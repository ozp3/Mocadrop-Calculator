import os
import json
import time
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

import requests
from datetime import datetime, timezone

# API keys are read from the environment (see .env.example); never hard-code them.
COINGECKO_API_KEY = os.getenv("COINGECKO_API_KEY", "")
OPENSEA_API_KEY = os.getenv("OPENSEA_API_KEY", "")
CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "price_cache.json")
CACHE_TTL = 300  # seconds (5 minutes)

def save_cache(data):
    try:
        # Write to a temp file and rename, so other workers never read a
        # half-written cache.
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(CACHE_FILE), prefix="price_cache.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump({
                    "timestamp": int(time.time()),
                    "data": data
                }, f)
            os.replace(tmp, CACHE_FILE)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
    except Exception as e:
        print(f"[ERROR] Failed to save cache: {e}")

def load_cache():
    if not os.path.exists(CACHE_FILE):
        # Nothing cached yet. Do not write a placeholder file: another worker
        # may be writing fresh prices right now.
        return None, None

    try:
        with open(CACHE_FILE, "r") as f:
            content = json.load(f)
            timestamp = content.get("timestamp", 0)
            if "data" in content:
                return content["data"], timestamp
    except Exception as e:
        print(f"[ERROR] Failed to load cache: {e}")
    return None, None

HTTP_HEADERS = {
    "accept": "application/json",
    # Some providers reject the default python-requests agent from cloud IPs.
    "user-agent": "mocaversetools/1.0 (+https://mocaversetools.fun)",
}


REQUEST_TIMEOUT = 5  # seconds per provider request
REFRESH_BUDGET = 12  # seconds for a whole refresh (gunicorn kills at 30)


def _timeout(deadline):
    """Per-request timeout within the refresh budget; None if it is spent."""
    if deadline is None:
        return REQUEST_TIMEOUT
    remaining = deadline - time.monotonic()
    return min(REQUEST_TIMEOUT, remaining) if remaining >= 1 else None


def fetch_json(url, params=None, headers=None, deadline=None):
    """(json, http_status). Never logs headers, so keys stay out of logs."""
    timeout = _timeout(deadline)
    if timeout is None:
        print(f"[WARN] Refresh budget spent; skipping {url}")
        return None, None
    try:
        res = requests.get(url, params=params, headers=headers, timeout=timeout)
        res.raise_for_status()
        return res.json(), res.status_code
    except requests.HTTPError as e:
        status = e.response.status_code if e.response is not None else None
        print(f"[ERROR] Request failed for {url}: HTTP {status if status is not None else e}")
        return None, status
    except Exception as e:
        print(f"[ERROR] Request failed for {url}: {type(e).__name__}")
        return None, None


def safe_get(url, params=None, headers=None, deadline=None):
    return fetch_json(url, params=params, headers=headers, deadline=deadline)[0]


COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"
# MOCA is quoted in KRW directly; the "usd" coin id is an unrelated token, not
# the US dollar, so it must not be used as a USD/KRW rate.
COINGECKO_PARAMS = {"ids": "ethereum,mocaverse,bitcoin", "vs_currencies": "usd,krw"}


def _coingecko_complete(data):
    return (isinstance(data, dict)
            and all(isinstance(data.get(c), dict) for c in ("ethereum", "mocaverse", "bitcoin"))
            and data["mocaverse"].get("usd"))


def _coingecko_key():
    return (COINGECKO_API_KEY or "").strip()


def get_prices_public(deadline=None):
    # Public API request without the API key
    return safe_get(COINGECKO_URL, params=COINGECKO_PARAMS, headers=dict(HTTP_HEADERS), deadline=deadline)


def get_prices_with_key(deadline=None):
    key = _coingecko_key()
    if not key:
        print("[WARN] COINGECKO_API_KEY is not set; skipping keyed CoinGecko request.")
        return None
    headers = dict(HTTP_HEADERS)
    headers["x-cg-demo-api-key"] = key
    data, status = fetch_json(COINGECKO_URL, params=COINGECKO_PARAMS, headers=headers, deadline=deadline)
    if status in (401, 403):
        print(f"[WARN] CoinGecko rejected COINGECKO_API_KEY (HTTP {status}): the key may be invalid, "
              "or a Pro key used against the Demo endpoint.")
    return data


def get_prices(deadline=None):
    """CoinGecko prices. The keyless endpoint is rate limited per IP and shared
    host IPs (Render) hit that limit, so the key is tried first when set."""
    order = (get_prices_with_key, get_prices_public) if _coingecko_key() else (get_prices_public,)
    for fetch in order:
        data = fetch(deadline)
        if _coingecko_complete(data):
            return data
    return None


def get_moca_nft_floor_price_eth(deadline=None):
    headers = dict(HTTP_HEADERS)
    key = (OPENSEA_API_KEY or "").strip()
    if key:
        headers["x-api-key"] = key
    data = safe_get("https://api.opensea.io/api/v2/collections/mocaverse/stats",
                    headers=headers, deadline=deadline)
    if isinstance(data, dict) and isinstance(data.get("total"), dict) and data["total"].get("floor_price"):
        return data["total"]["floor_price"]
    print("[WARN] NFT floor_price not found in response.")
    return None


_refresh_lock = threading.Lock()
_last_refresh_attempt = 0.0  # per worker; limits retries while APIs are down
RETRY_AFTER = 60  # seconds


def _row_live(row):
    return isinstance(row, dict) and row.get("price") not in (None, "", "Unavailable")


def _has_live_prices(summary):
    """True if the summary holds at least one real price."""
    return any(_row_live(v) for v in (summary or {}).values())


def get_price_summary():
    """Market summary, served from the cache file while it is younger than
    CACHE_TTL. The file is shared by all gunicorn workers; the lock keeps one
    worker thread from refreshing it several times at once."""
    cached, cached_timestamp = load_cache()
    if cached and cached_timestamp and _has_live_prices(cached) and time.time() - cached_timestamp < CACHE_TTL:
        return cached, cached_timestamp

    with _refresh_lock:
        # Another thread may have refreshed the cache while we waited.
        cached, cached_timestamp = load_cache()
        if cached and cached_timestamp and _has_live_prices(cached) and time.time() - cached_timestamp < CACHE_TTL:
            return cached, cached_timestamp
        global _last_refresh_attempt
        if time.time() - _last_refresh_attempt < RETRY_AFTER:
            # A refresh just failed: serve what we have instead of retrying.
            return (cached or _empty_summary()), cached_timestamp or int(time.time())
        _last_refresh_attempt = time.time()
        return _refresh_price_summary(cached, cached_timestamp)


def _empty_summary():
    return {
        "MOCA/USDT": {"price": "Unavailable"},
        "MOCA/ETH": {"price": "Unavailable"},
        "MOCA/BTC": {"price": "Unavailable"},
        "MOCA/KRW": {"price": "Unavailable"},
        "MOCAVERSE NFT FLOOR": {"price": "Unavailable"},
        "MOCA NFT/MOCA": {"price": "Unavailable"}
    }


# Fallback prices from public, keyless exchange tickers. They are used only for
# the inputs CoinGecko did not return. Each input tries its sources in order.
def _positive(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _gate_last(pair):
    def fetch(deadline):
        data = safe_get("https://api.gateio.ws/api/v4/spot/tickers", params={"currency_pair": pair},
                        headers=dict(HTTP_HEADERS), deadline=deadline)
        if isinstance(data, list) and data and isinstance(data[0], dict):
            return _positive(data[0].get("last"))
        return None
    return ("gate", fetch)


def _bybit_last(symbol):
    def fetch(deadline):
        data = safe_get("https://api.bybit.com/v5/market/tickers", params={"category": "spot", "symbol": symbol},
                        headers=dict(HTTP_HEADERS), deadline=deadline)
        try:
            return _positive(data["result"]["list"][0]["lastPrice"])
        except (TypeError, KeyError, IndexError):
            return None
    return ("bybit", fetch)


def _upbit_krw(market):
    def fetch(deadline):
        data = safe_get("https://api.upbit.com/v1/ticker", params={"markets": market},
                        headers=dict(HTTP_HEADERS), deadline=deadline)
        if isinstance(data, list) and data and isinstance(data[0], dict):
            return _positive(data[0].get("trade_price"))
        return None
    return ("upbit", fetch)


def _bithumb_krw(pair):
    def fetch(deadline):
        data = safe_get(f"https://api.bithumb.com/public/ticker/{pair}", headers=dict(HTTP_HEADERS),
                        deadline=deadline)
        if isinstance(data, dict) and data.get("status") == "0000" and isinstance(data.get("data"), dict):
            return _positive(data["data"].get("closing_price"))
        return None
    return ("bithumb", fetch)


FALLBACK_SOURCES = {
    "moca_usd": (_gate_last("MOCA_USDT"), _bybit_last("MOCAUSDT")),
    "eth_usd": (_gate_last("ETH_USDT"), _bybit_last("ETHUSDT")),
    "btc_usd": (_gate_last("BTC_USDT"), _bybit_last("BTCUSDT")),
    "moca_krw": (_upbit_krw("KRW-MOCA"), _bithumb_krw("MOCA_KRW")),
}


def _first_fallback(name, deadline):
    """(value, source) from the first exchange that answers for this input."""
    for source, fetch in FALLBACK_SOURCES[name]:
        try:
            value = fetch(deadline)
        except Exception as e:
            print(f"[ERROR] Fallback {source} for {name} failed: {type(e).__name__}")
            value = None
        if value:
            return value, source
    return None, None


def _coingecko_inputs(prices):
    prices = prices if isinstance(prices, dict) else {}

    def pick(coin, currency):
        entry = prices.get(coin)
        return _positive(entry.get(currency)) if isinstance(entry, dict) else None

    return {
        "moca_usd": pick("mocaverse", "usd"),
        "eth_usd": pick("ethereum", "usd"),
        "btc_usd": pick("bitcoin", "usd"),
        "moca_krw": pick("mocaverse", "krw"),
    }


def _gather_inputs(deadline):
    """CoinGecko, OpenSea and the exchange fallbacks run at the same time, so a
    slow provider cannot use up the budget the others need. CoinGecko wins
    for every input it returns; the exchanges fill only what it is missing."""
    with ThreadPoolExecutor(max_workers=2 + len(FALLBACK_SOURCES)) as pool:
        cg_future = pool.submit(get_prices, deadline)
        nft_future = pool.submit(get_moca_nft_floor_price_eth, deadline)
        fb_futures = {name: pool.submit(_first_fallback, name, deadline) for name in FALLBACK_SOURCES}
        inputs = _coingecko_inputs(cg_future.result())
        sources = {name: "coingecko" for name, value in inputs.items() if value}
        for name, future in fb_futures.items():
            value, source = future.result()
            if not inputs.get(name) and value:
                inputs[name], sources[name] = value, source
        nft_floor = nft_future.result()
    print("[INFO] Price sources: " + ", ".join(f"{name}={sources.get(name, 'none')}" for name in FALLBACK_SOURCES)
          + f", nft_floor={'opensea' if nft_floor else 'none'}")
    return inputs, nft_floor


def _refresh_price_summary(cached, cached_timestamp):
    """Each row is filled on its own: one failing provider or missing field
    leaves only the rows that depend on it Unavailable."""
    summary = _empty_summary()
    try:
        deadline = time.monotonic() + REFRESH_BUDGET
        inputs, nft_floor = _gather_inputs(deadline)
        eth_usd = inputs["eth_usd"]
        btc_usd = inputs["btc_usd"]
        moca_usd = inputs["moca_usd"]
        moca_krw = inputs["moca_krw"]

        if moca_usd:
            summary["MOCA/USDT"]["price"] = f"{moca_usd:.4f}"
            if eth_usd:
                summary["MOCA/ETH"]["price"] = f"{moca_usd / eth_usd:.8f}"
            if btc_usd:
                summary["MOCA/BTC"]["price"] = f"{moca_usd / btc_usd:.10f}"
        if moca_krw:
            summary["MOCA/KRW"]["price"] = f"{moca_krw:.2f}"
        if nft_floor:
            summary["MOCAVERSE NFT FLOOR"]["price"] = f"{nft_floor:.4f} ETH"
            if eth_usd and moca_usd:
                summary["MOCA NFT/MOCA"]["price"] = f"{nft_floor * eth_usd / moca_usd:.2f}"
    except Exception as e:
        print(f"[ERROR] get_price_summary failed: {type(e).__name__}: {e}")

    now = int(time.time())
    fresh = _has_live_prices(summary)
    for pair, row in summary.items():
        if _row_live(row):
            row["updated"] = now
        else:
            # Keep the last good value of a row whose provider failed this time.
            old = (cached or {}).get(pair)
            if _row_live(old):
                summary[pair] = dict(old)

    if fresh:
        save_cache(summary)
        return summary, now
    print("[WARN] No live prices from any provider; serving cached summary")
    if cached:
        return cached, cached_timestamp or now
    return summary, now


def get_last_updated_string():
    try:
        if not os.path.exists(CACHE_FILE):
            return None
        with open(CACHE_FILE, "r") as f:
            content = json.load(f)
            timestamp = content.get("timestamp")
            if timestamp:
                dt = datetime.fromtimestamp(timestamp, timezone.utc)
                return dt.strftime("Last update: %H:%M UTC")
    except Exception as e:
        print(f"[ERROR] Reading last update time: {e}")
    return None

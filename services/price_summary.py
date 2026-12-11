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


# Fallbacks, used only for inputs CoinGecko did not return. Sources were kept
# only where their published terms allow showing the data on this site:
# - Gate.io public spot tickers for MOCA, ETH and BTC in USDT.
# - MOCA/KRW is derived as MOCA/USD x USD/KRW from ExchangeRate-API's open
#   endpoint (attribution required, raw rates must not be redistributed;
#   its docs ask for at most one request per hour, hence the cache below).
# Upbit, Bithumb, Bybit and KuCoin were left out because of their terms.
COINGECKO_BUDGET = 6  # seconds of REFRESH_BUDGET CoinGecko may use
FX_URL = "https://open.er-api.com/v6/latest/USD"
FX_TTL = 3600  # seconds
_fx_cache = None  # (usd_krw, time.monotonic() when fetched)


def _positive(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _gate_last(pair, deadline):
    data = safe_get("https://api.gateio.ws/api/v4/spot/tickers", params={"currency_pair": pair},
                    headers=dict(HTTP_HEADERS), deadline=deadline)
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return _positive(data[0].get("last"))
    return None


def get_usd_krw(deadline=None):
    global _fx_cache
    if _fx_cache and time.monotonic() - _fx_cache[1] < FX_TTL:
        return _fx_cache[0]
    data = safe_get(FX_URL, headers=dict(HTTP_HEADERS), deadline=deadline)
    rate = None
    if isinstance(data, dict) and data.get("result") == "success" and isinstance(data.get("rates"), dict):
        rate = _positive(data["rates"].get("KRW"))
    if rate:
        _fx_cache = (rate, time.monotonic())
    return rate


GATE_PAIRS = {"moca_usd": "MOCA_USDT", "eth_usd": "ETH_USDT", "btc_usd": "BTC_USDT"}
INPUTS = ("moca_usd", "eth_usd", "btc_usd", "moca_krw")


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
    """CoinGecko first (within COINGECKO_BUDGET), OpenSea alongside it. Only
    the inputs CoinGecko did not return are then asked of the fallbacks, in
    the time left. Returns (inputs, sources, nft_floor)."""
    cg_deadline = min(deadline, time.monotonic() + COINGECKO_BUDGET)
    with ThreadPoolExecutor(max_workers=1 + len(GATE_PAIRS)) as pool:
        nft_future = pool.submit(get_moca_nft_floor_price_eth, deadline)
        inputs = _coingecko_inputs(get_prices(cg_deadline))
        sources = {name: ("coingecko",) for name, value in inputs.items() if value}

        missing = [name for name in GATE_PAIRS if not inputs[name]]
        need_fx = not inputs["moca_krw"]
        gate = {name: pool.submit(_gate_last, GATE_PAIRS[name], deadline) for name in missing}
        fx_future = pool.submit(get_usd_krw, deadline) if need_fx else None
        for name, future in gate.items():
            value = future.result()
            if value:
                inputs[name], sources[name] = value, ("gate",)
        if fx_future is not None:
            usd_krw = fx_future.result()
            if usd_krw and inputs["moca_usd"]:
                inputs["moca_krw"] = inputs["moca_usd"] * usd_krw
                sources["moca_krw"] = sources["moca_usd"] + ("exchangerate-api",)
        nft_floor = nft_future.result()
    print("[INFO] Price sources: " + ", ".join(f"{n}={'+'.join(sources.get(n, ('none',)))}" for n in INPUTS)
          + f", nft_floor={'opensea' if nft_floor else 'none'}")
    return inputs, sources, nft_floor


def _fmt_usd(value):
    # MOCA trades well below one dollar: keep four significant digits.
    return f"{value:.2f}" if value >= 1000 else f"{value:#.4g}"


SOURCE_LINKS = {
    # CoinGecko's API terms require the words "Powered by CoinGecko".
    "coingecko": ("Powered by CoinGecko", "https://www.coingecko.com"),
    "opensea": ("OpenSea", "https://opensea.io"),
    "gate": ("Gate.io", "https://www.gate.com"),
    # ExchangeRate-API's open endpoint requires this attribution link.
    "exchangerate-api": ("Rates By Exchange Rate API", "https://www.exchangerate-api.com"),
}


def sources_used(summary):
    """[(label, url)] of the providers behind the rows currently shown."""
    used = set()
    for row in (summary or {}).values():
        if _row_live(row) and isinstance(row.get("sources"), list):
            used.update(row["sources"])
    return [SOURCE_LINKS[key] for key in SOURCE_LINKS if key in used]


def _refresh_price_summary(cached, cached_timestamp):
    """Each row is filled on its own: one failing provider or missing field
    leaves only the rows that depend on it Unavailable."""
    summary = _empty_summary()
    try:
        deadline = time.monotonic() + REFRESH_BUDGET
        inputs, sources, nft_floor = _gather_inputs(deadline)
        eth_usd = inputs["eth_usd"]
        btc_usd = inputs["btc_usd"]
        moca_usd = inputs["moca_usd"]
        moca_krw = inputs["moca_krw"]

        def src(*names):
            return sorted({s for n in names for s in sources.get(n, ())})

        if moca_usd:
            summary["MOCA/USDT"].update(price=_fmt_usd(moca_usd), sources=src("moca_usd"))
            if eth_usd:
                summary["MOCA/ETH"].update(price=f"{moca_usd / eth_usd:.8f}", sources=src("moca_usd", "eth_usd"))
            if btc_usd:
                summary["MOCA/BTC"].update(price=f"{moca_usd / btc_usd:.10f}", sources=src("moca_usd", "btc_usd"))
        if moca_krw:
            summary["MOCA/KRW"].update(price=f"{moca_krw:.2f}", sources=src("moca_krw"))
        if nft_floor:
            summary["MOCAVERSE NFT FLOOR"].update(price=f"{nft_floor:.4f} ETH", sources=["opensea"])
            if eth_usd and moca_usd:
                summary["MOCA NFT/MOCA"].update(price=f"{nft_floor * eth_usd / moca_usd:.2f}",
                                                sources=["opensea"] + src("moca_usd", "eth_usd"))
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

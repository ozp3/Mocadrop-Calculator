import os
import json
import time
import tempfile
import threading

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


def safe_get(url, params=None, headers=None, timeout=8):
    try:
        res = requests.get(url, params=params, headers=headers, timeout=timeout)
        res.raise_for_status()
        return res.json()
    except requests.HTTPError as e:
        status = e.response.status_code if e.response is not None else e
        print(f"[ERROR] Request failed for {url}: HTTP {status}")
    except Exception as e:
        print(f"[ERROR] Request failed for {url}: {type(e).__name__}")
    return None


COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"
# MOCA is quoted in KRW directly; the "usd" coin id is an unrelated token, not
# the US dollar, so it must not be used as a USD/KRW rate.
COINGECKO_PARAMS = {"ids": "ethereum,mocaverse,bitcoin", "vs_currencies": "usd,krw"}


def _coingecko_complete(data):
    return (isinstance(data, dict)
            and all(isinstance(data.get(c), dict) for c in ("ethereum", "mocaverse", "bitcoin"))
            and data["mocaverse"].get("usd"))


def get_prices_public():
    # Public API request without the API key
    return safe_get(COINGECKO_URL, params=COINGECKO_PARAMS, headers=dict(HTTP_HEADERS))


def get_prices_with_key():
    if not COINGECKO_API_KEY:
        print("[WARN] COINGECKO_API_KEY is not set; skipping keyed CoinGecko request.")
        return None
    headers = dict(HTTP_HEADERS)
    headers["x-cg-demo-api-key"] = COINGECKO_API_KEY.strip()
    return safe_get(COINGECKO_URL, params=COINGECKO_PARAMS, headers=headers)


def get_prices():
    """CoinGecko prices. The keyless endpoint is rate limited per IP and shared
    host IPs (Render) hit that limit, so the key is tried first when set."""
    order = (get_prices_with_key, get_prices_public) if COINGECKO_API_KEY else (get_prices_public,)
    for fetch in order:
        data = fetch()
        if _coingecko_complete(data):
            return data
    return None


def get_moca_nft_floor_price_eth():
    headers = dict(HTTP_HEADERS)
    if OPENSEA_API_KEY:
        headers["x-api-key"] = OPENSEA_API_KEY.strip()
    data = safe_get("https://api.opensea.io/api/v2/collections/mocaverse/stats",
                    headers=headers)
    if isinstance(data, dict) and isinstance(data.get("total"), dict) and data["total"].get("floor_price"):
        return data["total"]["floor_price"]
    print("[WARN] NFT floor_price not found in response.")
    return None


_refresh_lock = threading.Lock()
_last_refresh_attempt = 0.0  # per worker; limits retries while APIs are down
RETRY_AFTER = 60  # seconds


def _has_live_prices(summary):
    """True if the cached summary holds at least one real price."""
    return any(
        isinstance(v, dict) and v.get("price") not in (None, "", "Unavailable")
        for v in (summary or {}).values()
    )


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


def _refresh_price_summary(cached, cached_timestamp):
    """Each row is filled on its own: one failing provider or missing field
    leaves only the rows that depend on it Unavailable."""
    summary = _empty_summary()
    try:
        prices = get_prices() or {}
        eth_usd = prices.get("ethereum", {}).get("usd")
        btc_usd = prices.get("bitcoin", {}).get("usd")
        moca_usd = prices.get("mocaverse", {}).get("usd")
        moca_krw = prices.get("mocaverse", {}).get("krw")
        nft_floor = get_moca_nft_floor_price_eth()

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

    if _has_live_prices(summary):
        save_cache(summary)
        return summary, int(time.time())
    print("[WARN] No live prices from any provider; serving cached summary")
    if cached:
        return cached, cached_timestamp or int(time.time())
    return summary, int(time.time())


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

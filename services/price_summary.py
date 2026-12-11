import os
import json
import time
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
        tmp = f"{CACHE_FILE}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump({
                "timestamp": int(time.time()),
                "data": data
            }, f)
        os.replace(tmp, CACHE_FILE)
    except Exception as e:
        print(f"[ERROR] Failed to save cache: {e}")

def load_cache():
    if not os.path.exists(CACHE_FILE):
        print("[WARN] Cache file not found, creating default cache.")
        default_data = {
            "MOCA/USDT": {"price": "Unavailable"},
            "MOCA/ETH": {"price": "Unavailable"},
            "MOCA/BTC": {"price": "Unavailable"},
            "MOCA/KRW": {"price": "Unavailable"},
            "MOCAVERSE NFT FLOOR": {"price": "Unavailable"},
            "MOCA NFT/MOCA": {"price": "Unavailable"}
        }
        save_cache(default_data)

    try:
        with open(CACHE_FILE, "r") as f:
            content = json.load(f)
            timestamp = content.get("timestamp", 0)
            if "data" in content:
                return content["data"], timestamp
    except Exception as e:
        print(f"[ERROR] Failed to load cache: {e}")
    return None, None

def safe_get(url, params=None, headers=None, timeout=5):
    try:
        res = requests.get(url, params=params, headers=headers, timeout=timeout)
        res.raise_for_status()
        return res.json()
    except Exception as e:
        print(f"[ERROR] Request failed for {url}: {e}")
        return None

def get_prices_public():
    # Public API request without the API key
    headers = {
        "accept": "application/json"  # Public request
    }
    data = safe_get("https://api.coingecko.com/api/v3/simple/price",
                     params={
                         "ids": "ethereum,mocaverse,bitcoin,usd",
                         "vs_currencies": "usd,krw"
                     }, headers=headers)
    return data

def get_prices_with_key():
    if not COINGECKO_API_KEY:
        print("[WARN] COINGECKO_API_KEY is not set; skipping keyed CoinGecko request.")
        return None
    # API key-based request for CoinGecko
    headers = {
        "accept": "application/json",
        "x-cg-demo-api-key": COINGECKO_API_KEY  # Using the API key for authenticated requests
    }
    data = safe_get("https://api.coingecko.com/api/v3/simple/price",
                     params={
                         "ids": "ethereum,mocaverse,bitcoin,usd",
                         "vs_currencies": "usd,krw"
                     }, headers=headers)
    return data

def get_moca_nft_floor_price_eth():
    headers = {"accept": "application/json"}
    if OPENSEA_API_KEY:
        headers["x-api-key"] = OPENSEA_API_KEY
    data = safe_get("https://api.opensea.io/api/v2/collections/mocaverse/stats",
                    headers=headers)
    if data and "total" in data and "floor_price" in data["total"]:
        return data["total"]["floor_price"]
    print("[WARN] NFT floor_price not found in response.")
    return None

def calculate_moca_parity(eth_usd=None, moca_usd=None):
    try:
        # Avoid multiple calls by fetching prices once
        if eth_usd is None or moca_usd is None:
            price_data = get_prices_public()
            eth_usd = price_data.get("ethereum", {}).get("usd", None) if eth_usd is None else eth_usd
            moca_usd = price_data.get("mocaverse", {}).get("usd", None) if moca_usd is None else moca_usd
        nft_floor_eth = get_moca_nft_floor_price_eth()
        if eth_usd and moca_usd and nft_floor_eth:
            nft_floor_usd = nft_floor_eth * eth_usd
            parity = nft_floor_usd / moca_usd
            return round(parity, 2), nft_floor_eth
    except Exception as e:
        print(f"[ERROR] calculate_moca_parity failed: {e}")
    return None, None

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
        if cached and time.time() - _last_refresh_attempt < RETRY_AFTER:
            # A refresh just failed or is stale-but-recent: serve what we have.
            return cached, cached_timestamp or int(time.time())
        _last_refresh_attempt = time.time()
        return _refresh_price_summary(cached, cached_timestamp)


def _refresh_price_summary(cached, cached_timestamp):
    summary = {
        "MOCA/USDT": {"price": "Unavailable"},
        "MOCA/ETH": {"price": "Unavailable"},
        "MOCA/BTC": {"price": "Unavailable"},
        "MOCA/KRW": {"price": "Unavailable"},
        "MOCAVERSE NFT FLOOR": {"price": "Unavailable"},
        "MOCA NFT/MOCA": {"price": "Unavailable"}
    }

    try:
        print("[INFO] Trying API 1 (Public Request)")
        price_data = get_prices_public()  # First try public request
        if not price_data:
            print("[INFO] Public request failed, trying API 2 (API Key Request)")
            price_data = get_prices_with_key()  # If public fails, use API key

        eth_usd = price_data.get("ethereum", {}).get("usd", None)
        moca_usd = price_data.get("mocaverse", {}).get("usd", None)
        btc_usd = price_data.get("bitcoin", {}).get("usd", None)
        krw_rate = price_data.get("usd", {}).get("krw", None)

        parity, nft_floor = calculate_moca_parity(eth_usd, moca_usd)

        # Check if the data is incomplete and fallback to cached data
        if not all([eth_usd, moca_usd, btc_usd, krw_rate]):
            print("[WARN] Incomplete API data, using cached summary")
            if cached:
                return cached, cached_timestamp or int(time.time())
            return summary, int(time.time())

        # Fill the summary with the latest price data
        summary["MOCA/USDT"]["price"] = f"{moca_usd:.4f}"
        summary["MOCA/ETH"]["price"] = f"{moca_usd / eth_usd:.6f}"
        summary["MOCA/BTC"]["price"] = f"{moca_usd / btc_usd:.8f}"
        summary["MOCA/KRW"]["price"] = f"{moca_usd * krw_rate:.2f}"
        summary["MOCAVERSE NFT FLOOR"]["price"] = f"{nft_floor:.4f} ETH" if nft_floor else "Unavailable"
        summary["MOCA NFT/MOCA"]["price"] = f"{parity:.2f}" if parity else "Unavailable"

        # Save the updated data to the cache
        save_cache(summary)
        return summary, int(time.time())

    except Exception as e:
        print(f"[ERROR] get_price_summary failed: {e}")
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

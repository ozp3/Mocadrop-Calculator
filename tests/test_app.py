"""Route tests with every external API mocked (no network)."""

import os
import re
import tempfile
import unittest
from unittest import mock

import requests

import services.price_summary as price_summary
from app import app

API = "https://api.staking.mocaverse.xyz/api"

PROJECTS = {
    "data": [
        {"id": "p-flex", "name": "Flexy", "urlSlug": "flexy", "tokenTicker": "FLX", "tokensOffered": "1000000",
         "registrationEndDate": "2025-01-01T00:00:00.000Z", "mode": "flexible"},
        {"id": "p-fixed", "name": "Fixie", "urlSlug": "fixie", "tokenTicker": "FIX", "tokensOffered": "500000",
         "registrationEndDate": "2025-01-01T00:00:00.000Z", "mode": "fixed"},
    ]
}
POOLS = {
    "flexy": {"stakingPowerBurnt": "4000000", "registrationEndDate": "2025-01-01T00:00:00.000Z", "mode": "flexible"},
    "fixie": {
        "stakingPowerBurnt": "2500000",
        "registrationEndDate": "2025-01-01T00:00:00.000Z",
        "mode": "fixed",
        "tierConfig": [
            {"tier": 1, "minPower": "1000", "lots": 10, "tokenAllocation": "1234.5678"},
            {"tier": 2, "minPower": "500", "lots": 0, "tokenAllocation": "99.9"},
        ],
    },
}
WALLET = {"totalGenerated": "1000", "baseRatePerDay": "8.64", "boostRatePerDay": "1", "totalBoostPercent": 5,
          "earlyBonus": "0", "balance": "1234.5", "tier": 2}
ELIGIBILITY = {"tier": 1, "snapshotedAt": "2025-01-01T00:00:00.000Z", "tierParticipationCount": 7}
ADDR = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(str(self.status_code))

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


# Fallback prices differ from the CoinGecko fixture so tests can tell which
# source filled a row.
GATE = {"MOCA_USDT": "0.2", "ETH_USDT": "4000", "BTC_USDT": "100000"}
FX = {"result": "success", "base_code": "USD", "rates": {"USD": 1, "KRW": 1500}}


def fake_exchange(url, params):
    if url == "https://api.gateio.ws/api/v4/spot/tickers":
        pair = params.get("currency_pair")
        return FakeResponse([{"currency_pair": pair, "last": GATE[pair]}])
    if url == "https://open.er-api.com/v6/latest/USD":
        return FakeResponse(FX)
    return None


def fake_get(url, *args, **kwargs):
    if url == f"{API}/mocadrop/projects/":
        return FakeResponse(PROJECTS)
    for slug, pool in POOLS.items():
        if url == f"{API}/mocadrop/projects/{slug}":
            return FakeResponse(pool)
    if url.startswith(f"{API}/power"):
        return FakeResponse(WALLET)
    if url.endswith("/eligibility"):
        return FakeResponse(ELIGIBILITY)
    if "coingecko" in url:
        return FakeResponse({"ethereum": {"usd": 3000}, "mocaverse": {"usd": 0.1, "krw": 140}, "bitcoin": {"usd": 90000},
                             "usd": {"krw": 1.5}})
    if "opensea" in url:
        return FakeResponse({"total": {"floor_price": 1.5}})
    exchange = fake_exchange(url, kwargs.get("params") or {})
    if exchange is not None:
        return exchange
    raise AssertionError(f"unexpected URL {url}")


def text(resp):
    html = re.sub(r"(?s)<(script|style|svg)\b.*?</\1>", " ", resp.get_data(as_text=True))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


class RouteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for patcher in (
            mock.patch("requests.get", side_effect=fake_get),
            mock.patch.object(price_summary, "CACHE_FILE", os.path.join(tmp.name, "cache.json")),
            mock.patch.object(price_summary, "_last_refresh_attempt", 0.0),
            mock.patch.object(price_summary, "_fx_cache", None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = app.test_client()

    def test_index_market_summary(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("0.1000", text(r))  # MOCA/USDT
        self.assertIn("1.5000 ETH", text(r))  # NFT floor

    def test_index_post_redirects_old_forms(self):
        r = self.client.post("/", data={"project": "Fixie"})
        self.assertEqual(r.status_code, 303)
        self.assertIn("/calculator?project=Fixie", r.headers["Location"])

    def test_flexible_result_math(self):
        r = self.client.post("/result", data={"project": "Flexy", "sp_burned": "1000", "custom_price": "0.5"})
        self.assertEqual(r.status_code, 200)
        t = text(r)
        self.assertIn("$125.00", t)  # (1e6 / 4e6) * 1000 * 0.5
        self.assertIn("250.00", t)  # tokens received

    def test_fixed_tier_rewards(self):
        r = self.client.post("/calculator?project=Fixie", data={"custom_price": "2", "calculate_fixed": ""})
        self.assertEqual(r.status_code, 200)
        t = text(r)
        self.assertIn("2469.14", t)  # round(1234.5678 * 2, 2)
        self.assertIn("199.80", t)

    def test_eligibility_allocation(self):
        r = self.client.post("/calculator", data={"project": "Fixie", "evm_address": ADDR, "fetch_eligibility": ""})
        self.assertEqual(r.status_code, 200)
        self.assertIn("1763.668", text(r))  # 1234.5678 / (7 / 10)

    def test_utilities_profile(self):
        r = self.client.post("/utilities", data={"evm_address": ADDR, "fetch_wallet_data": ""})
        self.assertEqual(r.status_code, 200)
        self.assertIn("100.00", text(r))  # 8.64 / 0.0864 MOCA staked

    def test_malformed_api_data_does_not_500(self):
        def broken(url, *args, **kwargs):
            if url == f"{API}/mocadrop/projects/":
                return FakeResponse({"data": [{"name": "NoSlug"}, PROJECTS["data"][0]]})
            if url == f"{API}/mocadrop/projects/flexy":
                return FakeResponse({"stakingPowerBurnt": None})
            return FakeResponse(ValueError("not json"))

        with mock.patch("requests.get", side_effect=broken):
            for path in ("/", "/calculator", "/utilities"):
                self.assertEqual(self.client.get(path).status_code, 200, path)
            r = self.client.post("/result", data={"project": "Flexy", "sp_burned": "1", "custom_price": "1"})
            self.assertEqual(r.status_code, 302)

    def test_price_cache_served_within_ttl(self):
        self.client.get("/")
        with mock.patch("requests.get", side_effect=AssertionError("cache should be used")):
            self.assertEqual(self.client.get("/").status_code, 200)

    def _fixed_with_tiers(self, tier_config):
        pools = dict(POOLS, fixie=dict(POOLS["fixie"], tierConfig=tier_config))

        def get(url, *args, **kwargs):
            if url == f"{API}/mocadrop/projects/fixie":
                return FakeResponse(pools["fixie"])
            return fake_get(url, *args, **kwargs)

        with mock.patch("requests.get", side_effect=get):
            return self.client.post("/calculator?project=Fixie", data={"custom_price": "2", "calculate_fixed": ""})

    def test_malformed_tier_config_string(self):
        r = self._fixed_with_tiers("not-a-list")
        self.assertEqual(r.status_code, 200)

    def test_malformed_tier_config_non_dict_items(self):
        r = self._fixed_with_tiers(["junk", 3, POOLS["fixie"]["tierConfig"][0]])
        self.assertEqual(r.status_code, 200)
        self.assertIn("2469.14", text(r))  # the valid tier is still calculated

    def test_malformed_tier_config_null_allocation(self):
        tiers = [{"tier": 1, "minPower": "1", "lots": 1, "tokenAllocation": None}, POOLS["fixie"]["tierConfig"][1]]
        r = self._fixed_with_tiers(tiers)
        self.assertEqual(r.status_code, 200)
        self.assertIn("199.80", text(r))

    def _summary_with(self, get):
        with mock.patch("requests.get", side_effect=get):
            return price_summary.get_price_summary()[0]

    def test_krw_uses_moca_krw_quote(self):
        s = self._summary_with(fake_get)
        self.assertEqual(s["MOCA/KRW"]["price"], "140.00")  # not 0.1 * usd-token krw
        self.assertEqual(s["MOCA NFT/MOCA"]["price"], "45000.00")  # 1.5 * 3000 / 0.1

    def test_public_coingecko_refused_without_key_keeps_opensea_rows(self):
        def get(url, *args, **kwargs):
            if "coingecko" in url:
                return FakeResponse({}, status=429)
            return fake_get(url, *args, **kwargs)

        with mock.patch.object(price_summary, "COINGECKO_API_KEY", ""):
            s = self._summary_with(get)
        # CoinGecko refused: every CoinGecko row is filled from the fallbacks.
        self.assertEqual(s["MOCA/USDT"]["price"], "0.2000")  # Gate.io
        self.assertEqual(s["MOCA/ETH"]["price"], "0.00005000")  # 0.2 / 4000
        self.assertEqual(s["MOCA/BTC"]["price"], "0.0000020000")  # 0.2 / 100000
        self.assertEqual(s["MOCA/KRW"]["price"], "300.00")  # 0.2 * 1500 USD/KRW
        self.assertEqual(s["MOCAVERSE NFT FLOOR"]["price"], "1.5000 ETH")
        self.assertEqual(s["MOCA NFT/MOCA"]["price"], "30000.00")  # 1.5 * 4000 / 0.2
        self.assertEqual([label for label, _ in price_summary.sources_used(s)],
                         ["OpenSea", "Gate.io", "Rates By Exchange Rate API"])

    def test_coingecko_up_skips_fallbacks(self):
        called = []

        def get(url, *args, **kwargs):
            called.append(url)
            return fake_get(url, *args, **kwargs)

        s = self._summary_with(get)
        self.assertEqual(s["MOCA/USDT"]["price"], "0.1000")
        self.assertEqual(s["MOCA/KRW"]["price"], "140.00")
        self.assertFalse([u for u in called if "gateio" in u or "er-api" in u])
        self.assertEqual([label for label, _ in price_summary.sources_used(s)], ["Powered by CoinGecko", "OpenSea"])

    def test_coingecko_missing_field_is_filled_per_input(self):
        called = []

        def get(url, *args, params=None, **kwargs):
            called.append((url, (params or {}).get("currency_pair")))
            if "coingecko" in url:
                return FakeResponse({"ethereum": {"usd": 3000}, "mocaverse": {"usd": 0.1}, "bitcoin": {}})
            return fake_get(url, *args, params=params, **kwargs)

        s = self._summary_with(get)
        self.assertEqual(s["MOCA/USDT"]["price"], "0.1000")  # CoinGecko
        self.assertEqual(s["MOCA/ETH"]["price"], "0.00003333")  # CoinGecko ETH
        self.assertEqual(s["MOCA/BTC"]["price"], "0.0000010000")  # 0.1 / Gate BTC 100000
        self.assertEqual(s["MOCA/KRW"]["price"], "150.00")  # CoinGecko MOCA/USD * 1500
        gate_pairs = [pair for url, pair in called if "gateio" in url]
        self.assertEqual(gate_pairs, ["BTC_USDT"])  # only the missing input

    def test_unlisted_answers_are_not_prices(self):
        def get(url, *args, **kwargs):
            if "coingecko" in url:
                return FakeResponse({}, status=404)
            if "gateio" in url:
                return FakeResponse([{"last": "0"}])
            if "er-api" in url:
                return FakeResponse({"result": "error", "error-type": "unsupported-code"})
            return fake_get(url, *args, **kwargs)

        s = self._summary_with(get)
        for pair in ("MOCA/USDT", "MOCA/ETH", "MOCA/BTC", "MOCA/KRW", "MOCA NFT/MOCA"):
            self.assertEqual(s[pair]["price"], "Unavailable", pair)
        self.assertEqual(s["MOCAVERSE NFT FLOOR"]["price"], "1.5000 ETH")

    def test_fx_down_only_blanks_krw(self):
        def get(url, *args, **kwargs):
            if "coingecko" in url or "er-api" in url:
                return FakeResponse({}, status=429)
            return fake_get(url, *args, **kwargs)

        s = self._summary_with(get)
        self.assertEqual(s["MOCA/KRW"]["price"], "Unavailable")
        self.assertEqual(s["MOCA/USDT"]["price"], "0.2000")

    def test_fx_rate_is_cached(self):
        calls = []

        def get(url, *args, **kwargs):
            if "er-api" in url:
                calls.append(url)
            if "coingecko" in url:
                return FakeResponse({}, status=429)
            return fake_get(url, *args, **kwargs)

        self._summary_with(get)
        with mock.patch.object(price_summary, "CACHE_TTL", -1), \
                mock.patch.object(price_summary, "_last_refresh_attempt", 0.0):
            s = self._summary_with(get)
        self.assertEqual(len(calls), 1)
        self.assertEqual(s["MOCA/KRW"]["price"], "300.00")

    def test_usdt_price_keeps_small_values_readable(self):
        def get(url, *args, **kwargs):
            if "coingecko" in url:
                return FakeResponse({"ethereum": {"usd": 1445.47}, "mocaverse": {"usd": 0.00463205, "krw": 6.14},
                                     "bitcoin": {"usd": 46840}})
            return fake_get(url, *args, **kwargs)

        s = self._summary_with(get)
        self.assertEqual(s["MOCA/USDT"]["price"], "0.004632")

    def test_index_shows_data_sources(self):
        r = self.client.get("/")
        page = r.get_data(as_text=True)
        self.assertIn("Powered by CoinGecko", page)
        self.assertIn('href="https://www.coingecko.com"', page)
        self.assertNotIn("Gate.io", page)

    def test_coingecko_gets_only_its_share_of_budget(self):
        timeouts = []

        def get(url, *args, timeout=None, **kwargs):
            if "coingecko" in url:
                timeouts.append(timeout)
            return fake_get(url, *args, **kwargs)

        with mock.patch.object(price_summary, "COINGECKO_BUDGET", 2):
            self._summary_with(get)
        self.assertTrue(timeouts and all(t <= 2 for t in timeouts))

    def test_opensea_failure_only_blanks_nft_rows(self):
        def get(url, *args, **kwargs):
            if "opensea" in url:
                return FakeResponse({}, status=401)
            return fake_get(url, *args, **kwargs)

        s = self._summary_with(get)
        self.assertEqual(s["MOCA/USDT"]["price"], "0.1000")
        self.assertEqual(s["MOCAVERSE NFT FLOOR"]["price"], "Unavailable")
        self.assertEqual(s["MOCA NFT/MOCA"]["price"], "Unavailable")

    def test_keyed_failure_falls_back_to_keyless(self):
        calls = []

        def get(url, *args, headers=None, **kwargs):
            if "coingecko" in url:
                keyed = bool(headers and headers.get("x-cg-demo-api-key"))
                calls.append(keyed)
                if keyed:
                    return FakeResponse({}, status=401)
            return fake_get(url, *args, headers=headers, **kwargs)

        with mock.patch.object(price_summary, "COINGECKO_API_KEY", " test-key \n"):
            s = self._summary_with(get)
        self.assertEqual(calls, [True, False])
        self.assertEqual(s["MOCA/USDT"]["price"], "0.1000")

    def test_key_is_stripped_in_header(self):
        seen = []

        def get(url, *args, headers=None, **kwargs):
            if "coingecko" in url:
                seen.append((headers or {}).get("x-cg-demo-api-key"))
            return fake_get(url, *args, headers=headers, **kwargs)

        with mock.patch.object(price_summary, "COINGECKO_API_KEY", " test-key \n"):
            self._summary_with(get)
        self.assertEqual(seen, ["test-key"])

    def test_partial_failure_keeps_cached_rows(self):
        self._summary_with(fake_get)  # warm the cache with all six rows

        def get(url, *args, **kwargs):
            if "opensea" in url:
                return FakeResponse({}, status=503)
            return fake_get(url, *args, **kwargs)

        with mock.patch.object(price_summary, "CACHE_TTL", -1), \
                mock.patch.object(price_summary, "_last_refresh_attempt", 0.0):
            s = self._summary_with(get)
        self.assertEqual(s["MOCAVERSE NFT FLOOR"]["price"], "1.5000 ETH")
        self.assertEqual(s["MOCA NFT/MOCA"]["price"], "45000.00")
        on_disk, _ = price_summary.load_cache()
        self.assertEqual(on_disk["MOCAVERSE NFT FLOOR"]["price"], "1.5000 ETH")

    def test_refresh_respects_time_budget(self):
        timeouts = []

        def get(url, *args, timeout=None, **kwargs):
            timeouts.append(timeout)
            return fake_get(url, *args, **kwargs)

        self._summary_with(get)
        self.assertTrue(timeouts and all(t <= price_summary.REQUEST_TIMEOUT for t in timeouts))
        with mock.patch.object(price_summary, "REFRESH_BUDGET", 0), \
                mock.patch.object(price_summary, "CACHE_TTL", -1), \
                mock.patch.object(price_summary, "_last_refresh_attempt", 0.0):
            timeouts.clear()
            self._summary_with(get)
        self.assertEqual(timeouts, [])  # budget spent: no provider call

    def test_missing_cache_file_is_not_created_by_reads(self):
        self.assertEqual(price_summary.load_cache(), (None, None))
        self.assertFalse(os.path.exists(price_summary.CACHE_FILE))

    def test_unexpected_ens_error_is_clean(self):
        from ens.exceptions import ENSException

        with mock.patch("services.ens_utils.Web3") as w3cls:
            w3cls.return_value.ens.address.side_effect = ENSException("boom")
            from services.ens_utils import resolve_ens_name
            self.assertEqual(resolve_ens_name("x.eth"), {"success": False, "error": "Could not resolve ENS name."})


if __name__ == "__main__":
    unittest.main()

import os
import time

import requests
from web3 import Web3
from web3.exceptions import Web3Exception

from ens.exceptions import ENSException, ENSValidationError, InvalidName, ResolverNotFound

# Raised by ENS for names that can never resolve (bad syntax etc.)
INVALID_NAME_ERRORS = (InvalidName, ENSValidationError)

# Public RPC providers that need no API key (checked Dec 2026).
# Override with a comma-separated ETH_RPC_URLS env var, e.g. a private RPC.
DEFAULT_RPC_LIST = [
    "https://ethereum-rpc.publicnode.com",
    "https://eth.drpc.org",
    "https://rpc.mevblocker.io",
    "https://1rpc.io/eth",
]
RPC_LIST = [u.strip() for u in os.getenv("ETH_RPC_URLS", "").split(",") if u.strip()] or DEFAULT_RPC_LIST

# Keep ENS lookups well inside gunicorn's default 30 s worker timeout.
RPC_TIMEOUT = 5  # seconds per request
TOTAL_BUDGET = 15  # seconds for all providers together

# Failures that say "this provider is unusable", so the next one is tried.
PROVIDER_ERRORS = (requests.exceptions.RequestException, Web3Exception, ValueError, OSError)


def resolve_ens_name(ens_name):
    """
    Resolve an ENS name, failing over to the next RPC provider only when a
    provider is unreachable or errors. A definitive "no address" answer stops
    the search, as every provider would give the same answer.

    :param ens_name: str, ENS name (e.g., vitalik.eth)
    :return: dict with success status and address or error message
    """
    deadline = time.monotonic() + TOTAL_BUDGET
    for rpc_url in RPC_LIST:
        remaining = deadline - time.monotonic()
        if remaining <= 1:
            print("[ENS] Time budget exhausted")
            break
        try:
            print(f"[ENS] Trying provider: {rpc_url}")
            w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": min(RPC_TIMEOUT, remaining)}))
            resolved = w3.ens.address(ens_name)
        except INVALID_NAME_ERRORS as e:
            print(f"[ENS] Invalid name {ens_name!r}: {e}")
            return {"success": False, "error": "Invalid ENS name."}
        except ResolverNotFound as e:
            print(f"[ENS] No resolver for {ens_name!r}: {e}")
            return {"success": False, "error": "ENS name not found."}
        except ENSException as e:
            # Any other ENS-level error is about the name, not the provider.
            print(f"[ENS] ENS error for {ens_name!r}: {e}")
            return {"success": False, "error": "Could not resolve ENS name."}
        except PROVIDER_ERRORS as e:
            print(f"[ENS] Error using {rpc_url}: {e}")
            continue

        if resolved:
            print(f"[ENS] Success with provider: {rpc_url}")
            return {"success": True, "address": resolved, "provider": rpc_url}
        print(f"[ENS] {ens_name} has no address record")
        return {"success": False, "error": "ENS name not found."}

    return {"success": False, "error": "No provider could resolve ENS."}


def resolve_ens_or_evm_address(input_value):
    """
    Resolves ENS name or validates EVM address.

    :param input_value: str, ENS name (e.g., vitalik.eth) or EVM address
    :return: dict with success status and address or error message
    """
    if input_value.endswith(".eth"):
        return resolve_ens_name(input_value)

    if Web3.is_address(input_value):
        return {"success": True, "type": "EVM", "address": input_value}

    return {"success": False, "error": "Invalid ENS or EVM address."}

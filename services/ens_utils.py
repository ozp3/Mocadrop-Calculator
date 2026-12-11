import os

from web3 import Web3

# Public RPC providers that need no API key (checked Dec 2026).
# Override with a comma-separated ETH_RPC_URLS env var, e.g. a private RPC.
DEFAULT_RPC_LIST = [
    "https://ethereum-rpc.publicnode.com",
    "https://eth.drpc.org",
    "https://rpc.mevblocker.io",
    "https://1rpc.io/eth",
]
RPC_LIST = [u.strip() for u in os.getenv("ETH_RPC_URLS", "").split(",") if u.strip()] or DEFAULT_RPC_LIST


def resolve_ens_name(ens_name):
    """
    Try to resolve ENS name using multiple public RPC providers.

    :param ens_name: str, ENS name (e.g., vitalik.eth)
    :return: dict with success status and address or error message
    """
    for rpc_url in RPC_LIST:
        try:
            print(f"[ENS] Trying provider: {rpc_url}")
            w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 8}))

            if not w3.is_connected():
                print(f"[ENS] Failed to connect: {rpc_url}")
                continue

            resolved = w3.ens.address(ens_name)
            if resolved:
                print(f"[ENS] Success with provider: {rpc_url}")
                return {"success": True, "address": resolved, "provider": rpc_url}
            print(f"[ENS] Name not found on: {rpc_url}")

        except Exception as e:
            print(f"[ENS] Error using {rpc_url}: {e}")
            continue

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

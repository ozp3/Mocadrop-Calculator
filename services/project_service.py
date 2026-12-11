import requests
from datetime import datetime, timezone

# Seconds to wait for the Mocaverse API before treating data as unavailable.
REQUEST_TIMEOUT = 10

# Malformed upstream payloads (non-JSON, wrong types, missing keys) are
# treated like an unreachable API instead of raising a 500.
DATA_ERRORS = (ValueError, TypeError, KeyError, AttributeError)

def fetch_projects():
    """
    Fetch the list of projects from the Mocaverse API.
    """
    try:
        response = requests.get("https://api.staking.mocaverse.xyz/api/mocadrop/projects/", timeout=REQUEST_TIMEOUT)
        response.raise_for_status()  # Check for errors
        data = response.json().get("data", [])
    except requests.exceptions.RequestException as e:
        print(f"Error fetching project list: {e}")
        return []
    except DATA_ERRORS as e:
        print(f"Malformed project list: {e}")
        return []
    if not isinstance(data, list):
        print("Malformed project list: 'data' is not a list")
        return []

    projects = []
    for project in data:
        # Skip entries without the fields every page relies on.
        if not isinstance(project, dict) or not project.get("name") or not project.get("urlSlug"):
            print(f"Skipping malformed project entry: {project!r:.120}")
            continue
        projects.append(
            {
                "id": project.get("id"),  # ✅ id eklendi
                "name": project["name"],
                "url": f"https://api.staking.mocaverse.xyz/api/mocadrop/projects/{project['urlSlug']}",
                "iconUrl": project.get("iconUrl", ""),  # Proje ikonu
                "tokenIconUrl": project.get("tokenIconUrl", ""),  # Token ikonu
                "tokenTicker": project.get("tokenTicker", ""),
                "tokensOffered": project.get("tokensOffered", "0"),
                "registrationEndDate": project.get("registrationEndDate", "N/A"),
                "mode": project.get("mode", "flexible"),  # Mode: flexible or fixed
            }
        )
    return projects


def get_pool_data(project_url):
    """
    Fetch detailed data for a specific project.
    Handles 'mode: fixed' by returning tier configuration.
    """
    try:
        response = requests.get(project_url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        data = response.json()

        # Ortak veriler
        staking_power_burnt = float(data.get("stakingPowerBurnt", 0))
        registration_end_date = data.get("registrationEndDate", "N/A")

        if registration_end_date != "N/A":
            try:
                dt = datetime.strptime(registration_end_date, "%Y-%m-%dT%H:%M:%S.%fZ")
                registration_end_date = dt.strftime("%Y-%m-%d %H:%M:%S UTC")
            except ValueError:
                registration_end_date = "Invalid date format"

        # Mode kontrolü: fixed ise tierConfig verisini de al
        mode = data.get("mode", "flexible")
        tier_config = _clean_tier_config(data.get("tierConfig", [])) if mode == "fixed" else []

        return {
            "staking_power_burnt": staking_power_burnt,
            "registration_end_date": registration_end_date,
            "mode": mode,
            "tier_config": tier_config,
        }
    except (requests.exceptions.RequestException, *DATA_ERRORS) as e:
        print(f"Error fetching project data: {e}")
        return {
            "staking_power_burnt": None,
            "registration_end_date": "Error fetching date",
            "mode": "flexible",
            "tier_config": [],
        }

def _clean_tier_config(raw):
    """Keep only well-formed tiers (dicts with a numeric tokenAllocation).
    Valid tiers are returned unchanged, so formatting and math stay the same."""
    if not isinstance(raw, list):
        if raw:
            print("Malformed tierConfig: not a list")
        return []
    tiers = []
    for tier in raw:
        try:
            float(tier["tokenAllocation"])
        except (KeyError, TypeError, ValueError):
            print(f"Skipping malformed tier: {tier!r:.120}")
            continue
        tiers.append(tier)
    return tiers


def check_deadline(registration_end_date):
    """
    Check if the registration deadline has passed.
    """
    try:
        deadline = datetime.strptime(registration_end_date, "%Y-%m-%dT%H:%M:%S.%fZ")
        return datetime.now(timezone.utc).replace(tzinfo=None) > deadline
    except ValueError:
        return False

def fetch_wallet_data(evm_address):
    """
    Fetch wallet data for the given EVM address from the Mocaverse API.
    """
    api_url = f"https://api.staking.mocaverse.xyz/api/power?walletAddress={evm_address}"
    try:
        response = requests.get(api_url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        wallet_data = response.json()

        # Format numbers with commas
        def format_number(value):
            try:
                return f"{float(value):,.2f}" if value not in [None, "N/A"] else "N/A"
            except (ValueError, TypeError):
                return "N/A"

        # Parse and format data
        return {
            "totalGenerated": format_number(wallet_data.get("totalGenerated", "N/A")),
            "baseRatePerDay": format_number(wallet_data.get("baseRatePerDay", "N/A")),
            "boostRatePerDay": format_number(wallet_data.get("boostRatePerDay", "N/A")),
            "totalBoostPercent": wallet_data.get("totalBoostPercent", "N/A"),  # Percent remains unchanged
            "earlyBonus": format_number(wallet_data.get("earlyBonus", "N/A")),
            "balance": format_number(wallet_data.get("balance", "N/A")),
            "tier": wallet_data.get("tier", wallet_data.get("tierIndex", "N/A")),  # tier veya tierIndex
        }
    except (requests.exceptions.RequestException, *DATA_ERRORS) as e:
        print(f"Error fetching wallet data: {e}")
        return {"error": "Unable to fetch wallet data. Please try again."}


def fetch_wallet_project_eligibility(evm_address, project_id):
    """
    Fetch eligibility info for a wallet in a specific project.
    """
    api_url = f"https://api.staking.mocaverse.xyz/api/mocadrop/wallets/{evm_address}/projects/{project_id}/eligibility"
    try:
        response = requests.get(api_url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        data = response.json()

        # ✅ snapshotAt formatını düzelttik
        snapshot_raw = data.get("snapshotedAt")
        snapshot_fmt = snapshot_raw
        if snapshot_raw:
            try:
                dt = datetime.strptime(snapshot_raw, "%Y-%m-%dT%H:%M:%S.%fZ")
                snapshot_fmt = dt.strftime("%Y-%m-%d %H:%M:%S UTC")
            except (ValueError, TypeError):
                snapshot_fmt = snapshot_raw

        return {
            "tier": data.get("tier"),
            "snapshotedAt": snapshot_fmt,
            "tierParticipationCount": data.get("tierParticipationCount")
        }
    except (requests.exceptions.RequestException, *DATA_ERRORS) as e:
        print(f"Error fetching eligibility data: {e}")
        return {"error": "Unable to fetch eligibility data. Please try again."}

import os
import json
import datetime
from flask import render_template, request, redirect, url_for

from services.project_service import (
    fetch_projects,
    get_pool_data,
    check_deadline,
    fetch_wallet_data,
    fetch_wallet_project_eligibility  # ✅ eligibility fonksiyonu
)

from services.ens_utils import resolve_ens_or_evm_address

from services.price_summary import (
    get_price_summary,
    get_prices_public,
    get_prices_with_key,
    get_last_updated_string,   # ✅ last_updated import edildi
    calculate_moca_parity
)


def setup_routes(app):
    @app.route("/")
    def index():
        try:
            price_summary, _ = get_price_summary()
            last_updated = get_last_updated_string()
        except Exception as e:
            print(f"[ERROR] price_summary failed: {e}")
            price_summary = {}
            last_updated = None
        return render_template("index.html", price_summary=price_summary, last_updated=last_updated)

    @app.route("/calculator", methods=["GET", "POST"])
    def calculator():
        projects = fetch_projects()

        try:
            print("[INFO] Trying API 1 (Public Request)")
            price_data = get_prices_public()
            if not price_data:
                print("[INFO] Public request failed, trying API 2 (API Key Request)")
                price_data = get_prices_with_key()

            eth_usd = price_data.get('ethereum', {}).get('usd')
            moca_usd = price_data.get('mocaverse', {}).get('usd')
            moca_parity, _ = calculate_moca_parity(eth_usd, moca_usd)
        except Exception as e:
            # Price data is optional for this page (it is not used in any
            # calculation), so a CoinGecko/OpenSea outage must not block it.
            print(f"[WARN] Calculator: price data unavailable: {e}")
            moca_parity = None

        if not projects:
            return render_template("calculator.html", error="Could not fetch projects.",
                                   projects=[], token_name="", tokens_offered="",
                                   total_sp_burnt="", registration_end_date="",
                                   is_ended=False, mode="flexible", tiers=[],
                                   custom_price=None, expected_reward=None,
                                   wallet_data=None, evm_address=None,
                                   moca_parity=moca_parity,
                                   eligibility=None,
                                   last_updated=None)

        selected_project_name = request.values.get("project") or projects[0]["name"]
        selected_project = next((p for p in projects if p["name"] == selected_project_name), None)

        if not selected_project:
            return render_template("calculator.html", error="Invalid project selected.",
                                   projects=projects, token_name="", tokens_offered="",
                                   total_sp_burnt="", registration_end_date="",
                                   is_ended=False, mode="flexible", tiers=[],
                                   custom_price=None, expected_reward=None,
                                   wallet_data=None, evm_address=None,
                                   moca_parity=moca_parity,
                                   eligibility=None,
                                   last_updated=None)

        pool_data = get_pool_data(selected_project["url"])
        total_sp_burnt = pool_data.get("staking_power_burnt", 0)
        registration_end_date = pool_data.get("registration_end_date", "N/A")
        mode = pool_data.get("mode", "flexible")
        tier_config = pool_data.get("tier_config", [])
        is_ended = check_deadline(selected_project.get("registrationEndDate", ""))

        # ✅ Eligibility bilgisi için değişken
        eligibility = None
        evm_address = None

        # Eğer kullanıcı eligibility formunu doldurduysa
        if request.method == "POST" and "fetch_eligibility" in request.form:
            input_address = request.form.get("evm_address", "").strip()
            if input_address:
                result = resolve_ens_or_evm_address(input_address)
                if result["success"]:
                    evm_address = result["address"]
                    eligibility = fetch_wallet_project_eligibility(evm_address, selected_project.get("id"))
                else:
                    eligibility = {"error": result["error"]}

            # ✅ Kullanıcı eligibility arattığında last_updated güncellenir
            last_updated = datetime.datetime.now(datetime.timezone.utc).strftime("%H:%M UTC")
        else:
            # Normal durum: API’den gelen last_updated
            last_updated = get_last_updated_string()

        custom_price = None
        if mode == "fixed" and request.method == "POST" and "calculate_fixed" in request.form:
            try:
                custom_price = float(request.form.get("custom_price", 0))
                for tier in tier_config:
                    tokens_per_slot = float(tier.get("tokenAllocation", 0))
                    tier["expected_reward"] = round(tokens_per_slot * custom_price, 2)
            except ValueError:
                custom_price = None

        tokens_offered = selected_project.get("tokensOffered", "0")
        total_sp_burnt_display = f"{total_sp_burnt:,.0f}" if total_sp_burnt else "N/A"

        return render_template("calculator.html",
                               projects=projects,
                               token_name=selected_project["name"],
                               tokens_offered=tokens_offered,
                               total_sp_burnt=total_sp_burnt_display,
                               registration_end_date=registration_end_date,
                               is_ended=is_ended,
                               mode=mode,
                               tiers=tier_config,
                               custom_price=custom_price,
                               expected_reward=None,
                               wallet_data=None,
                               evm_address=evm_address,
                               moca_parity=moca_parity,
                               eligibility=eligibility,
                               last_updated=last_updated)  # ✅ eklendi

    @app.route("/result", methods=["GET", "POST"])
    def result():
        if request.method == "POST":
            project_name = request.form.get("project")
            try:
                custom_price = float(request.form.get("custom_price", 0))
                your_sp_burned = float(request.form.get("sp_burned", 0))
            except ValueError:
                return redirect(url_for("calculator"))

            projects = fetch_projects()
            selected_project = next((p for p in projects if p["name"] == project_name), None)

            if not selected_project:
                return redirect(url_for("calculator"))

            pool_data = get_pool_data(selected_project["url"])
            total_sp_burnt = pool_data.get("staking_power_burnt", 0)
            tokens_offered = float(selected_project.get("tokensOffered", 0))

            if total_sp_burnt > 0 and custom_price > 0 and your_sp_burned > 0:
                expected_reward = round((tokens_offered / total_sp_burnt) * your_sp_burned * custom_price, 2)
                tokens_received = round((tokens_offered / total_sp_burnt) * your_sp_burned, 2)

                return render_template("result.html",
                                       token_name=selected_project["name"],
                                       tokens_offered=tokens_offered,
                                       total_sp_burnt=f"{total_sp_burnt:,.0f}",
                                       your_sp_burn=your_sp_burned,
                                       token_price=custom_price,
                                       reward=expected_reward,
                                       tokens_received=tokens_received)

        return redirect(url_for("calculator"))

    @app.route("/utilities", methods=["GET", "POST"])
    def utilities():
        try:
            print("[INFO] Trying API 1 (Public Request)")
            price_data = get_prices_public()
            if not price_data:
                print("[INFO] Public request failed, trying API 2 (API Key Request)")
                price_data = get_prices_with_key()

            eth_usd = price_data.get('ethereum', {}).get('usd')
            moca_usd = price_data.get('mocaverse', {}).get('usd')
            moca_parity, _ = calculate_moca_parity(eth_usd, moca_usd)
        except Exception as e:
            # Price data is optional for this page (it is not used in any
            # calculation), so a CoinGecko/OpenSea outage must not block it.
            print(f"[WARN] Utilities: price data unavailable: {e}")
            moca_parity = None

        wallet_data = None

        if request.method == "POST" and "fetch_wallet_data" in request.form:
            input_address = request.form.get("evm_address", "").strip()
            if input_address:
                result = resolve_ens_or_evm_address(input_address)
                if result["success"]:
                    evm_address = result["address"]
                    wallet_data = fetch_wallet_data(evm_address)
                    if wallet_data and "error" not in wallet_data:
                        wallet_data = {
                            k: f"{float(v):.2f}" if isinstance(v, str) and v.replace('.', '', 1).isdigit() else v
                            for k, v in wallet_data.items()
                        }
                    else:
                        wallet_data = {"error": "Failed to fetch wallet data."}
                else:
                    wallet_data = {"error": result["error"]}

        return render_template("utilities.html", moca_parity=moca_parity, wallet_data=wallet_data)

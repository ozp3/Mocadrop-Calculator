# Mocadrop Calculator · Mocaverse Tools

**Live on:** [mocaversetools.fun](https://mocaversetools.fun)

MocaDrop reward calculator (Flexible and Fixed projects), eligibility checker,
live MOCA market summary and Moca staking profile lookup (EVM or ENS address).

## Stack

| Part | Tech |
| --- | --- |
| Server | Python 3.11 · Flask 3 · gunicorn · Jinja templates (`app.py`, `services/`, `templates/`) |
| Browser code | TypeScript (strict) bundled by Vite into `static/dist/` (`frontend/src/`) |
| Quality | ESLint (typescript-eslint strict) · Prettier · `tsc --noEmit` · GitHub Actions CI |

All calculations and upstream API calls (Mocaverse staking API, CoinGecko,
OpenSea, Ethereum RPC for ENS, and, only for prices CoinGecko does not return,
Gate.io public tickers and ExchangeRate-API's open USD/KRW rate) run on the server; API keys never reach the browser.

## Run locally

```bash
# 1. Python server
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # optional keys, see below
flask --app app run --port 5000 --debug

# 2. Frontend (only needed when you change frontend/src)
npm ci
npm run dev                   # rebuilds static/dist on every change
```

Open http://127.0.0.1:5000.

### Scripts

| Command | What it does |
| --- | --- |
| `npm run build` | Production build into `static/dist/app.js` + `app.css` |
| `npm run dev` | Same build in watch mode (run next to Flask) |
| `npm run typecheck` | `tsc --noEmit` (strict) |
| `npm run lint` / `npm run format` | ESLint / Prettier |
| `npm run check` | typecheck + lint + format check + build (what CI runs) |

`static/dist/` is committed on purpose: the Python host serves it as-is and
needs **no Node build step**. CI fails if the committed bundle is out of date,
so run `npm run build` and commit `static/dist/` together with `frontend/src` changes.

## Environment variables

Set these in `.env` locally and in the hosting panel in production
(see `.env.example`). All are optional; never commit real values.

| Variable | Used for |
| --- | --- |
| `COINGECKO_API_KEY` | Tried before the public CoinGecko endpoint, which is rate-limited per IP |
| `OPENSEA_API_KEY` | Mocaverse NFT floor (Market Summary); public request is tried first |
| `ETH_RPC_URLS` | Comma-separated Ethereum RPC URLs for ENS resolution (defaults to keyless public RPCs) |

## Deploy

The app is a standard Flask/WSGI service:

- **Build command:** `pip install -r requirements.txt`
- **Start command:** `gunicorn app:app`
- **Python:** 3.11 (`.python-version`)

## Liquid Glass

The glass effect is a framework-free TypeScript port of
[liquid-glass-react](https://github.com/rdev/liquid-glass-react) (MIT), which
adapts [shuding/liquid-glass](https://github.com/shuding/liquid-glass) (MIT); see
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Refraction (SVG displacement
of the backdrop) renders in Chromium browsers; Safari and Firefox automatically
get blurred frosted glass, and browsers without `backdrop-filter` get a solid
translucent fill.

---

## 🚀 v4.0.0 (Latest)

- 💎 Rebuilt **Liquid Glass** UI: real refraction with chromatic edges, elastic pills, animated aurora background, responsive mobile layout, accessible contrast and focus states, reduced-motion support
- 🧱 Frontend moved to **Vite + strict TypeScript**, with ESLint, Prettier and GitHub Actions CI
- 🔐 API keys moved to environment variables
- 🧹 Removed the legacy interface and the experimental glass toggle (one look, automatic fallback)
- 🛠 Dependencies updated (pip-audit / npm audit clean), dead ENS RPC endpoints replaced, pages no longer fail when price APIs are rate-limited
- 🔢 Calculator math and results unchanged

---

## ✨ v3.0.0

- ✨ Introduced new visual language **“Liquid Glass”**
- 🔎 Added **Eligibility Result** on the Calculator page  
  → Check any **EVM** or **ENS** address for MOCADROP eligibility  
  → Real-time updates: tier info + tier participation count
- 📘 Added **About “Fixed” and “Flexible” projects** section for clearer explanation
- 🔄 Added **Switch Legacy Mode** (removed in v4.0.0)

---

## 🆕 v2.3.0

- 🎨 Refreshed UI & visuals
- 📊 New **Market Summary** (MOCA-related pairs)
- 🧭 Added **navbar**
- 📄 Each tool now has a dedicated page for smoother experience

---

## 🛠 v2.2.0

- 👤 Added **Wallet profile**
- 🔗 Support for **ENS + EVM**

---

## 🔧 v2.1.1

- 🐞 Bug fixes & performance improvements
- ⏳ Can calculate **ended projects**

---

## ⚡ v2.1.0

- 📌 Added support for **Fixed** and **Flexible** projects

---

## 📡 v2.0.2

- 💰 **Realtime Token Price** (activated)

---

## 📋 v2.0.1

- 🟢 Added support for **active Moca Drop projects**

---

## 💎 v2.0.0

- 📊 **Realtime Total SP Burnt**
- 💰 **Realtime Token Price** (initially deactivated)
- 🎨 Improved visuals
- 📄 Added **Results page**
- ⏳ Added **Deadline tracking**

# RE:SOURCE AI

**AI-Powered Resource Recovery, Waste Prediction & Smart Redistribution Platform**

RE:SOURCE AI is a role-aware coordination workspace for surplus-food listings, NGO/shelter pickup requests, dispatch handover, forecasting and impact reporting. It was prepared for the **DATUM Society GenAI Mastermind Challenge at CUI Sahiwal**.

> **Assessment prototype:** This application supports demonstrations and workflow evaluation. Its local forecasts, priority rules, recipient matches, route estimates and environmental-impact conversions are planning aids—not validated predictions, navigation instructions, food-safety decisions or proof of service. Confirm food handling, addresses and quantities with the responsible people.

## What is included

- **Super Admin, Donor and NGO/Shelter workspaces:** registration and approval, role-aware profiles, notifications, account and organization review.
- **Recovery workflow:** post a surplus listing, request a pickup, accept or reject it, record transit and sign a condition-checked handover.
- **Planning:** local urgency prioritization, capacity/dietary-aware matching, historical/event-based forecasts and dispatch tracking.
- **Impact:** date- and mode-filtered reports with confirmed handover values separated from estimated meals and modeled environmental metrics; export CSV/JSON or print.
- **Assistant:** optional OpenAI-backed structured responses with local rule-based guidance where supported. AI output is advisory; safety checks and approvals remain human responsibilities.
- **100-Meal Cafeteria Demo:** repeatable synthetic scenario that is tagged as demo data and kept out of real-mode impact totals.
- **Appearance & Themes:** responsive sidebar, keyboard-friendly controls and the 3D background option in Appearance & Themes only.

## Screenshots

These are captures of the running local app, not mockups:

![RE:SOURCE AI desktop workspace](docs/screenshots/workspace-desktop.png)

![RE:SOURCE AI narrow mobile workspace](docs/screenshots/workspace-mobile.png)

## Quick start (Windows PowerShell)

Use Python 3.10 or later and Node.js 20 or later for the full test suite. From the project root:

```powershell
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `.env` before the first launch. Set a private `ADMIN_EMAIL`, `ADMIN_BOOTSTRAP_PASSWORD` (at least 12 characters) and long random `SESSION_SECRET`. Do not replace an existing `.env`; keep the account and database paths already in use. The optional `DEMO_BOOTSTRAP_PASSWORD` creates the synthetic `orhania` recipient account only when explicitly set. No shared demo password is shipped.

The primary FastAPI app uses `requirements.txt`. To run the alternate Gradio, NiceGUI, or Streamlit entry points, install their optional packages with `python -m pip install -r requirements-demo.txt`.

Initialize the operations schema (this does not clear or reset existing rows) and start the primary app:

```powershell
python scripts/migrate_operations.py
python -m uvicorn web_app:app --host 127.0.0.1 --port 8080
```

Open [http://127.0.0.1:8080/](http://127.0.0.1:8080/). If the port is occupied, choose another port, for example `8083`. New organization registrations require Super Admin approval before operational actions are enabled.

## Deploy to Vercel

Vercel serves the FastAPI application through `api/index.py`, which imports `app` from `web_app.py`. Vercel functions do not provide persistent local disk storage, so production uses PostgreSQL for accounts, profiles, operations, and forecasts. Add a PostgreSQL database through the Vercel Marketplace (for example, Neon) and configure its `DATABASE_URL` in the Vercel project.

Set these Vercel environment variables before the first production deployment:

- `DATABASE_URL` — the hosted PostgreSQL connection string.
- `ADMIN_EMAIL` — the initial Super Admin email.
- `ADMIN_BOOTSTRAP_PASSWORD` — a private password of at least 12 characters.
- `SESSION_SECRET` — a long, random, private value.
- `AUTH_COOKIE_SECURE=true` — required for the HTTPS deployment.

The cloud database starts empty; local SQLite files and their records are not deployed or imported. Keep `.env`, database files, and logs private. Local development continues to use SQLite when `DATABASE_URL` is unset.

After deploying and connecting the PostgreSQL database, you can import the local account, pickup, inventory, dispatch, forecast, and profile rows. Stop local app writers and back up the three SQLite files first. Pull the Vercel environment to the ignored `.env.local`, then run:

```powershell
$env:RESOURCE_AI_ENV_FILE = ".env.local"
python scripts/migrate_sqlite_to_postgres.py
Remove-Item Env:RESOURCE_AI_ENV_FILE
```

The importer reads local files in read-only mode, preserves existing cloud users and operations rows on key conflicts, updates matching profile rows from the local source, and prints table row counts only. Review any conflicts before relying on imported operational records.

## Data safety, setup and migration

The primary FastAPI app uses three local SQLite stores:

| Store | Default file | Contents |
|---|---|---|
| Accounts | `resource_ai_auth.sqlite3` | Users, pickup requests and notifications |
| Operations | `resource_ai_operations.sqlite3` | Listings, dispatch events and dated forecast inputs |
| Organization profiles | `resource_ai_profiles.sqlite3` | Network directory and synthetic starter profiles |

Set `AUTH_DB_PATH`, `RESOURCE_AI_OPERATIONS_DB` and `RESOURCE_AI_PROFILES_DB` to choose the files. A clean profile database seeds a small synthetic network once; existing profile rows are retained. For an assessment/demo, use separate files for all three stores. See the [demo guide](docs/demo-guide.md).

Back up all three database files before making changes. The initializer is additive. To import an earlier JSON export, first back up the target databases, then run:

```powershell
python scripts/migrate_operations.py --import-json .\legacy-export.json
```

Imports retain existing listing IDs, skip duplicate IDs and avoid duplicate dispatch stages. For an explicitly synthetic inventory fixture and forecast history, use `--seed-demo`; the command is idempotent for its sample listing and marks it as demo data. Do not point an assessment demo at a database containing real user data.

## Run the 3-minute assessment demo

Follow the [repeatable demo setup and run-of-show](docs/demo-guide.md). It covers sign-in, a listing, urgency/matching, pickup acceptance, transit/handover and impact exports, and distinguishes that real workflow from the simulated 100-meal scenario.

## Architecture and user documentation

- [Architecture](docs/architecture.md) — services, storage boundaries, trust limits and data flow.
- [User guide](docs/user-guide.md) — role-specific workflows and interface controls.
- [API reference](docs/api.md) — routes, roles and payload conventions.

### Project layout

```text
web_app.py                 FastAPI application and role-aware APIs
database.py                SQLite/PostgreSQL operations and organization-profile storage
forecasting.py             Dated, mode-separated projections
ai_engine.py               Optional AI calls, validation and local fallbacks
frontend/                  Local React UI, styles, icons and vendored assets
scripts/migrate_operations.py
                           Additive initialization/import/demo fixture utility
tests/                     Python API/workflow tests and Node UI tests
docs/                      Architecture, API, user and demo guides
app.py                     Alternate Gradio entry point
main.py                    Alternate NiceGUI entry point
layout_controls.py         Streamlit layout-control component
requirements-demo.txt      Optional dependencies for alternate demo entry points
```

`web_app.py` is the primary full workflow. The Gradio and NiceGUI entry points are alternative demonstrations, not a second API server sharing the same browser session.

## Tests

```powershell
python -m unittest discover -s tests -v
node --test tests/*.test.cjs
```

The Python suite exercises role-aware APIs, profile and notification persistence, demo/real separation, recovery transitions and the complete pickup-to-handover workflow. The Node suite checks UI rendering, navigation/header behavior and feature placement. GitHub Actions runs both suites on pushes and pull requests.

## Troubleshooting

- **Admin cannot sign in:** confirm `ADMIN_EMAIL` and `ADMIN_BOOTSTRAP_PASSWORD` in the `.env` used at first setup. Bootstrap does not replace an existing account's password or status.
- **Session expires after restart:** set a stable, private `SESSION_SECRET`; without it, the app generates an ephemeral key.
- **Database appears empty:** confirm all database path variables and the process working directory. Real and demo reports are intentionally filtered separately.
- **No eligible match:** check that the organization is approved, capacity meets the listing quantity, and its location/dietary/storage details are current.
- **AI unavailable:** local guidance remains available where implemented; set `OPENAI_API_KEY` only if you intend to use the external provider. Do not send sensitive user data to an unapproved provider.
- **Map tiles or road directions unavailable:** map coordinates may be illustrative zone centroids. Configure local PNG MBTiles and, optionally, a compatible local OSRM service with `RESOURCE_AI_LOCAL_ROUTING=1`; otherwise use the displayed straight-line estimate only for planning.
- **Frontend tests cannot start:** install Node.js 20+ and verify `node --version`; the UI test files use Node's built-in test runner.

Review deployment security, backups, privacy requirements, operational food-safety procedures and route data before any real-world use.

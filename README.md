<h1 align="center">
  <img src="https://capsule-render.vercel.app/api?type=waving&color=0:0b1120,55:0b1120,80:10b981,100:06b6d4&height=240&section=header&text=RE%3ASOURCE%20AI&fontSize=54&fontColor=10b981&fontAlignY=35&desc=AI-Powered%20Surplus%20Food%20Recovery%20%26%20Smart%20Redistribution&descSize=18&descColor=06b6d4&descAlignY=58&animation=fadeIn" alt="RE:SOURCE AI — AI-Powered Surplus Food Recovery & Smart Redistribution" width="100%" />
</h1>

<div align="center">

**AI-assisted surplus food recovery, forecasting, and redistribution**

[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-optional-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![GitHub Stars](https://img.shields.io/github/stars/usman-infinity/RE-SOURCE-AI?style=social)](https://github.com/usman-infinity/RE-SOURCE-AI/stargazers)

**A role-aware coordination workspace for donors, NGOs and shelters.**

[Live deployment](https://re-source-ai.vercel.app/auth)

[Quick Start](#-quick-start) · [Features](#-features) · [Demo](#-three-minute-demo) · [Architecture](#-architecture) · [Documentation](#-documentation)

</div>

---

RE:SOURCE AI connects surplus food listings with pickup requests and coordinates the full recovery flow:

**Publish → Request → Accept → Dispatch → Handover → Report**

Donors can post surplus inventory, approved recipients can request and collect it, and Super Admins can manage approvals, operations and impact reporting. The platform also supports local forecasting, advisory matching, optional AI guidance, and clear separation of real from synthetic records.

> [!WARNING]
> This is an assessment prototype, not a food-safety, navigation or operational certification system.
>
> Priority scores, recipient matches, forecasts, routes and environmental estimates are planning aids. Responsible people must independently verify food condition, temperatures, allergens, quantities, addresses and local handling requirements.

---

## ✨ Features

| Area | What it enables |
|---|---|
| **Role-aware workspaces** | Separate Donor, NGO/Shelter and Super Admin workflows with approval and account controls |
| **Recovery workflow** | Listing creation, pickup requests, acceptance/rejection, transit updates and signed handovers |
| **Smart matching** | Capacity-, location-, storage-, dietary- and deadline-aware recipient ranking |
| **Forecasting** | Dated historical observations and scheduled-event projections with ranges clearly labeled as illustrative |
| **AI Copilot** | Optional OpenAI-backed responses plus deterministic local fallbacks where supported |
| **Impact reporting** | Real/demo filtering, date ranges, confirmed handover values and separate modeled environmental estimates |
| **Data export** | CSV and JSON exports plus print-ready impact reports |
| **Demo isolation** | A repeatable 100-meal synthetic scenario kept outside real-mode totals |
| **Responsive interface** | Desktop, tablet and mobile layouts, keyboard-friendly controls and configurable themes |
| **Local-first maps** | Optional local MBTiles and OSRM routing; no public tile service is required or enabled |

---

## 🖥️ How it works

```mermaid
flowchart LR
    A[Donor publishes surplus] --> B[Approved recipient requests pickup]
    B --> C[Donor accepts or rejects]
    C --> D[Dispatch marked in transit]
    D --> E[Recipient confirms and signs handover]
    E --> F[Confirmed impact is reported]

    G[Super Admin] --> H[Approves organizations]
    G --> I[Monitors exceptions]
    G --> J[Reviews real and demo reports]

    K[AI and local rules] -. advisory guidance .-> B
    K -. matching and forecasts .-> F
```

### Core principles

- **Human verification stays human.** AI and rules never replace food-safety checks or approval decisions.
- **Real and synthetic data stay separate.** Demo listings and impact records are explicitly marked with `is_demo=true`.
- **Confirmed values are distinct from estimates.** Signed handover counts are reported separately from modeled CO₂e and water values.
- **Access follows role and organization state.** Operations require the appropriate role and approved organization status.

---

## 🚀 Quick start

### Prerequisites

- Python **3.12 or later**
- Node.js **20 or later** for the JavaScript test suite
- PostgreSQL is optional; local development uses SQLite

### 1. Clone and install

```bash
git clone https://github.com/usman-infinity/RE-SOURCE-AI.git
cd RE-SOURCE-AI

python -m venv .venv
```

Activate the virtual environment:

```bash
# Windows PowerShell
.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate
```

Install dependencies:

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 2. Configure the environment

Create a local environment file:

```bash
# Windows PowerShell
Copy-Item .env.example .env

# macOS / Linux
cp .env.example .env
```

Set private values before the first launch:

```dotenv
ADMIN_EMAIL=admin@example.org
ADMIN_BOOTSTRAP_PASSWORD=replace-with-a-long-random-password
SESSION_SECRET=replace-with-a-long-random-secret
AUTH_COOKIE_SECURE=false
```

`ADMIN_BOOTSTRAP_PASSWORD` must be at least 12 characters. Keep `ADMIN_EMAIL` and `SESSION_SECRET` stable, especially after accounts or sessions are created.

For alternate demo interfaces:

```bash
python -m pip install -r requirements-demo.txt
```

### 3. Initialize and run

```bash
python scripts/migrate_operations.py
python -m uvicorn web_app:app --host 127.0.0.1 --port 8080
```

Open **http://127.0.0.1:8080/**

New donor and NGO/Shelter registrations remain pending until the Super Admin approves them.

---

## 🧪 Three-minute demo

Use an isolated account and database directory so synthetic data cannot mix with real operational records.

Follow the [three-minute demo run-of-show](docs/demo-guide.md):

1. Sign in as the Super Admin.
2. Approve a donor and an NGO/Shelter.
3. Create a surplus listing.
4. Submit and accept a pickup request.
5. Record transit and a signed handover.
6. Compare real impact data and exports.
7. Optionally run the synthetic 100-meal scenario.

The 100-meal scenario is **simulated demo data**. It is not evidence of a real pickup or recovery.

---

## 🗄️ Data and storage

Local development uses three independent SQLite stores:

| Store | Default file | Contents |
|---|---|---|
| Accounts | `resource_ai_auth.sqlite3` | Users, pickup requests and notifications |
| Operations | `resource_ai_operations.sqlite3` | Listings, dispatch events and forecast inputs |
| Organization profiles | `resource_ai_profiles.sqlite3` | Matching directory, profiles and synthetic starter entries |

```dotenv
AUTH_DB_PATH=resource_ai_auth.sqlite3
RESOURCE_AI_OPERATIONS_DB=resource_ai_operations.sqlite3
RESOURCE_AI_PROFILES_DB=resource_ai_profiles.sqlite3
```

Back up all three files before migration or manual changes. The initialization script is additive and does not reset existing databases.

For PostgreSQL deployment, set `DATABASE_URL`. Serverless environments such as Vercel require hosted storage because local disk is not persistent.

---

## ☁️ Deploy to Vercel

The primary application is exposed through `api/index.py`, which imports `app` from `web_app.py`.

Configure these variables in the Vercel project:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Hosted PostgreSQL connection string |
| `ADMIN_EMAIL` | Initial Super Admin identity |
| `ADMIN_BOOTSTRAP_PASSWORD` | Private bootstrap password of at least 12 characters |
| `SESSION_SECRET` | Stable, long, random session-signing secret |
| `AUTH_COOKIE_SECURE=true` | Required for the HTTPS deployment |

Local SQLite files are **not** deployed or imported automatically.

After taking local backups and stopping local writers:

```powershell
$env:RESOURCE_AI_ENV_FILE = ".env.local"
python scripts/migrate_sqlite_to_postgres.py
Remove-Item Env:RESOURCE_AI_ENV_FILE
```

The importer preserves existing cloud conflicts and reports table row counts. Review key conflicts before relying on imported operational records.

---

## 🧰 Development

The FastAPI application in `web_app.py` is the supported end-to-end browser workflow. `app.py`, `main.py` and `layout_controls.py` are alternate demonstration entry points, not additional API servers.

```text
web_app.py                 FastAPI application and role-aware APIs
database.py                SQLite/PostgreSQL storage
forecasting.py             Dated forecasts and projections
ai_engine.py               Optional AI integration and local fallbacks
frontend/                  HTML, CSS, JavaScript and local assets
scripts/                   Database initialization and migration utilities
tests/                     Python API/workflow and Node UI tests
docs/                      Architecture, API, user and demo documentation
```

### Run tests

```bash
python -m unittest discover -s tests -v
node --test tests/*.test.cjs
```

The suite covers role-aware APIs, persistence, demo/real separation, recovery transitions and pickup-to-handover workflows.

### Docker

```bash
docker build -t re-source-ai .
mkdir -p data

docker run --rm -p 8080:8080 \
  -v "$PWD/data:/data" \
  -e ADMIN_EMAIL="admin@example.org" \
  -e ADMIN_BOOTSTRAP_PASSWORD="replace-with-a-long-random-password" \
  -e SESSION_SECRET="replace-with-a-long-random-secret" \
  re-source-ai
```

Open **http://127.0.0.1:8080/**.

---

## 📚 Documentation

- [Architecture](docs/architecture.md) — services, storage boundaries and data flow
- [User guide](docs/user-guide.md) — role-specific workflows and interface controls
- [API reference](docs/api.md) — routes, access roles and request conventions
- [Demo guide](docs/demo-guide.md) — isolated setup and three-minute assessment run

---

## ⚠️ Operational limits

- Store account, profile and operations data behind appropriate access controls.
- Back up databases and exports before migration or cleanup.
- Do not commit `.env` files, database files, logs or exports.
- Do not send real personal, health or organization information to an unapproved AI provider.
- Verify food-safety and legal requirements independently for every real collection.
- Organization approval is a local workflow state, not external accreditation.
- Use local map data and routing only in the environment they were configured for.

Before real-world use, review security, privacy, backup, food-handling, route and deployment requirements. The application is a local assessment prototype, not a multi-node production service.

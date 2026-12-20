# Architecture

## System overview

```text
Browser
  ├─ Local HTML/CSS and React workspace (frontend/)
  └─ Same-origin JSON requests
        ↓
FastAPI application (web_app.py)
  ├─ Session, role and organization checks
  ├─ Pickup, notification, admin, dispatch and report workflows
  ├─ AI engine (ai_engine.py; optional OpenAI + local fallbacks)
  ├─ Forecast projection (forecasting.py)
  └─ SQLite stores (database.py and web_app.py)
```

The primary application is `web_app.py`, served by Uvicorn. Frontend assets—including React, Leaflet, fonts and the optional scene library—are served locally. Normal page interactions do not require a public tile server.

`app.py` (Gradio) and `main.py` (NiceGUI) are alternate demonstrations. `layout_controls.py` contains a Streamlit component. They are separate entry points; the role-aware FastAPI application is the supported end-to-end browser workflow.

## Workflow boundaries

1. A donor publishes a listing. The API validates category, quantity, storage and required details before writing the record.
2. An approved recipient submits a pickup request. The donor can accept or reject it; accepting reserves the listing and records a `Matched` dispatch event.
3. The donor records transit. The assigned recipient records a signed handover only after confirming pickup and condition.
4. The listing and its dispatch stages persist in operations storage. The pickup request and role-scoped notifications persist in the account store.
5. Impact reporting reads completed handovers. Confirmed meals, weight and beneficiaries are reported separately from estimated quantities and environmental factors.

Dispatch stages are append-only workflow events. If a process stops after reservation but before its first stage is recorded, an authorized user can use **Recover assignment** to restore the missing initial stage.

## Local data stores

| Store | Configuration | Data |
|---|---|---|
| Account database | `AUTH_DB_PATH` | User accounts, password hashes, pickup requests and notifications |
| Operations database | `RESOURCE_AI_OPERATIONS_DB` | Listings, dispatch history and dated forecast inputs |
| Profile database | `RESOURCE_AI_PROFILES_DB` | Organization directory profiles used for matching and the cafeteria scenario |

Defaults are SQLite files at the project root. Each path is independently configurable. `RESOURCE_AI_ENV_FILE` can point to an alternate dotenv file; otherwise the normal `.env` lookup is used. Keep all database files private and back up all three before migration or manual edits.

The profile database inserts its synthetic starter profiles only when its `profile_meta` marker is absent. Startup account bootstrap uses insert-if-absent behavior; it does not delete legacy accounts, rename organizations, overwrite an existing admin password or re-enable a suspended admin. A demo recipient account is created only when `DEMO_BOOTSTRAP_PASSWORD` is explicitly configured.

Operations listing records and forecast inputs carry an `is_demo` flag. Demo-mode queries and impact totals filter by that flag; the default report is real mode. The 100-Meal Cafeteria Demo writes a completed, synthetic demo listing. The separately seeded recipient/donor directory entries are synthetic starter profiles, not verified real organizations.

For assessment, put account, operations and profile stores in a new isolated directory. Do not mix synthetic accounts or profiles with real user records. The [demo guide](demo-guide.md) shows a safe setup.

## Identity and authorization

- The browser uses a signed session cookie; the account row is loaded again for requests.
- Passwords are stored as PBKDF2-SHA256 hashes. The configured admin email is supplied via `ADMIN_EMAIL`.
- API routes apply role checks for admin, donor and recipient actions. New registrations are pending until an administrator approves them.
- Set a stable random `SESSION_SECRET` and enable `AUTH_COOKIE_SECURE=true` only when served over HTTPS.
- Login throttling and organization-scoped notification reads are implemented in process/application storage. This is not a substitute for a production identity provider, centralized rate limiting, audited deployment secrets or a formal security review.

## AI, forecasts and operational estimates

`ai_engine.py` can call the OpenAI API when `OPENAI_API_KEY` is configured. Structured responses are validated against application data before use. Local, deterministic fallback logic is used for supported tasks when AI is unavailable. Some natural-language operations require the provider and can return an explicit configuration/service error.

Forecasts are based on supplied dated history, scheduled event inputs or local averages. Confidence/range output is illustrative and not calibrated. Priority scores and recipient ranking are rules-based planning aids. Straight-line route distances and ETAs are estimates; map pins may be zone centroids. Modeled CO₂e and water values use factors shown in the impact report and are not independently measured.

AI and local rules do **not** approve food as safe, validate a temperature log, guarantee a match, or replace local health regulations. Staff must verify preparation time, measured temperature, packaging, allergens, address, pickup and handover.

## Maps and external services

Map tiles are read from a configured local PNG MBTiles file (`RESOURCE_AI_MBTILES`). Optional road routing uses a compatible local OSRM service when `RESOURCE_AI_LOCAL_ROUTING=1`. Without these, the UI can show a coordinate grid and straight-line planning estimate. No public map tile endpoint is configured by default.

The only optional external AI integration is OpenAI. Leave the key unset to avoid provider calls and use local behavior where available.

## Migration and resilience

`python scripts/migrate_operations.py` initializes operations and forecast tables additively. `--import-json` imports a legacy listing array or an object with `listings` and `dispatch_events`; existing listing IDs and duplicate event stages are preserved/skipped. `--seed-demo` adds explicitly marked demo fixtures. The script does not reset or delete existing databases.

## Known boundaries

- The application is a local assessment prototype, not a multi-node production service.
- SQLite and local/session files require explicit backup and access-control practices.
- Map quality depends on supplied local data; ETA and environmental impact are estimates.
- Approval, food-safety checks, route validation and final quantity sign-off remain human tasks.

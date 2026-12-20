# Three-minute assessment demo

This run-of-show demonstrates the manual recovery workflow first. The 100-Meal Cafeteria Demo is a separate synthetic shortcut and should be introduced as simulated data, not presented as a real accepted pickup.

## One-time isolated setup

Use a new local directory for the assessment data so it cannot mix with existing user accounts or database records.

1. From the project root, install the dependencies and create a private demo data directory:

   ```powershell
   python -m pip install -r requirements.txt
   New-Item -ItemType Directory -Force .\data\assessment-demo | Out-Null
   Copy-Item .env.example .\data\assessment-demo\.env
   ```

2. Edit `data\assessment-demo\.env`:
   - Set `ADMIN_EMAIL`, `ADMIN_BOOTSTRAP_PASSWORD` and `SESSION_SECRET` to private, unique values.
   - Set each database path to a separate file in the demo directory, for example:

     ```dotenv
     AUTH_DB_PATH=resource_ai_auth.sqlite3
     RESOURCE_AI_OPERATIONS_DB=resource_ai_operations.sqlite3
     RESOURCE_AI_PROFILES_DB=resource_ai_profiles.sqlite3
     ```

   - Leave `DEMO_BOOTSTRAP_PASSWORD` and `OPENAI_API_KEY` empty unless you explicitly need those features.
   - Never copy credentials from the real `.env` into this demo file.

3. Start the server from the isolated data directory. `RESOURCE_AI_ENV_FILE` selects that dotenv file; `PYTHONPATH` points back to the application source so assets and modules continue to resolve:

   ```powershell
   $projectRoot = (Get-Location).Path
   $env:PYTHONPATH = $projectRoot
   $env:RESOURCE_AI_ENV_FILE = Join-Path $projectRoot 'data\assessment-demo\.env'
   Push-Location .\data\assessment-demo
   python -m uvicorn web_app:app --host 127.0.0.1 --port 8080
   ```

   Keep this terminal running. Open [http://127.0.0.1:8080/](http://127.0.0.1:8080/).

4. Before the live demo, use separate browser profiles to register a donor and an NGO/Shelter, then sign in as the Super Admin and approve both. Complete donor/recipient profile capacity, area, storage and dietary information. Sign in to each account once to confirm credentials and role access. Keep the synthetic organizations and demo database isolated.

   For a fresh repeatable run, create a new directory such as `data\assessment-demo-02` and new database file names. Do not delete or reset existing databases.

## Three-minute run-of-show

| Time | Action | What to call out |
|---|---|---|
| 0:00–0:25 | Sign in as the prepared Super Admin; show dashboard and notification count. | Admin approval and operational exceptions are role-scoped. |
| 0:25–0:55 | Switch to the approved donor browser profile; create a surplus listing with a short deadline and a measured storage observation if available. | The deadline/priority is planning information; an observation needs a source. |
| 0:55–1:20 | Switch to the NGO/Shelter profile; review availability, urgency and matching, then submit a pickup request. | Candidate ranking is rule-based/advisory; confirm details with the donor. |
| 1:20–1:45 | Return to donor; accept the request and show the recipient notification/confirmation. | Acceptance reserves the listing and starts a persisted dispatch record. |
| 1:45–2:15 | Donor marks transit; recipient signs handover after confirming condition and pickup and enters only verifiable counts. | Each stage records its own event; sign-off is not automated safety approval. |
| 2:15–2:45 | Open Impact; show real-mode confirmed values, modeled estimates separately, and export CSV or JSON. | Reports distinguish signed quantities from modeled CO₂e/water estimates. |
| 2:45–3:00 | Optionally point to Appearance & Themes and the isolated 100-Meal Cafeteria Demo. | The 100-meal item is simulated and excluded from real-mode totals. |

When switching roles, use separate browser profiles/private windows so each role retains its own session. If the demo runs long, prioritize the request → acceptance → transit → handover → report chain.

## Optional 100-Meal Cafeteria Demo

The admin-facing `/api/demo/run` workflow creates a completed, synthetic 100-meal record (`is_demo=true`) and an illustrative straight-line route. It depends on the synthetic donor and verified kitchen starter profiles in the selected profile database. It is not a live pickup request and should not be used to claim real meals served. Use the demo database, and compare the demo impact view with real mode to show separation.

To create the additional demo inventory/forecast fixture used by the workspace:

```powershell
python scripts/migrate_operations.py --seed-demo
```

Run this only while the process is configured to use the isolated demo stores. It is idempotent for the sample listing. It does not reset existing data.

## Reset-free troubleshooting

- **Login fails:** verify the isolated `.env` path, admin email and password. A bootstrap password is used only when a new admin row is inserted.
- **Donor/recipient actions are disabled:** approve the organization and complete required profile fields before the assessment.
- **No recipient is ranked:** use an approved synthetic recipient with sufficient capacity and compatible location, dietary and storage attributes.
- **Demo route or basemap is sparse:** coordinates may be zone centroids; the route is illustrative. Local map data is optional.
- **Demo data appears in an unexpected mode:** verify that the server is using the isolated operations database and that the report mode is correct.
- **Port is already in use:** choose another port and open that exact local URL.

Stop the server with Ctrl+C. Keep the demo data directory for later assessment; do not use a cleanup command that could remove real databases.

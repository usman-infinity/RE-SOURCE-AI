# API reference

The primary API is served by `web_app.py` at the same origin as the browser application. Most JSON request bodies use the envelope `{"data": {...}}`. Authentication uses the signed local session cookie established by the login endpoints. Responses use ordinary HTTP status codes and include an explanatory `detail` for API errors.

## Authentication and account management

| Method and path | Access | Purpose |
|---|---|---|
| `GET /auth` | Public | Sign-in and organization registration page |
| `POST /api/auth/register` | Public | Register donor or recipient; creates a pending account |
| `POST /api/auth/login` | Public | Sign in as an approved organization user |
| `POST /api/auth/admin-login` | Public | Sign in using the configured Super Admin identity |
| `POST /auth/logout` | Signed in | Clear the current session |
| `GET /api/auth/me` | Signed in | Return the current public user/session |
| `GET /api/profile` | Signed in | Read role-aware profile |
| `PATCH /api/profile` | Signed in | Update allowed profile fields; verification state is not user-editable |

Registration requires account type, organization and worker details, valid contact/location values, a password and confirmation, and (for recipient organizations) capacity/storage details. Newly registered accounts require admin approval.

## Notifications and profiles

| Method and path | Access | Purpose |
|---|---|---|
| `GET /api/notifications` | Signed in | Current role/organization feed and unread count |
| `GET /api/notifications/stream` | Signed in | Notification event stream |
| `POST /api/notifications/read-all` | Signed in | Mark the current feed read |
| `POST /api/notifications/{notification_id}/read` | Signed in | Mark one current-user notification read |

## Inventory, pickup and dispatch

| Method and path | Access | Purpose |
|---|---|---|
| `GET /api/inventory?mode=real\|demo` | Signed in | List the selected mode's inventory |
| `POST /api/donate` | Approved donor | Create a listing |
| `POST /api/listings/{record_id}/observations` | Donor owner | Record sourced temperature/deadline observations |
| `POST /api/pickup-requests` | Approved recipient | Request pickup for an available listing |
| `GET /api/donor/requests` | Donor | View incoming requests |
| `GET /api/my/pickup-requests` | Recipient | View submitted requests |
| `POST /api/pickup-requests/{request_id}/respond` | Listing donor | Accept or reject a pending request |
| `POST /api/pickup-requests/{request_id}/report` | Donor/recipient | Report a request concern |
| `GET /api/dispatch?mode=real\|demo` | Signed in | View saved dispatch stages |
| `POST /api/dispatch/{record_id}/resume` | Donor/recipient | Recover a reserved listing missing its initial event |
| `POST /api/match` | Recipient | Rank and request allocation matches |
| `POST /api/claim/{record_id}` | Recipient | Claim an eligible listing |
| `POST /api/transit/{record_id}` | Listing donor | Record transit details |
| `POST /api/handover/{record_id}` | Assigned recipient | Complete signed, checklist-confirmed handover |
| `POST /api/safety` | Donor/recipient | Request advisory food-handling triage |
| `POST /api/route` | Donor/recipient | Estimate a route for an allocation |

The handover request requires `signed_by`, `condition_confirmed: true` and `pickup_confirmed: true`. Optional `confirmed_meals`, `confirmed_beneficiaries` and `confirmed_weight_kg` are checked and persisted as measured/confirmed values.

Example request envelope:

```json
{
  "data": {
    "listing_id": "INV-EXAMPLE",
    "pickup_window": "Today 4–6 PM",
    "notes": "Synthetic assessment request"
  }
}
```

## Admin and assessment/demo

| Method and path | Access | Purpose |
|---|---|---|
| `GET /api/admin/dashboard?mode=real\|demo` | Super Admin | Accounts, organizations, inventory and operational overview |
| `POST /api/admin/account-status` | Super Admin | Approve/suspend an account |
| `POST /api/admin/member/{member_id}` | Super Admin | Update network-member status |
| `PUT /api/admin/organizations/{member_id}` | Super Admin | Update organization profile |
| `DELETE /api/admin/organizations/{member_id}` | Super Admin | Remove an organization directory entry |
| `POST /api/admin/staff/{staff_id}` | Super Admin | Update staff information |
| `POST /api/admin/inventory/{record_id}` | Super Admin | Admin inventory action |
| `GET /api/admin/pickup-requests/{request_id}` | Super Admin | Inspect a pickup request |
| `POST /api/network` | Super Admin | Analyze network connections |
| `POST /api/complete/{record_id}` | Super Admin | Admin completion action |
| `POST /api/demo/run` | Super Admin | Run the synthetic 100-meal scenario |
| `POST /api/copilot` | Signed in | Ask the app assistant a question |

## Forecasts and impact

| Method and path | Access | Purpose |
|---|---|---|
| `POST /api/forecast` | Super Admin | Forecast supplied historical trends |
| `GET /api/forecast/dashboard` | Super Admin | Read forecast dashboard |
| `GET /api/forecast/project?mode=real\|demo` | Super Admin | Project from dated inputs and available inventory |
| `POST /api/forecast/inputs` | Super Admin | Save historical observation or scheduled event |
| `POST /api/forecast/import` | Donor | Import supported donor forecast data |
| `GET /api/impact?mode=real\|demo&start=YYYY-MM-DD&end=YYYY-MM-DD` | Signed in | Read impact totals for the selected mode/range |

Forecasts, urgency scores, match rankings, straight-line routes/ETAs and environmental factors are estimates. Review the report methodology and verify operational details independently.

## Maps

| Method and path | Access | Purpose |
|---|---|---|
| `GET /api/map/config` | Signed in | Report configured local map/routing capabilities |
| `GET /api/map/tiles/{z}/{x}/{y}` | Signed in | Read a tile from configured local PNG MBTiles |
| `POST /api/map/route` | Signed in | Request road-route geometry from configured local routing |

Without local map/routing data, the application may show zone-centroid pins or straight-line estimates. These are not navigation instructions.

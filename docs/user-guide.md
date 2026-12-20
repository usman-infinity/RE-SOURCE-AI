# User guide

## Sign in and registration

Use the Super Admin sign-in configured by `ADMIN_EMAIL`. Set `ADMIN_BOOTSTRAP_PASSWORD` before the first launch; existing account passwords are not reset by startup. Donors and NGO/Shelter organizations register with their organization and authorized worker details. New accounts remain pending until the Super Admin reviews and approves them.

Use a separate browser profile or private window when demonstrating multiple roles; a browser session represents one signed-in user at a time.

## Super Admin

1. Open the dashboard and review pending organization registrations.
2. Verify organization details before approving. Update or suspend an organization from the organization/account controls.
3. Review flagged listings, pickup requests, notifications and dispatch exceptions.
4. Use the forecast and impact sections to inspect the selected real/demo data mode.
5. Use the 100-Meal Cafeteria Demo only as an explicitly simulated scenario. It does not represent a newly accepted, manually handed-over real pickup.

Administrative approval is a local workflow state, not an external accreditation or food-safety certification.

## Donor

1. Complete the donor profile and wait for approval.
2. Create a listing with the food item, category, quantity, storage condition and pickup deadline.
3. Record measured storage temperature and a dated pickup deadline only when you have a source for those values. These observations are recorded evidence, not an automated safety clearance.
4. Open **Pickup Requests** to accept or reject requests. Acceptance reserves the listing and sends a notification with pickup details.
5. In **Dispatch**, record that the assigned pickup is in transit. Coordinate collection with the recipient.
6. Resolve operational questions and report issues through the relevant listing/request controls.

## NGO / Shelter recipient

1. Complete the organization profile, capacity, location, dietary and storage information; wait for approval.
2. Explore available listings and check their stated quantity, handling, pickup location and deadline with the donor.
3. Submit a pickup request with a requested pickup window and notes.
4. Review acceptance/rejection and follow dispatch progress.
5. At handover, enter the receiving signer's name, confirm pickup and condition, and record only the quantities and beneficiaries you can verify.

## Notifications

The bell displays unread notifications for the signed-in role and organization. Opening a notification navigates to its related listing, request or dispatch details. Mark an individual notification or all visible notifications as read. Admin notices are scoped to the configured admin feed.

## Forecasting, matching and impact

- **Urgency/priority:** sorting and risk labels are heuristic triage; they are not validated food-safety decisions.
- **Matching:** candidate recipients are ranked using available profile information and application rules. Confirm capacity, dietary needs, storage and pickup details directly.
- **Forecasts:** enter dated history and scheduled demand separately. Estimates use the available observations and may show a descriptive range; the range is not a statistical guarantee.
- **Impact report:** select real or demo mode and an optional date range. Confirmed handover counts and quantities are separated from estimated meals and modeled CO₂e/water values. Export CSV or JSON, or print the report.
- **AI Copilot:** answers questions about app workflows and available data. Provider-backed responses may be unavailable without configuration; local responses are rules-based and advisory.

## Appearance, navigation and accessibility

Use **Appearance & Themes** to choose a theme, layout density and sidebar preferences. The **3D Background** option is available there only; it is not in the header or search dialog. The sidebar can be collapsed, repositioned or hidden where supported by the current viewport. Controls use buttons, labels and dialog semantics for keyboard operation.

The workspace adapts to desktop, tablet and narrow mobile widths. On mobile, use the menu/sidebar control to move between sections and scroll within the page; the sticky header remains independent of content scrolling.

## Data and privacy

Use the isolated stores described in [Architecture](architecture.md) for a synthetic demo. Do not enter real personal, health, donor or recipient information into a public demo or unapproved AI provider. Back up the account, operations and profile databases before migration. Do not commit `.env`, databases, logs or exports.

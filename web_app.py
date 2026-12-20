"""React SSR entry point for the RE:SOURCE AI application."""
from __future__ import annotations

from pathlib import Path
import json
import html
import math
import re
from datetime import datetime, timezone
from threading import RLock
import os
import secrets
import sqlite3
import logging
import hashlib
import hmac
import base64
import binascii
import time
import asyncio

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse, Response
from starlette.middleware.sessions import SessionMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from forecasting import project as project_surplus, save_input as save_forecast_input

from ai_engine import (
    AIServiceError, analyze_network_connections, ask_savefood_chatbot,
    assess_food_safety, explainable_ai_match, forecast_surplus_trends,
    generate_delivery_route,
)
from database import (
    HISTORICAL_CONSUMPTION_LOGS, add_surplus, claim_surplus, complete_surplus, delete_member,
    get_admin_directory, get_initial_network_members, get_inventory,
    update_member_status, update_staff, update_surplus,
    dispatch_events, save_dispatch_event, transition_dispatch,
    coordinates_for_location,
)
from storage import INTEGRITY_ERRORS, connect_database, is_postgres_configured

logger = logging.getLogger(__name__)
_SESSION_SECRET = os.getenv("SESSION_SECRET") or secrets.token_urlsafe(48)
if not os.getenv("SESSION_SECRET"):
    logger.warning("SESSION_SECRET not set; auth sessions will reset when this process restarts.")
_ADMIN_EMAIL = (os.getenv("ADMIN_EMAIL") or "admin@example.org").strip().casefold()
_AUTH_DB = Path(os.getenv("AUTH_DB_PATH", str(Path(__file__).parent / "resource_ai_auth.sqlite3")))
_LOGIN_ATTEMPTS: dict[str, list[float]] = {}
_LOGIN_LOCK = RLock()


def _notice_role(role: str) -> str:
    return 'ngo_shelter' if role in {'recipient', 'ngo_shelter'} else role


def _notify(role: str, recipient_id: str, kind: str, title: str, body: str, entity_id: str = '', *, event_key: str = ''):
    role = _notice_role(role)
    if role not in {'admin', 'donor', 'ngo_shelter'} or not recipient_id:
        return
    identity = hashlib.sha256(f'{role}:{recipient_id}:{kind}:{event_key}'.encode()).hexdigest()[:24] if event_key else secrets.token_hex(12)
    connection = _auth_db()
    try:
        with connection:
            connection.execute('INSERT INTO notifications (id,recipient_role,recipient_id,type,title,body,entity_id,created_at) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING',
                (identity, role, recipient_id, kind, title, body, entity_id, datetime.now(timezone.utc).isoformat(timespec='seconds')))
    finally:
        connection.close()


def _org_identity(email: str) -> str:
    return 'ORG-' + hashlib.sha256(email.casefold().encode()).hexdigest()[:12].upper()


def _notify_admin(kind: str, title: str, body: str, entity_id: str = ''):
    _notify('admin', 'global_admin', kind, title, body, entity_id)


def _notify_matching_listing(record: dict, donor: dict):
    connection = _auth_db()
    try:
        recipients = connection.execute("SELECT email,location,capacity FROM users WHERE org_type='recipient' AND status='APPROVED'").fetchall()
    finally:
        connection.close()
    for recipient in recipients:
        area = str(recipient['location']).strip().casefold()
        location = str(record.get('location') or donor.get('location') or '').strip().casefold()
        if area and location and (area in location or location in area) and int(recipient['capacity'] or 0) >= int(record.get('estimated_meals') or 0):
            _notify('ngo_shelter', _org_identity(recipient['email']), 'listing_match', 'New surplus in your area',
                f"{record.get('food_item', 'Food listing')} is available from {donor.get('org_name', 'a donor')}.", record.get('record_id', ''), event_key=record.get('record_id', ''))


def _notify_dispatch(record_id: str, kind: str, title: str, body: str):
    connection = _auth_db()
    try:
        rows = connection.execute("SELECT id,requester_id,donor_id FROM pickup_requests WHERE listing_id=? AND status='accepted'", (record_id,)).fetchall()
    finally:
        connection.close()
    for row in rows:
        _notify('ngo_shelter', row['requester_id'], kind, title, body, row['id'], event_key=record_id)
        _notify('donor', row['donor_id'], kind, title, body, row['id'], event_key=record_id)


def _refresh_donor_reminders(recipient: str):
    now = datetime.now(timezone.utc)
    for record in get_inventory():
        if record.get('donor_id') != recipient or record.get('allocation_status') != 'AVAILABLE':
            continue
        deadline = str(record.get('pickup_deadline') or '')
        try:
            due = datetime.fromisoformat(deadline.replace('Z', '+00:00'))
            if due.tzinfo is None:
                continue
        except ValueError:
            continue
        remaining = (due - now).total_seconds()
        if remaining <= 3600:
            kind = 'listing_expired' if remaining <= 0 else 'listing_expiring'
            _notify('donor', recipient, kind, 'Listing deadline passed' if remaining <= 0 else 'Listing expires soon',
                f"Review {record.get('food_item', 'your listing')} before arranging pickup.", record['record_id'], event_key=record['record_id'])
    connection = _auth_db()
    try:
        requests = connection.execute("SELECT id,pickup_window,food_title FROM pickup_requests WHERE donor_id=? AND status='accepted'", (recipient,)).fetchall()
    finally:
        connection.close()
    for item in requests:
        try:
            due = datetime.fromisoformat(item['pickup_window'].replace('Z', '+00:00'))
            if due.tzinfo is None:
                continue
        except ValueError:
            continue
        if 0 <= (due - now).total_seconds() <= 3600:
            _notify('donor', recipient, 'pickup_reminder', 'Pickup window approaching', item['food_title'], item['id'], event_key=item['id'])


def _refresh_admin_notices():
    now = datetime.now(timezone.utc)
    connection = _auth_db()
    try:
        rows = connection.execute("SELECT id,food_title,status,created_at,pickup_window FROM pickup_requests WHERE status IN ('pending','accepted')").fetchall()
    finally:
        connection.close()
    for row in rows:
        try:
            due = datetime.fromisoformat((row['created_at'] if row['status'] == 'pending' else row['pickup_window']).replace('Z', '+00:00'))
            if due.tzinfo is None:
                continue
            overdue = (now - due).total_seconds() > (7200 if row['status'] == 'pending' else 3600)
        except ValueError:
            continue
        if overdue:
            _notify('admin', 'global_admin', 'dispatch_overdue', 'Pickup needs attention',
                f"Review the overdue pickup for {row['food_title']}.", row['id'], event_key=row['id'])


def _auth_db():
    if not is_postgres_configured():
        _AUTH_DB.parent.mkdir(parents=True, exist_ok=True)
    connection = connect_database(_AUTH_DB, timeout=10)
    connection.execute("""CREATE TABLE IF NOT EXISTS users (
        email TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', picture TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT '', last_login TEXT NOT NULL DEFAULT '',
        org_type TEXT NOT NULL DEFAULT 'recipient', org_category TEXT NOT NULL DEFAULT '',
        org_name TEXT NOT NULL DEFAULT '', worker_name TEXT NOT NULL DEFAULT '',
        designation TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '',
        location TEXT NOT NULL DEFAULT '', capacity INTEGER NOT NULL DEFAULT 0,
        storage TEXT NOT NULL DEFAULT 'Ambient', password_hash TEXT,
        role TEXT NOT NULL DEFAULT 'recipient', status TEXT NOT NULL DEFAULT 'PENDING'
    )""")
    connection.execute("""CREATE TABLE IF NOT EXISTS pickup_requests (
        id TEXT PRIMARY KEY, listing_id TEXT NOT NULL, donor_id TEXT NOT NULL,
        requester_id TEXT NOT NULL, requester_name TEXT NOT NULL,
        pickup_window TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, response_reason TEXT NOT NULL DEFAULT '',
        donor_name TEXT NOT NULL DEFAULT '', food_title TEXT NOT NULL DEFAULT '', quantity TEXT NOT NULL DEFAULT '',
        pickup_location TEXT NOT NULL DEFAULT '', pickup_instructions TEXT NOT NULL DEFAULT ''
    )""")
    connection.execute("""CREATE TABLE IF NOT EXISTS notifications (
        id TEXT PRIMARY KEY, recipient_role TEXT NOT NULL, recipient_id TEXT NOT NULL,
        type TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
        entity_id TEXT NOT NULL DEFAULT '', read_at TEXT, created_at TEXT NOT NULL
    )""")
    connection.execute("CREATE INDEX IF NOT EXISTS notification_recipient ON notifications(recipient_role,recipient_id,created_at)")
    additions = {
        "org_type": "TEXT NOT NULL DEFAULT 'recipient'", "org_category": "TEXT NOT NULL DEFAULT ''",
        "org_name": "TEXT NOT NULL DEFAULT ''", "worker_name": "TEXT NOT NULL DEFAULT ''",
        "designation": "TEXT NOT NULL DEFAULT ''", "phone": "TEXT NOT NULL DEFAULT ''",
        "location": "TEXT NOT NULL DEFAULT ''", "capacity": "INTEGER NOT NULL DEFAULT 0",
        "storage": "TEXT NOT NULL DEFAULT 'Ambient'", "password_hash": "TEXT",
        "role": "TEXT NOT NULL DEFAULT 'recipient'", "status": "TEXT NOT NULL DEFAULT 'PENDING'",
        "contact_email": "TEXT NOT NULL DEFAULT ''", "address": "TEXT NOT NULL DEFAULT ''",
        "bio": "TEXT NOT NULL DEFAULT ''", "avatar_key": "TEXT NOT NULL DEFAULT 'leaf'",
        "pickup_location": "TEXT NOT NULL DEFAULT ''", "surplus_categories": "TEXT NOT NULL DEFAULT '[]'",
        "handling_notes": "TEXT NOT NULL DEFAULT ''", "pickup_windows": "TEXT NOT NULL DEFAULT ''",
        "license_id": "TEXT NOT NULL DEFAULT ''", "dietary_capabilities": "TEXT NOT NULL DEFAULT '[]'",
        "storage_capabilities": "TEXT NOT NULL DEFAULT '[]'", "dispatch_notes": "TEXT NOT NULL DEFAULT ''",
        "receiving_hours": "TEXT NOT NULL DEFAULT ''",
    }
    if is_postgres_configured():
        for column, definition in additions.items():
            connection.execute(f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {column} {definition}")
    else:
        existing = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
        for column, definition in additions.items():
            if column not in existing:
                connection.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
    return connection


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000)
    return "pbkdf2_sha256$600000$" + base64.urlsafe_b64encode(salt).decode().rstrip("=") + "$" + base64.urlsafe_b64encode(digest).decode().rstrip("=")


def _verify_password(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        scheme, iterations, salt_text, digest_text = encoded.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_text + "=" * (-len(salt_text) % 4))
        expected = base64.urlsafe_b64decode(digest_text + "=" * (-len(digest_text) % 4))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, binascii.Error):
        return False


def _json_list(value: str | list | None) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if isinstance(item, str)]
    try:
        parsed = json.loads(value or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    return [item for item in parsed if isinstance(item, str)] if isinstance(parsed, list) else []


def _account(email: str) -> dict | None:
    connection = _auth_db()
    try:
        row = connection.execute("SELECT * FROM users WHERE email=?", (email.casefold(),)).fetchone()
        return dict(row) if row else None
    finally:
        connection.close()


def _public_user(row: dict) -> dict:
    stored_role = row["org_type"]
    role = "admin" if row["email"].casefold() == _ADMIN_EMAIL else "donor" if stored_role == "donor" else "recipient" if stored_role in {"recipient", "ngo_shelter"} else stored_role
    role_label = {"admin": "Super Admin", "donor": "Verified Donor", "recipient": "Verified NGO/Shelter"}.get(role, "Member")
    if row.get("status") == "PENDING" and role != "admin":
        role_label = "Pending Donor Approval" if role == "donor" else "Pending Recipient Approval"
    return {"email": row["email"], "name": row["worker_name"] or row["name"], "org_name": row["org_name"] or "RE:SOURCE AI", "org_type": row["org_type"], "org_category": row["org_category"], "designation": row["designation"], "phone": row["phone"], "location": row["location"], "capacity": row["capacity"], "storage": row["storage"], "contact_email": row.get("contact_email") or row["email"], "address": row.get("address", ""), "bio": row.get("bio", ""), "avatar_key": row.get("avatar_key", "leaf"), "pickup_location": row.get("pickup_location", ""), "surplus_categories": _json_list(row.get("surplus_categories", "[]")), "handling_notes": row.get("handling_notes", ""), "pickup_windows": row.get("pickup_windows", ""), "license_id": row.get("license_id", ""), "dietary_capabilities": _json_list(row.get("dietary_capabilities", "[]")), "storage_capabilities": _json_list(row.get("storage_capabilities", "[]")), "dispatch_notes": row.get("dispatch_notes", ""), "receiving_hours": row.get("receiving_hours", ""), "role": role, "profile_role": "ngo_shelter" if role == "recipient" else role, "role_label": role_label, "status": row["status"], "verification_label": "Verified" if row["status"] == "APPROVED" else row["status"].title(), "organization_id": "ORG-" + hashlib.sha256(row["email"].casefold().encode()).hexdigest()[:12].upper()}


def _seed_auth_accounts():
    connection = _auth_db()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    admin_password = os.getenv("ADMIN_BOOTSTRAP_PASSWORD") or secrets.token_urlsafe(24)
    seeds = [
        (_ADMIN_EMAIL, "System Developer", "admin", "system", "RE:SOURCE AI", "System Developer", "Super Admin", "", "Platform", 0, "Ambient", "APPROVED", _hash_password(admin_password)),
    ]
    demo_password = os.getenv("DEMO_BOOTSTRAP_PASSWORD", "")
    if demo_password:
        if len(demo_password) < 12:
            connection.close()
            raise ValueError("DEMO_BOOTSTRAP_PASSWORD must contain at least 12 characters.")
        seeds.append(
            ("orhania@demo.resource.local", "orhania representative", "recipient", "Community Kitchen", "orhania", "orhania representative", "Organization representative", "", "Karachi", 0, "Ambient", "APPROVED", _hash_password(demo_password))
        )
    try:
        with connection:
            for email, name, org_type, category, org_name, worker, designation, phone, location, capacity, storage, status, password_hash in seeds:
                connection.execute("""INSERT INTO users
                    (email,name,created_at,last_login,org_type,org_category,org_name,worker_name,designation,phone,location,capacity,storage,password_hash,role,status)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(email) DO NOTHING""",
                    (email, name, now, now, org_type, category, org_name, worker, designation, phone, location, capacity, storage, password_hash, "admin" if email == _ADMIN_EMAIL else org_type, status))
    finally:
        connection.close()


def require_user(request: Request):
    path = request.url.path
    if path in {"/", "/auth"} or path.startswith("/auth/") or path.startswith("/api/auth/"):
        user_data = request.session.get("user")
        if user_data:
            row = _account(str(user_data.get("email", "")))
            if row and row["status"] != "SUSPENDED":
                request.state.user = _public_user(row)
                return request.state.user
            # A cookie can outlive a deleted account (or become suspended).
            # Clear it so / and /auth cannot redirect each other indefinitely.
            request.session.clear()
        return None
    session_user = request.session.get("user")
    row = _account(str(session_user.get("email", ""))) if session_user else None
    if not row:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    user = _public_user(row)
    if user["status"] == "SUSPENDED":
        request.session.clear()
        raise HTTPException(status_code=403, detail="This account is suspended. Contact the system administrator.")
    request.state.user = user
    return user


def require_admin(request: Request):
    user = getattr(request.state, "user", None) or {}
    if str(user.get("email", "")).casefold() != _ADMIN_EMAIL or user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="This control panel is restricted to the Super Admin account.")
    return user


def require_roles(*roles):
    def dependency(request: Request):
        user = getattr(request.state, "user", None) or {}
        if user.get("role") != "admin" and user.get("role") not in roles:
            raise HTTPException(status_code=403, detail="This action is not available for your organization account type.")
        if user.get("status") != "APPROVED":
            raise HTTPException(status_code=403, detail="Your organization is awaiting Super Admin approval.")
        return user
    return dependency


app = FastAPI(title="RE:SOURCE AI", dependencies=[Depends(require_user)])


@app.on_event("startup")
def initialize_auth_accounts():
    _seed_auth_accounts()


app.add_middleware(
    SessionMiddleware,
    secret_key=_SESSION_SECRET,
    session_cookie="resource_ai_session",
    same_site="lax",
    https_only=os.getenv("AUTH_COOKIE_SECURE", "false").casefold() == "true",
    max_age=60 * 60 * 24 * 7,
)
HERE = Path(__file__).parent
app.mount("/static", StaticFiles(directory=HERE / "frontend"), name="static")

HTML_UTF8_HEADERS = {"Content-Type": "text/html; charset=utf-8"}


@app.get("/auth", response_class=HTMLResponse, dependencies=[])
def auth_page(request: Request):
    session_user = request.session.get("user")
    if session_user:
        row = _account(str(session_user.get("email", "")))
        if row and row["status"] != "SUSPENDED":
            return RedirectResponse("/", status_code=303)
        # Handles stale cookies from a different account, removed records, and
        # sessions revoked by an administrator. The sign-in form must remain reachable.
        request.session.clear()
    auth_html = (HERE / "frontend" / "auth.html").read_text(encoding="utf-8")
    auth_html = auth_html.replace("__ADMIN_EMAIL__", html.escape(_ADMIN_EMAIL, quote=True))
    return HTMLResponse(auth_html, headers=HTML_UTF8_HEADERS)


class AuthPayload(BaseModel):
    data: dict = {}


def _login_user(request: Request, email: str, account: dict):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection = _auth_db()
    try:
        with connection:
            connection.execute("UPDATE users SET last_login=? WHERE email=?", (now, email))
    finally:
        connection.close()
    request.session.clear()
    request.session["user"] = {"email": email}
    return {"user": _public_user(account), "redirect_to": "/?panel=admin" if email == _ADMIN_EMAIL else "/"}


@app.post("/api/auth/register", dependencies=[])
def register_account(request: Request, payload: AuthPayload):
    data = payload.data
    email = str(data.get("email", "")).strip().casefold()
    if email == _ADMIN_EMAIL:
        raise HTTPException(status_code=409, detail="That address is reserved. Use the Super Admin sign-in panel.")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(email) > 254:
        raise HTTPException(status_code=400, detail="Enter a valid organization email address.")
    org_type = str(data.get("account_type", "")).casefold()
    if org_type not in {"donor", "recipient"}:
        raise HTTPException(status_code=400, detail="Choose Donor Organization or Recipient Organization.")
    required = {"org_name": "Organization name", "worker_name": "Authorized worker name", "designation": "Worker designation", "phone": "Contact phone", "location": "City or location"}
    cleaned = {}
    for field, label in required.items():
        value = str(data.get(field, "")).strip()
        if not value or len(value) > 160:
            raise HTTPException(status_code=400, detail=f"{label} is required (maximum 160 characters).")
        cleaned[field] = value
    category = str(data.get("org_category", "")).strip()
    allowed_categories = {"donor": {"Restaurant", "Bakery", "University Cafeteria", "Catering", "Wedding Hall", "Grocery Store"}, "recipient": {"NGO", "Shelter", "Community Kitchen", "Food Bank"}}
    if category not in allowed_categories[org_type]:
        raise HTTPException(status_code=400, detail="Choose a category that matches your account type.")
    password = str(data.get("password", ""))
    if len(password) < 12 or len(password) > 256:
        raise HTTPException(status_code=400, detail="Use a password between 12 and 256 characters.")
    if password != str(data.get("confirm_password", "")):
        raise HTTPException(status_code=400, detail="The passwords do not match.")
    try:
        capacity = int(data.get("capacity", 0))
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Capacity must be a whole number.")
    if not 0 <= capacity <= 1_000_000:
        raise HTTPException(status_code=400, detail="Capacity must be between 0 and 1,000,000.")
    storage = str(data.get("storage", "Ambient"))
    if storage not in {"Hot-Box", "Refrigerated", "Ambient"}:
        raise HTTPException(status_code=400, detail="Choose Hot-Box, Refrigerated, or Ambient storage.")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection = _auth_db()
    try:
        with connection:
            connection.execute("""INSERT INTO users(email,name,created_at,last_login,org_type,org_category,org_name,worker_name,designation,phone,location,capacity,storage,password_hash,role,status)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (email, cleaned["worker_name"], now, now, org_type, category, cleaned["org_name"], cleaned["worker_name"], cleaned["designation"], cleaned["phone"], cleaned["location"], capacity, storage, _hash_password(password), org_type, "PENDING"))
    except INTEGRITY_ERRORS as exc:
        raise HTTPException(status_code=409, detail="An account with this email already exists. Sign in instead.") from exc
    finally:
        connection.close()
    request.session.clear()
    request.session["user"] = {"email": email}
    if org_type == 'recipient':
        _notify_admin('verification_submitted', 'New NGO verification', f"{cleaned['org_name']} submitted an organization account for review.", _org_identity(email))
    return {"user": _public_user(_account(email)), "redirect_to": "/", "message": "Account created. The Super Admin must approve your organization before operational actions are enabled."}


def _authenticate(request: Request, data: dict, admin_only: bool):
    email = str(data.get("email", "")).strip().casefold()
    password = str(data.get("password", ""))
    if email == _ADMIN_EMAIL and not admin_only:
        raise HTTPException(status_code=403, detail="Use the Super Admin sign-in panel for this account.")
    if admin_only and email != _ADMIN_EMAIL:
        raise HTTPException(status_code=403, detail="Only the configured Super Admin account can use this sign-in.")
    throttle_key = f"{request.client.host if request.client else 'unknown'}:{email}"
    now = time.time()
    with _LOGIN_LOCK:
        recent = [stamp for stamp in _LOGIN_ATTEMPTS.get(throttle_key, []) if now - stamp < 900]
        _LOGIN_ATTEMPTS[throttle_key] = recent
        if len(recent) >= 5:
            raise HTTPException(status_code=429, detail="Too many sign-in attempts. Wait 15 minutes and try again.")
    account = _account(email)
    if not account or not _verify_password(password, account.get("password_hash")):
        with _LOGIN_LOCK:
            _LOGIN_ATTEMPTS.setdefault(throttle_key, []).append(now)
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    with _LOGIN_LOCK:
        _LOGIN_ATTEMPTS.pop(throttle_key, None)
    if account["status"] == "SUSPENDED":
        raise HTTPException(status_code=403, detail="This account is suspended. Contact the Super Admin.")
    if admin_only and (email != _ADMIN_EMAIL or account["role"] != "admin"):
        raise HTTPException(status_code=403, detail="Super Admin access is not available for this account.")
    return _login_user(request, email, account)


@app.post("/api/auth/login", dependencies=[])
def login(request: Request, payload: AuthPayload):
    return _authenticate(request, payload.data, admin_only=False)


@app.post("/api/auth/admin-login", dependencies=[])
def admin_login(request: Request, payload: AuthPayload):
    return _authenticate(request, payload.data, admin_only=True)


@app.post("/auth/logout", dependencies=[])
def auth_logout(request: Request):
    request.session.clear()
    return RedirectResponse("/auth", status_code=303)


@app.get("/api/auth/me", dependencies=[])
def auth_me(request: Request):
    session_user = request.session.get("user")
    row = _account(str(session_user.get("email", ""))) if session_user else None
    if row is None:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    return {"user": _public_user(row)}


class Payload(BaseModel):
    data: dict = {}


_PROFILE_AVATARS = {"leaf", "meal", "community", "basket", "shelter"}
_DONOR_CATEGORIES = {"Hot Meal", "Bakery", "Produce", "Packaged Food", "Reusable Supplies"}
_RECIPIENT_DIETARY = {"Halal", "Vegetarian", "Vegan", "Gluten-free", "Family packs", "Allergen-aware"}
_RECIPIENT_STORAGE = {"Refrigerated", "Frozen", "Hot-hold", "Dry"}


def _profile_snapshot(user: dict, row: dict) -> dict:
    profile_user = _public_user(row)
    donor = profile_user["role"] == "donor"
    org_id = profile_user["organization_id"]
    org_name = profile_user["org_name"].casefold()
    listings = [item for item in get_inventory() if item.get("donor_id") == org_id or str(item.get("hotel", "")).casefold() == org_name] if donor else []
    connection = _auth_db()
    try:
        if donor:
            pending = connection.execute("SELECT COUNT(*) AS count FROM pickup_requests WHERE donor_id=? AND status='pending'", (org_id,)).fetchone()["count"]
        else:
            pending = connection.execute("SELECT COUNT(*) AS count FROM pickup_requests WHERE requester_id=? AND status='pending'", (org_id,)).fetchone()["count"]
    finally:
        connection.close()
    profile_user["summary"] = {
        "active_listings": sum(item.get("allocation_status") == "AVAILABLE" for item in listings),
        "pending_requests": int(pending),
    }
    return profile_user


def _profile_user(request: Request) -> dict:
    user = getattr(request.state, "user", None) or {}
    if user.get("role") not in {"donor", "recipient", "ngo_shelter"}:
        raise HTTPException(status_code=403, detail="Profiles are available to donor and NGO/shelter accounts.")
    row = _account(str(user.get("email", "")))
    if row is None:
        raise HTTPException(status_code=401, detail="Please sign in again to edit your profile.")
    return _profile_snapshot(user, row)


@app.get("/api/profile")
def get_profile(request: Request):
    return {"profile": _profile_user(request)}


def _notification_target(request: Request) -> tuple[str, str]:
    user = request.state.user
    role = _notice_role(user.get('role', ''))
    if role not in {'admin', 'donor', 'ngo_shelter'}:
        raise HTTPException(status_code=403, detail='Notifications are unavailable for this account.')
    return role, 'global_admin' if role == 'admin' else user['organization_id']


@app.get('/api/notifications')
def list_notifications(request: Request):
    role, recipient = _notification_target(request)
    if role == 'donor':
        _refresh_donor_reminders(recipient)
    elif role == 'admin':
        _refresh_admin_notices()
    connection = _auth_db()
    try:
        notification_order = "id" if is_postgres_configured() else "rowid"
        rows = connection.execute(f'SELECT * FROM notifications WHERE recipient_role=? AND recipient_id=? ORDER BY created_at DESC, {notification_order} DESC LIMIT 200', (role, recipient)).fetchall()
        unread = connection.execute('SELECT COUNT(*) AS count FROM notifications WHERE recipient_role=? AND recipient_id=? AND read_at IS NULL', (role, recipient)).fetchone()["count"]
        return {'notifications': [dict(row) for row in rows], 'unread_count': unread}
    finally:
        connection.close()


@app.post('/api/notifications/read-all')
def read_all_notifications(request: Request):
    role, recipient = _notification_target(request)
    connection = _auth_db()
    try:
        with connection:
            connection.execute('UPDATE notifications SET read_at=? WHERE recipient_role=? AND recipient_id=? AND read_at IS NULL', (datetime.now(timezone.utc).isoformat(timespec='seconds'), role, recipient))
        return {'unread_count': 0}
    finally:
        connection.close()


@app.get('/api/notifications/stream')
async def notification_stream(request: Request):
    _notification_target(request)
    async def events():
        previous = ''
        while not await request.is_disconnected():
            snapshot = list_notifications(request)
            payload = json.dumps(snapshot, ensure_ascii=False)
            if payload != previous:
                yield f'event: notifications\ndata: {payload}\n\n'
                previous = payload
            else:
                yield ': keepalive\n\n'
            await asyncio.sleep(5)
    return StreamingResponse(events(), media_type='text/event-stream', headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


@app.post('/api/notifications/{notification_id}/read')
def read_notification(notification_id: str, request: Request):
    role, recipient = _notification_target(request)
    connection = _auth_db()
    try:
        with connection:
            changed = connection.execute('UPDATE notifications SET read_at=COALESCE(read_at,?) WHERE id=? AND recipient_role=? AND recipient_id=?', (datetime.now(timezone.utc).isoformat(timespec='seconds'), notification_id, role, recipient)).rowcount
            if not changed:
                raise HTTPException(status_code=404, detail='Notification not found.')
        return {'ok': True}
    finally:
        connection.close()


@app.patch("/api/profile")
def update_profile(p: Payload, request: Request):
    current = _profile_user(request)
    data = p.data
    is_donor = current["role"] == "donor"
    common = {"org_name", "worker_name", "contact_email", "phone", "location", "address", "bio", "avatar_key"}
    donor_fields = {"pickup_location", "surplus_categories", "handling_notes", "pickup_windows"}
    recipient_fields = {"capacity", "license_id", "dietary_capabilities", "storage_capabilities", "dispatch_notes", "receiving_hours"}
    allowed = common | (donor_fields if is_donor else recipient_fields)
    unknown = set(data) - allowed
    if unknown:
        raise HTTPException(status_code=400, detail="One or more profile fields are not editable for this account type.")
    values: dict[str, object] = {}
    max_lengths = {"org_name": 160, "worker_name": 160, "contact_email": 254, "phone": 40, "location": 160, "address": 300, "bio": 800, "pickup_location": 300, "handling_notes": 1000, "pickup_windows": 300, "license_id": 120, "dispatch_notes": 1000, "receiving_hours": 200}
    for key, limit in max_lengths.items():
        if key not in data:
            continue
        value = data[key]
        if not isinstance(value, str) or len(value.strip()) > limit:
            raise HTTPException(status_code=400, detail=f"{key.replace('_', ' ').capitalize()} must be {limit} characters or fewer.")
        values[key] = value.strip()
    for key in ("org_name", "worker_name", "contact_email", "location"):
        if key in values and not values[key]:
            raise HTTPException(status_code=400, detail=f"{key.replace('_', ' ').capitalize()} is required.")
    contact_email = values.get("contact_email")
    if contact_email and (not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", contact_email) or len(contact_email) > 254):
        raise HTTPException(status_code=400, detail="Enter a valid contact email address.")
    phone = values.get("phone")
    if phone and not re.fullmatch(r"\+?[0-9][0-9\s().-]{5,24}", phone):
        raise HTTPException(status_code=400, detail="Enter a valid phone number, or leave it blank.")
    if "avatar_key" in values and values["avatar_key"] not in _PROFILE_AVATARS:
        raise HTTPException(status_code=400, detail="Choose one of the available profile icons.")

    list_rules = {"surplus_categories": _DONOR_CATEGORIES, "dietary_capabilities": _RECIPIENT_DIETARY, "storage_capabilities": _RECIPIENT_STORAGE}
    for key, choices in list_rules.items():
        if key not in data:
            continue
        value = data[key]
        if not isinstance(value, list) or any(not isinstance(item, str) or item not in choices for item in value):
            raise HTTPException(status_code=400, detail=f"Choose only supported {key.replace('_', ' ')} values.")
        values[key] = json.dumps(list(dict.fromkeys(value)), ensure_ascii=False)
    if "capacity" in data:
        capacity = data["capacity"]
        if isinstance(capacity, bool) or not isinstance(capacity, int) or not 0 <= capacity <= 1_000_000:
            raise HTTPException(status_code=400, detail="Capacity must be a whole number from 0 to 1,000,000.")
        values["capacity"] = capacity
    if not values:
        raise HTTPException(status_code=400, detail="Make at least one profile change before saving.")

    assignments = ", ".join(f"{key}=?" for key in values)
    connection = _auth_db()
    try:
        with connection:
            changed = connection.execute(f"UPDATE users SET {assignments} WHERE email=?", [*values.values(), current["email"]]).rowcount
            if changed != 1:
                raise HTTPException(status_code=404, detail="Your profile could not be found.")
    finally:
        connection.close()
    updated = _account(current["email"])
    _notify_admin('profile_updated', 'Organization profile updated', f"{updated['org_name']} updated its profile.", current['organization_id'])
    return {"profile": _profile_snapshot(request.state.user, updated), "message": "Profile saved successfully."}

_HANDOVER_LOCK = RLock()
_PICKUP_REQUEST_LOCK = RLock()


def _record_stage(record_id: str, stage: str, detail: str, **metadata) -> dict:
    event = {"stage": stage, "detail": detail, "time": datetime.now(timezone.utc).isoformat(timespec="seconds"), **metadata}
    expected = {"Matched": None, "In Transit": "Matched", "Verified Handover": "In Transit"}[stage]
    with _HANDOVER_LOCK:
        if stage == 'Matched' and dispatch_events(record_id):
            raise HTTPException(status_code=409, detail='Dispatch already exists. Resume the saved run.')
        try:
            save_dispatch_event(record_id, event, expected)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    return event


def _rank_recipients(record: dict, request: str = '', override=False) -> list[dict]:
    """Rank candidates using declared capabilities and currently committed capacity."""
    _, directory = get_initial_network_members()
    candidates = [dict(x) for x in directory if x.get('status') == 'VERIFIED']
    connection = _auth_db()
    try:
        accounts = connection.execute("SELECT * FROM users WHERE org_type='recipient' AND status='APPROVED'").fetchall()
    finally:
        connection.close()
    for row in accounts:
        org = dict(row)
        existing = next((x for x in candidates if x.get('name', '').casefold() == org['org_name'].casefold()), None)
        if existing:
            existing.update(daily_capacity=org['capacity'], dietary_rule=', '.join(_json_list(org.get('dietary_capabilities'))) or existing.get('dietary_rule',''),
                storage_capability=', '.join(_json_list(org.get('storage_capabilities'))) or org.get('storage',''))
            continue
        lat, lon = coordinates_for_location(org['location'])
        candidates.append({'name':org['org_name'], 'shelter_type':org['org_category'], 'zone':org['location'],
            'daily_capacity':org['capacity'], 'dietary_rule':', '.join(_json_list(org.get('dietary_capabilities'))),
            'storage_capability':', '.join(_json_list(org.get('storage_capabilities'))) or org.get('storage',''),
            'latitude':lat,'longitude':lon,'status':'VERIFIED'})
    required_diets = [d for d in ('halal','vegetarian','vegan','gluten-free') if d in (request+' '+str(record.get('dietary_tag',''))).casefold()]
    storage = str(record.get('storage_condition','')).casefold()
    needed = 'refrigerated' if 'refrigerat' in storage else 'frozen' if 'frozen' in storage else 'hot-hold' if 'hot' in storage else 'dry'
    meals = int(record.get('estimated_meals', 0))
    committed = {}
    for item in get_inventory():
        if item.get('allocation_status') == 'CLAIMED' and bool(item.get('is_demo')) == bool(record.get('is_demo')):
            key = str(item.get('claimed_by','')).casefold()
            committed[key] = committed.get(key, 0) + int(item.get('estimated_meals',0))
    lat1, lon1 = map(math.radians, (float(record.get('latitude',24.8607)),float(record.get('longitude',67.0011))))
    ranked = []
    for candidate in candidates:
        name = candidate['name']; capacity = max(0, int(candidate.get('daily_capacity',0))-committed.get(name.casefold(),0))
        dietary = str(candidate.get('dietary_rule','')).casefold()
        capabilities = str(candidate.get('storage_capability','')).casefold().replace('hot holding','hot-hold').replace('hot-box','hot-hold')
        if 'ambient' in capabilities: capabilities += ' dry'
        conflicts = []
        if capacity < meals: conflicts.append('insufficient remaining capacity')
        if needed not in capabilities: conflicts.append(f'{needed} storage not declared')
        conflicts.extend(f'{diet} not declared' for diet in required_diets if diet not in dietary)
        if conflicts and not override: continue
        lat2, lon2 = map(math.radians,(float(candidate.get('latitude',24.8607)),float(candidate.get('longitude',67.0011))))
        distance = round(6371*2*math.asin(min(1, math.sqrt(math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2))),1)
        reasons = [f'{distance} km straight-line estimate', f'{capacity} places remaining', f'{needed} storage declared' if needed in capabilities else 'Storage exception']
        if required_diets: reasons.append('Dietary compatibility checked against declarations')
        reasons.extend(conflicts)
        ranked.append({'name':name,'type':candidate.get('shelter_type','Recipient'),'zone':candidate.get('zone',''),
            'distance_km':distance,'score':max(1,min(99,round(95-distance*1.4-min(30,len(conflicts)*15)))),
            'capacity':capacity,'dietary_rule':dietary or 'Not declared','urgency_compatible':not conflicts,
            'status':'VERIFIED','reasons':reasons,'conflicts':conflicts})
    return sorted(ranked,key=lambda x:(-x['score'],x['distance_km']))


def _visible_inventory(user: dict) -> list[dict]:
    rows = get_inventory()
    if user.get("role") == "admin":
        return rows
    if user.get("status") != "APPROVED":
        return []
    if user.get("role") == "donor":
        org_id = user.get("organization_id")
        org_name = str(user.get("org_name", "")).casefold()
        return [r for r in rows if r.get("donor_id") == org_id or str(r.get("hotel", "")).casefold() == org_name]
    org_name = str(user.get("org_name", "")).casefold()
    return [r for r in rows if r.get("allocation_status") == "AVAILABLE" or str(r.get("claimed_by", "")).casefold() == org_name]


def _mode_rows(rows, mode='real'):
    return [row for row in rows if bool(row.get('is_demo', False)) == (mode == 'demo')]


def _registered_accounts() -> list[dict]:
    connection = _auth_db()
    try:
        rows = connection.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
        result = []
        for row in rows:
            account = dict(row)
            public = _public_user(account)
            public.update({"created_at": account["created_at"], "last_login": account["last_login"]})
            result.append(public)
        return result
    finally:
        connection.close()

def _transition_or_conflict(*args, **kwargs):
    try:
        return transition_dispatch(*args, **kwargs)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def safe_call(fn):
    try:
        return fn()
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except AIServiceError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e

@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    session_user = request.session.get("user")
    row = _account(str(session_user.get("email", ""))) if session_user else None
    if not row:
        return RedirectResponse("/auth", status_code=303)
    user = _public_user(row)
    mode = 'demo' if request.query_params.get('mode') == 'demo' else 'real'
    records = _mode_rows(_visible_inventory(user), mode)
    initial = json.dumps(records, ensure_ascii=False).replace("</", "<\\/")
    cards = []
    for r in records:
        if r.get("allocation_status") != "AVAILABLE":
            continue
        if len(cards) >= 3:
            break
        cat = html.escape(str(r.get("category", "Food")), quote=True)
        item = html.escape(str(r.get("food_item", "Fresh surplus")), quote=True)
        hotel = html.escape(str(r.get("hotel", "Community donor")), quote=True)
        location = html.escape(str(r.get("location", "Karachi")), quote=True)
        pickup = html.escape(str(r.get("pickup_deadline", "Confirm with donor")), quote=True)
        qty = html.escape(str(r.get("quantity", f'{r.get("quantity_kg", "")} kg')), quote=True)
        emoji = "🍛" if r.get("category") == "Hot Meal" else "🥖" if r.get("category") == "Bakery" else "🍊"
        meals = int(r.get("estimated_meals", 0))
        art = cat.lower().replace(" ", "-")
        cards.append(f'<article class="listing-card"><div class="listing-art art-{art}"><span class="art-chip">{cat}</span><span class="food-emoji">{emoji}</span><span class="heart">♡</span></div><div class="listing-info"><div class="listing-place">{hotel} <span>· {location}</span></div><h3>{item}</h3><div class="listing-meta">{qty} · {meals} meals</div><div class="pickup"><span>Pickup by</span><b>{pickup}</b></div><div class="card-foot"><span class="status">● Available</span><button class="claim">Request pickup →</button></div></div></article>')
    ssr = ''.join(cards)
    page = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#fff"><script>try{{document.documentElement.dataset.theme=localStorage.getItem("resource-ai-theme")||"harvest"}}catch(_){{document.documentElement.dataset.theme="harvest"}}</script><title>RE:SOURCE AI — AI-Powered Resource Recovery, Waste Prediction &amp; Smart Redistribution Platform</title><link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin><link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&family=Manrope:wght@400;500;600;700;800&display=swap" rel="stylesheet"><link rel="stylesheet" href="/static/styles.css?v=ui-3d-20261218a"><script defer crossorigin src="https://cdn.jsdelivr.net/npm/react@18/umd/react.production.min.js"></script><script defer crossorigin src="https://cdn.jsdelivr.net/npm/react-dom@18/umd/react-dom.production.min.js"></script><script defer src="/static/app.js?v=ui-3d-20261218a"></script></head><body><div id="root"><div class="shell"><header class="topbar"><a class="brand" href="/" aria-label="RE:SOURCE AI home"><span class="brandmark" aria-hidden="true"><svg viewBox="0 0 48 48" role="img"><defs><linearGradient id="resourceMarkTop" x1="6" y1="4" x2="42" y2="44" gradientUnits="userSpaceOnUse"><stop stop-color="#ff765f"/><stop offset=".58" stop-color="#ed456d"/><stop offset="1" stop-color="#c93676"/></linearGradient></defs><rect x="2" y="2" width="44" height="44" rx="15" fill="url(#resourceMarkTop)"/><path d="M14 20a12 12 0 0 1 20-6" fill="none" stroke="white" stroke-width="2.4" stroke-linecap="round"/><path d="m31 10 4 4-6 1" fill="none" stroke="white" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M34 28a12 12 0 0 1-20 6" fill="none" stroke="white" stroke-width="2.4" stroke-linecap="round"/><path d="m17 38-4-4 6-1" fill="none" stroke="white" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M24 31c0-7 4-11 11-11-1 7-4 11-11 11Zm0 0c-1-6-4-9-10-9 1 6 4 9 10 9Zm0 0v4" fill="#fff2c2" stroke="#fff2c2" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg></span><span>re:source</span></a><div class="toplinks"><span>Food rescue, reimagined</span><span class="city"><i></i> Karachi, Pakistan</span></div><button class="profile" id="user-guide" aria-label="User guide" title="Open the user guide"><span aria-hidden="true">?</span><b>User guide</b></button></header><main><section class="hero"><div><div class="eyebrow"><span class="live-dot"></span> A smarter way to share surplus</div><h1>Good food deserves<br>another <em>first bite.</em></h1><p>Connect fresh surplus to the communities who need it.<br>Every meal counts. Every minute matters.</p><div class="hero-actions"><button class="primary" onclick="document.getElementById('tabs').scrollIntoView({{behavior:'smooth'}})">Explore available food <span>↗</span></button><span class="trust"><b>✳</b> AI-assisted · Human verified</span></div></div><div class="hero-art"><div class="orbit orbit1"></div><div class="orbit orbit2"></div><div class="plate"><span>🥗</span></div><span class="float f1">✳</span><span class="float f2">♡</span><span class="float f3">✦</span><div class="art-caption"><b>Rescued today</b><span>Good things are growing</span></div></div></section><section class="searchbar"><div class="searchfield"><span class="search-icon">⌕</span><div><small>WHERE</small><input id="search" placeholder="Try Clifton, Karachi"></div></div><div class="searchfield"><span class="search-icon">◷</span><div><small>WHEN</small><select id="time"><option>Any pickup time</option><option>Within 2 hours</option><option>Today</option><option>Tomorrow</option></select></div></div><div class="searchfield"><span class="search-icon">♧</span><div><small>WHAT DO YOU NEED?</small><select id="category"><option>All food</option><option>Hot Meal</option><option>Bakery</option><option>Produce</option></select></div></div><button class="searchgo" id="searchgo" aria-label="Search">⌕</button></section><section class="section-head"><div><div class="eyebrow muted">COMMUNITY FOOD EXCHANGE</div><h2>Explore good food nearby</h2><p>Thoughtfully matched surplus, ready for a second home.</p></div><div class="carousel-ctrl"><button id="prev" aria-label="Previous">‹</button><button id="next" aria-label="Next">›</button></div></section><nav class="tabs" id="tabs"><button class="tab active" data-tab="explore"><span>⌕</span> Explore</button><button class="tab" data-tab="donate"><span>+</span> Donate food</button><button class="tab" data-tab="inventory"><span>▦</span> Inventory</button><button class="tab" data-tab="safety"><span>✳</span> Food safety</button><button class="tab" data-tab="dispatch"><span>⌁</span> Dispatch</button><button class="tab" data-tab="impact"><span>↗</span> Your impact</button><button class="tab" data-tab="copilot"><span>✦</span> AI copilot</button><button class="tab" data-tab="requests"><span>↗</span> Pickup requests</button><button class="tab" data-tab="profile"><span>◉</span> Profile</button></nav><div id="content"><div class="listing-grid">{ssr}</div></div><footer><span>© 2026 RE:SOURCE AI</span><span>Rescue more. Waste less. <b>✳</b></span></footer></main></div><script>window.__INITIAL_INVENTORY__={initial}</script></div></body></html>'''
    page = page.replace("/static/app.js?v=ui-3d-20261218a", "/static/app.js?v=navigation-icons-20261220a", 1)
    page = page.replace('https://cdn.jsdelivr.net/npm/react@18/umd/react.production.min.js', '/static/vendor/react.min.js')
    page = page.replace('https://cdn.jsdelivr.net/npm/react-dom@18/umd/react-dom.production.min.js', '/static/vendor/react-dom.min.js')
    page = re.sub(r'<link[^>]+(?:fonts\.googleapis\.com|fonts\.gstatic\.com)[^>]*>', '', page)
    page = page.replace('</head>', '<link rel="stylesheet" href="/static/fonts.css"><link rel="stylesheet" href="/static/vendor/leaflet.css"><script defer src="/static/vendor/leaflet.js"></script><link rel="stylesheet" href="/static/workspace-upgrade.css"><script defer src="/static/workspace-upgrade.js?v=search-errors-1"></script><script defer src="/static/workspace-views.js"></script></head>', 1)
    page = page.replace("</head>", '<link rel="stylesheet" href="/static/profile-workspace.css?v=profile-workspace-20261219b"></head>', 1)
    page = page.replace("</head>", '<link rel="stylesheet" href="/static/notifications.css?v=20261219a"><script defer src="/static/notifications.js?v=20261219a"></script></head>', 1)
    page = page.replace("</head>", '<link rel="stylesheet" href="/static/pickup-requests.css?v=pickup-requests-20261219a"></head>', 1)
    page = page.replace("</head>", '<link rel="stylesheet" href="/static/scene-upgrade.css?v=appearance-20261219b"><link rel="stylesheet" href="/static/profile-modal.css?v=admin-profile-20261219a"><script defer src="/static/background.js?v=appearance-20261220a"></script></head>', 1)
    page = page.replace("</head>", '<link rel="stylesheet" href="/static/header-layout.css?v=sticky-header-20261220a"><script defer src="/static/header-layout.js?v=sticky-header-20261220a"></script></head>', 1)
    page = page.replace("<body><div id=\"root\">", '<body><canvas id="resource-scene" class="scene-canvas" aria-hidden="true"></canvas><div id="root">', 1)
    email = html.escape(str(user.get("email", "")), quote=True)
    organization = html.escape(str(user.get("org_name", "")), quote=True)
    worker = html.escape(str(user.get("name", "")), quote=True)
    role_label = html.escape(str(user.get("role_label", "Member")), quote=True)
    state_note = '<small class="account-pending">Awaiting approval</small>' if user.get("status") == "PENDING" else ""
    account = f'<div class="account-actions"><span class="role-pill">{role_label}</span><span class="account-details"><b>{organization}</b><small>{worker} · {email}</small></span>{state_note}<form method="post" action="/auth/logout"><button type="submit">Sign out</button></form></div>'
    page = page.replace("</button></header><main>", "</button>" + account + "</header><main>", 1)
    auth_json = json.dumps(user, ensure_ascii=False).replace("</", "<\\/")
    page = page.replace("</body>", f"<script>window.__AUTH_USER__={auth_json};window.__DATA_MODE__={json.dumps(mode)}</script></body>", 1)
    return HTMLResponse(page, headers=HTML_UTF8_HEADERS)

@app.get("/api/inventory")
def inventory(request: Request, mode: str = 'real'):
    try:
        return _mode_rows(_visible_inventory(request.state.user), mode)
    except Exception:
        logger.exception('Could not load inventory')
        raise HTTPException(status_code=503, detail='Listings are temporarily unavailable. Please try again.') from None


@app.get('/api/dispatch')
def dispatch_runs(request: Request, mode: str = 'real'):
    rows = _mode_rows(_visible_inventory(request.state.user), mode)
    return {'runs': [{'record': row, 'events': dispatch_events(row['record_id'])} for row in rows if row.get('allocation_status') in {'CLAIMED', 'COMPLETED'}]}


@app.post('/api/dispatch/{record_id}/resume', dependencies=[Depends(require_roles('donor', 'recipient'))])
def resume_dispatch(record_id: str, request: Request):
    row = next((r for r in _visible_inventory(request.state.user) if r['record_id'] == record_id), None)
    if not row or row.get('allocation_status') != 'CLAIMED' or not row.get('claimed_by'):
        raise HTTPException(status_code=409, detail='Only an assigned listing can be resumed.')
    if request.state.user.get('role') == 'recipient' and row['claimed_by'].casefold() != request.state.user['org_name'].casefold():
        raise HTTPException(status_code=409, detail='This listing is not assigned to your organization.')
    return _record_stage(record_id, 'Matched', 'Recovered assignment from saved listing.', receiver=row['claimed_by'], recovered=True)


def _pickup_request_row(row: sqlite3.Row | dict) -> dict:
    item = dict(row)
    item["requester_rating"] = None
    item["requester_label"] = item.get("requester_name") or "Recipient organization"
    return item


@app.post("/api/pickup-requests", status_code=201, dependencies=[Depends(require_roles("recipient"))])
def create_pickup_request(p: Payload, request: Request):
    user = request.state.user
    data = p.data
    listing_id = str(data.get("listing_id", "")).strip()
    record = next((row for row in get_inventory() if row.get("record_id") == listing_id), None)
    if not record:
        raise HTTPException(status_code=404, detail="That food listing is no longer available.")
    if record.get("allocation_status") != "AVAILABLE":
        raise HTTPException(status_code=409, detail="This listing has already been reserved or picked up.")
    if str(record.get("donor_id", "")) == str(user.get("organization_id", "")) or str(record.get("hotel", "")).casefold() == str(user.get("org_name", "")).casefold():
        raise HTTPException(status_code=400, detail="You cannot request a pickup from your own organization.")
    donor_id = str(record.get("donor_id", "")).strip()
    if not donor_id:
        connection = _auth_db()
        try:
            donor = connection.execute("SELECT email FROM users WHERE role='donor' AND lower(org_name)=lower(?) LIMIT 1", (str(record.get("hotel", "")),)).fetchone()
            donor_id = "ORG-" + hashlib.sha256(donor["email"].casefold().encode()).hexdigest()[:12].upper() if donor else ""
        finally:
            connection.close()
    if not donor_id:
        raise HTTPException(status_code=409, detail="The donor account for this listing could not be identified.")
    pickup_window = str(data.get("pickup_window", "")).strip()[:160]
    notes = str(data.get("notes", "")).strip()[:1000]
    if not pickup_window:
        raise HTTPException(status_code=400, detail="Choose a requested pickup time or window.")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    request_id = "PUP-" + secrets.token_hex(6).upper()
    entry = {
        "id": request_id, "listing_id": listing_id, "donor_id": donor_id,
        "requester_id": user["organization_id"], "requester_name": user["org_name"],
        "pickup_window": pickup_window, "notes": notes, "status": "pending",
        "created_at": now, "updated_at": now, "response_reason": "",
        "donor_name": str(record.get("hotel", "")), "food_title": str(record.get("food_item", "Food listing")),
        "quantity": str(record.get("quantity", "")), "pickup_location": str(record.get("location", "")),
        "pickup_instructions": str(record.get("pickup_instructions", "")),
    }
    with _PICKUP_REQUEST_LOCK:
        # Recheck availability while serialized with donor accept actions.
        current = next((row for row in get_inventory() if row.get("record_id") == listing_id), None)
        if not current or current.get("allocation_status") != "AVAILABLE":
            raise HTTPException(status_code=409, detail="This listing has just been reserved by another recipient.")
        connection = _auth_db()
        try:
            with connection:
                connection.execute("""INSERT INTO pickup_requests
                    (id,listing_id,donor_id,requester_id,requester_name,pickup_window,notes,status,created_at,updated_at,response_reason,donor_name,food_title,quantity,pickup_location,pickup_instructions)
                    VALUES(:id,:listing_id,:donor_id,:requester_id,:requester_name,:pickup_window,:notes,:status,:created_at,:updated_at,:response_reason,:donor_name,:food_title,:quantity,:pickup_location,:pickup_instructions)""", entry)
        finally:
            connection.close()
    _notify('donor', donor_id, 'pickup_requested', 'New pickup request', f"{user['org_name']} requested {entry['food_title']} ({pickup_window}).", request_id)
    return {"request": entry, "notification": "Pickup request sent to the donor.", "notified": True}


@app.get("/api/donor/requests", dependencies=[Depends(require_roles("donor"))])
def donor_pickup_requests(request: Request):
    connection = _auth_db()
    try:
        rows = connection.execute("SELECT * FROM pickup_requests WHERE donor_id=? ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, created_at DESC", (request.state.user["organization_id"],)).fetchall()
        return {"requests": [_pickup_request_row(row) for row in rows], "pending_count": sum(row["status"] == "pending" for row in rows)}
    finally:
        connection.close()


@app.get("/api/my/pickup-requests", dependencies=[Depends(require_roles("recipient"))])
def my_pickup_requests(request: Request):
    connection = _auth_db()
    try:
        rows = connection.execute("SELECT * FROM pickup_requests WHERE requester_id=? ORDER BY created_at DESC", (request.state.user["organization_id"],)).fetchall()
        return {"requests": [_pickup_request_row(row) for row in rows]}
    finally:
        connection.close()


@app.post("/api/pickup-requests/{request_id}/respond", dependencies=[Depends(require_roles("donor"))])
def respond_pickup_request(request_id: str, p: Payload, request: Request):
    user = request.state.user
    decision = str(p.data.get("decision", "")).casefold()
    if decision not in {"accepted", "rejected"}:
        raise HTTPException(status_code=400, detail="Choose accept or reject.")
    reason = str(p.data.get("reason", "")).strip()[:300]
    with _PICKUP_REQUEST_LOCK:
        connection = _auth_db()
        try:
            if is_postgres_configured():
                row = connection.execute("SELECT * FROM pickup_requests WHERE id=? FOR UPDATE", (request_id,)).fetchone()
            else:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute("SELECT * FROM pickup_requests WHERE id=?", (request_id,)).fetchone()
            if row is None:
                connection.rollback()
                raise HTTPException(status_code=404, detail="Pickup request not found.")
            if row["donor_id"] != user["organization_id"]:
                connection.rollback()
                raise HTTPException(status_code=403, detail="You can only respond to requests sent to your organization.")
            if row["status"] != "pending":
                connection.rollback()
                raise HTTPException(status_code=409, detail="This pickup request has already been resolved.")
            if decision == "accepted":
                current = next((item for item in get_inventory() if item.get("record_id") == row["listing_id"]), None)
                if not current or current.get("allocation_status") != "AVAILABLE":
                    connection.rollback()
                    raise HTTPException(status_code=409, detail="This listing is no longer available to reserve.")
                try:
                    claim_surplus(row["listing_id"], row["requester_name"])
                except ValueError as exc:
                    connection.rollback()
                    raise HTTPException(status_code=409, detail="This listing was just reserved by another request.") from exc
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            changed = connection.execute("UPDATE pickup_requests SET status=?,updated_at=?,response_reason=? WHERE id=? AND status='pending'", (decision, now, reason, request_id)).rowcount
            if changed != 1:
                connection.rollback()
                raise HTTPException(status_code=409, detail="This pickup request has already been resolved.")
            if decision == "accepted":
                competing = connection.execute("SELECT id,requester_id FROM pickup_requests WHERE listing_id=? AND id<>? AND status='pending'", (row['listing_id'], request_id)).fetchall()
                connection.execute("UPDATE pickup_requests SET status='rejected',updated_at=?,response_reason='This listing was reserved for another pickup request.' WHERE listing_id=? AND id<>? AND status='pending'", (now, row["listing_id"], request_id))
            else:
                competing = []
            connection.commit()
            updated = connection.execute("SELECT * FROM pickup_requests WHERE id=?", (request_id,)).fetchone()
            result = _pickup_request_row(updated)
        except HTTPException:
            raise
        finally:
            connection.close()
    if decision == 'accepted' and not dispatch_events(result['listing_id']):
        _record_stage(result['listing_id'], 'Matched', f"Assigned to {result['requester_name']}", receiver=result['requester_name'], request_id=request_id)
    result["message"] = "Pickup confirmed. Coordinate collection at the donor pickup location." if decision == "accepted" else (reason or "The donor could not accept this pickup request.")
    result["pickup_confirmation"] = {"location": result["pickup_location"], "instructions": result["pickup_instructions"]} if decision == "accepted" else None
    detail = f"Pickup: {result['pickup_location']}. {result['pickup_instructions']}" if decision == 'accepted' else (reason or 'The donor declined this request.')
    _notify('ngo_shelter', result['requester_id'], f'pickup_{decision}', f'Pickup request {decision}', f"{result['food_title']}: {detail}", request_id)
    _notify('donor', result['donor_id'], f'pickup_{decision}', f'Pickup request {decision}', f"{result['food_title']} · {result['requester_name']}", request_id)
    for other in competing:
        _notify('ngo_shelter', other['requester_id'], 'pickup_rejected', 'Pickup request rejected', 'This listing was reserved for another pickup request.', other['id'])
    return {"request": result, "requester_notified": True}


@app.get('/api/admin/pickup-requests/{request_id}', dependencies=[Depends(require_admin)])
def admin_pickup_detail(request_id: str):
    connection = _auth_db()
    try:
        row = connection.execute('SELECT * FROM pickup_requests WHERE id=?', (request_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail='Pickup request is no longer available.')
        return _pickup_request_row(row)
    finally:
        connection.close()


@app.post('/api/pickup-requests/{request_id}/report', dependencies=[Depends(require_roles('donor', 'recipient'))])
def report_pickup_issue(request_id: str, p: Payload, request: Request):
    reason = str(p.data.get('reason', '')).strip()
    if not reason or len(reason) > 500:
        raise HTTPException(status_code=400, detail='Enter an issue description of up to 500 characters.')
    connection = _auth_db()
    try:
        row = connection.execute('SELECT * FROM pickup_requests WHERE id=?', (request_id,)).fetchone()
    finally:
        connection.close()
    if not row or request.state.user['organization_id'] not in {row['donor_id'], row['requester_id']}:
        raise HTTPException(status_code=404, detail='Pickup request not found.')
    _notify('admin', 'global_admin', 'flagged_listing', 'Pickup issue reported', f"{row['food_title']}: {reason}", row['listing_id'], event_key=request_id)
    return {'message': 'Issue sent to the administrator.'}

@app.get("/api/admin/dashboard", dependencies=[Depends(require_admin)])
def admin_dashboard(mode: str = 'real'):
    """Demo-only administrator overview of organizations, staff and food."""
    data = get_admin_directory()
    data['inventory'] = _mode_rows(data['inventory'], mode)
    for member in data["donors"] + data["receivers"]:
        member_id = member["member_id"]
        name_key = str(member.get("name", "")).casefold()
        linked_food = [row for row in data["inventory"] if str(row.get("donor_id", "")) == member_id or str(row.get("hotel", "")).casefold() == name_key]
        linked_staff = [row for row in data["staff"] if str(row.get("organization_id", "")) == member_id or str(row.get("team", "")).casefold() == name_key]
        member["linked_food_count"] = len(linked_food)
        member["linked_staff_count"] = len(linked_staff)
        member["linked_food_records"] = [{"record_id": row.get("record_id", ""), "food_item": row.get("food_item", "Food listing"), "category": row.get("category", ""), "allocation_status": row.get("allocation_status", "") } for row in linked_food]
        member["linked_staff_records"] = [{"staff_id": row.get("staff_id", ""), "name": row.get("name", "Staff profile"), "role": row.get("role", "") } for row in linked_staff]
    data["registered_accounts"] = _registered_accounts()
    return data


@app.post("/api/admin/account-status", dependencies=[Depends(require_admin)])
def admin_update_account_status(p: Payload):
    email = str(p.data.get("email", "")).strip().casefold()
    status = str(p.data.get("status", "")).upper()
    if email == _ADMIN_EMAIL:
        raise HTTPException(status_code=403, detail="The Super Admin account cannot be changed through organization approval controls.")
    if status not in {"APPROVED", "PENDING", "SUSPENDED"}:
        raise HTTPException(status_code=400, detail="Choose Approved, Pending, or Suspended.")
    connection = _auth_db()
    try:
        with connection:
            cursor = connection.execute("UPDATE users SET status=? WHERE email=?", (status, email))
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="Organization account not found.")
    finally:
        connection.close()
    _notify_admin('account_update', 'Account status updated', f'Organization account status changed to {status}.', _org_identity(email))
    row = _account(email)
    if row:
        _notify(row['org_type'], _org_identity(email), 'verification_update', 'Verification status updated', f'Your organization status is now {status}.', _org_identity(email))
    return {"email": email, "status": status}

@app.post("/api/admin/member/{member_id}", dependencies=[Depends(require_admin)])
def admin_update_member(member_id: str, p: Payload):
    return safe_call(lambda: update_member_status(member_id, **p.data))


@app.put("/api/admin/organizations/{member_id}", dependencies=[Depends(require_admin)])
def admin_update_organization(member_id: str, p: Payload):
    updates = dict(p.data or {})
    name = str(updates.get("name", "")).strip()
    email = str(updates.get("email", "")).strip()
    phone = str(updates.get("phone", "")).strip()
    if not name:
        raise HTTPException(status_code=400, detail="Organization name is required.")
    if email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(status_code=400, detail="Enter a valid email address or leave it blank.")
    if phone and (not re.fullmatch(r"[+()\d.\- ]{7,24}", phone) or not 7 <= len(re.sub(r"\D", "", phone)) <= 15):
        raise HTTPException(status_code=400, detail="Enter a valid phone number or leave it blank.")
    if "daily_capacity" in updates:
        try:
            updates["daily_capacity"] = int(updates["daily_capacity"] or 0)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Daily capacity must be a whole number.") from exc
        if updates["daily_capacity"] < 0 or updates["daily_capacity"] > 1_000_000:
            raise HTTPException(status_code=400, detail="Daily capacity must be between 0 and 1,000,000.")
    if "status" in updates and updates["status"] not in {"VERIFIED", "PENDING", "SUSPENDED"}:
        raise HTTPException(status_code=400, detail="Choose VERIFIED, PENDING, or SUSPENDED.")
    old = next((m for group in get_initial_network_members() for m in group if m.get("member_id") == member_id), None)
    if not old:
        raise HTTPException(status_code=404, detail="Organization profile not found.")
    try:
        updated = update_member_status(member_id, **updates)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if old.get("name", "").casefold() != name.casefold():
        connection = _auth_db()
        try:
            with connection:
                connection.execute("UPDATE users SET org_name=? WHERE lower(org_name)=lower(?) AND role IN ('donor','recipient')", (name, old.get("name", "")))
        finally:
            connection.close()
    return updated


@app.delete("/api/admin/organizations/{member_id}", dependencies=[Depends(require_admin)])
def admin_delete_organization(member_id: str, p: Payload):
    if p.data.get("confirm_name") != p.data.get("organization_name"):
        raise HTTPException(status_code=400, detail="The organization name confirmation does not match.")
    try:
        return delete_member(member_id, delete_linked=bool(p.data.get("delete_linked", False)))
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

@app.post("/api/admin/staff/{staff_id}", dependencies=[Depends(require_admin)])
def admin_update_staff(staff_id: str, p: Payload):
    return safe_call(lambda: update_staff(staff_id, **p.data))

@app.post("/api/admin/inventory/{record_id}", dependencies=[Depends(require_admin)])
def admin_update_inventory(record_id: str, p: Payload):
    return safe_call(lambda: update_surplus(record_id, **p.data))

@app.post("/api/match", dependencies=[Depends(require_roles("recipient"))])
def match(p: Payload, request_context: Request):
    request = p.data.get("request", "")
    override = request_context.state.user.get('role') == 'admin' and p.data.get('override_constraints') is True and bool(str(p.data.get('override_reason','')).strip())
    def ranked_match():
        rows = [row for row in _mode_rows(get_inventory(), p.data.get("mode", "real")) if row.get("category") != "Reusable Supplies" and row.get("allocation_status") == "AVAILABLE"]
        result = explainable_ai_match(rows, request)
        by_id = {row["record_id"]: row for row in rows}
        for allocation in result.get("allocations", []):
            record = by_id.get(allocation["record_id"])
            allocation["recipient_matches"] = _rank_recipients(record, request, override=override) if record else []
        return result
    return safe_call(ranked_match)


@app.post("/api/claim/{record_id}", dependencies=[Depends(require_roles("recipient"))])
def confirm_match(record_id: str, p: Payload, request: Request):
    user = request.state.user
    receiver_name = user["org_name"] if user.get("role") == "recipient" else str(p.data.get("receiver_name", "")).strip()
    _, receivers = get_initial_network_members()
    receiver = next((x for x in receivers if x.get("name") == receiver_name and x.get("status") == "VERIFIED"), None)
    registered = next((x for x in _registered_accounts() if x.get("org_name") == receiver_name and x.get("role") == "recipient" and x.get("status") == "APPROVED"), None)
    if receiver is None and registered:
        receiver = {"name": registered["org_name"], "shelter_type": registered["org_category"], "zone": registered["location"], "daily_capacity": registered["capacity"], "status": "VERIFIED", "phone": registered["phone"], "dietary_rule": "Confirm dietary needs with recipient"}
    if receiver is None:
        raise HTTPException(status_code=400, detail="Choose a verified recipient from the ranked matches.")
    record = next((x for x in get_inventory() if x["record_id"] == record_id), None)
    if record is None:
        raise HTTPException(status_code=404, detail="That food listing no longer exists.")
    override = user.get('role') == 'admin' and p.data.get('override_constraints') is True and bool(str(p.data.get('override_reason','')).strip())
    if receiver_name not in {x["name"] for x in _rank_recipients(record, override=override)}:
        raise HTTPException(status_code=409, detail="This recipient does not currently meet the batch capacity requirements.")
    def commit():
        event = {'stage':'Matched', 'time':datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'detail':f'Confirmed for {receiver_name}.', 'receiver':receiver_name,
            'override_reason':str(p.data.get('override_reason',''))[:500] if override else ''}
        claimed = _transition_or_conflict(record_id, 'AVAILABLE', {'allocation_status':'CLAIMED', 'claimed_by':receiver_name}, event)
        return {"record":claimed, "recipient":receiver, "event":event, "stages":dispatch_events(record_id), "demo_only":bool(record.get('is_demo'))}
    return safe_call(commit)


@app.post("/api/transit/{record_id}", dependencies=[Depends(require_roles("donor"))])
def mark_in_transit(record_id: str, p: Payload, request: Request):
    record = next((x for x in get_inventory() if x["record_id"] == record_id), None)
    if record is None:
        raise HTTPException(status_code=404, detail="That food listing no longer exists.")
    user = request.state.user
    if user.get("role") == "donor" and record.get("donor_id") != user.get("organization_id") and str(record.get("hotel", "")).casefold() != str(user.get("org_name", "")).casefold():
        raise HTTPException(status_code=403, detail="You can only dispatch listings from your own organization.")
    if record.get("allocation_status") != "CLAIMED":
        raise HTTPException(status_code=409, detail="Confirm a recipient match before starting dispatch.")
    events = dispatch_events(record_id)
    if not events or events[-1]["stage"] != "Matched":
        raise HTTPException(status_code=409, detail="Resume a matched dispatch before starting transit.")
    driver = str(p.data.get("driver", "Volunteer driver")).strip() or "Volunteer driver"
    event = _record_stage(record_id, "In Transit", f"{driver} marked the batch in transit.", courier=driver, vehicle=str(p.data.get('vehicle', 'Not recorded'))[:120], checkpoint='Pickup confirmed')
    _notify_dispatch(record_id, 'dispatch_transit', 'Pickup is in transit', f"{record.get('food_item', 'Food listing')} is on its way.")
    return {"record": record, "event": event, "stages": dispatch_events(record_id), "demo_only": bool(record.get("is_demo"))}


@app.post("/api/handover/{record_id}", dependencies=[Depends(require_roles("recipient"))])
def verify_handover(record_id: str, p: Payload, request: Request):
    record = next((x for x in get_inventory() if x["record_id"] == record_id), None)
    if record is None:
        raise HTTPException(status_code=404, detail="That food listing no longer exists.")
    user = request.state.user
    if user.get("role") == "recipient" and str(record.get("claimed_by", "")).casefold() != str(user.get("org_name", "")).casefold():
        raise HTTPException(status_code=403, detail="Only the recipient assigned to this listing can verify its handover.")
    if record.get("allocation_status") != "CLAIMED":
        raise HTTPException(status_code=409, detail="Only a claimed batch can be handed over.")
    events = dispatch_events(record_id)
    if not events or events[-1]["stage"] != "In Transit":
        raise HTTPException(status_code=409, detail="Mark the confirmed batch in transit before handover sign-off.")
    signed_by = str(p.data.get("signed_by", "")).strip()
    if not signed_by or len(signed_by) > 100:
        raise HTTPException(status_code=400, detail="Enter the receiving coordinator’s name for digital sign-off.")
    if p.data.get("condition_confirmed") is not True or p.data.get("pickup_confirmed") is not True:
        raise HTTPException(status_code=400, detail="Confirm food condition and pickup before signing.")
    weight = p.data.get('confirmed_weight_kg')
    people = p.data.get('confirmed_beneficiaries')
    meals = p.data.get('confirmed_meals')
    if weight is not None and (isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight) or weight <= 0):
        raise HTTPException(status_code=400, detail='Confirmed weight must be a positive number.')
    if people is not None and (isinstance(people, bool) or not isinstance(people, int) or people < 0):
        raise HTTPException(status_code=400, detail='Confirmed beneficiaries must be a whole number.')
    if meals is not None and (isinstance(meals, bool) or not isinstance(meals, int) or meals < 0):
        raise HTTPException(status_code=400, detail='Confirmed meals must be a whole number.')
    def commit():
        now = datetime.now(timezone.utc).isoformat(timespec='seconds')
        observations = {'allocation_status':'COMPLETED'}
        if weight is not None:
            observations.update(measured_weight_kg=weight, weight_verified_at=now)
        if people is not None:
            observations['confirmed_beneficiaries'] = people
        if meals is not None:
            observations['confirmed_meals'] = meals
        event = {'stage':'Verified Handover', 'time':now, 'detail':f'Digitally signed by {signed_by}.',
            'signed_by':signed_by, 'condition_confirmed':True, 'pickup_confirmed':True,
            'confirmed_weight_kg':weight, 'confirmed_beneficiaries':people, 'confirmed_meals':meals}
        completed = _transition_or_conflict(record_id, 'CLAIMED', observations, event, 'In Transit')
        _notify_dispatch(record_id, 'dispatch_complete', 'Handover verified', f"{record.get('food_item', 'Food listing')} handover was completed.")
        return {"record": completed, "event": event, "stages": dispatch_events(record_id), "impact": _impact_summary(_mode_rows(_visible_inventory(user), "demo" if record.get("is_demo") else "real"), "demo" if record.get("is_demo") else "real"), "demo_only": bool(record.get("is_demo"))}
    return safe_call(commit)

@app.post("/api/donate", dependencies=[Depends(require_roles("donor"))])
def donate(p: Payload, request: Request):
    d = p.data
    user = request.state.user
    record = safe_call(lambda: add_surplus(hotel=user["org_name"], donor_id=user["organization_id"], location=user["location"], item=d["item"], category=d.get("category", "Hot Meal"), quantity=d["quantity"], storage_condition=d.get("storage", user["storage"]), pickup_deadline=d["deadline"], is_demo=d.get("is_demo") is True))
    _notify_matching_listing(record, user)
    if str(record.get('ai_priority', '')).startswith('P1'):
        _notify('donor', user['organization_id'], 'listing_flagged', 'Priority listing needs review', f"Review handling for {record.get('food_item', 'your listing')}.", record['record_id'], event_key=record['record_id'])
    return record


@app.post('/api/listings/{record_id}/observations', dependencies=[Depends(require_roles('donor'))])
def listing_observations(record_id: str, p: Payload, request: Request):
    record = next((r for r in get_inventory() if r['record_id'] == record_id and r.get('donor_id') == request.state.user['organization_id']), None)
    if not record:
        raise HTTPException(status_code=404, detail='Listing not found.')
    data = p.data
    values = {}
    if 'temperature' in data:
        temp = data['temperature']
        if isinstance(temp, bool) or not isinstance(temp, (int, float)) or not math.isfinite(temp) or data.get('temperature_unit') not in {'C', 'F'} or not str(data.get('temperature_source', '')).strip():
            raise HTTPException(status_code=400, detail='Provide a measured temperature, unit and source.')
        values.update(temperature=temp, temperature_unit=data['temperature_unit'], temperature_source=str(data['temperature_source'])[:160], temperature_verified_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))
    if 'expires_at' in data:
        try:
            deadline = datetime.fromisoformat(str(data['expires_at']).replace('Z', '+00:00'))
            if deadline.tzinfo is None or not str(data.get('deadline_source', '')).strip():
                raise ValueError()
        except ValueError:
            raise HTTPException(status_code=400, detail='Provide a deadline with time zone and its source.')
        values.update(expires_at=deadline.isoformat(), deadline_source=str(data['deadline_source'])[:160])
    if not values:
        raise HTTPException(status_code=400, detail='Add a temperature or deadline observation.')
    return update_surplus(record_id, **values)

@app.post("/api/safety", dependencies=[Depends(require_roles("donor", "recipient"))])
def safety(p: Payload):
    d = p.data
    return safe_call(lambda: assess_food_safety(d.get("item", ""), d.get("quantity", ""), d.get("storage", ""), d.get("deadline", "")))

@app.post('/api/route', dependencies=[Depends(require_roles('donor', 'recipient'))])
def route(p: Payload):
    d = p.data
    name = str(d.get('receiver_name', '')).strip()
    _, receivers = get_initial_network_members()
    receiver = next((r for r in receivers if r.get('name') == name and r.get('status') == 'VERIFIED'), None)
    if receiver:
        end = (float(receiver['latitude']), float(receiver['longitude']))
        zone = receiver['zone']
    else:
        account = next((r for r in _registered_accounts() if r.get('org_name') == name and r.get('role') == 'recipient' and r.get('status') == 'APPROVED'), None)
        if not account:
            raise HTTPException(status_code=404, detail='Choose a verified receiving organization.')
        zone = account['location']; end = coordinates_for_location(zone)
    ids = [x.get('record_id') for x in d.get('allocations', []) if isinstance(x, dict)]
    records = [r for r in get_inventory() if r['record_id'] in ids]
    if not records:
        raise HTTPException(status_code=400, detail='Choose at least one listing for the route.')
    def distance(a,b):
        x,y = map(math.radians,a); u,v = map(math.radians,b)
        return 6371*2*math.asin(min(1,math.sqrt(math.sin((u-x)/2)**2+math.cos(x)*math.cos(u)*math.sin((v-y)/2)**2)))
    points = [{'name':r['hotel'],'zone':r['location'],'lat':r['latitude'],'lon':r['longitude'],'record_id':r['record_id']} for r in records]
    points.append({'name':name,'zone':zone,'lat':end[0],'lon':end[1],'kind':'dropoff'})
    total = sum(distance((a['lat'],a['lon']),(b['lat'],b['lon'])) for a,b in zip(points,points[1:]))
    return {'map_points':points,'route_distance_km':round(total,1),'eta_minutes':round(total*2.4+8),
        'route_stops':[{'record_id':r['record_id'],'hotel':r['hotel'],'location':r['location'],'stop_number':i+1,
            'distance_km':round(distance((r['latitude'],r['longitude']),end),1),'eta':'Confirm on road map'} for i,r in enumerate(records)],
        'route_note':'Straight-line zone estimates. Request a road route on the map for road distance and ETA. Confirm exact addresses before dispatch.'}


@app.get('/api/map/config')
def map_config():
    tiles = os.getenv('RESOURCE_AI_MBTILES', '')
    return {'tiles': bool(tiles and Path(tiles).is_file()), 'routing': os.getenv('RESOURCE_AI_LOCAL_ROUTING') == '1'}


@app.get('/api/map/tiles/{z}/{x}/{y}')
def local_map_tile(z: int, x: int, y: int):
    path = os.getenv('RESOURCE_AI_MBTILES', '')
    if not path or not Path(path).is_file() or not 0 <= z <= 18 or not 0 <= x < 2**z or not 0 <= y < 2**z:
        raise HTTPException(status_code=404, detail='Local map tile unavailable.')
    connection = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)
    try:
        row = connection.execute('SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?', (z,x,2**z-1-y)).fetchone()
    finally:
        connection.close()
    if not row:
        raise HTTPException(status_code=404, detail='Local map tile unavailable.')
    return Response(row[0], media_type='image/png')


@app.post('/api/map/route')
def local_road_route(p: Payload):
    if os.getenv('RESOURCE_AI_LOCAL_ROUTING') != '1':
        raise HTTPException(status_code=503, detail='Local road routing is not configured.')
    points = p.data.get('points', [])
    if not isinstance(points, list) or not 2 <= len(points) <= 10:
        raise HTTPException(status_code=400, detail='Provide 2 to 10 map points.')
    try:
        coords = [(float(x['lon']), float(x['lat'])) for x in points]
        if any(not (-180 <= lon <= 180 and -90 <= lat <= 90) for lon,lat in coords):
            raise ValueError()
        import urllib.request
        address = 'http://127.0.0.1:5000/route/v1/driving/' + ';'.join(f'{lon},{lat}' for lon,lat in coords) + '?overview=full&geometries=geojson'
        with urllib.request.urlopen(address, timeout=8) as response:
            data = json.load(response)
        route = data['routes'][0]
        return {'geometry':route['geometry'], 'distance_km':round(route['distance']/1000,1), 'eta_minutes':math.ceil(route['duration']/60)}
    except (ValueError, KeyError, IndexError, OSError, TypeError) as exc:
        raise HTTPException(status_code=503, detail='Local road routing is unavailable. Confirm the route manually.') from exc

@app.post("/api/network", dependencies=[Depends(require_admin)])
def network():
    donors, shelters = get_initial_network_members()
    return safe_call(lambda: analyze_network_connections(donors, shelters, get_inventory()))

@app.post("/api/complete/{record_id}", dependencies=[Depends(require_admin)])
def complete(record_id: str): return safe_call(lambda: complete_surplus(record_id))

@app.post("/api/copilot")
def copilot(p: Payload, request: Request):
    d = p.data
    return safe_call(lambda: ask_savefood_chatbot(d.get("message", ""), d.get("history", []), _visible_inventory(request.state.user)))

@app.post("/api/forecast", dependencies=[Depends(require_admin)])
def forecast(): return safe_call(lambda: forecast_surplus_trends(HISTORICAL_CONSUMPTION_LOGS))

def _completion_date(row):
    events = dispatch_events(row['record_id'])
    return next((e['time'][:10] for e in reversed(events) if e['stage'] == 'Verified Handover'), '')


def _impact_summary(rows=None, mode='real'):
    source = _mode_rows(get_inventory(), mode) if rows is None else rows
    completed = [r for r in source if r.get('allocation_status') == 'COMPLETED' and _completion_date(r)]
    meals = sum(int(r.get('confirmed_meals', 0)) for r in completed)
    kg = round(sum(float(r.get('measured_weight_kg', 0)) for r in completed if r.get('weight_verified_at')), 1)
    people = sum(int(r.get('confirmed_beneficiaries', 0)) for r in completed)
    estimated_meals = sum(int(r.get('estimated_meals', 0)) for r in completed)
    estimated_kg = sum(float(r.get('quantity_kg', 0)) for r in completed if r.get('category') != 'Reusable Supplies')
    return {'meals': meals, 'kg': kg, 'rescued': len(completed), 'beneficiaries': people,
        'co2': round(estimated_kg * 2.5, 1), 'water_liters': estimated_meals * 70,
        'estimated_meals': estimated_meals, 'estimated_kg': round(estimated_kg, 1), 'mode': mode,
        'formula': {'co2': 'Modeled inventory weight × 2.5 kg CO₂e per kg. Actual emissions vary.', 'water': 'Modeled meal count × 70 L per meal. Actual water savings vary.', 'measured': 'Only quantities entered at signed handover are counted as confirmed.'}}


def _demo_forecast_row(row):
    storage = row.get("storage_condition", "Room Temp")
    is_supply = row.get("category") == "Reusable Supplies"
    storage_label = "Ambient" if is_supply else "Hot-Box" if "Hot Holding" in storage else "Refrigerated" if storage == "Refrigerated" else "Ambient"
    status = row.get("allocation_status", "AVAILABLE")
    freshness = int(row.get("freshness_score", 75))
    if status == "COMPLETED": priority = "Low"
    elif "Hot Holding" in storage or freshness <= 50: priority = "Critical"
    elif freshness <= 70: priority = "High"
    elif freshness <= 85: priority = "Medium"
    else: priority = "Low"
    safe_hours = "N/A — reusable" if is_supply else 2 if "Hot Holding" in storage else 24 if storage == "Refrigerated" else 12
    if row.get('expires_at'):
        try:
            safe_hours = max(0, round((datetime.fromisoformat(row['expires_at']) - datetime.now(timezone.utc)).total_seconds()/3600, 2))
        except (ValueError, TypeError):
            pass
    transport = "Clean, dry and separate from food" if is_supply else "Insulated carrier; keep hot" if storage_label == "Hot-Box" else "Maintain cold chain" if storage_label == "Refrigerated" else "Keep covered and dry"
    return {**row, "priority": priority, "safe_window_hours": safe_hours, "window_source": 'Recorded deadline' if row.get('expires_at') else 'Estimated', "storage_label": storage_label, "transport_constraint": transport, "estimate_note": "Planning estimate only; trained staff must verify time and temperature."}


@app.get("/api/forecast/dashboard", dependencies=[Depends(require_admin)])
def forecast_dashboard(request: Request, mode: str = 'real'):
    rows = [_demo_forecast_row(r) for r in _mode_rows(get_inventory(), mode)]
    available = [r for r in rows if r.get("allocation_status") == "AVAILABLE"]
    groups = {}
    for row in available:
        group = row.get("category", "Other")
        groups[group] = groups.get(group, {"meals": 0, "records": 0})
        groups[group]["meals"] += int(row.get("estimated_meals", 0))
        groups[group]["records"] += 1
    for category in ("Hot Meal", "Bakery", "Produce", "Reusable Supplies"):
        groups.setdefault(category, {"meals": 0, "records": 0})
    return {"rows": rows, "chart": [{"category": k, **v} for k, v in groups.items()], "history": HISTORICAL_CONSUMPTION_LOGS, "available_meals": sum(int(r.get("estimated_meals", 0)) for r in available), "critical_batches": sum(r["priority"] == "Critical" for r in available), "estimate_note": "Synthetic demo forecast combines seven-day history and current listings. Risk tiers are rule-based planning estimates; reusable-item availability is counted as listings, not meals. Shelf-life windows are not food-safety approvals."}


@app.get('/api/forecast/project', dependencies=[Depends(require_admin)])
def forecast_projection(days: int = 7, mode: str = 'real'):
    if not 1 <= days <= 30:
        raise HTTPException(status_code=400, detail='Choose a horizon of 1 to 30 days.')
    return project_surplus(days, mode == 'demo')


@app.post('/api/forecast/inputs', dependencies=[Depends(require_admin)])
def forecast_input(p: Payload):
    d = p.data
    try:
        save_forecast_input(str(d['day']), str(d['category']), str(d['kind']), d.get('supply', 0), d.get('demand', 0), d.get('is_demo') is True)
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {'saved': True}


@app.post("/api/forecast/import", dependencies=[Depends(require_roles("donor"))])
def forecast_import(p: Payload, request: Request):
    rows = p.data.get("rows") or []
    if not isinstance(rows, list) or not rows or len(rows) > 100:
        raise HTTPException(status_code=400, detail="Upload 1 to 100 CSV rows at a time.")
    created = []
    for index, raw in enumerate(rows):
        if not isinstance(raw, dict):
            raise HTTPException(status_code=400, detail=f"CSV row {index + 1} is invalid.")
        try:
            item = str(raw.get("item") or raw.get("food_item") or "").strip()
            quantity = str(raw.get("quantity") or "").strip()
            category = str(raw.get("category") or "Hot Meal").strip()
            storage = str(raw.get("storage") or raw.get("storage_condition") or "Room Temp").strip()
            user = request.state.user
            donor = user["org_name"]
            location = user["location"]
            if not item or not quantity:
                raise ValueError("Each CSV row needs item and quantity columns.")
            if storage == "Ambient": storage = "Room Temp"
            if storage == "Hot-Box": storage = "Hot Holding"
            created.append(add_surplus(hotel=donor, donor_id=user["organization_id"], item=item, quantity=quantity, category=category, storage_condition=storage, pickup_deadline=str(raw.get("deadline") or "Today"), location=location, is_demo=p.data.get("is_demo") is True))
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=f"CSV row {index + 1}: {exc}") from exc
    return {"imported": len(created), "records": created}


@app.post("/api/demo/run", dependencies=[Depends(require_admin)])
def run_cafeteria_demo():
    donors, receivers = get_initial_network_members()
    donor = next((x for x in donors if x.get("name") == "bhatwush" and x.get("status") == "VERIFIED"), None)
    eligible = [x for x in receivers if x.get("status") == "VERIFIED" and int(x.get("daily_capacity", 0)) >= 100 and "halal" in str(x.get("dietary_rule", "")).casefold() and "kitchen" in str(x.get("shelter_type", "")).casefold()]
    if not donor or not eligible:
        raise HTTPException(status_code=409, detail="The demo needs bhatwush and a verified halal community kitchen with 100-meal capacity.")
    def distance(a,b):
        lat1,lon1=math.radians(a["latitude"]),math.radians(a["longitude"]);lat2,lon2=math.radians(b["latitude"]),math.radians(b["longitude"])
        return round(6371*2*math.asin(math.sqrt(math.sin((lat2-lat1)/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2)),1)
    eligible.sort(key=lambda x: distance(donor,x))
    receiver=eligible[0]
    timestamps=[]
    def mark(stage,detail): timestamps.append({"stage":stage,"detail":detail,"time":datetime.now(timezone.utc).isoformat(timespec="seconds")})
    mark("Surplus Identified","100 post-event meals flagged at bhatwush.")
    record=add_surplus(hotel=donor["name"],item="Post-event vegetarian meal boxes",quantity="100 meals",category="Hot Meal",storage_condition="Hot Holding / Insulated Trays",pickup_deadline="Within 2 hours",location=donor["zone"],donor_id=donor["member_id"],quantity_kg=45.0,estimated_meals=100,is_demo=True)
    record=update_surplus(record["record_id"],freshness_score=38)
    mark("Matched",f"{receiver['name']} is verified, halal-compatible and has {receiver['daily_capacity']} meals/day capacity.")
    claimed=__import__("database").claim_surplus(record["record_id"],receiver["name"])
    _record_stage(record['record_id'], 'Matched', 'Simulated match', receiver=receiver['name'], is_demo=True)
    mark("In Transit", "Volunteer driver Ahsan Malik assigned; insulated vehicle and hot-hold handling required.")
    _record_stage(record['record_id'], 'In Transit', 'Simulated transit', courier='Ahsan Malik', vehicle='Insulated volunteer van', is_demo=True)
    completed=complete_surplus(record["record_id"])
    _record_stage(record['record_id'], 'Verified Handover', 'Simulated sign-off', signed_by='Demo coordinator', is_demo=True)
    completed=update_surplus(record['record_id'], confirmed_meals=100, confirmed_beneficiaries=100, measured_weight_kg=45, weight_verified_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))
    mark("Verified Handover", "Coordinator sign-off recorded; condition checklist confirmed for demo.")
    km=distance(donor,receiver)
    route={"pickup":{"name":donor["name"],"zone":donor["zone"],"latitude":donor["latitude"],"longitude":donor["longitude"]},"dropoff":{"name":receiver["name"],"zone":receiver["zone"],"latitude":receiver["latitude"],"longitude":receiver["longitude"]},"distance_km":km,"eta_minutes":max(12,round(km*2.4+8)),"driver":{"name":"Ahsan Malik","role":"Volunteer driver"},"vehicle":"Insulated volunteer van","route_note":"Illustrative straight-line zone route; confirm road navigation and handling at pickup."}
    ranked=[{"name":x["name"],"type":x.get("shelter_type","Recipient"),"zone":x["zone"],"capacity":int(x.get("daily_capacity",0)),"score":max(70,98-index*9),"distance_km":distance(donor,x),"status":x["status"],"dietary_rule":x.get("dietary_rule","Not listed"),"assigned":x["member_id"]==receiver["member_id"]} for index,x in enumerate(eligible[:3])]
    return {"record":completed,"donor":donor,"receiver":receiver,"recommendations":ranked,"route":route,"steps":timestamps,"impact":_impact_summary(_mode_rows(get_inventory(), 'demo'), 'demo'),"scenario":"Run 100-Meal Cafeteria Demo","demo_only":True}


@app.get("/api/impact")
def impact(request: Request, mode: str = 'real', start: str | None = None, end: str | None = None):
    rows = _mode_rows(_visible_inventory(request.state.user), mode)
    if start or end:
        rows = [row for row in rows if (not start or _completion_date(row) >= start) and (not end or _completion_date(row) <= end)]
    return _impact_summary(rows, 'demo' if mode == 'demo' else 'real')


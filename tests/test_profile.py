import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import Request
from fastapi.testclient import TestClient
import web_app


class OrganizationProfileApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "profile-auth.sqlite3"
        self.db_patch = patch.object(web_app, "_AUTH_DB", self.db_path)
        self.db_patch.start()
        connection = web_app._auth_db()
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with connection:
            connection.executemany("""INSERT INTO users
                (email,name,created_at,last_login,org_type,org_category,org_name,worker_name,designation,phone,location,capacity,storage,password_hash,role,status,contact_email)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", [
                ("donor@example.test", "Donor rep", now, now, "donor", "Restaurant", "Sample Donor", "Donor rep", "Kitchen lead", "03001234567", "Karachi", 0, "Ambient", None, "donor", "APPROVED", "donor@example.test"),
                ("ngo@example.test", "NGO rep", now, now, "recipient", "Community Kitchen", "Sample Kitchen", "NGO rep", "Coordinator", "03007654321", "Lahore", 80, "Refrigerated", None, "recipient", "APPROVED", "ngo@example.test"),
            ])
        connection.close()
        self.active_user = [web_app._public_user(web_app._account("donor@example.test"))]

        def override_user(request: Request):
            request.state.user = self.active_user[0]
            return self.active_user[0]

        self.original_override = web_app.app.dependency_overrides.get(web_app.require_user)
        web_app.app.dependency_overrides[web_app.require_user] = override_user
        self.client = TestClient(web_app.app)

    def tearDown(self):
        if self.original_override is None:
            web_app.app.dependency_overrides.pop(web_app.require_user, None)
        else:
            web_app.app.dependency_overrides[web_app.require_user] = self.original_override
        self.db_patch.stop()
        self.tmp.cleanup()

    def use_account(self, email):
        self.active_user[0] = web_app._public_user(web_app._account(email))

    def test_profile_role_rendering_is_role_aware(self):
        donor = self.client.get("/api/profile")
        self.assertEqual(donor.status_code, 200)
        self.assertEqual(donor.json()["profile"]["profile_role"], "donor")
        self.assertEqual(donor.json()["profile"]["role_label"], "Verified Donor")

        self.use_account("ngo@example.test")
        ngo = self.client.get("/api/profile")
        self.assertEqual(ngo.status_code, 200)
        self.assertEqual(ngo.json()["profile"]["profile_role"], "ngo_shelter")
        self.assertEqual(ngo.json()["profile"]["verification_label"], "Verified")

    def test_donor_preferences_update_and_persist_without_changing_verification(self):
        self.use_account("donor@example.test")
        response = self.client.patch("/api/profile", json={"data": {
            "org_name": "Sample Donor Kitchen", "worker_name": "Amina Khan",
            "contact_email": "dispatch@example.test", "phone": "+92 300 1234567",
            "location": "Karachi East", "address": "Block 4, Karachi", "bio": "Local meal donor.",
            "avatar_key": "basket", "pickup_location": "Private side entrance",
            "surplus_categories": ["Hot Meal", "Bakery"], "handling_notes": "Keep chilled.",
            "pickup_windows": "Weekdays 3–6 PM",
        }})
        self.assertEqual(response.status_code, 200, response.text)
        profile = response.json()["profile"]
        self.assertEqual(profile["org_name"], "Sample Donor Kitchen")
        self.assertEqual(profile["surplus_categories"], ["Hot Meal", "Bakery"])
        self.assertEqual(profile["pickup_location"], "Private side entrance")
        self.assertEqual(profile["status"], "APPROVED")
        stored = web_app._account("donor@example.test")
        self.assertEqual(stored["handling_notes"], "Keep chilled.")
        self.assertEqual(stored["status"], "APPROVED")

    def test_ngo_preferences_and_read_only_verification_status(self):
        self.use_account("ngo@example.test")
        response = self.client.patch("/api/profile", json={"data": {
            "org_name": "Sample Kitchen", "worker_name": "Bilal Ahmed",
            "contact_email": "team@kitchen.example", "phone": "03007654321",
            "location": "Lahore", "address": "Main Road", "bio": "Community meals.",
            "avatar_key": "community", "capacity": 120, "license_id": "NGO-8842",
            "dietary_capabilities": ["Halal", "Family packs"],
            "storage_capabilities": ["Refrigerated", "Dry"],
            "dispatch_notes": "Small van access.", "receiving_hours": "9 AM–5 PM",
        }})
        self.assertEqual(response.status_code, 200, response.text)
        profile = response.json()["profile"]
        self.assertEqual(profile["profile_role"], "ngo_shelter")
        self.assertEqual(profile["capacity"], 120)
        self.assertEqual(profile["storage_capabilities"], ["Refrigerated", "Dry"])
        self.assertEqual(profile["status"], "APPROVED")

        rejected = self.client.patch("/api/profile", json={"data": {"status": "SUSPENDED"}})
        self.assertEqual(rejected.status_code, 400)
        self.assertEqual(web_app._account("ngo@example.test")["status"], "APPROVED")

    def test_invalid_contact_email_is_rejected(self):
        response = self.client.patch("/api/profile", json={"data": {"contact_email": "not-an-email"}})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(web_app._account("donor@example.test")["contact_email"], "donor@example.test")


if __name__ == "__main__":
    unittest.main()


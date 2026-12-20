import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import web_app
import database
from fastapi import HTTPException


class PickupRequestWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "auth.sqlite3"
        self.patcher = patch.object(web_app, "_AUTH_DB", self.db_path)
        self.patcher.start()
        self.operations = patch.object(database, "_OPERATIONS_DB_PATH", Path(self.tmp.name) / "operations.sqlite3")
        self.operations.start()
        self.listing = {
            "record_id": "INV-TEST-1", "donor_id": "ORG-DONOR", "hotel": "Test Donor",
            "food_item": "Meal boxes", "quantity": "20 meals", "location": "Central zone",
            "pickup_deadline": "Today", "allocation_status": "AVAILABLE",
            "pickup_instructions": "Use the side entrance",
        }
        self.inventory_patcher = patch.object(web_app, "get_inventory", side_effect=lambda: [dict(self.listing)])
        self.inventory_patcher.start()
        self.claim_patcher = patch.object(web_app, "claim_surplus", side_effect=self.claim)
        self.claim_patcher.start()
        self.recipient = SimpleNamespace(state=SimpleNamespace(user={
            "role": "recipient", "status": "APPROVED", "organization_id": "ORG-RECIPIENT",
            "org_name": "Test Kitchen", "name": "Receiver Rep",
        }))
        self.donor = SimpleNamespace(state=SimpleNamespace(user={
            "role": "donor", "status": "APPROVED", "organization_id": "ORG-DONOR",
            "org_name": "Test Donor", "name": "Donor Rep",
        }))
        web_app._auth_db().close()

    def tearDown(self):
        self.claim_patcher.stop()
        self.inventory_patcher.stop()
        self.operations.stop()
        self.patcher.stop()
        self.tmp.cleanup()

    def claim(self, listing_id, recipient_name):
        if listing_id != self.listing["record_id"] or self.listing["allocation_status"] != "AVAILABLE":
            raise ValueError("Only available batches can be claimed.")
        self.listing["allocation_status"] = "CLAIMED"
        self.listing["claimed_by"] = recipient_name
        return dict(self.listing)

    def create(self):
        return web_app.create_pickup_request(
            web_app.Payload(data={"listing_id": "INV-TEST-1", "pickup_window": "Today 4–6 PM", "notes": "Van will arrive."}),
            self.recipient,
        )["request"]

    def test_creation_persists_pending_request_and_notifies_donor_inbox(self):
        request = self.create()
        self.assertEqual(request["status"], "pending")
        self.assertEqual(request["requester_id"], "ORG-RECIPIENT")
        inbox = web_app.donor_pickup_requests(self.donor)
        self.assertEqual(inbox["pending_count"], 1)
        self.assertEqual(inbox["requests"][0]["food_title"], "Meal boxes")

    def test_accept_reserves_listing_and_persists_confirmation_for_requester(self):
        request = self.create()
        response = web_app.respond_pickup_request(request["id"], web_app.Payload(data={"decision": "accepted"}), self.donor)
        self.assertEqual(response["request"]["status"], "accepted")
        self.assertEqual(self.listing["allocation_status"], "CLAIMED")
        self.assertEqual(response["request"]["pickup_confirmation"]["instructions"], "Use the side entrance")
        self.assertEqual(web_app.my_pickup_requests(self.recipient)["requests"][0]["status"], "accepted")

    def test_reject_keeps_listing_available_and_duplicate_response_conflicts(self):
        request = self.create()
        rejected = web_app.respond_pickup_request(request["id"], web_app.Payload(data={"decision": "rejected", "reason": "Pickup window unavailable."}), self.donor)
        self.assertEqual(rejected["request"]["status"], "rejected")
        self.assertEqual(self.listing["allocation_status"], "AVAILABLE")
        with self.assertRaises(HTTPException) as caught:
            web_app.respond_pickup_request(request["id"], web_app.Payload(data={"decision": "accepted"}), self.donor)
        self.assertEqual(caught.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()

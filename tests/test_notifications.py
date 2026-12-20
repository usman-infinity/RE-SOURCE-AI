import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import Request
from fastapi.testclient import TestClient
import web_app


class NotificationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = patch.object(web_app, '_AUTH_DB', Path(self.tmp.name) / 'notifications.sqlite3')
        self.db.start()
        self.user = {'role': 'donor', 'organization_id': 'DONOR-A'}
        def current(request: Request):
            request.state.user = self.user
            return self.user
        self.override = patch.dict(web_app.app.dependency_overrides, {web_app.require_user: current})
        self.override.start()
        self.client = TestClient(web_app.app)
        web_app._notify('donor', 'DONOR-A', 'pickup_requested', 'Donor A', 'Request', 'P1')
        web_app._notify('donor', 'DONOR-B', 'pickup_requested', 'Donor B', 'Request', 'P2')
        web_app._notify('ngo_shelter', 'NGO-A', 'pickup_accepted', 'NGO A', 'Accepted', 'P1')
        web_app._notify('ngo_shelter', 'NGO-B', 'pickup_rejected', 'NGO B', 'Rejected', 'P2')
        web_app._notify_admin('account_update', 'Admin', 'Account update')

    def tearDown(self):
        self.override.stop()
        self.db.stop()
        self.tmp.cleanup()

    def test_each_role_and_organization_only_sees_its_feed(self):
        for role, identity, expected in [('donor','DONOR-A','Donor A'), ('donor','DONOR-B','Donor B'),
            ('recipient','NGO-A','NGO A'), ('ngo_shelter','NGO-B','NGO B'), ('admin','ignored','Admin')]:
            self.user = {'role': role, 'organization_id': identity}
            response = self.client.get('/api/notifications')
            self.assertEqual(response.status_code, 200)
            self.assertEqual([n['title'] for n in response.json()['notifications']], [expected])
            self.assertEqual(response.json()['unread_count'], 1)

    def test_read_changes_only_current_unread_count(self):
        notice = self.client.get('/api/notifications').json()['notifications'][0]
        self.user = {'role':'recipient', 'organization_id':'NGO-A'}
        self.assertEqual(self.client.post(f"/api/notifications/{notice['id']}/read").status_code, 404)
        self.user = {'role':'donor', 'organization_id':'DONOR-A'}
        self.assertEqual(self.client.post(f"/api/notifications/{notice['id']}/read").status_code, 200)
        self.assertEqual(self.client.get('/api/notifications').json()['unread_count'], 0)
        self.user = {'role':'admin', 'organization_id':'ignored'}
        self.assertEqual(self.client.get('/api/notifications').json()['unread_count'], 1)
        self.assertEqual(self.client.post('/api/notifications/read-all').status_code, 200)
        self.assertEqual(self.client.get('/api/notifications').json()['unread_count'], 0)


if __name__ == '__main__':
    unittest.main()

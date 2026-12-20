import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi import Request
from fastapi.testclient import TestClient
import database
import forecasting
import web_app


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.operations = Path(self.tmp.name) / 'operations.sqlite3'
        self.patches = [
            patch.object(database, '_OPERATIONS_DB_PATH', self.operations),
            patch.object(web_app, '_AUTH_DB', Path(self.tmp.name) / 'accounts.sqlite3'),
        ]
        for p in self.patches:
            p.start()
        self.user = {'role':'admin', 'email':web_app._ADMIN_EMAIL, 'status':'APPROVED', 'organization_id':'ADMIN'}
        def current(request: Request):
            request.state.user = self.user
            return self.user
        self.override = patch.dict(web_app.app.dependency_overrides, {web_app.require_user: current})
        self.override.start()
        self.client = TestClient(web_app.app)

    def tearDown(self):
        self.client.close()
        self.override.stop()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def listing(self, demo=False):
        return database.add_surplus(hotel='Test donor', item='Meal boxes', quantity='20 meals',
            pickup_deadline='Today', storage_condition='Refrigerated', donor_id='D', is_demo=demo)

    def finish(self, record):
        identity = record['record_id']
        for status, next_status, stage, prior, updates in [
            ('AVAILABLE','CLAIMED','Matched',None,{'allocation_status':'CLAIMED','claimed_by':'Test kitchen'}),
            ('CLAIMED','CLAIMED','In Transit','Matched',{}),
            ('CLAIMED','COMPLETED','Verified Handover','In Transit',
             {'allocation_status':'COMPLETED','confirmed_meals':20,'confirmed_beneficiaries':18,
              'measured_weight_kg':5,'weight_verified_at':'2026-12-19T10:00:00+00:00'}),
        ]:
            database.transition_dispatch(identity, status, updates,
                {'stage':stage,'time':'2026-12-19T10:00:00+00:00','detail':stage}, prior)
        return identity

    def test_restart_restores_listing_and_dispatch_and_rejects_duplicate(self):
        identity = self.finish(self.listing())
        with self.assertRaises(ValueError):
            database.transition_dispatch(identity, 'CLAIMED', {}, {'stage':'Verified Handover'}, 'In Transit')
        env = dict(os.environ, RESOURCE_AI_OPERATIONS_DB=str(self.operations))
        code = "import database,json; print(json.dumps([database.get_inventory(),database.dispatch_events(" + repr(identity) + ")]))"
        result = subprocess.run([sys.executable, '-c', code], env=env, cwd=Path(database.__file__).parent,
                                capture_output=True, text=True, check=True)
        rows, events = json.loads(result.stdout)
        self.assertEqual(rows[0]['allocation_status'], 'COMPLETED')
        self.assertEqual([e['stage'] for e in events], ['Matched','In Transit','Verified Handover'])

    def test_demo_is_excluded_from_default_impact_and_date_filter(self):
        self.finish(self.listing())
        self.finish(self.listing(True))
        real = self.client.get('/api/impact').json()
        demo = self.client.get('/api/impact?mode=demo').json()
        self.assertEqual((real['rescued'],real['meals'],real['kg']), (1,20,5))
        self.assertEqual((demo['rescued'],demo['beneficiaries']), (1,18))
        self.assertEqual(self.client.get('/api/impact?start=2027-01-01').json()['rescued'], 0)

    def test_listing_pickup_acceptance_transit_and_handover_update_real_impact(self):
        self.user = {
            'role': 'donor', 'status': 'APPROVED', 'organization_id': 'DONOR-E2E',
            'org_name': 'Assessment Kitchen', 'location': 'Karachi', 'storage': 'Refrigerated',
        }
        created = self.client.post('/api/donate', json={'data': {
            'item': 'Assessment meal boxes', 'category': 'Hot Meal', 'quantity': '20 meals',
            'storage': 'Refrigerated', 'deadline': 'Today',
        }})
        self.assertEqual(created.status_code, 200, created.text)
        record_id = created.json()['record_id']

        self.user = {
            'role': 'recipient', 'status': 'APPROVED', 'organization_id': 'SHELTER-E2E',
            'org_name': 'Assessment Shelter', 'name': 'Receiving coordinator',
        }
        requested = self.client.post('/api/pickup-requests', json={'data': {
            'listing_id': record_id, 'pickup_window': 'Today, 4–6 PM', 'notes': 'Synthetic test run',
        }})
        self.assertEqual(requested.status_code, 201, requested.text)
        request_id = requested.json()['request']['id']

        self.user = {
            'role': 'donor', 'status': 'APPROVED', 'organization_id': 'DONOR-E2E',
            'org_name': 'Assessment Kitchen',
        }
        accepted = self.client.post(
            f'/api/pickup-requests/{request_id}/respond',
            json={'data': {'decision': 'accepted'}},
        )
        self.assertEqual(accepted.status_code, 200, accepted.text)
        transit = self.client.post(
            f'/api/transit/{record_id}',
            json={'data': {'driver': 'Synthetic driver', 'vehicle': 'Insulated van'}},
        )
        self.assertEqual(transit.status_code, 200, transit.text)

        self.user = {
            'role': 'recipient', 'status': 'APPROVED', 'organization_id': 'SHELTER-E2E',
            'org_name': 'Assessment Shelter',
        }
        handover = self.client.post(
            f'/api/handover/{record_id}',
            json={'data': {
                'signed_by': 'Synthetic coordinator', 'condition_confirmed': True,
                'pickup_confirmed': True, 'confirmed_weight_kg': 4.5,
                'confirmed_meals': 18, 'confirmed_beneficiaries': 16,
            }},
        )
        self.assertEqual(handover.status_code, 200, handover.text)
        self.assertEqual(
            [event['stage'] for event in handover.json()['stages']],
            ['Matched', 'In Transit', 'Verified Handover'],
        )

        self.user = {'role': 'admin', 'status': 'APPROVED', 'organization_id': 'ADMIN'}
        real = self.client.get('/api/impact?mode=real').json()
        demo = self.client.get('/api/impact?mode=demo').json()
        self.assertEqual((real['rescued'], real['meals'], real['kg'], real['beneficiaries']), (1, 18, 4.5, 16))
        self.assertEqual((demo['rescued'], demo['meals']), (0, 0))

    def test_bootstrap_preserves_existing_organizations_and_requires_demo_password(self):
        database_path = Path(self.tmp.name) / 'bootstrap.sqlite3'
        original_db = web_app._AUTH_DB
        original_admin = web_app._ADMIN_EMAIL
        with patch.object(web_app, '_AUTH_DB', database_path), \
                patch.object(web_app, '_ADMIN_EMAIL', 'admin@example.test'), \
                patch.dict(os.environ, {
                    'ADMIN_BOOTSTRAP_PASSWORD': 'assessment-admin-password',
                    'DEMO_BOOTSTRAP_PASSWORD': '',
                }):
            connection = web_app._auth_db()
            preserved = [
                ('al-madina.restaurant@demo.resource.local', 'Legacy Al Madina'),
                ('campus.cafeteria@demo.resource.local', 'Legacy Campus'),
                ('hope.shelter@demo.resource.local', 'Legacy Hope'),
                ('green.table@demo.resource.local', 'Legacy Green Table'),
                ('bhatwush@demo.resource.local', 'Donor Profile Name'),
                ('orhania@demo.resource.local', 'Recipient Profile Name'),
            ]
            with connection:
                connection.executemany(
                    'INSERT INTO users(email,org_name) VALUES(?,?)',
                    preserved,
                )
                connection.execute(
                    "INSERT INTO users(email,org_type,org_name,role,status,password_hash) "
                    "VALUES('admin@example.test','admin','Existing admin','admin','SUSPENDED','preserve-this-hash')"
                )
            connection.close()

            web_app._seed_auth_accounts()
            connection = web_app._auth_db()
            try:
                stored = connection.execute(
                    'SELECT email,org_name FROM users WHERE email IN (%s)' %
                    ','.join('?' for _ in preserved),
                    [email for email, _ in preserved],
                ).fetchall()
                self.assertEqual(
                    {row['email']: row['org_name'] for row in stored},
                    dict(preserved),
                )
                admin = connection.execute(
                    "SELECT status,password_hash FROM users WHERE email='admin@example.test'"
                ).fetchone()
                self.assertEqual((admin['status'], admin['password_hash']), ('SUSPENDED', 'preserve-this-hash'))
            finally:
                connection.close()

        self.assertEqual(web_app._AUTH_DB, original_db)
        self.assertEqual(web_app._ADMIN_EMAIL, original_admin)

        with patch.object(web_app, '_AUTH_DB', Path(self.tmp.name) / 'fresh-bootstrap.sqlite3'), \
                patch.object(web_app, '_ADMIN_EMAIL', 'admin@example.test'), \
                patch.dict(os.environ, {
                    'ADMIN_BOOTSTRAP_PASSWORD': 'assessment-admin-password',
                    'DEMO_BOOTSTRAP_PASSWORD': '',
                }):
            web_app._seed_auth_accounts()
            connection = web_app._auth_db()
            try:
                self.assertIsNone(connection.execute(
                    "SELECT 1 FROM users WHERE email='orhania@demo.resource.local'"
                ).fetchone())
            finally:
                connection.close()

    def test_projection_uses_events_and_inventory_in_separate_modes(self):
        today = date.today()
        forecasting.save_input((today-timedelta(days=1)).isoformat(),'Hot Meal','history',50,30)
        forecasting.save_input(today.isoformat(),'Hot Meal','event',0,5)
        self.listing()
        projection = forecasting.project(today=today)['rows'][0]
        self.assertEqual(projection['estimate'], 35)  # history 20 + current 20 minus event demand 5
        self.assertIsNone(projection['lower'])
        self.assertEqual(forecasting.project(is_demo=True, today=today)['rows'], [])

    def test_safety_observations_survive_normalization(self):
        record = self.listing()
        self.user = {'role':'donor','status':'APPROVED','organization_id':'D'}
        response = self.client.post('/api/listings/'+record['record_id']+'/observations', json={'data':{
            'temperature':4,'temperature_unit':'C','temperature_source':'Probe reading',
            'expires_at':'2027-01-01T12:00:00+05:00','deadline_source':'Kitchen log'}})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(database.get_inventory()[0]['temperature_source'], 'Probe reading')
        self.assertEqual(database.get_inventory()[0]['deadline_source'], 'Kitchen log')

    def test_notification_target_and_role_feed(self):
        connection = web_app._auth_db()
        with connection:
            connection.execute("""INSERT INTO pickup_requests(id,listing_id,donor_id,requester_id,requester_name,
                pickup_window,status,created_at,updated_at,food_title) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                ('P1','L1','D1','R1','Kitchen','Today','pending','2026-12-19','2026-12-19','Meals'))
        connection.close()
        web_app._notify('donor','D1','pickup_requested','Request','New','P1')
        web_app._notify('ngo_shelter','R2','pickup_rejected','Other','Declined','P2')
        self.user = {'role':'donor','status':'APPROVED','organization_id':'D1'}
        notices = self.client.get('/api/notifications').json()
        self.assertEqual([n['entity_id'] for n in notices['notifications']], ['P1'])
        self.client.post('/api/notifications/'+notices['notifications'][0]['id']+'/read')
        self.assertEqual(self.client.get('/api/notifications').json()['unread_count'],0)
        self.user = {'role':'admin','status':'APPROVED','email':web_app._ADMIN_EMAIL,'organization_id':'ADMIN'}
        self.assertEqual(self.client.get('/api/admin/pickup-requests/P1').json()['food_title'],'Meals')
        self.assertEqual(self.client.get('/api/admin/pickup-requests/missing').status_code,404)


if __name__ == '__main__':
    unittest.main()

"""Remote user isolation and QR-session ownership, without DB or network access."""
from datetime import date
from pathlib import Path
import sys
import tempfile
import os
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for layer in ('', 'information-service/repository', 'information-service/service',
              'information-service/endpoints', 'account-service/service',
              'local-tools/repository', 'local-tools/service', 'portfolio-service/repository'):
    sys.path.insert(0, str(ROOT / layer))

from starlette.applications import Starlette
from starlette.testclient import TestClient
import account_jwt
import information_endpoint as endpoint
import information_service as service
import information_repository as repository
import information_weread_repository as weread_repo
import information_weread_service as weread


class FakeRepository:
    public_group = staticmethod(repository.public_group)
    public_item = staticmethod(repository.public_item)

    def __init__(self):
        self.groups = {}
        self.items = {}

    def list_groups(self, owner):
        return [g for g in self.groups.values() if g['owner_id'] == owner]

    def find_group_by_kind(self, owner, kind):
        return next((g for g in self.list_groups(owner) if g['kind'] == kind), None)

    def create_group(self, owner, name, kind, config):
        row = dict(id=len(self.groups)+1, owner_id=owner, name=name, kind=kind, config=config,
                   created_at='', updated_at='')
        self.groups[row['id']] = row
        return row

    def get_group(self, owner, gid):
        row = self.groups.get(gid)
        return row if row and row['owner_id'] == owner else None

    def list_items(self, owner, **kwargs):
        return [r for r in self.items.values() if r['owner_id'] == owner
                and (kwargs.get('group_id') is None or r['group_id'] == kwargs['group_id'])]

    def get_item(self, owner, iid):
        row = self.items.get(iid)
        return row if row and row['owner_id'] == owner else None

    def update_impact(self, owner, iid, impact):
        row = self.get_item(owner, iid)
        if row:
            row['impact'] = impact
        return row


class RemoteInformationTests(unittest.TestCase):
    def setUp(self):
        self.repo = FakeRepository()
        mocked = patch.object(service, 'repo', self.repo)
        mocked.start()
        self.addCleanup(mocked.stop)
        app = Starlette()
        endpoint.register_routes(app, {})
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def headers(self, owner='alice'):
        return {'Authorization': 'Bearer ' + account_jwt.issue(owner, owner + '@example.com')}

    def create(self, owner='alice', **fields):
        return self.client.post('/api/information/groups', headers=self.headers(owner),
                                json={'name': 'News', 'kind': 'wechat', **fields})

    def test_groups_are_remote_user_resources_not_office_assets(self):
        first = self.create().json()
        second = self.create('bob').json()
        self.assertNotEqual(first['id'], second['id'])
        self.assertNotIn('project_id', first)
        self.assertNotIn('asset_id', first)
        own = self.client.get('/api/information/groups', headers=self.headers()).json()['groups']
        self.assertEqual(len(own), 2)
        self.assertNotIn(second['id'], [r['id'] for r in own])
        denied = self.client.get(f"/api/information/groups/{first['id']}/items", headers=self.headers('bob'))
        self.assertEqual(denied.status_code, 404)
        self.assertEqual(self.create(kind='weixin_bot').status_code, 400)
        self.assertEqual(self.client.post('/api/v1/bot-inbox/messages').status_code, 404)

    def test_all_data_and_session_routes_require_account_auth(self):
        for path in ('groups', 'adapters', 'weread/status'):
            self.assertEqual(self.client.get('/api/information/' + path).status_code, 401)

    def test_remote_repository_never_falls_back_to_sqlite(self):
        with patch.object(repository, 'store_mode', return_value='sqlite'), patch.object(repository, 'postgres_connection') as connection:
            with self.assertRaisesRegex(RuntimeError, 'PostgreSQL'):
                with repository.get_connection():
                    pass
        connection.assert_not_called()

    def test_cross_user_item_and_review_references_are_rejected(self):
        alice = self.create().json()
        bob = self.create('bob').json()
        self.repo.items[1] = dict(id=1, owner_id='alice', group_id=alice['id'], title='Private',
                                  fetched_date=date.today(), source_kind='wechat', source_name='Source')
        self.assertEqual(self.client.get('/api/information/items/1', headers=self.headers('bob')).status_code, 404)
        self.assertEqual(self.client.put('/api/information/items/1/impact', headers=self.headers('bob'),
                                         json={'impact': 'bad'}).status_code, 404)
        result = self.client.post(f"/api/information/groups/{bob['id']}/reviews", headers=self.headers('bob'),
                                  json={'item_refs': [{'id': 1}]})
        self.assertEqual(result.status_code, 404)

    def test_scan_status_and_sessions_receive_verified_owner(self):
        with patch.object(service.weread, 'current_status', return_value={'status': 'unauthenticated'}) as status:
            result = self.client.get('/api/information/weread/status', headers=self.headers())
        self.assertEqual(result.status_code, 200)
        status.assert_called_once_with('alice')
        with patch.object(service.weread, 'login_status', return_value={'status': 'missing'}) as login:
            self.client.get('/api/information/weread/login/session-a', headers=self.headers('bob'))
        login.assert_called_once_with('session-a', 'bob')

    def test_cookie_files_and_qr_sessions_are_user_isolated(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'INFORMATION_WEREAD_ROOT': directory}):
            weread_repo.save_cookie('alice-cookie', 'alice')
            weread_repo.save_cookie('bob-cookie', 'bob')
            self.assertEqual(weread_repo.load_cookie('alice'), 'alice-cookie')
            self.assertEqual(weread_repo.load_cookie('bob'), 'bob-cookie')
            self.assertTrue(weread_repo.session_directory('../outside').is_relative_to(Path(directory)))
        with patch.object(weread_repo, 'load_cookie', return_value=''), patch.object(weread.threading, 'Thread'):
            session = weread.start_login('alice')
            self.assertEqual(weread.login_status(session['session_id'], 'bob')['status'], 'expired')
        weread._login_sessions.clear()


if __name__ == '__main__':
    unittest.main()

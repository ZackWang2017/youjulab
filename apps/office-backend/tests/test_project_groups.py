import tempfile
import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from project_groups import validate_project_groups
from server import create_app
from sqlite_store import SqliteStore
from store import MemoryStore


class ProjectGroupTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.client = TestClient(create_app(self.store))
        account = self.client.post('/auth/register', json={'email': 'groups@example.com', 'password': 'secret1'}).json()
        self.user = account['user']
        self.headers = {'Authorization': 'Bearer ' + account['token']}
        self.project = self.user['last_project_id']
        self.body = {
            'folders': [{'id': 'g', 'name': '公司研究', 'children': [{'id': 'sub', 'name': '科技', 'children': []}]}],
            'placements': {self.project: 'sub'}, 'collapsed': {'g': True},
        }

    def test_authenticated_and_user_scoped(self):
        self.assertEqual(self.client.get('/project-groups').status_code, 401)
        self.assertFalse(self.client.get('/project-groups', headers=self.headers).json()['configured'])
        saved = self.client.put('/project-groups', headers=self.headers, json=self.body)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()['placements'], self.body['placements'])
        other = self.client.post('/auth/register', json={'email': 'other-groups@example.com', 'password': 'secret1'}).json()
        headers = {'Authorization': 'Bearer ' + other['token']}
        self.assertFalse(self.client.get('/project-groups', headers=headers).json()['configured'])
        self.assertEqual(self.client.put('/project-groups', headers=headers, json=self.body).status_code, 400)

    def test_does_not_change_project_asset_paths(self):
        before = self.store.project(self.user['id'], self.project)
        asset = self.store.create_asset(self.user['id'], self.project, 'document', '笔记', {'type': 'doc'})
        self.client.put('/project-groups', headers=self.headers, json=self.body).raise_for_status()
        self.assertEqual(self.store.project(self.user['id'], self.project), before)
        self.assertEqual(self.store.asset(self.user['id'], asset['id'])['project_id'], self.project)
        self.client.put('/project-groups', headers=self.headers, json={'folders': [], 'placements': {}, 'collapsed': {}}).raise_for_status()
        self.assertEqual(self.store.project(self.user['id'], self.project), before)

    def test_rejects_invalid_tree_and_preserves_previous_groups(self):
        self.client.put('/project-groups', headers=self.headers, json=self.body).raise_for_status()
        invalid = {**self.body, 'folders': [{'id': 'g', 'name': '重复', 'children': [{'id': 'g', 'name': '子组'}]}]}
        self.assertEqual(self.client.put('/project-groups', headers=self.headers, json=invalid).status_code, 400)
        self.assertEqual(self.client.get('/project-groups', headers=self.headers).json()['folders'], self.body['folders'])
        self.assertEqual(self.client.put('/project-groups', headers=self.headers, json={**self.body, 'placements': {self.project: 'missing'}}).status_code, 400)

    def test_limits_depth_and_size(self):
        with self.assertRaises(ValueError):
            validate_project_groups({'folders': [{'id': str(i), 'name': '组'} for i in range(301)]}, set())
        tree = []
        for index in range(11):
            tree = [{'id': str(index), 'name': '组', 'children': tree}]
        with self.assertRaises(ValueError):
            validate_project_groups({'folders': tree}, set())

    def test_sqlite_persistence_and_owner_reassignment(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'office.sqlite'
            store = SqliteStore(path)
            user = store.create_user('before@example.com', 'secret1')
            target = store.create_user('after@example.com', 'secret1')
            store.upsert_project_group_store(user['id'], self.body)
            store.close()
            reopened = SqliteStore(path)
            self.assertEqual(reopened.get_project_group_store(user['id'])['folders'], self.body['folders'])
            reopened.reassign_owner(user['id'], target['id'])
            reopened.close()
            again = SqliteStore(path)
            self.assertIsNone(again.get_project_group_store(user['id']))
            self.assertEqual(again.get_project_group_store(target['id'])['user_id'], target['id'])
            again.close()

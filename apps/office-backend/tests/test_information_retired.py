"""Local Office no longer exposes remote information as an asset or a bridge."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from store import MemoryStore
from server import create_app


class RetiredInformationTests(unittest.TestCase):
    def test_old_local_rows_are_hidden_and_no_local_routes_remain(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'OFFICE_FILE_ROOT': directory}):
            store = MemoryStore()
            with TestClient(create_app(store)) as client:
                account = client.post('/auth/register', json={'email': 'reader@example.com', 'password': 'secret1'}).json()
                headers = {'Authorization': 'Bearer ' + account['token']}
                owner = account['user']['id']
                project = account['user']['last_project_id']
                old = store.create_asset(owner, project, 'information', 'Old local news', {})
                for path in ('/api/information/groups', '/api/information/bot/config', '/weixin-bridge/health'):
                    self.assertEqual(client.get(path, headers=headers).status_code, 404)
                result = client.post(f'/projects/{project}/assets', headers=headers,
                                     json={'name': 'New news', 'kind': 'information'})
                self.assertEqual(result.status_code, 400)
                listed = client.get(f'/projects/{project}/assets', headers=headers).json()['assets']
                self.assertNotIn(old['id'], [row['id'] for row in listed])
                self.assertEqual(client.get('/assets/' + old['id'], headers=headers).status_code, 404)
                self.assertIn(old['id'], store._assets)
                self.assertFalse((Path(directory) / 'office.sqlite').exists())


if __name__ == '__main__':
    unittest.main()

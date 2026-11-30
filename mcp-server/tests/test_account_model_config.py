"""模型配置按登录账号分表保存，不写入账号行。"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ["FINANCE_STORE"] = "sqlite"
os.environ["FINANCE_SQLITE_PATH"] = "/tmp/youju-account-model-config.sqlite"
os.environ["ACCOUNT_JWT_SECRET"] = "account-test-secret-32chars"

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "account-service" / "repository"))
sys.path.insert(0, str(HERE / "account-service" / "service"))

import account_repository as repo  # noqa: E402
import account_service as service  # noqa: E402
from db.connection import get_connection  # noqa: E402


class AccountModelConfigTests(unittest.TestCase):
    def setUp(self):
        path = Path(os.environ["FINANCE_SQLITE_PATH"])
        if path.exists():
            path.unlink()
        repo.ensure_schema()
        repo.insert("alice", "alice@example.com", "hash")
        repo.insert("bob", "bob@example.com", "hash")

    def test_configs_stay_off_the_login_row_and_apart_by_account(self):
        service.save_model_config("alice", {
            "provider": "deepseek",
            "model": "deepseek-flash",
            "base_url": "https://api.deepseek.com",
            "api_key": "sk-alice-key-1234",
        })
        shown = service.public_model_config("alice")
        self.assertEqual(shown["key_last4"], "1234")
        self.assertNotIn("sk-alice-key-1234", str(shown))
        self.assertFalse(service.public_model_config("bob")["configured"])
        base, model, key = service.model_credentials("alice")
        self.assertEqual((base, model, key), ("https://api.deepseek.com", "deepseek-flash", "sk-alice-key-1234"))
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT model_config FROM accounts WHERE id = %s", ("alice",))
                self.assertIsNone(cur.fetchone()["model_config"])
                cur.execute("SELECT account_id FROM account_model_configs")
                self.assertEqual([row["account_id"] for row in cur.fetchall()], ["alice"])

    def test_legacy_column_moves_into_the_config_table(self):
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE accounts SET model_config = %s WHERE id = %s", ('{"model":"legacy"}', "bob"))
        repo.ensure_schema()
        self.assertEqual(repo.get_model_config("bob"), '{"model":"legacy"}')
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT model_config FROM accounts WHERE id = %s", ("bob",))
                self.assertIsNone(cur.fetchone()["model_config"])


if __name__ == "__main__":
    unittest.main()

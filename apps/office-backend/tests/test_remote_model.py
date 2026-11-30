"""在线时桌面模型调用读取远程账号配置。"""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from model_runtime import settings_for_user  # noqa: E402
from remote_auth import set_remote_token  # noqa: E402
from store import MemoryStore  # noqa: E402


class RemoteModelTests(unittest.TestCase):
    def tearDown(self):
        set_remote_token("")

    def test_logged_in_account_uses_remote_config(self):
        set_remote_token("remote-jwt")
        with patch.dict(os.environ, {"LLM_CONFIG_SET": "1"}, clear=False), patch(
            "model_runtime.fetch_model_credentials",
            return_value=(200, {
                "base_url": "https://api.deepseek.com",
                "model": "deepseek-flash",
                "api_key": "sk-remote",
            }),
        ):
            settings = settings_for_user(MemoryStore(), "local-user")
        self.assertEqual(settings.api_key, "sk-remote")
        self.assertEqual(settings.name, "deepseek-flash")
        self.assertEqual(settings.base_url, "https://api.deepseek.com")


if __name__ == "__main__":
    unittest.main()

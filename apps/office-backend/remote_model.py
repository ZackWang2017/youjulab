"""按当前登录账号向 mcp-server 读取模型凭据。密钥不经过页面。"""
from __future__ import annotations

import http.client
import json
from urllib.parse import urlparse

from config import mcp_remote_base


def fetch_model_credentials(token: str) -> tuple[int, dict]:
    token = (token or "").strip()
    if not token:
        return 401, {"error": "请先登录。"}
    url = mcp_remote_base().rstrip("/") + "/api/account/model-credentials"
    parsed = urlparse(url)
    path = parsed.path or "/"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    scheme = (parsed.scheme or "http").lower()
    host = parsed.hostname or "127.0.0.1"
    try:
        if scheme == "http":
            conn = http.client.HTTPConnection(host, parsed.port or 80, timeout=15)
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            status = int(resp.status)
            conn.close()
        elif scheme == "https":
            import httpx
            response = httpx.get(url, headers=headers, timeout=15)
            raw = response.content
            status = int(response.status_code)
        else:
            return 502, {"error": "远程服务地址无效。"}
    except OSError:
        return 502, {"error": "无法连接远程服务，暂时不能读取该账号的模型配置。"}
    except Exception:
        return 502, {"error": "无法连接远程服务，暂时不能读取该账号的模型配置。"}
    if not raw:
        return status, {}
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return 502, {"error": "远程模型配置响应无效。"}
    return status, payload if isinstance(payload, dict) else {}

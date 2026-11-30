#!/usr/bin/env python3
"""youjulab office-backend REST 调用封装（WorkBuddy Skill 用）。

用法：
  python3 youju_office.py ping
  python3 youju_office.py call spreadsheets/read '{"project_name":"p","table_name":"t","sheet_name":"Sheet1"}'
  python3 youju_office.py call documents/write --file payload.json

环境变量可覆盖下载时写入的默认值：
  YOUJU_OFFICE_BASE / YOUJU_OFFICE_TOKEN
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

DEFAULT_BASE = "__OFFICE_BASE_URL__"
DEFAULT_TOKEN = "__ACCESS_TOKEN__"


def base_url() -> str:
    return (os.environ.get("YOUJU_OFFICE_BASE") or DEFAULT_BASE).rstrip("/")


def token() -> str:
    return (os.environ.get("YOUJU_OFFICE_TOKEN") or DEFAULT_TOKEN).strip()


def request(method: str, path: str, body: dict | None = None) -> dict:
    url = f"{base_url()}{path}"
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token()}",
        "Accept": "application/json",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"HTTP {exc.code} {path}: {detail}") from None
    except urllib.error.URLError as exc:
        raise SystemExit(f"无法连接 {base_url()}: {exc}") from None


def cmd_ping(_: argparse.Namespace) -> None:
    health = request("GET", "/health")
    print(json.dumps({"base": base_url(), "health": health}, ensure_ascii=False, indent=2))


def cmd_call(args: argparse.Namespace) -> None:
    route = args.route.strip().lstrip("/")
    if not route.startswith("api/"):
        route = f"api/{route}"
    payload: dict | None
    if args.file:
        payload = json.loads(Path_read(args.file))
    elif args.json:
        payload = json.loads(args.json)
    else:
        payload = {}
    result = request("POST", f"/{route}", payload)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def Path_read(path: str) -> str:
    from pathlib import Path

    return Path(path).read_text(encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="youjulab office REST helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    ping = sub.add_parser("ping", help="检查 office-backend 是否可达")
    ping.set_defaults(func=cmd_ping)

    call = sub.add_parser("call", help="POST /api/<route>")
    call.add_argument("route", help="如 spreadsheets/read 或 api/documents/write")
    call.add_argument("json", nargs="?", help="JSON 请求体")
    call.add_argument("--file", help="从文件读 JSON 请求体")
    call.set_defaults(func=cmd_call)

    args = parser.parse_args()
    if "ACCESS_TOKEN" in token() or token() in {"", "__ACCESS_TOKEN__"}:
        print("警告：令牌仍是占位符，请使用设置页下载的 Skill 包。", file=sys.stderr)
    args.func(args)


if __name__ == "__main__":
    main()

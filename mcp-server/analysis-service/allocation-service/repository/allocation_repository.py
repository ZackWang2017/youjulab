"""配置方案持久化：Postgres（远程服务默认），首次访问自动建表。

表结构与前端契约一致：一行 = 一份方案的参数快照 + 结果快照。
owner_id 取 JWT sub，数据按用户私有隔离。
"""
from __future__ import annotations

import json
import threading
from datetime import date, datetime
from typing import Any

from db.connection import get_connection

_DDL = """
CREATE TABLE IF NOT EXISTS allocation_plans (
    id          BIGSERIAL PRIMARY KEY,
    owner_id    TEXT NOT NULL,
    name        VARCHAR(120) NOT NULL,
    params      TEXT NOT NULL DEFAULT '{}',
    result      TEXT NOT NULL DEFAULT '{}',
    window      VARCHAR(16) NOT NULL DEFAULT '3Y',
    data_as_of  DATE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_allocation_plans_owner
    ON allocation_plans (owner_id, updated_at DESC);
"""

_schema_lock = threading.Lock()
_schema_ready = False


def ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(_DDL)
        _schema_ready = True


def _json(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    try:
        data = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _plan(row: Any, *, full: bool) -> dict:
    data = dict(row)
    result = {
        "id": int(data["id"]),
        "name": data["name"],
        "window": data.get("window") or "3Y",
        "data_as_of": data["data_as_of"].isoformat() if isinstance(data.get("data_as_of"), date) else str(data.get("data_as_of") or ""),
        "created_at": data["created_at"].isoformat() if isinstance(data.get("created_at"), datetime) else str(data.get("created_at") or ""),
        "updated_at": data["updated_at"].isoformat() if isinstance(data.get("updated_at"), datetime) else str(data.get("updated_at") or ""),
    }
    if full:
        result["params"] = _json(data.get("params"))
        result["result"] = _json(data.get("result"))
    else:
        result["params"] = _json(data.get("params"))
    return result


def list_plans(owner_id: str) -> list[dict]:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name, params, window, data_as_of, created_at, updated_at "
                "FROM allocation_plans WHERE owner_id = %s ORDER BY updated_at DESC",
                (owner_id,),
            )
            return [_plan(row, full=False) for row in cur.fetchall()]


def get_plan(owner_id: str, plan_id: int) -> dict | None:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name, params, result, window, data_as_of, created_at, updated_at "
                "FROM allocation_plans WHERE owner_id = %s AND id = %s",
                (owner_id, plan_id),
            )
            row = cur.fetchone()
            return _plan(row, full=True) if row else None


def create_plan(owner_id: str, name: str, params: dict, result: dict, window: str, data_as_of: str) -> dict:
    ensure_schema()
    as_of = date.fromisoformat(data_as_of) if data_as_of else None
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO allocation_plans (owner_id, name, params, result, window, data_as_of) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (owner_id, name, json.dumps(params, ensure_ascii=False), json.dumps(result, ensure_ascii=False), window, as_of),
            )
            plan_id = int(cur.fetchone()["id"])
    return get_plan(owner_id, plan_id)  # type: ignore[return-value]


def update_plan(owner_id: str, plan_id: int, params: dict, result: dict, window: str, data_as_of: str) -> dict | None:
    ensure_schema()
    as_of = date.fromisoformat(data_as_of) if data_as_of else None
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE allocation_plans SET params = %s, result = %s, window = %s, data_as_of = %s, updated_at = NOW() "
                "WHERE owner_id = %s AND id = %s",
                (json.dumps(params, ensure_ascii=False), json.dumps(result, ensure_ascii=False), window, as_of, owner_id, plan_id),
            )
            if cur.rowcount == 0:
                return None
    return get_plan(owner_id, plan_id)


def delete_plan(owner_id: str, plan_id: int) -> bool:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM allocation_plans WHERE owner_id = %s AND id = %s", (owner_id, plan_id))
            return cur.rowcount > 0

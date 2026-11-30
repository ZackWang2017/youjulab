"""价投个股分析的持久化：分析记录和收藏夹。首次访问时自动建表。"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import date, datetime
from typing import Any

from db.connection import get_connection

DEFAULT_GROUP_NAME = "默认收藏夹"

_DDL = """
CREATE TABLE IF NOT EXISTS valuation_tang_groups (
    id         BIGSERIAL PRIMARY KEY,
    owner_id   TEXT NOT NULL,
    name       VARCHAR(80) NOT NULL,
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (owner_id, name)
);

CREATE TABLE IF NOT EXISTS valuation_tang_analyses (
    id                BIGSERIAL PRIMARY KEY,
    owner_id          TEXT NOT NULL,
    name              VARCHAR(120) NOT NULL,
    ticker_code       VARCHAR(32) NOT NULL,
    security_name     VARCHAR(128) NOT NULL DEFAULT '',
    market_code       VARCHAR(8) NOT NULL DEFAULT '',
    market_class      VARCHAR(8) NOT NULL DEFAULT '',
    currency          VARCHAR(8) NOT NULL DEFAULT '',
    status            VARCHAR(16) NOT NULL DEFAULT 'draft',
    summary           TEXT NOT NULL DEFAULT '{}',
    preliminary       TEXT NOT NULL DEFAULT '{}',
    ai                TEXT NOT NULL DEFAULT '{}',
    favorite_group_id BIGINT REFERENCES valuation_tang_groups(id) ON DELETE SET NULL,
    in_pool           BOOLEAN NOT NULL DEFAULT FALSE,
    analyzed_at       TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_valuation_tang_analyses_owner
    ON valuation_tang_analyses (owner_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS valuation_tang_dismissed_notes (
    owner_id    TEXT NOT NULL,
    analysis_id BIGINT NOT NULL REFERENCES valuation_tang_analyses(id) ON DELETE CASCADE,
    note_hash   VARCHAR(64) NOT NULL,
    PRIMARY KEY (owner_id, analysis_id, note_hash)
);
"""

_SUMMARY_COLUMNS = (
    "id, name, ticker_code, security_name, market_code, market_class, currency, status, summary, "
    "favorite_group_id, in_pool, analyzed_at, created_at, updated_at"
)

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


def _iso(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _json(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _analysis(row: Any, *, full: bool) -> dict:
    data = dict(row)
    result = {
        "id": int(data["id"]),
        "name": data["name"],
        "ticker_code": data["ticker_code"],
        "security_name": data["security_name"],
        "market_code": data["market_code"],
        "market_class": data["market_class"],
        "currency": data["currency"],
        "status": data["status"],
        "summary": _json(data["summary"]),
        "favorite_group_id": int(data["favorite_group_id"]) if data["favorite_group_id"] is not None else None,
        "favorited": data["favorite_group_id"] is not None,
        "in_pool": bool(data["in_pool"]),
        "analyzed_at": _iso(data["analyzed_at"]),
        "created_at": _iso(data["created_at"]),
        "updated_at": _iso(data["updated_at"]),
    }
    if full:
        result["preliminary"] = _json(data["preliminary"])
        result["ai"] = _json(data["ai"])
    return result


def _group(row: Any) -> dict:
    data = dict(row)
    return {"id": int(data["id"]), "name": data["name"], "is_default": bool(data["is_default"])}


# ---------------------------------------------------------------------------
# 收藏夹
# ---------------------------------------------------------------------------

def list_groups(owner_id: str) -> list[dict]:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name, is_default FROM valuation_tang_groups WHERE owner_id = %s ORDER BY is_default DESC, id",
                (owner_id,),
            )
            return [_group(row) for row in cur.fetchall()]


def default_group(owner_id: str) -> dict:
    """默认收藏夹；没有时创建。"""
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO valuation_tang_groups (owner_id, name, is_default)
                VALUES (%s, %s, TRUE)
                ON CONFLICT (owner_id, name) DO NOTHING
                """,
                (owner_id, DEFAULT_GROUP_NAME),
            )
            cur.execute(
                "SELECT id, name, is_default FROM valuation_tang_groups WHERE owner_id = %s AND name = %s",
                (owner_id, DEFAULT_GROUP_NAME),
            )
            return _group(cur.fetchone())


def get_group(owner_id: str, group_id: int) -> dict | None:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name, is_default FROM valuation_tang_groups WHERE owner_id = %s AND id = %s",
                (owner_id, group_id),
            )
            row = cur.fetchone()
    return _group(row) if row else None


# ---------------------------------------------------------------------------
# 分析记录
# ---------------------------------------------------------------------------

def list_analyses(owner_id: str, *, favorites_only: bool = False) -> list[dict]:
    ensure_schema()
    condition = " AND favorite_group_id IS NOT NULL" if favorites_only else ""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {_SUMMARY_COLUMNS}
                FROM valuation_tang_analyses
                WHERE owner_id = %s{condition}
                ORDER BY updated_at DESC, id DESC
                """,
                (owner_id,),
            )
            return [_analysis(row, full=False) for row in cur.fetchall()]


def get_analysis(owner_id: str, analysis_id: int) -> dict | None:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {_SUMMARY_COLUMNS}, preliminary, ai
                FROM valuation_tang_analyses
                WHERE owner_id = %s AND id = %s
                """,
                (owner_id, analysis_id),
            )
            row = cur.fetchone()
    return _analysis(row, full=True) if row else None


def create_analysis(
    owner_id: str,
    *,
    name: str,
    ticker_code: str,
    security_name: str,
    market_code: str,
    market_class: str,
) -> dict:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO valuation_tang_analyses
                    (owner_id, name, ticker_code, security_name, market_code, market_class)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (owner_id, name, ticker_code, security_name, market_code, market_class),
            )
            analysis_id = int(cur.fetchone()["id"])
    return get_analysis(owner_id, analysis_id)


def delete_analysis(owner_id: str, analysis_id: int) -> bool:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM valuation_tang_analyses WHERE owner_id = %s AND id = %s",
                (owner_id, analysis_id),
            )
            return cur.rowcount > 0


def save_preliminary(
    owner_id: str,
    analysis_id: int,
    *,
    preliminary: dict,
    summary: dict,
    currency: str,
) -> bool:
    """写入初步分析结果。指标变了，旧的 AI 解析不再对应，一并清空。"""
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE valuation_tang_analyses
                SET preliminary = %s, summary = %s, currency = %s, ai = '{}',
                    status = 'preliminary', analyzed_at = NOW(), updated_at = NOW()
                WHERE owner_id = %s AND id = %s
                """,
                (
                    json.dumps(preliminary, ensure_ascii=False),
                    json.dumps(summary, ensure_ascii=False),
                    currency,
                    owner_id,
                    analysis_id,
                ),
            )
            return cur.rowcount > 0


def save_ai(owner_id: str, analysis_id: int, ai: dict) -> bool:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE valuation_tang_analyses SET ai = %s, updated_at = NOW() WHERE owner_id = %s AND id = %s",
                (json.dumps(ai, ensure_ascii=False), owner_id, analysis_id),
            )
            return cur.rowcount > 0


def set_favorite(owner_id: str, analysis_id: int, group_id: int | None) -> bool:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE valuation_tang_analyses SET favorite_group_id = %s WHERE owner_id = %s AND id = %s",
                (group_id, owner_id, analysis_id),
            )
            return cur.rowcount > 0


def note_hash(note: str) -> str:
    return hashlib.sha256(str(note).strip().encode("utf-8")).hexdigest()


def is_note_dismissed(owner_id: str, analysis_id: int, note: str) -> bool:
    ensure_schema()
    digest = note_hash(note)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT 1 FROM valuation_tang_dismissed_notes
                WHERE owner_id = %s AND analysis_id = %s AND note_hash = %s
                """,
                (owner_id, analysis_id, digest),
            )
            return cur.fetchone() is not None


def dismiss_note(owner_id: str, analysis_id: int, note: str) -> None:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT preliminary FROM valuation_tang_analyses WHERE owner_id=%s AND id=%s", (owner_id, analysis_id))
            row = cur.fetchone()
            raw = row["preliminary"] if row else None
            preliminary = json.loads(raw) if raw else {}
            if preliminary.get("data_note") == note:
                preliminary["data_note"] = ""
                # Compare the original JSON so closing a stale prompt cannot overwrite a newer analysis.
                cur.execute("UPDATE valuation_tang_analyses SET preliminary=%s WHERE owner_id=%s AND id=%s AND preliminary=%s",
                            (json.dumps(preliminary, ensure_ascii=False), owner_id, analysis_id, raw))
            cur.execute(
                """
                INSERT INTO valuation_tang_dismissed_notes (owner_id, analysis_id, note_hash)
                SELECT owner_id, id, %s FROM valuation_tang_analyses
                WHERE owner_id = %s AND id = %s
                ON CONFLICT (owner_id, analysis_id, note_hash) DO NOTHING
                """,
                (note_hash(note), owner_id, analysis_id),
            )


def set_in_pool(owner_id: str, analysis_id: int, in_pool: bool) -> bool:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE valuation_tang_analyses SET in_pool = %s WHERE owner_id = %s AND id = %s",
                (in_pool, owner_id, analysis_id),
            )
            return cur.rowcount > 0

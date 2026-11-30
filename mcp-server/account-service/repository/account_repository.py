"""账号表。身份只存在远程 Postgres，不进本地文档库。"""
from __future__ import annotations

from db.connection import get_connection
from db.config import store_mode

_DDL = """
CREATE TABLE IF NOT EXISTS accounts (
    id            TEXT PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    os_username   TEXT,
    model_config  TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

# 模型配置单独成表，不放进登录账号行。一行对应一个登录账号。
_CONFIG_DDL = """
CREATE TABLE IF NOT EXISTS account_model_configs (
    account_id TEXT PRIMARY KEY,
    config     TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


def ensure_schema() -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(_DDL)
            if store_mode() == "sqlite":
                cur.execute("PRAGMA table_info(accounts)")
                columns = {row[1] for row in cur.fetchall()}
                if "os_username" not in columns:
                    cur.execute("ALTER TABLE accounts ADD COLUMN os_username TEXT")
                if "model_config" not in columns:
                    cur.execute("ALTER TABLE accounts ADD COLUMN model_config TEXT")
            else:
                cur.execute("ALTER TABLE accounts ADD COLUMN IF NOT EXISTS model_config TEXT")
            cur.execute(_CONFIG_DDL)
            cur.execute(
                """
                INSERT INTO account_model_configs (account_id, config)
                SELECT id, model_config FROM accounts
                WHERE model_config IS NOT NULL AND TRIM(model_config) <> ''
                ON CONFLICT (account_id) DO NOTHING
                """
            )
            cur.execute("UPDATE accounts SET model_config = NULL WHERE model_config IS NOT NULL")


def get_by_email(email: str) -> dict | None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, email, password_hash FROM accounts WHERE email = %s", (email,))
            row = cur.fetchone()
    return dict(row) if row else None


def get_by_id(account_id: str) -> dict | None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, email, password_hash FROM accounts WHERE id = %s", (account_id,))
            row = cur.fetchone()
    return dict(row) if row else None


def insert(account_id: str, email: str, password_hash: str) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO accounts (id, email, password_hash)
                VALUES (%s, %s, %s)
                RETURNING id, email, password_hash
                """,
                (account_id, email, password_hash),
            )
            row = cur.fetchone()
    return dict(row)


def get_model_config(account_id: str) -> str | None:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT config FROM account_model_configs WHERE account_id = %s", (account_id,))
            row = cur.fetchone()
    if not row or row["config"] is None:
        return None
    return str(row["config"])


def set_model_config(account_id: str, raw: str | None) -> None:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            if raw is None:
                cur.execute("DELETE FROM account_model_configs WHERE account_id = %s", (account_id,))
                return
            cur.execute(
                """
                INSERT INTO account_model_configs (account_id, config, updated_at)
                VALUES (%s, %s, NOW())
                ON CONFLICT (account_id) DO UPDATE
                SET config = EXCLUDED.config, updated_at = NOW()
                """,
                (account_id, raw),
            )


def update_password(account_id: str, password_hash: str) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE accounts SET password_hash = %s WHERE id = %s", (password_hash, account_id))

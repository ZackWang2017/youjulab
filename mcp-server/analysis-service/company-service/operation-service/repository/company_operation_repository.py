"""User-owned operating analyses and immutable forecast snapshots in PostgreSQL."""
import json
import threading
import hashlib

from db.connection import get_connection

_ready = False
_lock = threading.Lock()
DDL = """
CREATE TABLE IF NOT EXISTS company_operation_analyses (
 id BIGSERIAL PRIMARY KEY, owner_id TEXT NOT NULL, name VARCHAR(120) NOT NULL,
 ticker_code VARCHAR(32) NOT NULL, security_name VARCHAR(128) NOT NULL,
 years INTEGER NOT NULL, quarters BOOLEAN NOT NULL DEFAULT FALSE,
 favorited BOOLEAN NOT NULL DEFAULT FALSE, revision INTEGER NOT NULL DEFAULT 0,
 snapshot TEXT NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_company_operation_owner ON company_operation_analyses(owner_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS company_operation_forecasts (
 id BIGSERIAL PRIMARY KEY, analysis_id BIGINT NOT NULL REFERENCES company_operation_analyses(id) ON DELETE CASCADE,
 owner_id TEXT NOT NULL, snapshot TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_company_operation_forecast ON company_operation_forecasts(owner_id, analysis_id, id DESC);
CREATE TABLE IF NOT EXISTS company_operation_dismissed_notes (
 owner_id TEXT NOT NULL, analysis_id BIGINT NOT NULL REFERENCES company_operation_analyses(id) ON DELETE CASCADE,
 note_hash VARCHAR(64) NOT NULL, PRIMARY KEY(owner_id, analysis_id, note_hash)
);
CREATE TABLE IF NOT EXISTS company_operation_comparisons (
 owner_id TEXT NOT NULL, analysis_id BIGINT NOT NULL REFERENCES company_operation_analyses(id) ON DELETE CASCADE,
 forecast_id BIGINT NOT NULL, revision INTEGER NOT NULL, snapshot TEXT NOT NULL,
 PRIMARY KEY(owner_id, analysis_id, forecast_id)
);
CREATE TABLE IF NOT EXISTS company_operation_report_profiles (
 owner_id TEXT NOT NULL, ticker_code VARCHAR(32) NOT NULL,
 revision INTEGER NOT NULL DEFAULT 0, snapshot TEXT NOT NULL DEFAULT '{"items":[]}',
 PRIMARY KEY(owner_id, ticker_code)
);
"""


def ensure_schema():
    global _ready
    if _ready:
        return
    with _lock:
        if not _ready:
            with get_connection() as conn, conn.cursor() as cur:
                cur.execute(DDL)
            _ready = True


def _row(row):
    data = dict(row)
    for key in ("created_at", "updated_at"):
        if data.get(key) is not None:
            data[key] = data[key].isoformat() if hasattr(data[key], "isoformat") else str(data[key])
    if "snapshot" in data:
        data["snapshot"] = json.loads(data["snapshot"] or "{}")
    data.pop("owner_id", None)
    return data


def list_analyses(owner):
    ensure_schema()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id,name,ticker_code,security_name,years,quarters,favorited,revision,created_at,updated_at FROM company_operation_analyses WHERE owner_id=%s ORDER BY updated_at DESC,id DESC", (owner,))
        return [_row(row) for row in cur.fetchall()]


def get_analysis(owner, aid):
    ensure_schema()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM company_operation_analyses WHERE owner_id=%s AND id=%s", (owner, aid))
        row = cur.fetchone()
        if row is None:
            return None
        result = _row(row)
        cur.execute("SELECT id,snapshot,created_at FROM company_operation_forecasts WHERE owner_id=%s AND analysis_id=%s ORDER BY id DESC", (owner, aid))
        result["forecasts"] = [_row(item) for item in cur.fetchall()]
        cur.execute("SELECT revision,snapshot FROM company_operation_report_profiles WHERE owner_id=%s AND ticker_code=%s", (owner, result["ticker_code"]))
        profile = cur.fetchone()
        result["report_profile"] = _row(profile) if profile else {"revision": 0, "snapshot": {"items": []}}
        return result


def create(owner, name, ticker, security_name, years, quarters):
    ensure_schema()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO company_operation_analyses(owner_id,name,ticker_code,security_name,years,quarters) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id", (owner, name, ticker, security_name, years, quarters))
        return int(cur.fetchone()["id"])


def save_snapshot(owner, aid, snapshot, revision):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE company_operation_analyses SET snapshot=%s,revision=revision+1,updated_at=NOW() WHERE owner_id=%s AND id=%s AND revision=%s", (json.dumps(snapshot, ensure_ascii=False, allow_nan=False), owner, aid, revision))
        return cur.rowcount > 0


def add_forecast(owner, aid, snapshot, revision):
    # Lock against a data refresh, so a stale preview cannot overwrite newly reported data.
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE company_operation_analyses SET revision=revision+1,updated_at=NOW() WHERE owner_id=%s AND id=%s AND revision=%s", (owner, aid, revision))
        if not cur.rowcount:
            return False
        cur.execute("INSERT INTO company_operation_forecasts(owner_id,analysis_id,snapshot) VALUES(%s,%s,%s)", (owner, aid, json.dumps(snapshot, ensure_ascii=False, allow_nan=False)))
        return True


def favorite(owner, aid, enabled):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE company_operation_analyses SET favorited=%s WHERE owner_id=%s AND id=%s", (enabled, owner, aid))
        return cur.rowcount > 0


def delete(owner, aid):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM company_operation_analyses WHERE owner_id=%s AND id=%s", (owner, aid))
        return cur.rowcount > 0


def note_hash(note):
    return hashlib.sha256(str(note).strip().encode("utf-8")).hexdigest()


def dismissed_notes(owner, aid):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT note_hash FROM company_operation_dismissed_notes WHERE owner_id=%s AND analysis_id=%s", (owner, aid))
        return {row["note_hash"] for row in cur.fetchall()}


def dismiss_notes(owner, aid, notes):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT snapshot FROM company_operation_analyses WHERE owner_id=%s AND id=%s", (owner, aid))
        row = cur.fetchone()
        if row:
            raw = row["snapshot"]
            snapshot = json.loads(raw)
            snapshot["notes"] = [note for note in snapshot.get("notes", []) if note not in notes]
            cur.execute("UPDATE company_operation_analyses SET snapshot=%s WHERE owner_id=%s AND id=%s AND snapshot=%s",
                        (json.dumps(snapshot, ensure_ascii=False), owner, aid, raw))
        for note in notes:
            cur.execute("""INSERT INTO company_operation_dismissed_notes(owner_id,analysis_id,note_hash)
                SELECT owner_id,id,%s FROM company_operation_analyses WHERE owner_id=%s AND id=%s
                ON CONFLICT(owner_id,analysis_id,note_hash) DO NOTHING""", (note_hash(note), owner, aid))


def get_comparisons(owner, aid, revision):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT forecast_id,snapshot FROM company_operation_comparisons WHERE owner_id=%s AND analysis_id=%s AND revision=%s", (owner, aid, revision))
        return {int(row["forecast_id"]): json.loads(row["snapshot"]) for row in cur.fetchall()}


def save_comparisons(owner, aid, revision, projections):
    with get_connection() as conn, conn.cursor() as cur:
        for fid, projection in projections.items():
            cur.execute("""INSERT INTO company_operation_comparisons(owner_id,analysis_id,forecast_id,revision,snapshot)
                SELECT owner_id,id,%s,revision,%s FROM company_operation_analyses WHERE owner_id=%s AND id=%s AND revision=%s
                ON CONFLICT(owner_id,analysis_id,forecast_id) DO UPDATE SET revision=excluded.revision,snapshot=excluded.snapshot""",
                (fid, json.dumps(projection, ensure_ascii=False, allow_nan=False), owner, aid, revision))


def save_report_profile(owner, ticker, profile, expected_revision):
    """CAS on the company profile also invalidates stale previews of every affected analysis."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO company_operation_report_profiles(owner_id,ticker_code)
            VALUES(%s,%s) ON CONFLICT(owner_id,ticker_code) DO NOTHING""", (owner, ticker))
        cur.execute("""UPDATE company_operation_report_profiles SET snapshot=%s,revision=revision+1
            WHERE owner_id=%s AND ticker_code=%s AND revision=%s""",
            (json.dumps(profile, ensure_ascii=False, allow_nan=False), owner, ticker, expected_revision))
        if not cur.rowcount:
            return False
        cur.execute("""UPDATE company_operation_analyses SET revision=revision+1,updated_at=NOW()
            WHERE owner_id=%s AND ticker_code=%s""", (owner, ticker))
        return True

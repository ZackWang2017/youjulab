"""标准报表项目（A 股 / H 股 / 美股）和源科目映射。

标准项目的种子在同目录 standard_items.json：
- A 股取东方财富 F10 通用报表的列，金融类公司特有科目补自新浪财经财报接口；
- H 股、美股取东方财富 F10 的标准科目（STD_ITEM_CODE），按「报表 + 名称」合并各公司类型的模板。

每个项目有唯一编号：市场字母（A / H / U）+ 报表序号（1 资产负债表、2 利润表、3 现金流量表）+ 四位序号。
编号只增不改；新增科目追加在各报表末尾。

财报入库时按证券市场自动选择对应的项目表，把源科目映射到标准项目，
在 financial_statements 中保存项目编号并冗余标准名称。金额单位统一为元，币种记录下载到的金额币种（港股是折算后的人民币）。
"""
from __future__ import annotations

import json
import re
import sys
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from db.config import store_mode  # noqa: E402
from db.connection import get_connection  # noqa: E402

SEED_PATH = Path(__file__).with_name("standard_items.json")
MARKET_CLASSES = ("A", "H", "US")
MARKET_CLASS_LABELS = {"A": "A股", "H": "H股", "US": "美股"}
MARKET_CLASS_BY_CODE = {"SH": "A", "SZ": "A", "BJ": "A", "HK": "H", "US": "US"}
ITEM_CATEGORIES = ("资产负债表", "利润表", "现金流量表")
# A 股以人民币列报；港股取的是东方财富折算成人民币的报表。美股币种随数据下载。
DEFAULT_CURRENCY = {"A": "CNY", "H": "CNY"}

MATCH_CODE = "code"    # 源数据自带的科目编码或字段名
MATCH_EXACT = "exact"  # 源科目名原文
MATCH_NAME = "name"    # 归一化后的源科目名

_DDL = """
CREATE TABLE IF NOT EXISTS financial_standard_items (
    item_code     VARCHAR(16) PRIMARY KEY,
    market_class  VARCHAR(8) NOT NULL,
    item_category VARCHAR(16) NOT NULL,
    standard_name VARCHAR(256) NOT NULL,
    sort_order    INTEGER NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_financial_standard_items_market
    ON financial_standard_items (market_class, item_category, sort_order);

CREATE TABLE IF NOT EXISTS financial_standard_item_mappings (
    id            BIGSERIAL PRIMARY KEY,
    market_class  VARCHAR(8) NOT NULL,
    item_category VARCHAR(16) NOT NULL,
    match_kind    VARCHAR(8) NOT NULL,
    source_key    VARCHAR(256) NOT NULL,
    item_code     VARCHAR(16) NOT NULL REFERENCES financial_standard_items(item_code),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (market_class, item_category, match_kind, source_key)
);
"""

_SUFFIX = re.compile(r"[（(][A-Za-z0-9_]+[）)]$")
_PREFIX = re.compile(r"^(?:加|减|其中)[:：]|^[（(][一二三四五六七八九十]+[）)]|^[一二三四五六七八九十]+、")
_PUNCT = re.compile(r"[（）()：:、，,/／\-－—·.。]")

_schema_lock = threading.Lock()
_schema_ready = False
_index_lock = threading.Lock()
_db_index: dict[tuple[str, str], dict[str, dict[str, str]]] | None = None
_db_names: dict[str, str] = {}


def market_class(market_code: str | None) -> str | None:
    """SH / SZ / BJ → A，HK → H，US → US；其它市场没有标准项目表。"""
    return MARKET_CLASS_BY_CODE.get(str(market_code or "").strip().upper())


def market_class_of_ticker(ticker_code: str | None) -> str | None:
    text = str(ticker_code or "").strip().upper()
    if "." not in text:
        return None
    return market_class(text.rsplit(".", 1)[1])


def normalize_item_name(name: str | None) -> str:
    """去掉入库时为区分重名加的字段后缀、「加:/减:/其中:」前缀和标点，统一几种常见的同义写法。"""
    text = _SUFFIX.sub("", str(name or "").strip())
    text = re.sub(r"\s+", "", text)
    previous = None
    while previous != text:
        previous = text
        text = _PREFIX.sub("", text)
    text = text.replace("所有者", "股东").replace("帐", "账")
    text = _PUNCT.sub("", text)
    return text.replace("的", "").replace("所", "")


@lru_cache(maxsize=1)
def load_seed() -> tuple[dict[str, Any], ...]:
    data = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    return tuple(data["items"])


@lru_cache(maxsize=1)
def _seed_names() -> dict[str, str]:
    return {item["code"]: item["name"] for item in load_seed()}


def _seed_mappings() -> list[tuple[str, str, str, str, str]]:
    """(market_class, item_category, match_kind, source_key, item_code)，同键先出现者优先。"""
    seen: set[tuple[str, str, str, str]] = set()
    rows: list[tuple[str, str, str, str, str]] = []

    def add(item: dict[str, Any], kind: str, key: str) -> None:
        key = str(key or "").strip()
        if not key:
            return
        ident = (item["market"], item["category"], kind, key)
        if ident in seen:
            return
        seen.add(ident)
        rows.append((*ident, item["code"]))

    # 标准名称先于别名登记：别名和另一个项目的标准名称相同时，以标准名称为准。
    items = load_seed()
    for item in items:
        for key in item.get("keys") or []:
            add(item, MATCH_CODE, key)
    for item in items:
        add(item, MATCH_EXACT, item["name"])
    for item in items:
        for alias in item.get("aliases") or []:
            add(item, MATCH_EXACT, alias)
    for item in items:
        add(item, MATCH_NAME, normalize_item_name(item["name"]))
    for item in items:
        for alias in item.get("aliases") or []:
            add(item, MATCH_NAME, normalize_item_name(alias))
    return rows


def _build_index(rows: list[tuple[str, str, str, str, str]]) -> dict[tuple[str, str], dict[str, dict[str, str]]]:
    index: dict[tuple[str, str], dict[str, dict[str, str]]] = {}
    for market, category, kind, key, code in rows:
        bucket = index.setdefault((market, category), {MATCH_CODE: {}, MATCH_EXACT: {}, MATCH_NAME: {}})
        bucket.setdefault(kind, {}).setdefault(key, code)
    return index


@lru_cache(maxsize=1)
def seed_index() -> dict[tuple[str, str], dict[str, dict[str, str]]]:
    return _build_index(_seed_mappings())


def resolve_standard_item(
    market_code: str | None,
    item_category: str | None,
    source_item_name: str | None,
    source_item_code: str | None = None,
    *,
    index: dict[tuple[str, str], dict[str, dict[str, str]]] | None = None,
    names: dict[str, str] | None = None,
) -> tuple[str, str] | None:
    """返回 (项目编号, 标准名称)。市场由 market_code 自动识别；没有对应标准项目时返回 None。"""
    klass = market_class(market_code) or (market_code if market_code in MARKET_CLASSES else None)
    if klass is None:
        return None
    bucket = (index if index is not None else seed_index()).get((klass, str(item_category or "").strip()))
    if not bucket:
        return None
    code = None
    if source_item_code:
        code = bucket[MATCH_CODE].get(str(source_item_code).strip())
    if code is None and source_item_name:
        text = str(source_item_name).strip()
        code = bucket[MATCH_EXACT].get(text) or bucket[MATCH_NAME].get(normalize_item_name(text))
    if code is None:
        return None
    name = (names or _seed_names()).get(code)
    return (code, name) if name else None


# ---------------------------------------------------------------------------
# 数据库：建表、给 financial_statements 加列、写入种子、回填历史数据
# ---------------------------------------------------------------------------

def _is_sqlite() -> bool:
    return store_mode() == "sqlite"


def _add_column(cur: Any, table: str, column: str, definition: str) -> None:
    if _is_sqlite():
        cur.execute(f"PRAGMA table_info({table})")
        if any(row["name"] == column for row in cur.fetchall()):
            return
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        return
    cur.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition}")


def _base_ddl() -> tuple[str, ...]:
    if _is_sqlite():
        from db.sqlite_schema import ALL_DDL
    else:
        from db.schema import ALL_DDL
    return tuple(ALL_DDL)


def _seed_database(cur: Any) -> None:
    """只补库里还没有的项目和映射；已有的行（包括人工改过的）不动。"""
    cur.execute("SELECT item_code FROM financial_standard_items")
    known_items = {row["item_code"] for row in cur.fetchall()}
    new_items = [
        (item["code"], item["market"], item["category"], item["name"], order)
        for order, item in enumerate(load_seed(), 1)
        if item["code"] not in known_items
    ]
    if new_items:
        cur.executemany(
            """
            INSERT INTO financial_standard_items (item_code, market_class, item_category, standard_name, sort_order)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (item_code) DO NOTHING
            """,
            new_items,
        )
    cur.execute("SELECT market_class, item_category, match_kind, source_key FROM financial_standard_item_mappings")
    known_mappings = {
        (row["market_class"], row["item_category"], row["match_kind"], row["source_key"])
        for row in cur.fetchall()
    }
    new_mappings = [row for row in _seed_mappings() if row[:4] not in known_mappings]
    if new_mappings:
        cur.executemany(
            """
            INSERT INTO financial_standard_item_mappings (market_class, item_category, match_kind, source_key, item_code)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (market_class, item_category, match_kind, source_key) DO NOTHING
            """,
            new_mappings,
        )


def ensure_schema() -> None:
    """建标准项目表，给财报表加「项目编号」「币种」两列，并回填已有数据。只做新增，不删改旧列。"""
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        with get_connection() as conn:
            with conn.cursor() as cur:
                for ddl in _base_ddl():
                    cur.execute(ddl)
                cur.execute(_DDL)
                _add_column(cur, "financial_statements", "standard_item_code", "VARCHAR(16)")
                _add_column(cur, "financial_statements", "currency", "VARCHAR(8)")
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS idx_financial_statements_item_code "
                    "ON financial_statements (ticker_code, standard_item_code)"
                )
                _seed_database(cur)
        _schema_ready = True
    backfill_statement_items()


def _load_db_index() -> tuple[dict[tuple[str, str], dict[str, dict[str, str]]], dict[str, str]]:
    """库里的映射可以人工增补；同键时以库为准，库里没有的沿用种子。"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT item_code, standard_name FROM financial_standard_items")
            names = {row["item_code"]: row["standard_name"] for row in cur.fetchall()}
            cur.execute(
                "SELECT market_class, item_category, match_kind, source_key, item_code "
                "FROM financial_standard_item_mappings ORDER BY id"
            )
            rows = [
                (row["market_class"], row["item_category"], row["match_kind"], row["source_key"], row["item_code"])
                for row in cur.fetchall()
            ]
    return _build_index(rows + _seed_mappings()), {**_seed_names(), **names}


def reset_cache() -> None:
    """清空进程内缓存。测试用。"""
    global _db_index, _schema_ready
    with _index_lock:
        _db_index = None
    _schema_ready = False


def resolve_for_storage(
    market_code: str | None,
    item_category: str | None,
    source_item_name: str | None,
    source_item_code: str | None = None,
) -> tuple[str, str] | None:
    """入库和回填用：按库里的映射解析。"""
    global _db_index, _db_names
    if _db_index is None:
        with _index_lock:
            if _db_index is None:
                _db_index, _db_names = _load_db_index()
    return resolve_standard_item(
        market_code, item_category, source_item_name, source_item_code,
        index=_db_index, names=_db_names,
    )


def backfill_statement_items(ticker_code: str | None = None) -> dict[str, int]:
    """给还没有项目编号的历史财报补上编号和标准名称；A 股、港股补上币种 CNY。可重复执行。"""
    ensure_schema()
    params: list[Any] = []
    ticker_filter = ""
    if ticker_code:
        ticker_filter = " AND ticker_code = %s"
        params.append(ticker_code)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT DISTINCT market_code, item_category, source_item_name
                FROM financial_statements
                WHERE standard_item_code IS NULL{ticker_filter}
                """,
                params,
            )
            pending = [dict(row) for row in cur.fetchall()]
            updates = []
            for row in pending:
                found = resolve_for_storage(row["market_code"], row["item_category"], row["source_item_name"])
                if found:
                    updates.append((found[0], found[1], row["market_code"], row["item_category"], row["source_item_name"], *params))
            if updates:
                cur.executemany(
                    f"""
                    UPDATE financial_statements
                    SET standard_item_code = %s, standard_item_name = %s
                    WHERE market_code = %s::market_code_enum
                      AND item_category = %s::item_category_enum
                      AND source_item_name = %s
                      AND standard_item_code IS NULL{ticker_filter}
                    """,
                    updates,
                )
            cur.execute(
                f"""
                UPDATE financial_statements
                SET currency = 'CNY'
                WHERE currency IS NULL
                  AND market_code IN (
                      'SH'::market_code_enum, 'SZ'::market_code_enum, 'BJ'::market_code_enum, 'HK'::market_code_enum
                  ){ticker_filter}
                """,
                params,
            )
    return {"pending": len(pending), "mapped": len(updates)}


def statement_currency_missing(ticker_code: str) -> bool:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 AS ok FROM financial_statements WHERE ticker_code = %s AND currency IS NULL LIMIT 1",
                (ticker_code,),
            )
            return cur.fetchone() is not None


def set_statement_currency(ticker_code: str, currency: str) -> None:
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE financial_statements SET currency = %s WHERE ticker_code = %s AND currency IS NULL",
                (currency, ticker_code),
            )


def statement_currency(ticker_code: str) -> str | None:
    """该证券最新一期财报的币种。"""
    ensure_schema()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT currency FROM financial_statements
                WHERE ticker_code = %s AND currency IS NOT NULL
                ORDER BY fiscal_year DESC LIMIT 1
                """,
                (ticker_code,),
            )
            row = cur.fetchone()
    return str(row["currency"]) if row else None


def list_standard_items(market: str | None = None, item_category: str | None = None) -> list[dict[str, Any]]:
    ensure_schema()
    conditions: list[str] = []
    params: list[Any] = []
    if market:
        conditions.append("market_class = %s")
        params.append(market)
    if item_category:
        conditions.append("item_category = %s")
        params.append(item_category)
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT item_code, market_class, item_category, standard_name
                FROM financial_standard_items{where}
                ORDER BY sort_order, item_code
                """,
                params,
            )
            return [dict(row) for row in cur.fetchall()]

"""标准报表项目：种子完整性、源科目映射、入库时写编号和币种、历史数据回填。SQLite，不访问外网。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "financial-data-service" / "repository"))
sys.path.insert(0, str(HERE / "financial-data-service" / "service"))

import a_share_statement_repository as a_share  # noqa: E402
import eastmoney_repository as em  # noqa: E402
import standard_item_repository as standard  # noqa: E402
import statement_ensure  # noqa: E402
import statement_service  # noqa: E402
import us_statement_repository as us  # noqa: E402
from db.connection import get_connection  # noqa: E402


class SeedTests(unittest.TestCase):
    def test_codes_are_unique_and_follow_scheme(self):
        items = standard.load_seed()
        codes = [item["code"] for item in items]
        self.assertEqual(len(codes), len(set(codes)))
        prefix = {"A": "A", "H": "H", "US": "U"}
        digit = {"资产负债表": "1", "利润表": "2", "现金流量表": "3"}
        for item in items:
            self.assertIn(item["market"], standard.MARKET_CLASSES)
            self.assertEqual(item["code"][:2], prefix[item["market"]] + digit[item["category"]])
            self.assertEqual(len(item["code"]), 6)
            self.assertTrue(item["name"])

    def test_every_market_has_three_statements(self):
        seen = {(item["market"], item["category"]) for item in standard.load_seed()}
        for market in standard.MARKET_CLASSES:
            for category in standard.ITEM_CATEGORIES:
                self.assertIn((market, category), seen)

    def test_names_are_unique_within_market_statement(self):
        seen: set[tuple[str, str, str]] = set()
        for item in standard.load_seed():
            key = (item["market"], item["category"], item["name"])
            self.assertNotIn(key, seen)
            seen.add(key)


class ResolveTests(unittest.TestCase):
    def test_market_is_recognized_from_code(self):
        self.assertEqual(standard.market_class("SH"), "A")
        self.assertEqual(standard.market_class("bj"), "A")
        self.assertEqual(standard.market_class("HK"), "H")
        self.assertEqual(standard.market_class("US"), "US")
        self.assertIsNone(standard.market_class("其他"))
        self.assertEqual(standard.market_class_of_ticker("00700.HK"), "H")
        self.assertEqual(standard.market_class_of_ticker("AAPL.US"), "US")

    def test_a_share_by_field_and_by_name(self):
        by_field = standard.resolve_standard_item("SH", "资产负债表", "随便什么名字", "MONETARYFUNDS")
        self.assertEqual(by_field[1], "货币资金")
        self.assertTrue(by_field[0].startswith("A1"))
        self.assertEqual(standard.resolve_standard_item("SZ", "资产负债表", "货币资金"), by_field)

    def test_normalized_name_tolerates_prefix_and_suffix(self):
        base = standard.resolve_standard_item("SH", "利润表", "营业成本")
        self.assertEqual(standard.resolve_standard_item("SH", "利润表", "减:营业成本"), base)
        profit = standard.resolve_standard_item("SH", "利润表", "归属于母公司股东的净利润")
        self.assertEqual(standard.resolve_standard_item("SH", "利润表", "归属于母公司所有者的净利润"), profit)

    def test_same_field_in_two_statements_maps_per_statement(self):
        income = standard.resolve_standard_item("SH", "利润表", None, "NETPROFIT")
        cash = standard.resolve_standard_item("SH", "现金流量表", None, "NETPROFIT")
        self.assertTrue(income[0].startswith("A2"))
        self.assertTrue(cash[0].startswith("A3"))

    def test_hk_and_us_use_their_own_tables(self):
        hk = standard.resolve_standard_item("HK", "资产负债表", "总资产")
        us_item = standard.resolve_standard_item("US", "资产负债表", "总资产")
        self.assertTrue(hk[0].startswith("H1"))
        self.assertTrue(us_item[0].startswith("U1"))
        self.assertIsNone(standard.resolve_standard_item("HK", "资产负债表", "资产总计啊"))
        self.assertIsNone(standard.resolve_standard_item("其他", "资产负债表", "总资产"))


class UsParseTests(unittest.TestCase):
    def row(self, **extra):
        base = {
            "ITEM_NAME": "营业收入", "STD_ITEM_CODE": "004001999", "AMOUNT": "416161000000",
            "REPORT_DATE": "2025-09-27 00:00:00", "REPORT": "2025/FY", "DATE_TYPE_CODE": "001",
            "CURRENCY_ABBR": "USD",
        }
        return {**base, **extra}

    def test_annual_row_uses_fiscal_year_and_currency(self):
        record = us.us_row_to_record(self.row(), ticker_code="AAPL.US", item_category="利润表")
        self.assertEqual((record.fiscal_year, record.report_period), (2025, "年报"))
        self.assertEqual(record.market_code, "US")
        self.assertEqual(record.currency, "USD")
        self.assertEqual(record.standard_value, Decimal("416161000000"))
        self.assertEqual(record.source_unit, "元")

    def test_fiscal_year_follows_report_label_not_calendar_year(self):
        record = us.us_row_to_record(
            self.row(REPORT_DATE="2025-12-27 00:00:00", REPORT="2026/Q1", DATE_TYPE_CODE="003"),
            ticker_code="AAPL.US", item_category="利润表",
        )
        self.assertEqual((record.fiscal_year, record.report_period), (2026, "1季报"))

    def test_single_quarter_rows_are_skipped(self):
        for code in ("006", "007", "008"):
            self.assertIsNone(
                us.us_row_to_record(self.row(DATE_TYPE_CODE=code), ticker_code="AAPL.US", item_category="利润表")
            )

    def test_ticker_normalization(self):
        self.assertEqual(us.normalize_us_ticker("aapl"), ("AAPL.US", "AAPL"))
        self.assertEqual(us.normalize_us_ticker("BABA.US"), ("BABA.US", "BABA"))
        self.assertEqual(us.normalize_us_ticker("brk.b.us"), ("BRK.B.US", "BRK_B"))
        self.assertEqual(us.US_PERIOD_FILTER, '(DATE_TYPE_CODE in ("001","002","003","004"))')

    def test_duplicate_names_keep_one_row_per_code(self):
        first = us.us_row_to_record(self.row(), ticker_code="AAPL.US", item_category="利润表")
        same = us.us_row_to_record(self.row(), ticker_code="AAPL.US", item_category="利润表")
        other = us.us_row_to_record(self.row(STD_ITEM_CODE="001001999"), ticker_code="AAPL.US", item_category="利润表")
        names = [item.source_item_name for item in us.dedupe_records([first, same, other])]
        self.assertEqual(names, ["营业收入", "营业收入（001001999）"])


class StorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch.dict(
            os.environ,
            {"FINANCE_STORE": "sqlite", "FINANCE_SQLITE_PATH": str(Path(self.temp.name) / "finresearch.sqlite")},
            clear=False,
        )
        self.patch.start()
        standard.reset_cache()
        standard.ensure_schema()
        with get_connection() as conn:
            with conn.cursor() as cur:
                for ticker, name in (("600519.SH", "贵州茅台"), ("00700.HK", "腾讯控股")):
                    cur.execute(
                        "INSERT INTO securities (ticker_code, name, security_type) VALUES (%s, %s, '股票')",
                        (ticker, name),
                    )

    def tearDown(self) -> None:
        standard.reset_cache()
        self.patch.stop()
        self.temp.cleanup()

    def test_catalog_is_seeded_once(self):
        items = standard.list_standard_items()
        self.assertEqual(len(items), len(standard.load_seed()))
        standard.reset_cache()
        standard.ensure_schema()
        self.assertEqual(len(standard.list_standard_items()), len(items))
        self.assertTrue(all(item["market_class"] == "H" for item in standard.list_standard_items("H")))

    def test_save_writes_item_code_standard_name_and_currency(self):
        row = {
            "REPORT_DATE": "2025-12-31 00:00:00", "REPORT_TYPE": "年报", "CURRENCY": "CNY",
            "MONETARYFUNDS": "100", "TOTAL_ASSETS": 500, "UNKNOWN_FIELD": 12,
        }
        records = a_share.eastmoney_row_to_records(
            row, ticker_code="600519.SH", market_code="SH", item_category="资产负债表",
        )
        self.assertEqual(em.save_financial_statements(records), 3)
        rows = {
            item["source_item_name"]: item
            for item in statement_service.query_financial_statements(ticker_code="600519.SH")
        }
        cash = rows["货币资金"]
        self.assertEqual(cash["standard_item_name"], "货币资金")
        self.assertEqual(cash["standard_item_code"], standard.resolve_standard_item("SH", "资产负债表", "货币资金")[0])
        self.assertEqual(cash["currency"], "CNY")
        self.assertEqual(cash["standard_unit"], "元")
        self.assertEqual(cash["standard_value"], 100.0)
        unknown = rows["UNKNOWN_FIELD"]
        self.assertIsNone(unknown["standard_item_code"])
        self.assertEqual(unknown["standard_item_name"], "UNKNOWN_FIELD")
        by_code = statement_service.query_financial_statements(standard_item_code=cash["standard_item_code"])
        self.assertEqual([item["source_item_name"] for item in by_code], ["货币资金"])

    def test_hk_record_maps_by_source_code_and_is_saved_in_cny(self):
        row = {
            "STD_ITEM_NAME": "总资产", "STD_ITEM_CODE": "004009999", "AMOUNT": "1000",
            "REPORT_DATE": "2025-12-31 00:00:00", "DATE_TYPE_CODE": "001",
        }
        record = em.row_to_record(row, ticker_code="00700.HK", item_category="资产负债表")
        em.save_financial_statements([record])
        saved = statement_service.query_financial_statements(ticker_code="00700.HK")[0]
        self.assertEqual(saved["currency"], "CNY")
        self.assertEqual(saved["standard_item_name"], "总资产")
        self.assertTrue(saved["standard_item_code"].startswith("H1"))

    def test_backfill_maps_rows_saved_before_the_columns_existed(self):
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO financial_statements (
                        ticker_code, market_code, fiscal_year, report_period, item_category,
                        source_item_name, standard_item_name, source_value, standard_value, source_unit, standard_unit
                    ) VALUES ('600519.SH', 'SH', 2024, '年报', '利润表', '减:营业成本', '减:营业成本', 1, 1, '元', '元')
                    """
                )
                cur.execute(
                    """
                    INSERT INTO financial_statements (
                        ticker_code, market_code, fiscal_year, report_period, item_category,
                        source_item_name, standard_item_name, source_value, standard_value, source_unit, standard_unit
                    ) VALUES ('00700.HK', 'HK', 2024, '年报', '利润表', '毛利', '毛利', 2, 2, '元', '元')
                    """
                )
        result = standard.backfill_statement_items()
        self.assertEqual(result["mapped"], 2)
        a_row = statement_service.query_financial_statements(ticker_code="600519.SH")[0]
        self.assertEqual(a_row["standard_item_name"], "营业成本")
        self.assertEqual(a_row["currency"], "CNY")
        hk_row = statement_service.query_financial_statements(ticker_code="00700.HK")[0]
        self.assertTrue(hk_row["standard_item_code"].startswith("H2"))
        self.assertEqual(hk_row["currency"], "CNY")
        self.assertFalse(standard.statement_currency_missing("00700.HK"))
        self.assertEqual(standard.backfill_statement_items()["pending"], 0)

    def test_rows_saved_without_currency_get_the_market_default(self):
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO financial_statements (
                        ticker_code, market_code, fiscal_year, report_period, item_category,
                        source_item_name, standard_item_name, source_value, standard_value, source_unit, standard_unit,
                        standard_item_code
                    ) VALUES ('00700.HK', 'HK', 2024, '年报', '资产负债表', '总资产', '总资产', 7, 7, '元', '元', 'H10001')
                    """
                )
        self.assertTrue(standard.statement_currency_missing("00700.HK"))
        self.assertEqual(statement_ensure.ensure_statement_currency("00700.HK", "HK"), "CNY")
        saved = statement_service.query_financial_statements(ticker_code="00700.HK")[0]
        self.assertEqual((saved["standard_value"], saved["currency"]), (7.0, "CNY"))


if __name__ == "__main__":
    unittest.main()

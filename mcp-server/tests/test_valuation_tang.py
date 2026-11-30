"""价投初步分析：三个市场各自取数、指标公式、分析记录的保存与收藏入池。SQLite，不访问外网。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
TANG = HERE / "analysis-service" / "company-service" / "valuation-tang-service"
sys.path.insert(0, str(HERE))
for layer in ("repository", "service", "endpoints"):
    sys.path.insert(0, str(HERE / "financial-data-service" / layer))
    sys.path.insert(0, str(TANG / layer))
sys.path.insert(0, str(HERE / "account-service" / "service"))

import eastmoney_repository as em  # noqa: E402
import standard_item_repository as standard  # noqa: E402
import statement_ensure  # noqa: E402
import valuation_tang_indicators as indicators  # noqa: E402
import valuation_tang_repository as repository  # noqa: E402
import valuation_tang_service as service  # noqa: E402
from db.connection import get_connection  # noqa: E402

BS, IS, CF = "资产负债表", "利润表", "现金流量表"

A_ITEMS = {
    (IS, "归属于母公司股东的净利润"): 200, (BS, "归属于母公司股东权益合计"): 1000, (BS, "资产总计"): 2000,
    (IS, "利润总额"): 300, (IS, "营业收入"): 1000, (IS, "营业成本"): 400,
    (BS, "应收票据"): 30, (BS, "应收账款"): 70, (BS, "应收票据及应收账款"): 100, (BS, "应收款项融资"): 50,
    (BS, "流动资产合计"): 900, (BS, "流动负债合计"): 300, (BS, "存货"): 150,
    (CF, "经营活动产生的现金流量净额"): 260, (CF, "现金及现金等价物净增加额"): 40,
    (CF, "投资活动产生的现金流量净额"): -120, (CF, "筹资活动产生的现金流量净额"): -100,
    (CF, "期末现金及现金等价物余额"): 500,
    (BS, "短期借款"): 50, (BS, "一年内到期的非流动负债"): 10, (BS, "长期借款"): 100, (BS, "应付债券"): 30,
    (BS, "租赁负债"): 10, (BS, "应付票据"): 999,
    (BS, "固定资产"): 300, (BS, "在建工程"): 100, (BS, "工程物资"): 20, (BS, "无形资产"): 80,
    (IS, "销售费用"): 60, (IS, "管理费用"): 50, (IS, "研发费用"): 30, (IS, "财务费用"): -20,
}
H_ITEMS = {
    (IS, "股东应占溢利"): 200, (BS, "股东权益"): 1000, (BS, "总资产"): 2000, (IS, "除税前溢利"): 300,
    (IS, "营运收入"): 1000, (IS, "营业额"): 990, (IS, "销售成本"): 400, (IS, "毛利"): 600,
    (BS, "应收帐款"): 70, (BS, "应收票据"): 30,
    (BS, "流动资产合计"): 900, (BS, "流动负债合计"): 300, (BS, "存货"): 150,
    (CF, "经营业务现金净额"): 260, (CF, "现金净额"): 40, (CF, "期末现金"): 500,
    (CF, "投资业务现金净额"): -120, (CF, "融资业务现金净额"): -100,
    (BS, "短期贷款"): 60, (BS, "长期贷款"): 100, (BS, "应付债券"): 30, (BS, "融资租赁负债(非流动)"): 10,
    (BS, "物业厂房及设备"): 300, (BS, "固定资产"): 777, (BS, "在建工程"): 100, (BS, "土地使用权"): 100,
    (IS, "销售及分销费用"): 60, (IS, "行政开支"): 50, (IS, "研发费用"): 30, (IS, "融资成本"): -20,
}
US_ITEMS = {
    (IS, "归属于母公司股东净利润"): 200, (BS, "归属于母公司股东权益"): 1000, (BS, "总资产"): 2000,
    (IS, "持续经营税前利润"): 300, (IS, "营业收入"): 1000, (IS, "营业成本"): 400, (IS, "毛利"): 600,
    (BS, "应收账款"): 70, (BS, "应收票据(流动)"): 30,
    (BS, "流动资产合计"): 900, (BS, "流动负债合计"): 300, (BS, "存货"): 150,
    (CF, "经营活动产生的现金流量净额"): 260, (CF, "现金及现金等价物增加(减少)额"): 40,
    (CF, "投资活动产生的现金流量净额"): -120, (CF, "筹资活动产生的现金流量净额"): -100,
    (CF, "现金及现金等价物期末余额"): 500,
    (BS, "短期债务"): 60, (BS, "长期负债(本期部分)"): 10, (BS, "长期负债"): 130,
    (BS, "物业、厂房及设备"): 500,
    (IS, "营销费用"): 60, (IS, "一般及行政费用"): 50, (IS, "研发费用"): 30, (IS, "利息支出"): -20,
}
EXPECTED = {
    "roe": 20.0, "interest_debt_ratio": 10.0, "asset_light": 60.0, "receivables_ratio": 3.5,
    "gross_margin": 60.0, "fee_to_revenue": 12.0, "fee_to_gross_profit": 20.0,
    "ocf_to_profit": 1.3, "cash_flow_profile": "奶牛型", "current_ratio": 3.0, "quick_ratio": 2.5,
    "cash_net_change": 40.0, "cash_balance": 500.0,
}


def statement_rows(market: str, items: dict, *, year: int = 2025, period: str = "年报") -> list[dict]:
    rows = []
    for (category, name), value in items.items():
        code, standard_name = standard.resolve_standard_item(market, category, name)
        rows.append({
            "fiscal_year": year, "report_period": period, "item_category": category,
            "source_item_name": name, "standard_item_name": standard_name,
            "standard_item_code": code, "standard_value": float(value), "source_value": float(value),
        })
    return rows


def values_of(result: dict, position: int = 0) -> dict:
    return {item["id"]: item["values"][position]["value"] for item in result["indicators"]}


class IndicatorTests(unittest.TestCase):
    def assert_expected(self, result: dict) -> None:
        values = values_of(result)
        for indicator_id, expected in EXPECTED.items():
            if isinstance(expected, str):
                self.assertEqual(values[indicator_id], expected, msg=indicator_id)
            else:
                self.assertAlmostEqual(values[indicator_id], expected, places=6, msg=indicator_id)
        self.assertTrue(all(item["values"][0]["status"] == "ok" for item in result["indicators"]))

    def test_indicators_in_spec_order(self):
        self.assertEqual(list(indicators.INDICATOR_IDS), list(EXPECTED))

    def test_a_share_uses_a_share_items(self):
        result = indicators.compute_indicators("SH", statement_rows("SH", A_ITEMS))
        self.assertEqual((result["market_class"], result["market_label"]), ("A", "A股"))
        self.assert_expected(result)

    def test_hk_uses_hk_items(self):
        result = indicators.compute_indicators("HK", statement_rows("HK", H_ITEMS))
        self.assertEqual(result["market_class"], "H")
        self.assert_expected(result)

    def test_us_uses_us_items(self):
        result = indicators.compute_indicators("US", statement_rows("US", US_ITEMS))
        self.assertEqual(result["market_class"], "US")
        self.assert_expected(result)

    def test_market_is_dispatched_by_code_not_by_item_names(self):
        # 港股的项目编号交给 A 股计算时取不到数，不会张冠李戴。
        result = indicators.compute_indicators("SZ", statement_rows("HK", H_ITEMS))
        self.assertTrue(all(item["values"][0]["status"] == "missing_inputs" for item in result["indicators"]))

    def test_unsupported_market_is_rejected(self):
        with self.assertRaises(ValueError):
            indicators.compute_indicators("其他", [])

    def test_inputs_list_the_statement_items_used(self):
        result = indicators.compute_indicators("SH", statement_rows("SH", A_ITEMS))
        debt = next(item for item in result["indicators"] if item["id"] == "interest_debt_ratio")
        used = debt["values"][0]["inputs"][0]
        self.assertEqual(used["label"], "有息负债")
        self.assertEqual(used["value"], 200.0)
        self.assertEqual(
            [item["name"] for item in used["items"]],
            ["短期借款", "一年内到期的非流动负债", "长期借款", "应付债券", "租赁负债"],
        )
        self.assertTrue(all(item["code"].startswith("A1") for item in used["items"]))

    def test_receivables_use_accounts_receivable_only(self):
        result = indicators.compute_indicators("SH", statement_rows("SH", A_ITEMS))
        receivables = next(item for item in result["indicators"] if item["id"] == "receivables_ratio")["values"][0]
        used = {item["key"]: item for item in receivables["inputs"]}
        self.assertEqual([item["name"] for item in used["accounts_receivable"]["items"]], ["应收账款"])
        # 报表里没有单列的银票，这一项没有取值，也不扣减。
        self.assertIsNone(used["bank_acceptance"]["value"])
        self.assertEqual(used["bank_acceptance"]["items"], [])
        items = {key: value for key, value in A_ITEMS.items() if key[1] != "应收账款"}
        missing = indicators.compute_indicators("SH", statement_rows("SH", items))
        value = next(item for item in missing["indicators"] if item["id"] == "receivables_ratio")["values"][0]
        self.assertEqual((value["status"], value["missing"]), ("missing_inputs", ["应收账款"]))

    def test_hk_revenue_prefers_operating_revenue(self):
        result = indicators.compute_indicators("HK", statement_rows("HK", H_ITEMS))
        margin = next(item for item in result["indicators"] if item["id"] == "gross_margin")["values"][0]
        revenue = next(item for item in margin["inputs"] if item["key"] == "revenue")
        self.assertEqual([item["name"] for item in revenue["items"]], ["营运收入"])

    def test_cash_flow_profile_follows_the_signs(self):
        cases = {
            (1, 1, 1): "妖精型", (1, 1, -1): "老母鸡型", (1, -1, 1): "蛮牛型", (1, -1, -1): "奶牛型",
            (-1, 1, 1): "骗吃骗喝型", (-1, 1, -1): "混吃等死型", (-1, -1, 1): "赌徒型", (-1, -1, -1): "大出血型",
        }
        for (ocf, icf, fcf), expected in cases.items():
            items = {
                **A_ITEMS, (CF, "经营活动产生的现金流量净额"): ocf,
                (CF, "投资活动产生的现金流量净额"): icf, (CF, "筹资活动产生的现金流量净额"): fcf,
            }
            result = indicators.compute_indicators("SH", statement_rows("SH", items))
            self.assertEqual(values_of(result)["cash_flow_profile"], expected)
        items = {key: value for key, value in A_ITEMS.items() if key[1] != "筹资活动产生的现金流量净额"}
        result = indicators.compute_indicators("SH", statement_rows("SH", items))
        profile = next(item for item in result["indicators"] if item["id"] == "cash_flow_profile")["values"][0]
        self.assertEqual((profile["value"], profile["missing"]), (None, ["融资现金流净额"]))

    def test_cash_balance_lists_interest_debt_for_comparison(self):
        result = indicators.compute_indicators("SH", statement_rows("SH", A_ITEMS))
        cash = next(item for item in result["indicators"] if item["id"] == "cash_balance")["values"][0]
        self.assertEqual({item["key"]: item["value"] for item in cash["inputs"]}, {"cash_balance": 500.0, "interest_debt": 200.0})

    def test_missing_input_is_reported_not_guessed(self):
        items = {key: value for key, value in A_ITEMS.items() if key[1] != "存货"}
        result = indicators.compute_indicators("SH", statement_rows("SH", items))
        quick = next(item for item in result["indicators"] if item["id"] == "quick_ratio")["values"][0]
        self.assertIsNone(quick["value"])
        self.assertEqual(quick["status"], "missing_inputs")
        self.assertEqual(quick["missing"], ["存货"])
        self.assertAlmostEqual(values_of(result)["current_ratio"], 3.0)

    def test_zero_denominator_is_calc_error(self):
        items = {**A_ITEMS, (BS, "流动负债合计"): 0}
        result = indicators.compute_indicators("SH", statement_rows("SH", items))
        current = next(item for item in result["indicators"] if item["id"] == "current_ratio")["values"][0]
        self.assertIsNone(current["value"])
        self.assertEqual(current["status"], "calc_error")

    def test_periods_are_recent_annuals_plus_newer_interim(self):
        periods = [(year, "年报") for year in range(2018, 2026)] + [(2026, "1季报"), (2026, "2季报"), (2025, "3季报")]
        self.assertEqual(
            indicators.select_periods(periods),
            [(2026, "2季报"), (2025, "年报"), (2024, "年报"), (2023, "年报"), (2022, "年报"), (2021, "年报")],
        )
        self.assertEqual(indicators.select_periods([(2025, "年报"), (2025, "3季报")]), [(2025, "年报")])
        self.assertEqual(indicators.select_periods([(2025, "2季报")]), [(2025, "2季报")])
        self.assertEqual(indicators.select_periods([]), [])

    def test_rows_without_item_code_are_ignored(self):
        rows = statement_rows("SH", A_ITEMS)
        rows.append({
            "fiscal_year": 2025, "report_period": "年报", "item_category": BS, "source_item_name": "某自定义科目",
            "standard_item_code": None, "standard_value": 1e12,
        })
        self.assert_expected(indicators.compute_indicators("SH", rows))


class ServiceTests(unittest.TestCase):
    OWNER = "user-1"

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch.dict(
            os.environ,
            {"FINANCE_STORE": "sqlite", "FINANCE_SQLITE_PATH": str(Path(self.temp.name) / "finresearch.sqlite")},
            clear=False,
        )
        self.patch.start()
        standard.reset_cache()
        repository._schema_ready = False
        statement_ensure.reset_statement_sync_state()
        standard.ensure_schema()
        with get_connection() as conn:
            with conn.cursor() as cur:
                for ticker, name, kind in (
                    ("600519.SH", "贵州茅台", "股票"), ("00700.HK", "腾讯控股", "股票"), ("AAPL.US", "Apple", "股票"),
                ):
                    cur.execute(
                        "INSERT INTO securities (ticker_code, name, security_type) VALUES (%s, %s, %s)",
                        (ticker, name, kind),
                    )
        self.refresh = patch.object(service.statement_refresh, "refresh_existing_statements", return_value=[])
        self.refresh.start()

    def tearDown(self) -> None:
        self.refresh.stop()
        standard.reset_cache()
        repository._schema_ready = False
        self.patch.stop()
        self.temp.cleanup()

    def save_statements(self, ticker: str, market: str, items: dict, *, currency: str | None, year: int = 2025) -> None:
        records = [
            em.FinancialStatementRecord(
                ticker_code=ticker, market_code=market, fiscal_year=year, report_period="年报",
                item_category=category, source_item_name=name, standard_item_name=name,
                source_value=value, standard_value=value, source_unit="元", standard_unit="元", currency=currency,
            )
            for (category, name), value in items.items()
        ]
        em.save_financial_statements(records)

    def test_create_normalizes_ticker_and_defaults_name(self):
        created = service.create_analysis(self.OWNER, {"ticker_code": "700.hk", "security_name": "腾讯控股"})
        self.assertEqual(created["ticker_code"], "00700.HK")
        self.assertEqual((created["market_code"], created["market_class"]), ("HK", "H"))
        self.assertEqual(created["name"], "腾讯控股 指标分析")
        self.assertEqual(created["status"], "draft")
        self.assertFalse(created["favorited"])
        self.assertFalse(created["in_pool"])

    def test_create_rejects_unknown_or_missing_stock(self):
        with self.assertRaises(service.ValuationError):
            service.create_analysis(self.OWNER, {"name": "空"})
        with self.assertRaises(service.ValuationError) as raised:
            service.create_analysis(self.OWNER, {"ticker_code": "000001.SZ"})
        self.assertIn("证券库里没有", str(raised.exception))

    def test_preliminary_dispatches_by_market_and_stores_result(self):
        cases = (
            ("600519.SH", "SH", A_ITEMS, "CNY", "A"),
            ("00700.HK", "HK", H_ITEMS, "CNY", "H"),
            ("AAPL.US", "US", US_ITEMS, "USD", "US"),
        )
        for ticker, market, items, currency, klass in cases:
            with self.subTest(ticker=ticker):
                self.save_statements(ticker, market, items, currency=currency)
                created = service.create_analysis(self.OWNER, {"ticker_code": ticker})
                done = service.run_preliminary(self.OWNER, created["id"])
                self.assertEqual(done["status"], "preliminary")
                self.assertEqual(done["currency"], currency)
                self.assertTrue(done["analyzed_at"])
                preliminary = done["preliminary"]
                self.assertEqual(preliminary["market_class"], klass)
                self.assertEqual([item["label"] for item in preliminary["periods"]], ["2025年报"])
                for indicator_id, expected in EXPECTED.items():
                    self.assertAlmostEqual(values_of(preliminary)[indicator_id], expected, places=6, msg=indicator_id)
                self.assertEqual(done["summary"]["period"], "2025年报")
                self.assertEqual(done["summary"]["highlights"][0], {"id": "roe", "name": "ROE", "unit": "%", "value": 20.0})

    def test_preliminary_reports_missing_statements(self):
        created = service.create_analysis(self.OWNER, {"ticker_code": "AAPL.US"})
        with patch.object(statement_ensure, "_sync_market", return_value={"saved": 0, "data_source": "东方财富"}):
            with self.assertRaises(service.ValuationError) as raised:
                service.run_preliminary(self.OWNER, created["id"])
        self.assertEqual(raised.exception.status, 422)
        self.assertEqual(service.get_analysis(self.OWNER, created["id"])["status"], "draft")

    def test_refresh_failure_does_not_block_analysis(self):
        self.save_statements("600519.SH", "SH", A_ITEMS, currency="CNY")
        created = service.create_analysis(self.OWNER, {"ticker_code": "600519.SH"})
        with patch.object(service.statement_refresh, "refresh_existing_statements", side_effect=RuntimeError("down")):
            done = service.run_preliminary(self.OWNER, created["id"])
        self.assertEqual(done["status"], "preliminary")

    def test_favorite_uses_default_group_and_pool_is_a_flag(self):
        created = service.create_analysis(self.OWNER, {"ticker_code": "600519.SH"})
        favorited = service.set_favorite(self.OWNER, created["id"], {"favorited": True})
        self.assertTrue(favorited["favorited"])
        listing = service.list_analyses(self.OWNER, favorites_only=True)
        self.assertEqual([item["id"] for item in listing["analyses"]], [created["id"]])
        self.assertEqual(listing["groups"], [{"id": favorited["favorite_group_id"], "name": "默认收藏夹", "is_default": True}])
        service.set_favorite(self.OWNER, created["id"], {"favorited": True})
        self.assertEqual(len(service.list_analyses(self.OWNER)["groups"]), 1)
        self.assertFalse(service.set_favorite(self.OWNER, created["id"], {"favorited": False})["favorited"])
        self.assertEqual(service.list_analyses(self.OWNER, favorites_only=True)["analyses"], [])
        self.assertTrue(service.set_in_pool(self.OWNER, created["id"], {"in_pool": True})["in_pool"])
        self.assertFalse(service.set_in_pool(self.OWNER, created["id"], {"in_pool": False})["in_pool"])

    def test_records_are_private_to_owner(self):
        created = service.create_analysis(self.OWNER, {"ticker_code": "600519.SH"})
        self.assertEqual(service.list_analyses("someone-else")["analyses"], [])
        for call in (
            lambda: service.get_analysis("someone-else", created["id"]),
            lambda: service.delete_analysis("someone-else", created["id"]),
            lambda: service.set_in_pool("someone-else", created["id"], {}),
        ):
            with self.assertRaises(service.ValuationError) as raised:
                call()
            self.assertEqual(raised.exception.status, 404)
        service.delete_analysis(self.OWNER, created["id"])
        self.assertEqual(service.list_analyses(self.OWNER)["analyses"], [])

    def test_ai_results_are_kept_per_indicator_and_cleared_on_rerun(self):
        self.save_statements("600519.SH", "SH", A_ITEMS, currency="CNY")
        created = service.create_analysis(self.OWNER, {"ticker_code": "600519.SH"})
        with self.assertRaises(service.ValuationError) as raised:
            service.save_ai(self.OWNER, created["id"], {"result": {"summary": "x"}})
        self.assertEqual(raised.exception.status, 409)
        service.run_preliminary(self.OWNER, created["id"])
        result = {"rating": "优秀", "summary": "盈利能力强", "analysis": "ROE 20%。", "risks": ["a", ""], "extra": 1}
        service.save_ai(self.OWNER, created["id"], {"indicator_id": "roe", "result": result, "model_name": "m"})
        saved = service.save_ai(self.OWNER, created["id"], {"result": {**result, "rating": "乱写"}})
        self.assertEqual(saved["ai"]["items"]["roe"]["rating"], "优秀")
        self.assertEqual(saved["ai"]["items"]["roe"]["risks"], ["a"])
        self.assertEqual(saved["ai"]["items"]["roe"]["model_name"], "m")
        self.assertNotIn("extra", saved["ai"]["items"]["roe"])
        self.assertEqual(saved["ai"]["overall"]["rating"], "无法判断")
        with self.assertRaises(service.ValuationError):
            service.save_ai(self.OWNER, created["id"], {"indicator_id": "nope", "result": result})
        with self.assertRaises(service.ValuationError):
            service.save_ai(self.OWNER, created["id"], {"result": {"rating": "优秀"}})
        self.assertEqual(service.run_preliminary(self.OWNER, created["id"])["ai"], {})

    def test_dismissed_data_note_stays_hidden_until_the_text_changes(self):
        self.save_statements("600519.SH", "SH", A_ITEMS, currency="CNY")
        created = service.create_analysis(self.OWNER, {"ticker_code": "600519.SH"})
        refreshed = [{"action": service.statement_refresh.ACTION_REFRESH, "reason": "2025三季报"}]

        def run():
            with patch.object(service.statement_refresh, "refresh_existing_statements", return_value=refreshed):
                return service.run_preliminary(self.OWNER, created["id"])

        note = run()["preliminary"]["data_note"]
        self.assertEqual(note, "已更新到最新报告期（2025三季报）。")
        hidden = service.dismiss_data_note(self.OWNER, created["id"], {"note": note})
        self.assertEqual(hidden["preliminary"]["data_note"], "")
        self.assertEqual(repository.get_analysis(self.OWNER, created["id"])["preliminary"]["data_note"], "")
        self.assertEqual(service.get_analysis(self.OWNER, created["id"])["preliminary"]["data_note"], "")
        self.assertEqual(run()["preliminary"]["data_note"], "")
        self.assertEqual(repository.get_analysis(self.OWNER, created["id"])["preliminary"]["data_note"], "")
        refreshed[0]["reason"] = "2025年报"
        self.assertEqual(run()["preliminary"]["data_note"], "已更新到最新报告期（2025年报）。")
        with self.assertRaises(service.ValuationError) as raised:
            service.dismiss_data_note("someone-else", created["id"], {"note": note})
        self.assertEqual(raised.exception.status, 404)


if __name__ == "__main__":
    unittest.main()

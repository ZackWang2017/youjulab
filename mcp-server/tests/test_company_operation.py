"""Offline model, statement, ownership and immutable forecast contract tests."""
import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for service in (ROOT / "financial-data-service", ROOT / "analysis-service/company-service/valuation-tang-service", ROOT / "analysis-service/company-service/operation-service"):
    for layer in ("repository", "service", "endpoints"):
        sys.path.insert(0, str(service / layer))
sys.path.insert(0, str(ROOT / "account-service/service"))

import company_operation_repository as repo
import company_operation_service as service
import company_operation_table as table
import operation_models as models


def fixture():
    template = [{"item_code": "r", "standard_name": "营业收入", "item_category": "利润表"},
                {"item_code": "c", "standard_name": "营业成本", "item_category": "利润表"},
                {"item_code": "b", "standard_name": "资产总计", "item_category": "资产负债表"}]
    raw = [{"standard_item_code": code, "fiscal_year": 2025, "report_period": p, "standard_value": value}
           for code in ("r", "c", "b") for p, value in (("1季报", 10), ("2季报", 30), ("3季报", 60), ("年报", 100))]
    return raw, template


class TableTests(unittest.TestCase):
    def test_rates_use_same_quarter_last_year_and_previous_quarter_not_display_neighbors(self):
        raw, template = fixture()
        raw += [{"standard_item_code": "r", "fiscal_year": 2026, "report_period": "1季报", "standard_value": 15}]
        result = table.build_table(raw, template, years=5, quarters=False, year=2026)
        rates = table.comparisons(result)["rows"]["r"]
        self.assertEqual(rates["2026Q1"]["yoy"]["value"], 50)
        self.assertEqual(rates["2026Q1"]["qoq"]["value"], -62.5)
        self.assertEqual(rates["2026Q1"]["qoq"]["base_period"], "2025Q4")
        self.assertIsNone(rates["2025FY"]["qoq"]["value"])
        self.assertIn("全年", rates["2025FY"]["qoq"]["note"])

    def test_annual_yoy_and_missing_zero_negative_baselines(self):
        base = {"periods": [{"id": "2026FY", "year": 2026, "quarter": 0}],
                "rows": [{"id": "r", "cells": {"2026FY": {"value": 120}, "2025FY": {"value": 100}}}]}
        self.assertEqual(table.comparisons(base)["rows"]["r"]["2026FY"]["yoy"]["value"], 20)
        for value in (None, 0, -100):
            base["rows"][0]["cells"]["2025FY"]["value"] = value
            rate = table.comparisons(base)["rows"]["r"]["2026FY"]["yoy"]
            self.assertIsNone(rate["value"])
            self.assertTrue(rate["note"])

    def test_forecast_projection_prefers_actual_and_keeps_snapshots_immutable(self):
        result = {"periods": [{"id": "2026Q1", "year": 2026, "quarter": 1}],
                  "rows": [{"id": "r", "cells": {"2025Q1": {"value": 100}}}]}
        points = [{"row_id": "r", "period": "2026Q1", "value": 120}]
        original = copy.deepcopy(points)
        self.assertEqual(table.comparisons(result, points)["rows"]["r"]["2026Q1"]["yoy"]["value"], 20)
        self.assertTrue(table.comparisons(result, points)["rows"]["r"]["2026Q1"]["yoy"]["forecast"])
        result["rows"][0]["cells"]["2026Q1"] = {"value": 130}
        self.assertEqual(table.comparisons(result, points)["rows"]["r"]["2026Q1"]["yoy"]["value"], 30)
        self.assertEqual(points, original)

    def test_quarter_flows_and_balance_dates(self):
        raw, template = fixture()
        result = table.build_table(raw, template, years=5, quarters=True, year=2026)
        rows = {r["id"]: r for r in result["rows"]}
        self.assertEqual([rows["r"]["cells"][f"2025Q{q}"]["value"] for q in range(1, 5)], [10, 20, 30, 40])
        self.assertEqual(rows["r"]["cells"]["2025FY"]["value"], 100)
        self.assertEqual(rows["b"]["cells"]["2025Q2"]["value"], 30)
        self.assertEqual(rows["r"]["cells"]["2025Q4"]["status"], "derived")

    def test_missing_predecessor_is_not_zero_and_current_quarters_always_exist(self):
        raw, template = fixture()
        raw = [r for r in raw if r["report_period"] != "1季报"]
        result = table.build_table(raw, template, years=10, quarters=True, year=2026)
        self.assertIsNone(result["rows"][0]["cells"]["2025Q2"]["value"])
        annual_only = table.build_table(raw, template, years=5, quarters=False, year=2026)
        self.assertEqual(len(annual_only["periods"]), 10)
        self.assertIn("2026Q4", [p["id"] for p in annual_only["periods"]])
        self.assertNotIn("2025Q1", [p["id"] for p in annual_only["periods"]])

    def test_research_operating_profit_is_not_reported_operating_profit(self):
        raw, template = fixture()
        result = table.build_table(raw, template, years=5, quarters=False, year=2026)
        self.assertEqual(result["targets"]["operating_profit"], "model:operating_profit")

    def test_deviation_preserves_zero_baseline_and_forecast(self):
        result = {"periods": [{"id": "2026Q1"}], "rows": [{"id": "r", "cells": {"2026Q1": {"value": 10}}}]}
        forecast = {"points": [{"row_id": "r", "period": "2026Q1", "value": 0}]}
        original = copy.deepcopy(forecast)
        points = table.deviations(result, forecast)
        self.assertEqual(points[0]["delta"], 10)
        self.assertIsNone(points[0]["delta_pct"])
        self.assertEqual(forecast, original)


class ModelTests(unittest.TestCase):
    def test_distinct_company_models_and_no_generated_code(self):
        self.assertEqual(len(models.catalog("00700.HK")), 1)
        self.assertEqual(len(models.catalog("600519.SH")), 1)
        with self.assertRaises(ValueError):
            models.calculate("tencent-segments", "600519.SH", {})

    def test_tencent_segments_profit_bridge(self):
        model = models.MODELS["tencent-segments"]
        parameters = {f["id"]: 0 for f in model["parameters"]}
        for s in model["segments"]:
            parameters.update({s["id"] + "_base": 100, s["id"] + "_growth": 10, s["id"] + "_margin": 50})
        parameters.update(operating_expenses=20, other_pretax=10, income_tax=30, minority_profit=5)
        result = models.calculate(model["id"], "00700.HK", parameters)["values"]
        self.assertAlmostEqual(result["revenue"]["value"], 660)
        self.assertAlmostEqual(result["net_profit"]["value"], 285)

    def test_moutai_volume_price_other_revenue_and_levies(self):
        model = models.MODELS["moutai-volume-price"]
        parameters = {f["id"]: 0 for f in model["parameters"]}
        parameters.update(moutai_liquor_volume=2, moutai_liquor_price=100, moutai_liquor_margin=80,
                          other_revenue=10, other_margin=50, levies=20)
        result = models.calculate(model["id"], "600519.SH", parameters)["values"]
        self.assertEqual(result["revenue"]["value"], 210)
        self.assertEqual(result["net_profit"]["value"], 145)
        for invalid in ({}, {**parameters, "levies": float("nan")}, {**parameters, "levies": True}, {**parameters, "execute": "x"}):
            with self.assertRaises(ValueError):
                models.calculate(model["id"], "600519.SH", invalid)


class PersistenceTests(unittest.TestCase):
    def test_default_name_uses_operating_forecast_label(self):
        self.assertEqual(self.item["name"], "00700.HK 经营预测")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"FINANCE_STORE": "sqlite", "FINANCE_SQLITE_PATH": str(Path(self.temp.name) / "test.sqlite")})
        self.env.start()
        repo._ready = False
        self.item = service.create("u1", {"ticker_code": "00700.HK", "years": 5})
        raw, template = fixture()
        snapshot = table.build_table(raw, template, years=5, quarters=False, year=2026)
        repo.save_snapshot("u1", self.item["id"], snapshot, self.item["revision"])
        self.item = service.get("u1", self.item["id"])
        self.body = {"revision": self.item["revision"], "mode": "manual", "period": "2026Q4", "assumptions": "人工假设", "points": [{"row_id": "r", "value": 120}]}

    def tearDown(self):
        repo._ready = False
        self.env.stop()
        self.temp.cleanup()

    def test_ownership_every_action(self):
        aid = self.item["id"]
        for fn in (lambda: service.get("u2", aid), lambda: service.preview("u2", aid, self.body), lambda: service.commit("u2", aid, self.body), lambda: service.refresh("u2", aid), lambda: service.deviation("u2", aid, 1)):
            with self.assertRaises(service.ValuationError):
                fn()
        self.assertEqual(repo.list_analyses("u2"), [])

    def test_dismissal_survives_reload_refresh_and_is_scoped_to_owner_and_analysis(self):
        aid = self.item["id"]
        snapshot = self.item["snapshot"]
        snapshot["notes"] = ["强制补齐已入库财报"]
        repo.save_snapshot("u1", aid, snapshot, self.item["revision"])
        result = service.dismiss_notes("u1", aid, {"notes": snapshot["notes"]})
        self.assertEqual(result["snapshot"]["notes"], [])
        self.assertEqual(repo.get_analysis("u1", aid)["snapshot"]["notes"], [])
        self.assertEqual(service.get("u1", aid)["snapshot"]["notes"], [])
        snapshot["updated_at"] = "new timestamp"
        snapshot["notes"].append("新提示")
        repo.save_snapshot("u1", aid, snapshot, result["revision"])
        self.assertEqual(service.get("u1", aid)["snapshot"]["notes"], ["新提示"])
        self.assertEqual(repo.dismissed_notes("u2", aid), set())
        another = service.create("u1", {"ticker_code": "00700.HK"})
        self.assertEqual(repo.dismissed_notes("u1", another["id"]), set())
        with self.assertRaises(service.ValuationError):
            service.dismiss_notes("u2", aid, {"notes": ["强制补齐已入库财报"]})

    def test_growth_projections_are_persisted_refreshed_and_do_not_change_forecasts(self):
        aid = self.item["id"]
        before = repo.get_comparisons("u1", aid, self.item["revision"])
        self.assertIn(0, before)
        result = service.commit("u1", aid, self.body)
        stored = repo.get_comparisons("u1", aid, result["revision"])
        fid = result["forecasts"][0]["id"]
        self.assertEqual(set(stored), {0, fid})
        self.assertEqual(stored[fid], result["forecasts"][0]["comparisons"])
        immutable = copy.deepcopy(result["forecasts"][0]["snapshot"])
        result["snapshot"]["rows"][0]["cells"]["2026Q4"] = {"value": 150}
        repo.save_snapshot("u1", aid, result["snapshot"], result["revision"])
        refreshed = service.get("u1", aid)
        self.assertEqual(refreshed["forecasts"][0]["snapshot"], immutable)
        self.assertEqual(refreshed["forecasts"][0]["comparisons"], refreshed["snapshot"]["comparisons"])

    def _edit_report(self, *, updates=None, additions=None, owner="u1", aid=None):
        aid = aid or self.item["id"]
        current = service.get(owner, aid)
        return service.update_report_items(owner, aid, {"revision": current["revision"], "report_revision": current["report_revision"],
                                                       "updates": updates or [], "additions": additions or []})

    def test_report_rename_keeps_id_original_snapshot_targets_and_amounts(self):
        original = repo.get_analysis("u1", self.item["id"])["snapshot"]
        result = self._edit_report(updates=[{"id": "r", "name": "腾讯收入", "hidden": False}])
        row = next(row for row in result["snapshot"]["rows"] if row["id"] == "r")
        self.assertEqual(row["name"], "腾讯收入")
        self.assertEqual(row["original_name"], "营业收入")
        self.assertEqual(row["cells"], original["rows"][0]["cells"])
        self.assertEqual(result["snapshot"]["targets"], original["targets"])
        self.assertEqual(repo.get_analysis("u1", self.item["id"])["snapshot"], original)
        self.assertEqual(result["snapshot"]["comparisons"]["rows"]["r"], self.item["snapshot"]["comparisons"]["rows"]["r"])

    def test_company_items_shared_only_with_same_owner_and_ticker(self):
        result = self._edit_report(additions=[{"name": "自营渠道收入", "category": "利润表"}])
        added = next(row for row in result["snapshot"]["rows"] if row["source_type"] == "company")
        self.assertRegex(added["id"], r"^C[0-9a-f]{32}$")
        same = service.create("u1", {"ticker_code": "00700.HK"})
        self.assertIn(added["id"], [row["id"] for row in same["snapshot"]["rows"]])
        other_company = service.create("u1", {"ticker_code": "600519.SH"})
        other_user = service.create("u2", {"ticker_code": "00700.HK"})
        for other in (other_company, other_user):
            self.assertNotIn(added["id"], [row["id"] for row in other["snapshot"]["rows"]])
        before = result["revision"]
        saved = service.commit("u1", result["id"], {**self.body, "revision": before, "points": [{"row_id": added["id"], "value": 42}]})
        self.assertEqual(saved["forecasts"][0]["snapshot"]["points"][0]["row_id"], added["id"])
        self.assertEqual(saved["forecasts"][0]["snapshot"]["points"][0]["value"], 42)

    def test_delete_restore_preserves_historical_references_and_refresh_overlay(self):
        saved = service.commit("u1", self.item["id"], self.body)
        forecast = copy.deepcopy(saved["forecasts"][0]["snapshot"])
        result = self._edit_report(updates=[{"id": "r", "name": "收入", "hidden": True}])
        self.assertTrue(next(r for r in result["snapshot"]["rows"] if r["id"] == "r")["hidden"])
        self.assertEqual(result["forecasts"][0]["snapshot"], forecast)
        with self.assertRaises(service.ValuationError):
            service.preview("u1", result["id"], {**self.body, "revision": result["revision"]})
        model = models.MODELS["tencent-segments"]
        computed = service.preview("u1", result["id"], {**self.body, "revision": result["revision"], "mode": "model", "model_id": model["id"], "parameters": {p["id"]: 0 for p in model["parameters"]}})
        self.assertEqual(next(p["row_id"] for p in computed["points"] if p["name"] == "收入"), "r")
        # Refresh rebuilds a raw standard snapshot; company customization is applied again on read.
        raw, template = fixture()
        rebuilt = table.build_table(raw, template, years=5, quarters=False, year=2026)
        repo.save_snapshot("u1", result["id"], rebuilt, result["revision"])
        current = service.get("u1", result["id"])
        self.assertEqual(next(r["name"] for r in current["snapshot"]["rows"] if r["id"] == "r"), "收入")
        restored = self._edit_report(updates=[{"id": "r", "hidden": False}])
        self.assertFalse(next(r for r in restored["snapshot"]["rows"] if r["id"] == "r")["hidden"])
        self.assertEqual(restored["forecasts"][0]["snapshot"], forecast)

    def test_report_cas_invalidates_previews_on_every_same_company_record(self):
        other = service.create("u1", {"ticker_code": "00700.HK"})
        current = service.get("u1", self.item["id"])
        stale = {"revision": current["revision"], "report_revision": current["report_revision"], "updates": [{"id": "r", "name": "新收入"}]}
        self._edit_report(updates=[{"id": "r", "name": "收入"}])
        with self.assertRaises(service.ValuationError) as caught:
            service.update_report_items("u1", current["id"], stale)
        self.assertEqual(caught.exception.status, 409)
        self.assertGreater(service.get("u1", other["id"])["revision"], other["revision"])
        with self.assertRaises(service.ValuationError):
            service.commit("u1", current["id"], self.body)

    def test_rejects_foreign_ids_type_category_or_id_changes(self):
        cases = [
            {"updates": [{"id": "foreign", "name": "x"}]},
            {"updates": [{"id": "r", "category": "资产负债表"}]},
            {"updates": [{"id": "r", "type": "company"}]},
            {"updates": [{"id": "r", "name": ""}]},
            {"additions": [{"id": "H20001", "name": "伪造", "category": "利润表"}]},
            {"additions": [{"name": "x", "category": "不存在"}]},
        ]
        for body in cases:
            with self.assertRaises(service.ValuationError):
                self._edit_report(**body)
        self.assertEqual(service.get("u1", self.item["id"])["report_revision"], 0)
        with self.assertRaises(service.ValuationError):
            service.update_report_items("u2", self.item["id"], {"revision": 0, "report_revision": 0})

    def test_revision_and_immutable_versions(self):
        aid = self.item["id"]
        result = service.commit("u1", aid, self.body)
        self.assertEqual(len(result["forecasts"]), 1)
        with self.assertRaises(service.ValuationError):
            service.commit("u1", aid, self.body)
        second = {**self.body, "revision": result["revision"], "points": [{"row_id": "r", "value": 130}]}
        result = service.commit("u1", aid, second)
        self.assertEqual([f["snapshot"]["points"][0]["value"] for f in result["forecasts"]], [130, 120])
        self.assertTrue(repo.save_snapshot("u1", aid, result["snapshot"], result["revision"]))
        self.assertEqual(len(service.get("u1", aid)["forecasts"]), 2)

    def test_reject_actual_overwrite_unknown_row_and_duplicate(self):
        aid = self.item["id"]
        for body in ({**self.body, "period": "2025FY"}, {**self.body, "points": [{"row_id": "unknown", "value": 1}]}, {**self.body, "points": self.body["points"] * 2}):
            with self.assertRaises((ValueError, service.ValuationError)):
                service.preview("u1", aid, body)

    def test_favorite_delete_cascades(self):
        aid = self.item["id"]
        service.commit("u1", aid, self.body)
        repo.favorite("u1", aid, True)
        self.assertTrue(repo.list_analyses("u1")[0]["favorited"])
        self.assertFalse(repo.delete("u2", aid))
        self.assertTrue(repo.delete("u1", aid))
        self.assertIsNone(repo.get_analysis("u1", aid))

    def test_period_snapshots_keep_earlier_forecasts_and_roll_up_complete_year(self):
        aid = self.item["id"]
        row = next(r for r in self.item["snapshot"]["rows"] if r["id"] == "r")
        row["cells"]["2026Q1"] = {"value": 10, "status": "actual"}
        row["cells"]["2026Q2"] = {"value": 20, "status": "actual"}
        repo.save_snapshot("u1", aid, self.item["snapshot"], self.item["revision"])
        current = service.get("u1", aid)
        first = {**self.body, "revision": current["revision"], "period": "2026Q3", "points": [{"row_id": "r", "value": 30}]}
        saved = service.commit("u1", aid, first)
        second = {**self.body, "revision": saved["revision"], "points": [{"row_id": "r", "value": 40}]}
        saved = service.commit("u1", aid, second)
        points = saved["forecasts"][0]["snapshot"]["points"]
        self.assertEqual({p["period"]: p["value"] for p in points}, {"2026Q3": 30, "2026Q4": 40, "2026FY": 100})
        with self.assertRaises(service.ValuationError):
            service.preview("u1", aid, {**self.body, "revision": saved["revision"], "period": "2026Q1"})


class EndpointTests(unittest.TestCase):
    def test_auth_and_validation(self):
        from starlette.applications import Starlette
        from starlette.testclient import TestClient
        import company_operation_endpoint as endpoint
        app = Starlette()
        endpoint.register_routes(app, {})
        with TestClient(app) as client:
            self.assertEqual(client.get(endpoint.BASE).status_code, 401)
            with patch.object(endpoint, "_owner", return_value="u"), patch.object(service.repository, "list_analyses", return_value=[]) as listed:
                self.assertEqual(client.get(endpoint.BASE).json(), {"analyses": []})
                listed.assert_called_once_with("u")
                response = client.post(endpoint.BASE, content='[]', headers={"content-type": "application/json"})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(client.post(endpoint.BASE, content='x' * (256 * 1024 + 1)).status_code, 413)


if __name__ == "__main__":
    unittest.main()

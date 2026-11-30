"""Calendar-year statement projection. Missing values are never silently zeroed."""
from datetime import datetime
import math
from zoneinfo import ZoneInfo

from operation_models.base import number

CATEGORIES = ("利润表", "资产负债表", "现金流量表")
TARGET_NAMES = {
    "revenue": ("营业收入", "营运收入", "营业额", "经营收入总额", "收入总额"),
    "gross_profit": ("毛利润", "毛利"),
    "operating_profit": (),
    "net_profit": ("归属于母公司股东的净利润", "股东应占溢利", "归属于母公司股东净利润", "归属于普通股股东净利润"),
}
TARGET_LABELS = {"revenue": "营业收入", "gross_profit": "毛利润", "operating_profit": "经营利润（研究口径）", "net_profit": "归母净利润"}


def current_year():
    return datetime.now(ZoneInfo("Asia/Shanghai")).year


def build_table(raw, template, *, years, quarters, year=None):
    year = year or current_year()
    indexed = {}
    for row in raw:
        code = row.get("standard_item_code")
        if not code:
            continue
        value = row.get("standard_value")
        if value is None:
            value = row.get("source_value")
        if value is None:
            continue
        try:
            value = number(value, "财报数值")
        except ValueError:
            continue
        key = (str(code), int(row["fiscal_year"]), row["report_period"])
        indexed.setdefault(key, {"value": value, "source": row.get("data_source") or row.get("source") or "财报数据库",
                                 "updated_at": row.get("updated_at"), "report_period": row["report_period"]})
    periods = []
    for y in range(year - years, year + 1):
        if quarters or y == year:
            periods.extend({"id": f"{y}Q{q}", "year": y, "quarter": q, "label": f"{y} Q{q}"} for q in range(1, 5))
        periods.append({"id": f"{y}FY", "year": y, "quarter": 0, "label": f"{y} 全年"})

    def cell(code, category, period):
        y, q = period["year"], period["quarter"]
        # US source periods may have vendor-specific single-quarter semantics.
        # This release only creates A/H analyses; do not assume US YTD here.
        report = "年报" if q in (0, 4) else f"{q}季报"
        found = indexed.get((code, y, report))
        if q == 4 and found is None:
            found = indexed.get((code, y, "4季报"))
        if found is None:
            return {"value": None, "status": "missing"}
        if category == "资产负债表" or q in (0, 1):
            return {**found, "status": "actual"}
        previous = indexed.get((code, y, f"{q - 1}季报"))
        if previous is None:
            return {"value": None, "status": "missing", "note": "缺少上一累计期，无法推导单季度"}
        return {"value": found["value"] - previous["value"], "status": "derived", "source": found["source"],
                "note": "本期累计减上一期累计", "inputs": [found, previous]}

    rows = []
    target_codes = {}
    for item in template:
        code, name = item["item_code"], item["standard_name"]
        if item["item_category"] not in CATEGORIES:
            continue
        target = next((key for key, names in TARGET_NAMES.items() if name in names and item["item_category"] == "利润表"), None)
        if target and target not in target_codes:
            target_codes[target] = code
        rows.append({"id": code, "name": name, "category": item["item_category"],
                     "cells": {p["id"]: cell(code, item["item_category"], p) for p in periods}})
    by_id = {row["id"]: row for row in rows}
    for key, label in TARGET_LABELS.items():
        code = target_codes.get(key)
        if code is None:
            code = f"model:{key}"
            row = {"id": code, "name": label, "category": "利润表", "cells": {}}
            rows.append(row)
            by_id[code] = row
        target_codes[key] = code
    if target_codes["gross_profit"].startswith("model:"):
        revenue = by_id[target_codes["revenue"]]
        costs = next((row for row in rows if row["name"] in ("营业成本", "销售成本") and row["category"] == "利润表"), None)
        if costs:
            for p in periods:
                a, b = revenue["cells"].get(p["id"], {}), costs["cells"].get(p["id"], {})
                if a.get("value") is not None and b.get("value") is not None:
                    by_id[target_codes["gross_profit"]]["cells"][p["id"]] = {
                        "value": a["value"] - b["value"], "status": "derived", "note": "收入减营业成本", "inputs": [a, b]}
    for p in periods:
        p["reported"] = any(row["cells"].get(p["id"], {}).get("value") is not None for row in rows)
    visible = {p["id"] for p in periods}
    needed = {base for p in periods for base in comparison_periods(p).values() if base and base not in visible}
    comparison_inputs = {}
    for row in rows:
        hidden = {}
        for pid in needed:
            y, suffix = pid[:4], pid[4:]
            period = {"year": int(y), "quarter": 0 if suffix == "FY" else int(suffix[1:])}
            value = cell(row["id"], row["category"], period).get("value")
            if row["id"] == "model:gross_profit" and costs:
                a = cell(target_codes["revenue"], "利润表", period).get("value")
                b = cell(costs["id"], "利润表", period).get("value")
                value = a - b if a is not None and b is not None else None
            if value is not None:
                hidden[pid] = value
        comparison_inputs[row["id"]] = hidden
    return {"year": year, "periods": periods, "rows": rows, "targets": target_codes, "amount_unit": "元",
            "comparison_inputs": comparison_inputs}


COMPARISON_VERSION = 1


def comparison_periods(period):
    y, q = period["year"], period["quarter"]
    return {"yoy": f"{y - 1}Q{q}" if q else f"{y - 1}FY",
            "qoq": (f"{y}Q{q - 1}" if q > 1 else f"{y - 1}Q4") if q else None}


def comparisons(table, points=None):
    """Percentage change of comparable single quarters or fiscal years, never adjacent display columns."""
    point_values = {(p["row_id"], p["period"]): p["value"] for p in points or []}
    rows = {row["id"]: row for row in table.get("rows", [])}
    for row_id, _period in point_values:
        rows.setdefault(row_id, {"id": row_id, "cells": {}})
    result = {}
    for row_id, row in rows.items():
        def value_at(pid, allow_forecast=True):
            actual = row.get("cells", {}).get(pid, {}).get("value")
            if actual is None:
                actual = table.get("comparison_inputs", {}).get(row_id, {}).get(pid)
            if actual is not None:
                return actual, False
            return (point_values.get((row_id, pid)), True) if allow_forecast else (None, False)

        cells = {}
        for period in table.get("periods", []):
            current, predicted = value_at(period["id"])
            if current is None:
                continue
            rates = {}
            for mode, base_period in comparison_periods(period).items():
                base, base_predicted = value_at(base_period, allow_forecast=predicted)
                value, note = None, ""
                if base_period is None:
                    note = "全年数据不计算季度环比"
                elif current is None:
                    note = "本期数据缺失"
                elif base is None:
                    note = f"缺少可比基期 {base_period}"
                elif base <= 0:
                    note = "基期为零或负数，增长率不适用"
                else:
                    value = (current - base) / base * 100
                    # Guard division overflow without serializing NaN/Infinity into JSON.
                    if not math.isfinite(value):
                        value, note = None, "增长率超出可计算范围"
                rates[mode] = {"value": value, "base_period": base_period, "base_value": base,
                               "note": note, "forecast": bool(predicted or base_predicted) if value is not None else False}
            cells[period["id"]] = rates
        result[row_id] = cells
    return {"version": COMPARISON_VERSION, "unit": "%", "rows": result}


def deviations(table, forecast):
    periods = {p["id"] for p in table["periods"]}
    rows = {row["id"]: row for row in table["rows"]}
    result = []
    for point in forecast.get("points", []):
        actual = rows.get(point["row_id"], {}).get("cells", {}).get(point["period"], {})
        if point["period"] not in periods or actual.get("value") is None:
            continue
        value = actual["value"]
        delta = value - point["value"]
        result.append({**point, "actual": value, "delta": delta,
                       "delta_pct": delta / abs(point["value"]) * 100 if point["value"] else None})
    return result

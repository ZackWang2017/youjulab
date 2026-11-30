"""Explicit input contracts and auditable output formulas. Amounts are yuan."""
import math


def number(value, label):
    if isinstance(value, bool):
        raise ValueError(f"{label}必须是有限数值。")
    try:
        result = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"请填写{label}。") from None
    if not math.isfinite(result) or abs(result) > 1e18:
        raise ValueError(f"{label}超出数值范围。")
    return result


def calculate_model(model, parameters):
    if not isinstance(parameters, dict):
        raise ValueError("模型参数必须是对象。")
    expected = {field["id"] for field in model["parameters"]}
    if set(parameters) - expected:
        raise ValueError("存在未知模型参数。")
    values = {}
    for field in model["parameters"]:
        value = number(parameters.get(field["id"]), field["label"])
        if not field.get("min", -1e18) <= value <= field.get("max", 1e18):
            raise ValueError(f"{field['label']}超出允许范围。")
        values[field["id"]] = value
    result = {}
    revenue = gross = 0.0
    for segment in model["segments"]:
        key = segment["id"]
        if model["type"] == "internet":
            amount = values[f"{key}_base"] * (1 + values[f"{key}_growth"] / 100)
            formula = f"{segment['label']}上年同期收入 × (1 + 增长率)"
        else:
            amount = values[f"{key}_volume"] * values[f"{key}_price"]
            formula = f"{segment['label']}销量（吨）× 不含税实现均价（元/吨）"
        revenue += amount
        gross += amount * values[f"{key}_margin"] / 100
        result[key] = {"value": amount, "formula": formula}
    if model["type"] == "consumer":
        revenue += values["other_revenue"]
        gross += values["other_revenue"] * values["other_margin"] / 100
    operating = gross - values["operating_expenses"] - values.get("levies", 0)
    pretax = operating + values["other_pretax"]
    profit = pretax - values["income_tax"] - values["minority_profit"]
    result.update({
        "revenue": {"value": revenue, "formula": "各业务收入之和"},
        "gross_profit": {"value": gross, "formula": "各业务收入 × 对应毛利率之和"},
        "operating_profit": {"value": operating, "formula": "毛利润 - 经营费用 - 税金及附加（不含所得税）；研究口径"},
        "net_profit": {"value": profit, "formula": "经营利润 + 其他税前净损益 - 所得税 - 少数股东损益"},
    })
    return {"model_id": model["id"], "model_version": model["version"], "parameters": values, "values": result}


def common_parameters():
    return [
        {"id": "operating_expenses", "label": "经营费用（销售、管理、研发等，不重复计成本）", "unit": "元", "min": 0},
        {"id": "other_pretax", "label": "其他税前净损益（利息、投资、减值等，净收益为正）", "unit": "元"},
        {"id": "income_tax", "label": "所得税费用（收益为负）", "unit": "元"},
        {"id": "minority_profit", "label": "少数股东损益（亏损为负）", "unit": "元"},
    ]

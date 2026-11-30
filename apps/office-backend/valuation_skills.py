"""公司指标分析技能：读取与 company-service 同层级的 skills 提示词，结果写回 mcp-server。

指标的计算和存储都在 mcp-server；这里只取已算好的指标交给模型解读。
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from information_skills import _complete, _parse_json, _remote, skill_group_dir
from model_runtime import model_name

SKILL_DIR = skill_group_dir("analysis-service/company-service/valuation-tang-service")
SKILL_INDICATOR = "tang-indicator"
SKILL_OVERALL = "tang-overall"
SKILL_STANDARDS = "tang-standards"
OVERALL = "overall"
API = "/api/analysis/tang/analyses"
RESULT_LISTS = ("highlights", "risks", "follow_up")
INPUTS_NONE, INPUTS_BRIEF, INPUTS_FULL = "none", "brief", "full"


def load_skill(name: str) -> str:
    path = SKILL_DIR / f"{name}.md"
    if not path.is_file():
        raise ValueError(f"未找到价投分析技能：{name}")
    return path.read_text(encoding="utf-8")


def system_prompt(skill: str) -> str:
    """单项和整体解析共用一张评价表，接在各自的说明后面。"""
    return f"{load_skill(skill)}\n\n{load_skill(SKILL_STANDARDS)}"


def _company(analysis: dict, preliminary: dict) -> dict:
    return {
        "name": analysis.get("security_name") or "",
        "ticker_code": analysis.get("ticker_code") or "",
        "market": preliminary.get("market_label") or "",
        "currency": preliminary.get("currency") or analysis.get("currency") or "",
        "amount_unit": preliminary.get("amount_unit") or "元",
    }


def _series(indicator: dict, periods: list[dict], *, inputs: str) -> list[dict]:
    """把一个指标各期的值配上报告期；缺数据的期保留缺失原因，让模型知道不是零。

    inputs：full 带上每个输入用到的报表项目；brief 只带输入的名称和金额；none 不带。
    """
    rows = []
    for period, value in zip(periods, indicator.get("values") or []):
        row: dict[str, Any] = {"period": period.get("label") or "", "value": value.get("value")}
        if value.get("status") != "ok":
            missing = value.get("missing") or []
            row["unavailable"] = f"缺少{'、'.join(missing)}" if missing else "无法计算"
        if inputs == INPUTS_BRIEF:
            row["inputs"] = {item.get("label") or "": item.get("value") for item in value.get("inputs") or []}
        elif inputs == INPUTS_FULL:
            row["inputs"] = [
                {
                    "name": item.get("label") or "",
                    "value": item.get("value"),
                    "items": [
                        {"name": source.get("name") or "", "value": source.get("value")}
                        for source in item.get("items") or []
                    ],
                }
                for item in value.get("inputs") or []
            ]
        rows.append(row)
    return rows


def _indicator(indicator: dict, periods: list[dict], *, inputs: str) -> dict:
    return {
        "id": indicator.get("id"),
        "name": indicator.get("name") or "",
        "unit": indicator.get("unit") or "",
        "formula": indicator.get("formula") or "",
        "note": indicator.get("note") or "",
        "values": _series(indicator, periods, inputs=inputs),
    }


def build_payload(analysis: dict, indicator_id: str | None) -> tuple[str, dict]:
    """返回 (技能名, 交给模型的材料)。indicator_id 为空表示整体解析。"""
    preliminary = analysis.get("preliminary") or {}
    indicators = preliminary.get("indicators") or []
    periods = preliminary.get("periods") or []
    if not indicators or not periods:
        raise ValueError("请先完成初步分析。")
    company = _company(analysis, preliminary)
    if not indicator_id or indicator_id == OVERALL:
        return SKILL_OVERALL, {
            "company": company,
            "indicators": [_indicator(item, periods, inputs=INPUTS_BRIEF) for item in indicators],
        }
    target = next((item for item in indicators if item.get("id") == indicator_id), None)
    if target is None:
        raise ValueError("指标不存在。")
    return SKILL_INDICATOR, {
        "company": company,
        "indicator": _indicator(target, periods, inputs=INPUTS_FULL),
        "other_indicators": [
            _indicator(item, periods, inputs=INPUTS_NONE) for item in indicators if item.get("id") != indicator_id
        ],
    }


def _result(data: dict) -> dict:
    result: dict[str, Any] = {
        "rating": str(data.get("rating") or "").strip(),
        "summary": str(data.get("summary") or "").strip(),
        "analysis": str(data.get("analysis") or "").strip(),
    }
    for key in RESULT_LISTS:
        value = data.get(key)
        result[key] = [str(item).strip() for item in value if str(item).strip()] if isinstance(value, list) else []
    if not result["summary"] and not result["analysis"]:
        raise ValueError("模型没有给出解析内容。")
    return result


async def iter_tang_analyze_events(analysis_id: int, indicator_id: str | None = None) -> AsyncIterator[dict]:
    analysis = _remote("GET", f"{API}/{int(analysis_id)}")
    target = (indicator_id or "").strip() or OVERALL
    skill, payload = build_payload(analysis, target)
    async for event in _complete(system_prompt(skill), json.dumps(payload, ensure_ascii=False)):
        if event["type"] != "result":
            yield event
            continue
        result = _result(_parse_json(event["raw"]))
        name = model_name() or "模型"
        saved = _remote(
            "PUT",
            f"{API}/{int(analysis_id)}/ai",
            {"indicator_id": target, "result": result, "thinking": event["thinking"], "model_name": name},
        )
        ai = saved.get("ai") or {}
        entry = ai.get(OVERALL) if target == OVERALL else (ai.get("items") or {}).get(target)
        yield {
            "type": "done",
            "indicator_id": target,
            "result": entry or result,
            "analysis": saved,
            "thinking": event["thinking"],
            "model_name": name,
        }

"""Local model credentials, remote user-owned research data, mirrored skill directory."""
import asyncio
import json
import math
from datetime import date

from information_skills import _complete, _parse_json, _remote, skill_group_dir
from model_runtime import model_name

SKILL_DIR = skill_group_dir("analysis-service/company-service/operation-service")
API = "/api/analysis/company/operations"


def validate_institution(data, text, allowed):
    points = data.get("points") or []
    if not isinstance(points, list) or len(points) > 200:
        raise ValueError("机构预测格式无效。")
    factors = {"元": 1, "万元": 1e4, "百万元": 1e6, "亿元": 1e8}
    for point in points:
        if not isinstance(point, dict) or point.get("row_id") not in allowed:
            raise ValueError("机构预测包含未知财报项目。")
        evidence, raw = str(point.get("evidence") or ""), str(point.get("raw_number") or "")
        unit = point.get("unit")
        if not evidence or evidence not in text or not raw or raw not in evidence or unit not in factors or unit not in evidence:
            raise ValueError("机构预测缺少可验证的原文数字或单位。")
        try:
            converted = float(raw.replace(",", "")) * factors[unit]
            value = float(point["value"])
        except (ValueError, TypeError, KeyError):
            raise ValueError("机构预测数字无效。") from None
        if not math.isfinite(value) or not math.isclose(value, converted, rel_tol=1e-9, abs_tol=.01):
            raise ValueError("机构预测数字与原文单位换算不一致。")
    if not points:
        raise ValueError("来源没有可用于当前期间的机构预测，请更换报告或手工填写。")
    return data


async def iter_operation_events(body):
    aid = body["analysis_id"]
    item = await asyncio.to_thread(_remote, "GET", f"{API}/{aid}")
    action = body["action"]
    table = item.get("snapshot") or {}
    # Send core comparable statements, not all ten years of the full template.
    targets = set((table.get("targets") or {}).values())
    allowed = targets | {r["id"] for r in table.get("rows", []) if r.get("source_type") == "company" and not r.get("hidden")}
    periods = [p["id"] for p in table.get("periods", [])][-12:]
    payload = {"company": {key: item.get(key) for key in ("ticker_code", "security_name")},
               "currency": table.get("currency"), "period": body.get("period"),
               "history": [{"id": r["id"], "name": r["name"], "cells": {p: r["cells"].get(p) for p in periods}} for r in table.get("rows", []) if r["id"] in targets]}
    if action == "assumptions":
        model = next((m for m in item.get("models", []) if m["id"] == body.get("model_id")), None)
        if model is None:
            raise ValueError("模型不适用于该公司。")
        payload["model"] = model
        payload["material"] = body.get("text", "")
    elif action == "deviation":
        payload = await asyncio.to_thread(_remote, "GET", f"{API}/{aid}/deviation/{body.get('forecast_id') or 0}")
        if not payload.get("items"):
            raise ValueError("尚无可比较的实际数据，请先补全财报或选择其他预测版本。")
    elif action == "institution":
        text = body.get("text", "").strip()
        if not text and body.get("url"):
            yield {"type": "progress", "text": "正在读取机构预测来源…"}
            page = await asyncio.to_thread(_remote, "POST", "/api/local-tools/read-page", {"url": body["url"]})
            text = str(page.get("text") or page.get("content") or "") or "\n".join(str(s.get("text") or "") for s in page.get("sections", []))
        if not text:
            raise ValueError("请填写报告链接或粘贴预测原文。")
        payload["source_text"] = text[:40000]
        payload["allowed_rows"] = [{"id": r["id"], "name": r["name"]} for r in table.get("rows", []) if r["id"] in allowed and not r.get("hidden")]
    else:
        raise ValueError("未知经营预测技能。")
    prompt = (SKILL_DIR / f"{action}.md").read_text(encoding="utf-8")
    async for event in _complete(prompt, json.dumps(payload, ensure_ascii=False)):
        if event["type"] != "result":
            yield event
            continue
        result = _parse_json(event["raw"])
        if action == "institution":
            result = validate_institution(result, payload["source_text"], {row["id"] for row in payload["allowed_rows"]})
        yield {"type": "done", "result": result, "model_name": model_name()}

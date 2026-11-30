"""分析网页的模型技能。数据在本进程里读写，只把提示词交给用户自己的模型。"""
from __future__ import annotations

import json
import math
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx

import account_service
import company_operation_service
import information_service
import valuation_tang_service
import website_crawler_service

ROOT = Path(__file__).resolve().parents[2]
KEYWORD_SKILLS = {
    "finance_api": "finance-api-keywords",
    "finance_rss": "finance-rss-keywords",
}


def _skill(group: str, name: str) -> str:
    path = ROOT / "skills" / group / f"{name}.md"
    if not path.is_file():
        raise ValueError(f"未找到技能：{name}")
    return path.read_text(encoding="utf-8")


def _parse_json(raw: str) -> dict:
    text = (raw or "").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("模型未返回可用的 JSON。") from exc
    if not isinstance(data, dict):
        raise ValueError("模型未返回对象。")
    return data


async def _complete(owner: str, system: str, user: str) -> AsyncIterator[dict]:
    base, name, key = account_service.model_credentials(owner)
    if not base or not name or not key:
        raise ValueError("请先在设置中保存自有 DeepSeek API Key。")
    payload = {
        "model": name,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": True,
        "thinking": {"type": "enabled"},
        "reasoning_effort": "high",
        "response_format": {"type": "json_object"},
    }
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    raw = ""
    thinking = ""
    timeout = httpx.Timeout(15.0, read=180.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", f"{base}/chat/completions", headers=headers, json=payload) as response:
            if response.is_error:
                detail = (await response.aread()).decode("utf-8", "replace")[:400]
                raise ValueError(f"模型接口返回 HTTP {response.status_code}。{detail}")
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    if data == "[DONE]":
                        break
                    continue
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                delta = ((chunk.get("choices") or [{}])[0].get("delta") or {})
                reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                if reasoning:
                    thinking += str(reasoning)
                    yield {"type": "thinking", "text": str(reasoning)}
                text = delta.get("content")
                if text:
                    raw += str(text)
    yield {"type": "result", "raw": raw, "thinking": thinking.strip(), "model_name": name}


async def iter_keyword_events(owner: str, kind: str, description: str, extra: dict | None = None) -> AsyncIterator[dict]:
    skill = KEYWORD_SKILLS.get(kind)
    if not skill:
        raise ValueError("该类型不支持 AI 生成关键字。")
    text = (description or "").strip()
    if not text:
        raise ValueError("请先描述期望的关键字。")
    extra = extra or {}
    payload: dict[str, Any] = {"description": text}
    current = str(extra.get("keywords") or extra.get("current_keywords") or "").strip()
    revision = str(extra.get("revision") or "").strip()
    if current:
        payload["current_keywords"] = current
    if revision:
        payload["revision"] = revision
    async for event in _complete(owner, _skill("information-skills", skill), json.dumps(payload, ensure_ascii=False)):
        if event["type"] != "result":
            yield event
            continue
        data = _parse_json(event["raw"])
        keywords = str(data.get("keywords") or "").strip()
        if not keywords:
            raise ValueError("模型没有给出关键字。")
        yield {"type": "done", "keywords": keywords, "thinking": event["thinking"], "model_name": event["model_name"]}


async def iter_impact_events(owner: str, group_id: int, item_ids: list[int] | None = None) -> AsyncIterator[dict]:
    listed = information_service.list_items(owner, int(group_id), today_only=True)
    items = listed.get("items") or []
    if item_ids:
        wanted = {int(item_id) for item_id in item_ids}
        items = [item for item in items if int(item.get("id") or 0) in wanted]
    if not items:
        raise ValueError("没有可判断的资讯。")
    compact = [
        {"id": item["id"], "title": item.get("title") or "", "summary": item.get("summary") or "",
         "source_name": item.get("source_name") or "", "source_kind": item.get("source_kind") or ""}
        for item in items
    ]
    async for event in _complete(owner, _skill("information-skills", "item-impact"), json.dumps({"items": compact}, ensure_ascii=False)):
        if event["type"] != "result":
            yield event
            continue
        data = _parse_json(event["raw"])
        rows = data.get("items") if isinstance(data.get("items"), list) else []
        saved = []
        allowed = {int(item["id"]) for item in items}
        for row in rows:
            if not isinstance(row, dict) or not row.get("id") or int(row["id"]) not in allowed:
                continue
            impact = str(row.get("impact") or "").strip()
            if impact:
                saved.append(information_service.save_impact(owner, int(row["id"]), impact))
        yield {"type": "done", "items": saved, "thinking": event["thinking"], "model_name": event["model_name"]}


async def iter_analyze_events(owner: str, item_id: int) -> AsyncIterator[dict]:
    item = information_service.get_item(owner, int(item_id))
    url = str(item.get("url") or "").strip()
    page: dict[str, Any] = {"error": "没有原文链接。", "title": "", "sections": []}
    if url:
        page = website_crawler_service.read_web_page(url)
    payload = {
        "title": item.get("title") or "", "url": url, "source_name": item.get("source_name") or "",
        "published_at": item.get("published_at") or "", "page": page,
    }
    async for event in _complete(owner, _skill("information-skills", "item-analysis"), json.dumps(payload, ensure_ascii=False)):
        if event["type"] != "result":
            yield event
            continue
        data = _parse_json(event["raw"])
        analysis = {
            "summary": str(data.get("summary") or ""),
            "performance": str(data.get("performance") or ""),
            "financial": str(data.get("financial") or ""),
        }
        saved = information_service.save_analysis(owner, int(item_id), analysis)
        yield {"type": "done", "item": saved, "analysis": analysis, "thinking": event["thinking"], "model_name": event["model_name"]}


def _review_refs(rows: list, items: list[dict]) -> list[dict]:
    by_id = {int(item["id"]): item for item in items if item.get("id")}
    used: set[int] = set()
    refs: list[dict] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        item = by_id.get(int(row.get("id") or 0))
        if not item:
            continue
        sentiment = str(row.get("sentiment") or "中性").strip()
        if sentiment not in {"利好", "利空", "中性"}:
            sentiment = "中性"
        used.add(int(item["id"]))
        refs.append({"id": int(item["id"]), "title": item.get("title") or "", "url": item.get("url") or "", "sentiment": sentiment})
    for item in items:
        item_id = int(item.get("id") or 0)
        if item_id and item_id not in used:
            refs.append({"id": item_id, "title": item.get("title") or "", "url": item.get("url") or "", "sentiment": "中性"})
    return refs


async def iter_review_events(owner: str, group_id: int) -> AsyncIterator[dict]:
    gid = int(group_id)
    listed = information_service.list_items(owner, gid, today_only=True, for_review=True)
    summary = information_service.today_summary(owner, gid)
    items = listed.get("items") or []
    payload = {
        "date": summary.get("date"),
        "group": listed.get("group") or summary.get("group"),
        "items": [
            {"id": item.get("id"), "title": item.get("title") or "", "source_name": item.get("source_name") or "",
             "published_at": item.get("published_at") or "", "url": item.get("url") or "",
             "impact": item.get("impact") or "", "analysis": item.get("analysis")}
            for item in items
        ],
    }
    async for event in _complete(owner, _skill("information-skills", "daily-review"), json.dumps(payload, ensure_ascii=False)):
        if event["type"] != "result":
            yield event
            continue
        data = _parse_json(event["raw"])
        sentiment = str(data.get("sentiment") or "中性").strip()
        if sentiment not in {"利好", "利空", "中性"}:
            sentiment = "中性"
        saved = information_service.save_review(owner, gid, {
            "review_date": summary.get("date"),
            "success_count": len(items),
            "fail_count": 0,
            "sentiment": sentiment,
            "content": str(data.get("content") or "").strip(),
            "item_refs": _review_refs(data.get("items") if isinstance(data.get("items"), list) else [], items),
        })
        yield {"type": "done", "review": saved, "thinking": event["thinking"], "model_name": event["model_name"]}


def _series(indicator: dict, periods: list[dict], inputs: str) -> list[dict]:
    rows = []
    for period, value in zip(periods, indicator.get("values") or []):
        row: dict[str, Any] = {"period": period.get("label") or "", "value": value.get("value")}
        if value.get("status") != "ok":
            missing = value.get("missing") or []
            row["unavailable"] = f"缺少{'、'.join(missing)}" if missing else "无法计算"
        if inputs == "brief":
            row["inputs"] = {item.get("label") or "": item.get("value") for item in value.get("inputs") or []}
        elif inputs == "full":
            row["inputs"] = [
                {"name": item.get("label") or "", "value": item.get("value"),
                 "items": [{"name": source.get("name") or "", "value": source.get("value")} for source in item.get("items") or []]}
                for item in value.get("inputs") or []
            ]
        rows.append(row)
    return rows


def _indicator(indicator: dict, periods: list[dict], inputs: str) -> dict:
    return {
        "id": indicator.get("id"), "name": indicator.get("name") or "", "unit": indicator.get("unit") or "",
        "formula": indicator.get("formula") or "", "note": indicator.get("note") or "",
        "values": _series(indicator, periods, inputs),
    }


async def iter_tang_events(owner: str, analysis_id: int, indicator_id: str | None = None) -> AsyncIterator[dict]:
    analysis = valuation_tang_service.get_analysis(owner, int(analysis_id))
    preliminary = analysis.get("preliminary") or {}
    indicators = preliminary.get("indicators") or []
    periods = preliminary.get("periods") or []
    if not indicators or not periods:
        raise ValueError("请先完成初步分析。")
    company = {
        "name": analysis.get("security_name") or "",
        "ticker_code": analysis.get("ticker_code") or "",
        "market": preliminary.get("market_label") or "",
        "currency": preliminary.get("currency") or analysis.get("currency") or "",
        "amount_unit": preliminary.get("amount_unit") or "元",
    }
    target = (indicator_id or "").strip() or "overall"
    if target == "overall":
        skill = "tang-overall"
        payload = {"company": company, "indicators": [_indicator(item, periods, "brief") for item in indicators]}
    else:
        chosen = next((item for item in indicators if item.get("id") == target), None)
        if chosen is None:
            raise ValueError("指标不存在。")
        skill = "tang-indicator"
        payload = {
            "company": company,
            "indicator": _indicator(chosen, periods, "full"),
            "other_indicators": [_indicator(item, periods, "none") for item in indicators if item.get("id") != target],
        }
    group = "analysis-service/company-service/valuation-tang-service"
    prompt = f"{_skill(group, skill)}\n\n{_skill(group, 'tang-standards')}"
    async for event in _complete(owner, prompt, json.dumps(payload, ensure_ascii=False)):
        if event["type"] != "result":
            yield event
            continue
        data = _parse_json(event["raw"])
        result = {
            "rating": str(data.get("rating") or "").strip(),
            "summary": str(data.get("summary") or "").strip(),
            "analysis": str(data.get("analysis") or "").strip(),
        }
        for key in ("highlights", "risks", "follow_up"):
            value = data.get(key)
            result[key] = [str(item).strip() for item in value if str(item).strip()] if isinstance(value, list) else []
        if not result["summary"] and not result["analysis"]:
            raise ValueError("模型没有给出解析内容。")
        saved = valuation_tang_service.save_ai(owner, int(analysis_id), {
            "indicator_id": target, "result": result, "thinking": event["thinking"], "model_name": event["model_name"],
        })
        ai = saved.get("ai") or {}
        entry = ai.get("overall") if target == "overall" else (ai.get("items") or {}).get(target)
        yield {"type": "done", "indicator_id": target, "result": entry or result, "analysis": saved,
               "thinking": event["thinking"], "model_name": event["model_name"]}


async def iter_operation_events(owner: str, body: dict) -> AsyncIterator[dict]:
    aid = body.get("analysis_id")
    item = company_operation_service.get(owner, aid)
    action = body.get("action")
    table = item.get("snapshot") or {}
    targets = set((table.get("targets") or {}).values())
    allowed = targets | {row["id"] for row in table.get("rows", []) if row.get("source_type") == "company" and not row.get("hidden")}
    periods = [period["id"] for period in table.get("periods", [])][-12:]
    payload: dict[str, Any] = {
        "company": {key: item.get(key) for key in ("ticker_code", "security_name")},
        "currency": table.get("currency"), "period": body.get("period"),
        "history": [{"id": row["id"], "name": row["name"], "cells": {period: row["cells"].get(period) for period in periods}}
                    for row in table.get("rows", []) if row["id"] in targets],
    }
    if action == "assumptions":
        model = next((row for row in item.get("models", []) if row["id"] == body.get("model_id")), None)
        if model is None:
            raise ValueError("模型不适用于该公司。")
        payload["model"] = model
        payload["material"] = body.get("text", "")
    elif action == "deviation":
        payload = company_operation_service.deviation(owner, aid, body.get("forecast_id") or 0)
        if not payload.get("items"):
            raise ValueError("尚无可比较的实际数据，请先补全财报或选择其他预测版本。")
    elif action == "institution":
        text = str(body.get("text") or "").strip()
        if not text and body.get("url"):
            yield {"type": "progress", "text": "正在读取机构预测来源…"}
            page = website_crawler_service.read_web_page(str(body["url"]))
            text = str(page.get("text") or page.get("content") or "") or "\n".join(str(section.get("text") or "") for section in page.get("sections", []))
        if not text:
            raise ValueError("请填写报告链接或粘贴预测原文。")
        payload["source_text"] = text[:40000]
        payload["allowed_rows"] = [{"id": row["id"], "name": row["name"]} for row in table.get("rows", []) if row["id"] in allowed and not row.get("hidden")]
    else:
        raise ValueError("未知经营预测技能。")
    prompt = _skill("analysis-service/company-service/operation-service", str(action))
    async for event in _complete(owner, prompt, json.dumps(payload, ensure_ascii=False)):
        if event["type"] != "result":
            yield event
            continue
        result = _parse_json(event["raw"])
        if action == "institution":
            result = _validate_institution(result, payload["source_text"], {row["id"] for row in payload["allowed_rows"]})
        yield {"type": "done", "result": result, "model_name": event["model_name"]}


def _validate_institution(data: dict, text: str, allowed: set) -> dict:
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

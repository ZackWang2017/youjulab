"""价投个股分析：创建分析、执行初步分析、收藏、入池和保存 AI 解析。

初步分析按股票代码识别市场（A 股 / 港股 / 美股），补齐财报后用对应市场的标准报表项目计算指标。
财报的抓取和标准化由 financial-data-service 负责，这里只调用它的服务层。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import security_search_service
import statement_ensure
import statement_refresh
import statement_service
import valuation_tang_indicators as indicators
import valuation_tang_repository as repository

MAX_NAME = 60
MAX_AI_TEXT = 8000
MAX_AI_LIST = 8
MAX_AI_LIST_ITEM = 400
AI_RATINGS = ("优秀", "良好", "一般", "较差", "无法判断")
HIGHLIGHT_IDS = ("roe", "gross_margin", "interest_debt_ratio", "ocf_to_profit")
OVERALL = "overall"


class ValuationError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _require(owner_id: str, analysis_id: int) -> dict:
    analysis = repository.get_analysis(owner_id, analysis_id)
    if analysis is None:
        raise ValuationError("分析记录不存在。", 404)
    preliminary = analysis.get("preliminary")
    note = str(preliminary.get("data_note") or "") if isinstance(preliminary, dict) else ""
    if note and repository.is_note_dismissed(owner_id, analysis_id, note):
        analysis["preliminary"] = {**preliminary, "data_note": ""}
    return analysis


# ---------------------------------------------------------------------------
# 列表、创建、删除
# ---------------------------------------------------------------------------

def list_analyses(owner_id: str, *, favorites_only: bool = False) -> dict:
    return {
        "analyses": repository.list_analyses(owner_id, favorites_only=favorites_only),
        "groups": repository.list_groups(owner_id),
    }


def get_analysis(owner_id: str, analysis_id: int) -> dict:
    return _require(owner_id, analysis_id)


def dismiss_data_note(owner_id: str, analysis_id: int, payload: dict) -> dict:
    """同一条财报提示关掉后保持关闭。提示文字变了才会再出现。"""
    analysis = _require(owner_id, analysis_id)
    current = str((analysis.get("preliminary") or {}).get("data_note") or "")
    requested = str(payload.get("note") or "")
    if not current or requested != current:
        raise ValuationError("提示已更新，请刷新后再关闭。", 409)
    repository.dismiss_note(owner_id, analysis_id, current)
    return _require(owner_id, analysis_id)


def create_analysis(owner_id: str, payload: dict) -> dict:
    raw_ticker = _text(payload.get("ticker_code"), 32)
    if not raw_ticker:
        raise ValuationError("请选择股票。")
    try:
        ticker_code, market_code = statement_ensure.resolve_statement_ticker(raw_ticker)
        market_class = indicators.market_class_for(market_code)
    except ValueError as exc:
        raise ValuationError(str(exc)) from None
    security = security_search_service.lookup_security(ticker_code)
    if security is None:
        raise ValuationError(f"证券库里没有 {ticker_code}，请从搜索结果中选择股票。")
    security_name = _text(payload.get("security_name"), 128) or str(security.get("name") or "")
    name = _text(payload.get("name"), MAX_NAME) or f"{security_name or ticker_code} 指标分析"
    return repository.create_analysis(
        owner_id,
        name=name,
        ticker_code=ticker_code,
        security_name=security_name,
        market_code=market_code,
        market_class=market_class,
    )


def delete_analysis(owner_id: str, analysis_id: int) -> None:
    if not repository.delete_analysis(owner_id, analysis_id):
        raise ValuationError("分析记录不存在。", 404)


# ---------------------------------------------------------------------------
# 第一步：初步分析
# ---------------------------------------------------------------------------

def _refresh_if_stale(ticker_code: str) -> str:
    """库里已有财报时，顺带检查远程有没有更新的报告期。检查失败不影响用已有数据分析。"""
    try:
        results = statement_refresh.refresh_existing_statements([ticker_code])
    except Exception:  # noqa: BLE001
        return ""
    for item in results:
        if item.get("action") == statement_refresh.ACTION_REFRESH:
            return f"已更新到最新报告期（{item.get('reason') or ''}）。"
    return ""


def _highlights(result: dict) -> dict:
    periods = result.get("periods") or []
    if not periods:
        return {}
    by_id = {item["id"]: item for item in result["indicators"]}
    highlights = []
    for indicator_id in HIGHLIGHT_IDS:
        item = by_id.get(indicator_id)
        if not item or not item["values"]:
            continue
        highlights.append({
            "id": indicator_id,
            "name": item["name"],
            "unit": item["unit"],
            "value": item["values"][0]["value"],
        })
    return {"period": periods[0]["label"], "highlights": highlights}


def run_preliminary(owner_id: str, analysis_id: int) -> dict:
    analysis = _require(owner_id, analysis_id)
    ticker_code = analysis["ticker_code"]
    market_code = analysis["market_code"]
    try:
        indicators.market_class_for(market_code)
    except ValueError as exc:
        raise ValuationError(str(exc)) from None

    sync = statement_ensure.ensure_statements(ticker_code)
    if sync["status"] == "unavailable":
        raise ValuationError(sync["message"] or f"没有 {ticker_code} 的财报，无法分析。", 422)
    message = sync["message"]
    if sync["status"] == "ready":
        message = _refresh_if_stale(ticker_code)
    currency = statement_ensure.ensure_statement_currency(ticker_code, market_code) or ""

    rows = statement_service.query_financial_statements(ticker_code=ticker_code)
    result = indicators.compute_indicators(market_code, rows)
    if not result["periods"]:
        raise ValuationError(f"{ticker_code} 的财报没有可用于计算的报告期。", 422)

    preliminary = {
        "ticker_code": ticker_code,
        "security_name": analysis["security_name"],
        "market_code": market_code,
        "currency": currency,
        "amount_unit": "元",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_note": message,
        **result,
    }
    if message and repository.is_note_dismissed(owner_id, analysis_id, message):
        preliminary["data_note"] = ""
    repository.save_preliminary(
        owner_id,
        analysis_id,
        preliminary=preliminary,
        summary=_highlights(result),
        currency=currency,
    )
    return _require(owner_id, analysis_id)


# ---------------------------------------------------------------------------
# 收藏、入池
# ---------------------------------------------------------------------------

def set_favorite(owner_id: str, analysis_id: int, payload: dict) -> dict:
    _require(owner_id, analysis_id)
    if not bool(payload.get("favorited", True)):
        repository.set_favorite(owner_id, analysis_id, None)
        return _require(owner_id, analysis_id)
    raw_group = payload.get("group_id")
    if raw_group in (None, ""):
        group = repository.default_group(owner_id)
    else:
        try:
            group = repository.get_group(owner_id, int(raw_group))
        except (TypeError, ValueError):
            group = None
        if group is None:
            raise ValuationError("收藏夹不存在。", 404)
    repository.set_favorite(owner_id, analysis_id, group["id"])
    return _require(owner_id, analysis_id)


def set_in_pool(owner_id: str, analysis_id: int, payload: dict) -> dict:
    _require(owner_id, analysis_id)
    repository.set_in_pool(owner_id, analysis_id, bool(payload.get("in_pool", True)))
    return _require(owner_id, analysis_id)


# ---------------------------------------------------------------------------
# AI 解析结果
# ---------------------------------------------------------------------------

def _text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    cleaned = [_text(item, MAX_AI_LIST_ITEM) for item in value]
    return [item for item in cleaned if item][:MAX_AI_LIST]


def _clean_ai_result(result: Any) -> dict:
    if not isinstance(result, dict):
        raise ValuationError("AI 解析结果格式不正确。")
    rating = _text(result.get("rating"), 16)
    cleaned = {
        "rating": rating if rating in AI_RATINGS else "无法判断",
        "summary": _text(result.get("summary"), 600),
        "analysis": _text(result.get("analysis"), MAX_AI_TEXT),
        "highlights": _text_list(result.get("highlights")),
        "risks": _text_list(result.get("risks")),
        "follow_up": _text_list(result.get("follow_up")),
    }
    if not cleaned["summary"] and not cleaned["analysis"]:
        raise ValuationError("AI 解析结果为空。")
    return cleaned


def save_ai(owner_id: str, analysis_id: int, payload: dict) -> dict:
    """保存一次 AI 解析。indicator_id 为空或 overall 表示整体解析，否则是单项指标的解析。"""
    analysis = _require(owner_id, analysis_id)
    if not (analysis.get("preliminary") or {}).get("indicators"):
        raise ValuationError("请先完成初步分析。", 409)
    indicator_id = _text(payload.get("indicator_id"), 64) or OVERALL
    if indicator_id != OVERALL and indicator_id not in indicators.INDICATOR_IDS:
        raise ValuationError("指标不存在。", 404)
    entry = {
        **_clean_ai_result(payload.get("result")),
        "thinking": _text(payload.get("thinking"), MAX_AI_TEXT),
        "model_name": _text(payload.get("model_name"), 80),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    ai = dict(analysis.get("ai") or {})
    if indicator_id == OVERALL:
        ai[OVERALL] = entry
    else:
        items = dict(ai.get("items") or {})
        items[indicator_id] = entry
        ai["items"] = items
    repository.save_ai(owner_id, analysis_id, ai)
    return _require(owner_id, analysis_id)

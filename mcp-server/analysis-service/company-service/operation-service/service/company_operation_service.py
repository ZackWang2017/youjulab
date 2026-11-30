"""Company operating research: shared statements, isolated models and forecast history."""
from datetime import datetime, timezone
from urllib.parse import urlparse

import company_operation_repository as repository
import company_operation_table as tables
import company_report_items as report_items
import operation_models
import standard_item_repository as standard_items
import statement_ensure
import statement_refresh
import statement_service
from operation_models.base import number
from valuation_tang_service import ValuationError


def require(owner, aid):
    result = repository.get_analysis(owner, aid)
    if result is None:
        raise ValuationError("经营预测不存在或无权访问。", 404)
    profile = result.pop("report_profile")
    result["report_revision"] = profile["revision"]
    result["snapshot"] = report_items.apply_profile(result["snapshot"], profile["snapshot"])
    return result


def get(owner, aid):
    result = require(owner, aid)
    result["models"] = operation_models.catalog(result["ticker_code"])
    if result["snapshot"].get("periods"):
        projections = repository.get_comparisons(owner, aid, result["revision"])
        ids = {0, *(forecast["id"] for forecast in result["forecasts"])}
        if set(projections) != ids or any(p.get("version") != tables.COMPARISON_VERSION for p in projections.values()):
            projections = {0: tables.comparisons(result["snapshot"])}
            projections.update({f["id"]: tables.comparisons(result["snapshot"], f["snapshot"]["points"]) for f in result["forecasts"]})
            repository.save_comparisons(owner, aid, result["revision"], projections)
        result["snapshot"]["comparisons"] = projections[0]
        for forecast in result["forecasts"]:
            forecast["comparisons"] = projections[forecast["id"]]
    hidden = repository.dismissed_notes(owner, aid)
    result["snapshot"]["notes"] = [note for note in result["snapshot"].get("notes", []) if repository.note_hash(note) not in hidden]
    return result


def dismiss_notes(owner, aid, body):
    item = require(owner, aid)
    requested = body.get("notes")
    if not isinstance(requested, list) or any(not isinstance(note, str) for note in requested):
        raise ValuationError("关闭提示的内容无效。")
    allowed = set(item["snapshot"].get("notes", []))
    if any(note not in allowed for note in requested):
        raise ValuationError("提示已更新，请刷新后再关闭。", 409)
    repository.dismiss_notes(owner, aid, requested)
    return get(owner, aid)


def update_report_items(owner, aid, body):
    item = require(owner, aid)
    _revision(item, body)
    if type(body.get("report_revision")) is not int or body["report_revision"] != item["report_revision"]:
        raise ValuationError("公司报表项目已在其他会话修改，请刷新后重试。", 409)
    stored = repository.get_analysis(owner, aid)["report_profile"]
    profile = report_items.update_profile(item["snapshot"], stored["snapshot"], body)
    if not repository.save_report_profile(owner, item["ticker_code"], profile, body["report_revision"]):
        raise ValuationError("公司报表项目已在其他会话修改，请刷新后重试。", 409)
    return get(owner, aid)


def create(owner, body):
    ticker, market = statement_ensure.resolve_statement_ticker(str(body.get("ticker_code") or ""))
    if market not in {"SH", "SZ", "BJ", "HK"}:
        raise ValuationError("首版经营预测支持 A 股与港股；美股非自然财年和单季度口径后续适配。")
    years = body.get("years", 5)
    if type(years) is not int or years not in (5, 10) or type(body.get("quarters", False)) is not bool:
        raise ValuationError("历史年度仅支持近5年或近10年，季度选项必须是开关。")
    name = str(body.get("name") or f"{ticker} 经营预测").strip()
    security_name = str(body.get("security_name") or ticker).strip()
    if not name or len(name) > 120 or len(security_name) > 128:
        raise ValuationError("预测名称或股票名称过长。")
    aid = repository.create(owner, name, ticker, security_name, years, body.get("quarters", False))
    return get(owner, aid)


def refresh(owner, aid):
    item = require(owner, aid)
    ticker = item["ticker_code"]
    sync = statement_ensure.ensure_statements(ticker)
    notes = []
    if sync["status"] == "unavailable":
        notes.append(sync.get("message") or "远程暂未返回财报。")
    elif sync["status"] == "ready":
        refreshed = statement_refresh.refresh_existing_statements([ticker], force=True)
        notes.extend(str(entry.get("reason") or "") for entry in refreshed)
    market = ticker.rsplit(".", 1)[1]
    standard_items.backfill_statement_items(ticker)
    currency = statement_ensure.ensure_statement_currency(ticker, market)
    raw = statement_service.query_financial_statements(ticker_code=ticker, currency_unit="元")
    template = standard_items.list_standard_items(standard_items.market_class(market))
    snapshot = tables.build_table(raw, template, years=item["years"], quarters=item["quarters"])
    snapshot.update({"currency": currency or "", "updated_at": datetime.now(timezone.utc).isoformat(),
                     "notes": notes, "basis": "利润及现金流为单季度；资产负债为期末余额；缺失不填零。"})
    missing = [p["label"] for p in snapshot["periods"] if not p["reported"] and p["year"] < snapshot["year"]]
    if missing:
        snapshot["notes"].append("数据源尚缺报告期：" + "、".join(missing))
    if not raw:
        snapshot["notes"].append("未获取到财报；已保留预测记录，可稍后再次补全。")
    dismissed = repository.dismissed_notes(owner, aid)
    snapshot["notes"] = [note for note in snapshot["notes"] if repository.note_hash(note) not in dismissed]
    if not repository.save_snapshot(owner, aid, snapshot, item["revision"]):
        raise ValuationError("财报或预测已在其他会话更新，请刷新后重试。", 409)
    return get(owner, aid)


def _revision(item, body):
    if type(body.get("revision")) is not int or body["revision"] != item["revision"]:
        raise ValuationError("预测记录已更新，请刷新后重新生成预览。", 409)


def preview(owner, aid, body):
    item = require(owner, aid)
    _revision(item, body)
    table = item["snapshot"]
    if not table.get("periods"):
        raise ValuationError("请先加载财报数据。")
    period = next((p for p in table["periods"] if p["id"] == body.get("period") and p["year"] == table["year"]), None)
    if period is None:
        raise ValuationError("请选择今年的季度或全年。")
    mode = body.get("mode")
    assumptions = str(body.get("assumptions") or "").strip()
    if not assumptions or len(assumptions) > 20000:
        raise ValuationError("请填写预测依据和假设（不超过2万字）。")
    allowed_rows = {row["id"]: row for row in table["rows"]}
    snapshot = {"mode": mode, "period": period["id"], "assumptions": assumptions, "points": [],
                "basis": "IFRS/中国会计准则；模型经营利润为研究口径，不自动等同报表营业利润",
                "scenario": str(body.get("scenario") or "基准")[:40], "input_revision": item["revision"]}
    if mode == "model":
        computed = operation_models.calculate(body.get("model_id"), item["ticker_code"], body.get("parameters"))
        snapshot.update({key: computed[key] for key in ("model_id", "model_version", "parameters")})
        for target, output in computed["values"].items():
            row_id = table["targets"].get(target)
            if not row_id:
                row_id = f"segment:{target}"
                allowed_rows[row_id] = {"name": next((s["label"] for m in operation_models.catalog(item["ticker_code"]) for s in m["segments"] if s["id"] == target), target), "cells": {}}
            snapshot["points"].append({"row_id": row_id, "period": period["id"], "value": output["value"], "formula": output["formula"]})
    elif mode in {"manual", "institution"}:
        points = body.get("points")
        if not isinstance(points, list) or not 1 <= len(points) <= 200:
            raise ValuationError("请填写1至200个预测数据。")
        for point in points:
            if not isinstance(point, dict) or point.get("row_id") not in allowed_rows:
                raise ValuationError("预测财报项目无效。")
            if allowed_rows[point["row_id"]].get("hidden"):
                raise ValuationError("该项目已从公司报表删除，请恢复后再录入新的预测。")
            snapshot["points"].append({"row_id": point["row_id"], "period": period["id"], "value": number(point.get("value"), "预测值"), "formula": "手工录入" if mode == "manual" else "机构预测原值"})
        if mode == "institution":
            source = body.get("source") or {}
            if not isinstance(source, dict):
                raise ValuationError("机构来源格式错误。")
            url = str(source.get("url") or "")
            if urlparse(url).scheme not in {"https", "http"} or not urlparse(url).hostname:
                raise ValuationError("请提供机构预测来源链接。")
            institution = str(source.get("institution") or "").strip()
            try:
                published = datetime.fromisoformat(str(source.get("published_at") or "")).date()
            except ValueError:
                raise ValuationError("请填写机构预测发布日期。") from None
            if not institution or published > datetime.now().date():
                raise ValuationError("机构名称或发布日期无效。")
            snapshot["source"] = {"institution": institution[:200], "url": url[:4096], "published_at": published.isoformat(), "kind": "consensus" if source.get("kind") == "consensus" else "institution"}
    else:
        raise ValuationError("请选择模型、手工或机构预测。")
    seen = set()
    for point in snapshot["points"]:
        if point["row_id"] in seen:
            raise ValuationError("预测项目重复。")
        seen.add(point["row_id"])
        row = allowed_rows[point["row_id"]]
        if row.get("cells", {}).get(period["id"], {}).get("value") is not None:
            raise ValuationError("该期间已有实际数据，不允许覆盖为预测。")
        point["name"] = row["name"]
        number(point["value"], point["name"])
    return snapshot


def commit(owner, aid, body):
    snapshot = preview(owner, aid, body)  # Recalculate server-side; never trust client output.
    snapshot["created_at"] = datetime.now(timezone.utc).isoformat()
    item = require(owner, aid)
    origin = {key: value for key, value in snapshot.items() if key != "points"}
    for point in snapshot["points"]:
        point["origin"] = origin
    # A version is a complete scenario snapshot, so forecasting Q4 does not hide an earlier Q3 forecast.
    previous = next((f["snapshot"] for f in item["forecasts"] if f["snapshot"].get("scenario") == snapshot["scenario"]), None)
    if previous:
        replacing = {(point["row_id"], point["period"]) for point in snapshot["points"]}
        snapshot["points"].extend(point for point in previous["points"]
                                  if (point["row_id"], point["period"]) not in replacing and not point.get("annual_rollup"))
    table = item["snapshot"]
    rows = {row["id"]: row for row in table["rows"]}
    year = table["year"]
    fy = f"{year}FY"
    for row_id in {point["row_id"] for point in snapshot["points"]}:
        row = rows.get(row_id)
        if not row or row["category"] == "资产负债表" or row.get("cells", {}).get(fy, {}).get("value") is not None:
            continue
        if any(p["row_id"] == row_id and p["period"] == fy for p in snapshot["points"]):
            continue
        parts = []
        for q in range(1, 5):
            period = f"{year}Q{q}"
            actual = row.get("cells", {}).get(period, {})
            point = next((p for p in snapshot["points"] if p["row_id"] == row_id and p["period"] == period), None)
            value = actual.get("value") if actual.get("value") is not None else point.get("value") if point else None
            if value is None:
                break
            parts.append({"period": period, "value": value, "kind": "actual" if actual.get("value") is not None else "forecast"})
        if len(parts) == 4:
            snapshot["points"].append({"row_id": row_id, "period": fy, "name": row["name"], "value": sum(p["value"] for p in parts),
                                       "formula": "四个单季度之和（含实际及预测）", "annual_rollup": True, "inputs": parts, "origin": origin})
    if not repository.add_forecast(owner, aid, snapshot, body["revision"]):
        raise ValuationError("预测记录已更新，请重新预览。", 409)
    return get(owner, aid)


def deviation(owner, aid, fid):
    item = require(owner, aid)
    forecast = next((f for f in item["forecasts"] if f["id"] == fid), None)
    if forecast is None:
        raise ValuationError("预测版本不存在。", 404)
    return {"forecast_id": fid, "created_at": forecast["created_at"], "assumptions": forecast["snapshot"]["assumptions"],
            "items": tables.deviations(item["snapshot"], forecast["snapshot"]), "company": item["security_name"]}

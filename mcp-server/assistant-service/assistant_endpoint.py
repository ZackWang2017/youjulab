"""分析网页的模型流：/api/assistant/*。身份来自账号 JWT。"""
from __future__ import annotations

import json

from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse

import assistant_skills as skills
from account_jwt import current_sub, verify_bearer
from account_service import AccountError


def _owner(request: Request) -> str:
    owner = current_sub()
    if not owner:
        claims = verify_bearer(request.headers.get("authorization", ""))
        owner = str(claims.get("sub") or "") if claims else ""
    if not owner:
        raise AccountError("请先登录。", 401)
    return str(owner)


async def _body(request: Request) -> dict:
    raw = await request.body()
    data = json.loads(raw) if raw else {}
    if not isinstance(data, dict):
        raise AccountError("请求体必须是对象。")
    return data


def _stream(request: Request, events):
    cors = getattr(request.app.state, "assistant_cors", {})

    async def encode():
        try:
            async for event in events:
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode()
        except (AccountError, ValueError) as exc:
            yield f"data: {json.dumps({'type': 'error', 'error': str(exc)}, ensure_ascii=False)}\n\n".encode()
        except Exception:
            yield f"data: {json.dumps({'type': 'error', 'error': '模型请求失败，请检查模型配置与服务日志。'}, ensure_ascii=False)}\n\n".encode()

    return StreamingResponse(encode(), media_type="text/event-stream", headers={
        **cors, "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
    })


def register_routes(app, cors: dict) -> None:
    app.state.assistant_cors = cors

    async def keywords(request: Request):
        try:
            owner = _owner(request)
            body = await _body(request)
        except AccountError as exc:
            return JSONResponse({"error": str(exc)}, status_code=exc.status, headers=cors)
        return _stream(request, skills.iter_keyword_events(owner, str(body.get("kind") or ""), str(body.get("description") or ""), body.get("extra") if isinstance(body.get("extra"), dict) else None))

    async def impact(request: Request):
        try:
            owner = _owner(request)
            body = await _body(request)
        except AccountError as exc:
            return JSONResponse({"error": str(exc)}, status_code=exc.status, headers=cors)
        ids = body.get("item_ids") if isinstance(body.get("item_ids"), list) else None
        return _stream(request, skills.iter_impact_events(owner, int(body.get("group_id") or 0), ids))

    async def analyze(request: Request):
        try:
            owner = _owner(request)
            body = await _body(request)
        except AccountError as exc:
            return JSONResponse({"error": str(exc)}, status_code=exc.status, headers=cors)
        return _stream(request, skills.iter_analyze_events(owner, int(body.get("item_id") or 0)))

    async def review(request: Request):
        try:
            owner = _owner(request)
            body = await _body(request)
        except AccountError as exc:
            return JSONResponse({"error": str(exc)}, status_code=exc.status, headers=cors)
        return _stream(request, skills.iter_review_events(owner, int(body.get("group_id") or 0)))

    async def tang(request: Request):
        try:
            owner = _owner(request)
            body = await _body(request)
        except AccountError as exc:
            return JSONResponse({"error": str(exc)}, status_code=exc.status, headers=cors)
        return _stream(request, skills.iter_tang_events(owner, int(body.get("analysis_id") or 0), body.get("indicator_id")))

    async def operation(request: Request):
        try:
            owner = _owner(request)
            body = await _body(request)
        except AccountError as exc:
            return JSONResponse({"error": str(exc)}, status_code=exc.status, headers=cors)
        return _stream(request, skills.iter_operation_events(owner, body))

    app.add_route("/api/assistant/information/keywords", keywords, methods=["POST", "OPTIONS"])
    app.add_route("/api/assistant/information/impact", impact, methods=["POST", "OPTIONS"])
    app.add_route("/api/assistant/information/analyze", analyze, methods=["POST", "OPTIONS"])
    app.add_route("/api/assistant/information/review", review, methods=["POST", "OPTIONS"])
    app.add_route("/api/assistant/valuation/tang/analyze", tang, methods=["POST", "OPTIONS"])
    app.add_route("/api/assistant/company/operation", operation, methods=["POST", "OPTIONS"])

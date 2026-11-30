"""价投个股分析 REST：/api/analysis/tang/*。用户身份来自账号 JWT 的 sub。"""
from __future__ import annotations

import asyncio
import json

from starlette.requests import Request
from starlette.responses import JSONResponse

import valuation_tang_service as service
from valuation_tang_service import ValuationError

BASE = "/api/analysis/tang"
MAX_BODY = 256 * 1024


def _owner(request: Request) -> str:
    from account_jwt import current_sub, verify_bearer

    owner = current_sub()
    if not owner:
        claims = verify_bearer(request.headers.get("authorization", ""))
        owner = str(claims.get("sub") or "") if claims else ""
    if not owner:
        raise ValuationError("请先登录。", 401)
    return owner


async def _body(request: Request) -> dict:
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > MAX_BODY:
            raise ValuationError("请求内容超过大小限制。", 413)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise ValuationError("请求体不是合法 JSON。") from None
    if not isinstance(data, dict):
        raise ValuationError("请求体必须是对象。")
    return data


def _analysis_id(request: Request) -> int:
    try:
        return int(request.path_params["aid"])
    except (KeyError, TypeError, ValueError):
        raise ValuationError("分析记录 id 无效。") from None


def _handler(fn):
    async def route(request: Request):
        cors = request.app.state.valuation_tang_cors
        try:
            payload = await fn(request, _owner(request))
        except ValuationError as exc:
            return JSONResponse({"error": str(exc)}, status_code=exc.status, headers=cors)
        except Exception:  # noqa: BLE001
            return JSONResponse({"error": "价投分析服务暂不可用，请检查远程数据库和网络。"}, status_code=503, headers=cors)
        return JSONResponse(payload, headers=cors)

    return route


def register_routes(app, cors_headers: dict[str, str]) -> None:
    app.state.valuation_tang_cors = cors_headers

    @_handler
    async def analyses(request: Request, owner: str):
        if request.method == "POST":
            return await asyncio.to_thread(service.create_analysis, owner, await _body(request))
        favorites_only = (request.query_params.get("favorite") or "") in {"1", "true", "yes"}
        return await asyncio.to_thread(service.list_analyses, owner, favorites_only=favorites_only)

    @_handler
    async def analysis_item(request: Request, owner: str):
        analysis_id = _analysis_id(request)
        if request.method == "DELETE":
            await asyncio.to_thread(service.delete_analysis, owner, analysis_id)
            return {"ok": True}
        return await asyncio.to_thread(service.get_analysis, owner, analysis_id)

    @_handler
    async def preliminary(request: Request, owner: str):
        return await asyncio.to_thread(service.run_preliminary, owner, _analysis_id(request))

    @_handler
    async def dismiss_note(request: Request, owner: str):
        return await asyncio.to_thread(service.dismiss_data_note, owner, _analysis_id(request), await _body(request))

    @_handler
    async def favorite(request: Request, owner: str):
        return await asyncio.to_thread(service.set_favorite, owner, _analysis_id(request), await _body(request))

    @_handler
    async def pool(request: Request, owner: str):
        return await asyncio.to_thread(service.set_in_pool, owner, _analysis_id(request), await _body(request))

    @_handler
    async def ai(request: Request, owner: str):
        return await asyncio.to_thread(service.save_ai, owner, _analysis_id(request), await _body(request))

    app.add_route(f"{BASE}/analyses", analyses, methods=["GET", "POST", "OPTIONS"])
    app.add_route(f"{BASE}/analyses/{{aid}}", analysis_item, methods=["GET", "DELETE", "OPTIONS"])
    app.add_route(f"{BASE}/analyses/{{aid}}/preliminary", preliminary, methods=["POST", "OPTIONS"])
    app.add_route(f"{BASE}/analyses/{{aid}}/dismiss-note", dismiss_note, methods=["POST", "OPTIONS"])
    app.add_route(f"{BASE}/analyses/{{aid}}/favorite", favorite, methods=["POST", "OPTIONS"])
    app.add_route(f"{BASE}/analyses/{{aid}}/pool", pool, methods=["POST", "OPTIONS"])
    app.add_route(f"{BASE}/analyses/{{aid}}/ai", ai, methods=["PUT", "OPTIONS"])

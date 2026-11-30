"""配置管理 REST：/api/analysis/allocation/*。用户身份来自账号 JWT 的 sub。"""
from __future__ import annotations

import asyncio
import json

from starlette.requests import Request
from starlette.responses import JSONResponse

import allocation_service as service
from allocation_service import AllocationError

BASE = "/api/analysis/allocation"
MAX_BODY = 64 * 1024


def _owner(request: Request) -> str:
    from account_jwt import current_sub, verify_bearer

    owner = current_sub()
    if not owner:
        claims = verify_bearer(request.headers.get("authorization", ""))
        owner = str(claims.get("sub") or "") if claims else ""
    if not owner:
        raise AllocationError("请先登录。", 401)
    return owner


async def _body(request: Request) -> dict:
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > MAX_BODY:
            raise AllocationError("请求内容超过大小限制。", 413)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise AllocationError("请求体不是合法 JSON。") from None
    if not isinstance(data, dict):
        raise AllocationError("请求体必须是对象。")
    return data


def _plan_id(request: Request) -> int:
    try:
        return int(request.path_params["pid"])
    except (KeyError, TypeError, ValueError):
        raise AllocationError("方案 id 无效。") from None


def _handler(fn):
    async def route(request: Request):
        cors = request.app.state.allocation_cors
        try:
            payload = await fn(request, _owner(request))
        except AllocationError as exc:
            return JSONResponse({"error": str(exc)}, status_code=exc.status, headers=cors)
        except Exception:  # noqa: BLE001
            return JSONResponse({"error": "配置服务暂不可用，请检查行情数据源和数据库。"}, status_code=503, headers=cors)
        return JSONResponse(payload, headers=cors)

    return route


def register_routes(app, cors_headers: dict[str, str]) -> None:
    app.state.allocation_cors = cors_headers

    @_handler
    async def meta(request: Request, owner: str):
        return service.meta()

    @_handler
    async def plans(request: Request, owner: str):
        return service.list_plans(owner)

    @_handler
    async def create(request: Request, owner: str):
        body = await _body(request)
        return await asyncio.to_thread(service.create_plan, owner, str(body.get("name") or ""), body.get("params") or {})

    @_handler
    async def item(request: Request, owner: str):
        plan_id = _plan_id(request)
        if request.method == "DELETE":
            return await asyncio.to_thread(service.delete_plan, owner, plan_id)
        return await asyncio.to_thread(service.get_plan, owner, plan_id)

    @_handler
    async def update(request: Request, owner: str):
        body = await _body(request)
        return await asyncio.to_thread(service.update_plan, owner, _plan_id(request), body.get("params") or {})

    @_handler
    async def preview(request: Request, owner: str):
        return await asyncio.to_thread(service.preview, await _body(request))

    app.add_route(f"{BASE}/meta", meta, methods=["GET", "OPTIONS"])
    app.add_route(f"{BASE}/plans", plans, methods=["GET", "OPTIONS"])
    app.add_route(f"{BASE}/plans", create, methods=["POST", "OPTIONS"])
    app.add_route(f"{BASE}/plans/{{pid}}", item, methods=["GET", "DELETE", "OPTIONS"])
    app.add_route(f"{BASE}/plans/{{pid}}", update, methods=["PUT", "OPTIONS"])
    app.add_route(f"{BASE}/preview", preview, methods=["POST", "OPTIONS"])

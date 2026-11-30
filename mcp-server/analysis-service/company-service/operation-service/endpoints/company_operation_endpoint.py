"""Authenticated company operating research REST endpoints."""
import asyncio
import logging

from starlette.responses import JSONResponse
from valuation_tang_endpoint import _owner, _body, _analysis_id
from valuation_tang_service import ValuationError
import company_operation_service as service

BASE = "/api/analysis/company/operations"
log = logging.getLogger(__name__)


def register_routes(app, cors):
    def handler(action):
        async def route(request):
            try:
                owner = _owner(request)
                body = await _body(request) if request.method in {"POST", "PUT"} else {}
                aid = _analysis_id(request) if "aid" in request.path_params else None
                if action == "list":
                    result = await asyncio.to_thread(service.create, owner, body) if request.method == "POST" else {"analyses": await asyncio.to_thread(service.repository.list_analyses, owner)}
                elif action == "item":
                    if request.method == "DELETE":
                        await asyncio.to_thread(service.require, owner, aid)
                        await asyncio.to_thread(service.repository.delete, owner, aid)
                        result = {"ok": True}
                    else:
                        result = await asyncio.to_thread(service.get, owner, aid)
                elif action == "favorite":
                    await asyncio.to_thread(service.require, owner, aid)
                    if type(body.get("favorited")) is not bool:
                        raise ValuationError("收藏状态必须是开关。")
                    await asyncio.to_thread(service.repository.favorite, owner, aid, body["favorited"])
                    result = await asyncio.to_thread(service.get, owner, aid)
                elif action == "deviation":
                    result = await asyncio.to_thread(service.deviation, owner, aid, int(request.path_params["fid"]))
                else:
                    fn = {"refresh": service.refresh, "preview": service.preview, "commit": service.commit, "dismiss-notes": service.dismiss_notes, "report-items": service.update_report_items}[action]
                    args = (owner, aid) if action == "refresh" else (owner, aid, body)
                    result = await asyncio.to_thread(fn, *args)
                return JSONResponse(result, headers=cors)
            except (ValuationError, ValueError, TypeError) as exc:
                return JSONResponse({"error": str(exc)}, status_code=getattr(exc, "status", 422), headers=cors)
            except Exception:
                log.exception("Company operation request failed")
                return JSONResponse({"error": "经营预测服务暂不可用，请检查数据库与财报来源。"}, status_code=503, headers=cors)
        return route

    app.add_route(BASE, handler("list"), methods=["GET", "POST"])
    app.add_route(BASE + "/{aid:int}", handler("item"), methods=["GET", "DELETE"])
    for action in ("refresh", "preview", "commit", "favorite", "dismiss-notes", "report-items"):
        app.add_route(BASE + "/{aid:int}/" + action, handler(action), methods=["POST"])
    app.add_route(BASE + "/{aid:int}/deviation/{fid:int}", handler("deviation"), methods=["GET"])

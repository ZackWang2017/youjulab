"""投研数据 MCP 服务 —— 支持两种运行形态：

1) 本地 stdio（默认，DSH 子进程拉起）：FINANCE_MCP_TRANSPORT=stdio
   .venv/bin/python mcp-server/server.py

2) 独立第三方 REST 服务（streamable-http，DSH 远程 URL 调用）：
   FINANCE_MCP_TRANSPORT=http .venv/bin/python mcp-server/server.py
   启动后监听 http://<host>:<port>/mcp（默认 0.0.0.0:8000）

环境变量：
  FINANCE_MCP_TRANSPORT  stdio（默认）| http
  FINANCE_MCP_HOST       http 模式监听地址（默认 0.0.0.0）
  FINANCE_MCP_PORT       http 模式端口（默认 8000）
  MCP_ACCESS_TOKEN       静态 32 位访问令牌（http 模式必填；有默认值，不签发）
  ANALYSIS_PROFILE       analysis-profile.yaml 绝对路径（默认 ../research-config/analysis-profile.yaml）
  DATA_PROVIDER          mock（默认）| real

DSH 侧接入（dsh-mcp-client 插件）见 agent-preset/investment-research/agent.cordis.yml，
模型看到的工具名始终是 mcp__finresearch__<tool>，与传输方式无关。

设计要点：指标数值全部在本服务内确定性计算，模型只负责取数与解读。
办公资产工具（表格/文档/导图/项目计划）已迁到桌面 office-backend；本进程只保留财务 /mcp、
选区 /api/office、外部搜索 /mcp/external-tools、单页读取 /mcp/local-tools 等。
财务、外部搜索与本地工具入口用静态 MCP_ACCESS_TOKEN。
"""

from __future__ import annotations

import os
import sys
import warnings
from pathlib import Path

# mcp 1.x Settings.lifespan 含前向引用，pydantic-settings 会打无害警告（不影响运行）
warnings.filterwarnings(
    "ignore",
    message=r"Field 'lifespan' has an incomplete definition",
    category=Warning,
    module=r"pydantic_settings.*",
)

from mcp.server.fastmcp import FastMCP

# 允许直接从项目根运行本文件（python3 mcp-server/server.py）。桌面 sidecar
# 会把随包源码目录放入 MCP_SOURCE_ROOT，以便规则文件和模板仍可按原路径读取。
HERE = Path(os.environ.get("MCP_SOURCE_ROOT") or Path(__file__).resolve().parent).resolve()
sys.path.insert(0, str(HERE))
for _layer in (
    "external-tools/repository",
    "external-tools/service",
    "external-tools/endpoints",
    "local-office-tools/repository",
    "local-office-tools/service",
    "local-office-tools/endpoints",
    "financial-data-service/repository",
    "financial-data-service/service",
    "financial-data-service/endpoints",
    "local-tools/repository",
    "local-tools/service",
    "local-tools/endpoints",
    "portfolio-service/repository",
    "portfolio-service/service",
    "portfolio-service/endpoints",
    "account-service/repository",
    "account-service/service",
    "account-service/endpoints",
    "information-service/repository",
    "information-service/service",
    "information-service/endpoints",
    "analysis-service/company-service/valuation-tang-service/repository",
    "analysis-service/company-service/valuation-tang-service/service",
    "analysis-service/company-service/valuation-tang-service/endpoints",
    "analysis-service/company-service/operation-service/repository",
    "analysis-service/company-service/operation-service/service",
    "analysis-service/company-service/operation-service/endpoints",
    "analysis-service/allocation-service/repository",
    "analysis-service/allocation-service/service",
    "analysis-service/allocation-service/endpoints",
    "embedding-service/service",
    "embedding-service/endpoints",
    "assistant-service",
):
    sys.path.insert(0, str(HERE / _layer))

import market_endpoint  # noqa: E402
import pdf_report_endpoint  # noqa: E402
import office_agent_endpoint  # noqa: E402
import statement_endpoint  # noqa: E402
import security_search_endpoint  # noqa: E402
import search_endpoint as external_tools  # noqa: E402
import website_crawler_endpoint  # noqa: E402
import wechat_search_endpoint  # noqa: E402
import wechat_account_endpoint  # noqa: E402
import wechat_article_endpoint  # noqa: E402
import preset_news_endpoint  # noqa: E402
import feed_endpoint  # noqa: E402
import portfolio_endpoint  # noqa: E402
import information_endpoint  # noqa: E402
import valuation_tang_endpoint  # noqa: E402
import company_operation_endpoint  # noqa: E402
import allocation_endpoint  # noqa: E402
from access_token import bearer_matches, bearer_token  # noqa: E402
from account_jwt import reset_claims, set_claims, verify  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv(HERE.parent / ".env")

mcp = FastMCP("finresearch")
market_endpoint.register_tools(mcp)
pdf_report_endpoint.register_tools(mcp)
office_agent_endpoint.register_tools(mcp)
external_mcp = FastMCP("invp-external-tools", streamable_http_path="/mcp/external-tools")
external_tools.register_tools(external_mcp)
local_mcp = FastMCP("invp-local-tools", streamable_http_path="/mcp/local-tools")
website_crawler_endpoint.register_tools(local_mcp)
wechat_search_endpoint.register_tools(local_mcp)
wechat_account_endpoint.register_tools(local_mcp)
wechat_article_endpoint.register_tools(local_mcp)
preset_news_endpoint.register_tools(local_mcp)


# ---------------------------------------------------------------------------
# 运行形态
# ---------------------------------------------------------------------------

def _run_http() -> None:
    """同一进程：财务 /mcp、外部工具 /mcp/external-tools、本地工具 /mcp/local-tools。"""
    import uvicorn
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import JSONResponse

    from db.bootstrap import init_schema
    from db.config import store_mode
    if store_mode() == "sqlite":
        init_schema()
    import account_repository
    account_repository.ensure_schema()

    app = mcp.streamable_http_app()
    from office_agent_endpoint import register_routes
    register_routes(app)

    _CORS = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type, Authorization",
    }
    external_tools.mount_external_mcp(app, external_mcp)
    website_crawler_endpoint.mount_local_mcp(app, local_mcp)

    async def health(_request):
        return JSONResponse({"ok": True})

    async def version(_request):
        return JSONResponse({"version": os.environ.get("APP_VERSION", "0.1.0")})

    app.add_route("/health", health, methods=["GET"])
    app.add_route("/version.json", version, methods=["GET"])

    _PUBLIC = {
        "/health",
        "/version.json",
        "/api/account/health",
        "/api/account/register",
        "/api/account/login",
    }
    _JWT_PREFIXES = (
        "/api/portfolio",
        "/api/information",
        "/api/analysis",
        "/api/embeddings",
        "/api/scheduler",
        "/api/account/me",
        "/api/account/password",
        "/api/account/access-token",
        "/api/account/model-config",
        "/api/account/model-credentials",
        "/api/assistant",
        "/api/financial/securities",
        "/api/local-tools/weread",
        "/api/external-tools/invoke",
        "/api/local-tools/read-page",
    )

    def _needs_jwt(path: str) -> bool:
        return any(path == prefix or path.startswith(prefix + "/") or path.startswith(prefix) for prefix in _JWT_PREFIXES)

    async def guard(request, call_next):
        path = request.url.path
        # 预检不进入业务路由，公开的登录接口直接返回跨域响应。
        if request.method == "OPTIONS":
            return JSONResponse({}, headers=_CORS)
        if path in _PUBLIC:
            response = await call_next(request)
            response.headers.update(_CORS)
            return response
        header = request.headers.get("authorization", "")
        token = bearer_token(header)
        if _needs_jwt(path):
            claims = verify(token)
            if not claims:
                return JSONResponse({"error": "unauthorized"}, status_code=401, headers=_CORS)
            saved = set_claims(claims)
            try:
                response = await call_next(request)
            finally:
                reset_claims(saved)
            response.headers.update(_CORS)
            return response
        if not bearer_matches(header):
            return JSONResponse({"error": "unauthorized"}, status_code=401, headers=_CORS)
        response = await call_next(request)
        response.headers.update(_CORS)
        return response

    app.add_middleware(BaseHTTPMiddleware, dispatch=guard)
    print(
        "mcp-server: finance, external-tools and local-tools use MCP_ACCESS_TOKEN; office sheets/documents live on desktop office-backend",
        file=sys.stderr,
    )

    pdf_report_endpoint.register_routes(app, _CORS, pdf_report_endpoint.default_upload_root(HERE))
    statement_endpoint.register_routes(app, cors_headers=_CORS)
    security_search_endpoint.register_routes(app, _CORS)
    preset_news_endpoint.register_routes(app, _CORS)
    wechat_account_endpoint.register_routes(app, _CORS)
    feed_endpoint.register_routes(app, _CORS)
    portfolio_endpoint.register_routes(app, _CORS)
    information_endpoint.register_routes(app, _CORS)
    valuation_tang_endpoint.register_routes(app, _CORS)
    company_operation_endpoint.register_routes(app, _CORS)
    allocation_endpoint.register_routes(app, _CORS)
    portfolio_endpoint.mount_scheduler(app)
    import account_endpoint  # noqa: E402
    import embedding_endpoint  # noqa: E402
    account_endpoint.register_routes(app, _CORS)
    embedding_endpoint.register_routes(app, _CORS)
    import assistant_endpoint  # noqa: E402
    assistant_endpoint.register_routes(app, _CORS)
    external_tools.register_http(app, _CORS)
    website_crawler_endpoint.register_http(app, _CORS)

    host = os.environ.get("FINANCE_MCP_HOST", "0.0.0.0")
    port = int(os.environ.get("FINANCE_MCP_PORT", "8000"))
    print(f"finresearch MCP server: streamable-http at http://{host}:{port}/mcp", file=sys.stderr)
    print(f"invp-external-tools MCP: streamable-http at http://{host}:{port}/mcp/external-tools", file=sys.stderr)
    print(f"invp-local-tools MCP: streamable-http at http://{host}:{port}/mcp/local-tools", file=sys.stderr)
    print("office sheets/documents/mindmaps/project-plans: use desktop office-backend", file=sys.stderr)
    print(f"finresearch upload endpoint: POST http://{host}:{port}/upload?name=<文件名>.pdf", file=sys.stderr)
    print(f"finresearch financial API: GET http://{host}:{port}/api/financial/statements", file=sys.stderr)
    print(f"securities search: GET http://{host}:{port}/api/financial/securities/search", file=sys.stderr)
    print(f"preset news: GET http://{host}:{port}/api/local-tools/preset-news", file=sys.stderr)
    print(f"wechat account: GET http://{host}:{port}/api/local-tools/wechat-account", file=sys.stderr)
    print(f"weread shelf: GET http://{host}:{port}/api/local-tools/weread-shelf", file=sys.stderr)
    print(f"weread login: POST/GET http://{host}:{port}/api/local-tools/weread-login", file=sys.stderr)
    print(f"feed: POST http://{host}:{port}/api/local-tools/feed", file=sys.stderr)
    print(f"account: http://{host}:{port}/api/account/{{health,register,login}}", file=sys.stderr)
    print(f"embeddings: POST http://{host}:{port}/api/embeddings", file=sys.stderr)
    print(f"portfolio: GET/POST http://{host}:{port}/api/portfolio/portfolios (Authorization: Bearer JWT)", file=sys.stderr)
    print(f"scheduler: GET http://{host}:{port}/api/scheduler/tasks, POST /api/scheduler/tasks/{{name}}/run", file=sys.stderr)
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    transport = os.environ.get("FINANCE_MCP_TRANSPORT", "stdio").lower()
    if transport in ("http", "streamable-http", "streamable_http"):
        _run_http()
    else:
        # stdio 传输：DSH 的 dsh-mcp-client 以子进程方式拉起
        print("finresearch MCP server: stdio (waiting for DSH client)", file=sys.stderr)
        mcp.run(transport="stdio")

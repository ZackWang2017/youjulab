"""办公工作区 HTTP 服务：登录、项目、表格/文档/PDF/思维导图/日历资产。"""
from __future__ import annotations

import json
import logging
import re
import secrets
import sys
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote, urlparse

import os

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, ValidationError, field_validator
from contextlib import asynccontextmanager
import asyncio

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from auth import create_token, read_token  # noqa: E402
from assistant import clip_turn_content, iter_assistant_events, sse_pack  # noqa: E402
from office_patch import validate_office_patch  # noqa: E402
from sheet_cache import (  # noqa: E402
    apply_cache_patch,
    bind_sheet_context,
    normalize_cache_body,
    public_sheet_cache,
    structure_fingerprint,
)
from sheet_profile import generate_sheet_profile  # noqa: E402
from sheet_chart import generate_sheet_chart, iter_sheet_chart_events, validate_chart_plan  # noqa: E402
from assistant_sessions import public_session, public_session_list_item, session_title, validate_session_turns  # noqa: E402
from pdf_ask import iter_pdf_ask_events  # noqa: E402
from pdf_summary import iter_pdf_selection_summary_events  # noqa: E402
from pdf_translation import iter_pdf_page_translation_events, iter_pdf_selection_translation_events  # noqa: E402
from research_diagram import research_content
from drawio import diagram_content
from web_document import import_web_document
from quant_research.schema import default_strategy, strategy_content
from quant_research.endpoints import register_routes as register_quant_routes
from information_skills import iter_analyze_events, iter_impact_events, iter_keyword_events, iter_review_events  # noqa: E402
from valuation_skills import iter_tang_analyze_events  # noqa: E402
from company_operation_skills import iter_operation_events  # noqa: E402
from config import (  # noqa: E402
    mcp_remote_base,
    api_host,
    api_port,
    default_file_root,
    file_root,
    llm_config_set,
    mcp_token_matches,
    resolve_asset_file_path,
    set_file_root_override,
)
from model_credentials import CredentialEncryptionError, encrypt_api_key, public_model_config  # noqa: E402
from sheet_crypto import (  # noqa: E402
    LOCKED_MESSAGE,
    MIN_PASSWORD,
    SheetCryptoError,
    decrypt_sheet,
    encrypt_sheet,
    is_encrypted,
)
from model_runtime import model_api_key, model_configuration_error, model_configured, model_name, set_current_model, settings_for_user  # noqa: E402
from pdf_annot import add_pdf_annotation, delete_pdf_annotation, update_pdf_annotation  # noqa: E402
from office_pdf_vector import delete_document_index, ensure_index, get_index_status, pg_configured, search_chunks  # noqa: E402
from announcement_intelligence import iter_outline_events  # noqa: E402
from document_archive import archive_document, exceeds  # noqa: E402
from skills import list_skills, render_skill  # noqa: E402
from remote_auth import remote_token, set_remote_token  # noqa: E402
from store import (  # noqa: E402
    ACCESS_TOKEN_LENGTH,
    DEFAULT_DIAGRAM_NAME,
    DEFAULT_DOCUMENT_NAME,
    DEFAULT_MINDMAP_NAME,
    DEFAULT_RESEARCH_NAME,
    DEFAULT_SHEET_NAME,
    KINDS,
    Store,
    create_store,
    default_calc,
    default_calendar,
    default_diagram,
    default_document,
    default_mindmap,
    default_notebook,
    default_project_plan,
    default_research,
    default_sheet,
    empty_last_assets,
    recent_asset_histories,
    recent_asset_ids,
    remove_recent_asset,
    dismiss_project_recent_asset,
    is_singleton_user_kind,
    is_user_kind,
    supports_scoped_visibility,
    public_asset,
    public_project,
    public_user,
    hash_password,
    verify_password,
)

from concurrent.futures import ThreadPoolExecutor  # noqa: E402

_INDEX_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pdf-index")

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_PDF = 200 * 1024 * 1024
PDF_WRITE_CHUNK = 1024 * 1024


async def save_uploaded_pdf(file: UploadFile, dest: Path) -> int:
    """按块写入临时文件，避免把整份 PDF 读进内存。失败时不留下半截文件。"""
    partial = dest.with_name(dest.name + ".part")
    size = 0
    header = bytearray()
    try:
        with partial.open("wb") as out:
            while True:
                chunk = await file.read(PDF_WRITE_CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_PDF:
                    raise HTTPException(400, "PDF 不能超过 200 MB。")
                if len(header) < 5:
                    header.extend(chunk[: 5 - len(header)])
                out.write(chunk)
        if not bytes(header).startswith(b"%PDF"):
            raise HTTPException(400, "请上传 PDF 文件。")
        partial.replace(dest)
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    return size


def validation_message(exc: RequestValidationError) -> str:
    labels = {
        "email": "邮箱", "password": "密码", "name": "名称", "kind": "类型", "content": "内容",
        "revision": "版本", "url": "地址", "method": "请求方法", "function": "函数名",
        "headers": "请求头", "values": "选区",
    }
    seen: list[str] = []
    for err in exc.errors():
        loc = err.get("loc") or ()
        field = next((labels[part] for part in reversed(loc) if part in labels), "")
        kind = err.get("type", "")
        if kind == "missing":
            text = f"请填写{field}。" if field else "请填写完整信息。"
        elif kind == "string_too_short" and field == "密码":
            text = "密码至少 6 位。"
        elif kind == "string_too_short":
            text = f"{field}过短。" if field else "内容过短。"
        elif kind == "string_too_long":
            text = f"{field}过长。" if field else "内容过长。"
        elif kind == "model_attributes_type":
            text = "请求格式不正确。"
        else:
            text = err.get("msg") or "请求无效。"
        if text not in seen:
            seen.append(text)
    return " ".join(seen) or "请求无效。"


class PdfSearchBody(BaseModel):
    query: str = ""
    top_k: int = 8


class AuthBody(BaseModel):
    email: str = Field(min_length=3, max_length=120)
    password: str = Field(min_length=6, max_length=128)


class PasswordChangeBody(BaseModel):
    current_password: str = Field(min_length=6, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class BindAccountBody(BaseModel):
    """远程登录/注册刚校验通过的密码；本机只存哈希，供离线进入时核对。"""
    password: str | None = Field(default=None, max_length=128)


class LocalPasswordBody(BaseModel):
    password: str = Field(min_length=6, max_length=128)


class UserModelConfigBody(BaseModel):
    provider: Literal["deepseek"] = "deepseek"
    model: str = Field(min_length=1, max_length=100)
    base_url: str = Field(min_length=8, max_length=300)
    api_key: str = Field(min_length=3, max_length=512)

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        parsed = urlparse(cleaned)
        if parsed.scheme not in ("https", "http") or not parsed.netloc:
            raise ValueError("API 地址必须是完整的 HTTP(S) 地址。")
        return cleaned


class NameBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class PdfFolderStoreBody(BaseModel):
    folders: list[dict[str, Any]] = Field(default_factory=list, max_length=300)
    placements: dict[str, str] = Field(default_factory=dict)
    collapsed: dict[str, bool] = Field(default_factory=dict)


class DocumentFolderStoreBody(BaseModel):
    folders: list[dict[str, Any]] = Field(default_factory=list, max_length=300)
    placements: dict[str, str] = Field(default_factory=dict)
    collapsed: dict[str, bool] = Field(default_factory=dict)


class ProjectGroupStoreBody(BaseModel):
    folders: list[dict[str, Any]] = Field(default_factory=list, max_length=300)
    placements: dict[str, str] = Field(default_factory=dict)
    collapsed: dict[str, bool] = Field(default_factory=dict)


class CreateAssetBody(BaseModel):
    kind: str
    name: str = Field(min_length=1, max_length=80)
    visibility: Literal["project", "user"] = "project"
    content: dict | None = None
    source_url: str | None = Field(default=None, max_length=4096)


class SaveAssetBody(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    content: dict | list | None = None
    revision: int | None = Field(default=None, ge=0)
    visibility: Literal["project", "user"] | None = None
    password: str | None = None


class EncryptionBody(BaseModel):
    action: Literal["enable", "disable", "change"]
    password: str = Field(min_length=1)
    password_confirm: str | None = None
    new_password: str | None = None


class CopyAssetBody(BaseModel):
    content: dict | list


class ScreenLockPreferencesBody(BaseModel):
    background: Literal['orbit', 'stars', 'lake'] = 'stars'
    password_enabled: bool = False
    current_password: str = Field(default='', max_length=128)
    new_password: str = Field(default='', max_length=128)


class ScreenUnlockBody(BaseModel):
    password: str = Field(default='', max_length=128)


class HistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=24000)

    @field_validator("content", mode="before")
    @classmethod
    def clip_history_content(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return clip_turn_content(value)


class AssistantSessionTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=24000)

    @field_validator("content", mode="before")
    @classmethod
    def clip_session_content(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return clip_turn_content(value)


class RunBody(BaseModel):
    context: dict
    intent: str = Field(min_length=1, max_length=4000)
    task: Literal["explain", "generate"] = "explain"
    history: list[HistoryTurn] = Field(default_factory=list, max_length=40)
    summary: str = Field(default="", max_length=8000)
    use_sheet_cache: bool = False


class SheetCachePutBody(BaseModel):
    sheet_id: str = Field(min_length=1, max_length=200)
    sheet_name: str = ""
    revision: int = Field(default=0, ge=0)
    origin: dict = Field(default_factory=dict)
    rows: int = 0
    cols: int = 0
    range: str = ""
    merges: list = Field(default_factory=list)
    note: str = ""
    truncated: bool = False
    values: list
    headers: list | None = None


class SheetCachePatchBody(BaseModel):
    sheet_id: str = Field(min_length=1, max_length=200)
    revision: int | None = Field(default=None, ge=0)
    cells: list[dict] = Field(default_factory=list)
    merges: list | None = None
    rows: int | None = None
    cols: int | None = None
    range: str | None = None


class SheetCacheProfileBody(BaseModel):
    sheet_id: str = Field(min_length=1, max_length=200)


class SheetChartBody(BaseModel):
    sheet_id: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    selection: dict | None = None


class SheetChartSaveBody(BaseModel):
    sheet_id: str = Field(min_length=1, max_length=200)
    name: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=2000)
    chart: dict


class SheetChartRenameBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class AssistantSessionBody(BaseModel):
    title: str | None = Field(default=None, max_length=80)
    anchor: dict | None = None
    turns: list[AssistantSessionTurn] | None = None
    summary: str = Field(default="", max_length=8000)


class ValidateBody(BaseModel):
    context: dict
    patch: dict


class PdfAnnotBody(BaseModel):
    kind: Literal["highlight", "text"]
    page: int = Field(ge=1, le=5000)
    # 与 pdf_annot.MAX_BOXES 对齐；超长选区由服务端 coalesce
    boxes: list[list[float]] = Field(min_length=1, max_length=800)
    content: str = Field(default="", max_length=200_000)


class PdfAnnotUpdateBody(BaseModel):
    content: str = Field(min_length=1, max_length=200_000)


class PdfAskTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=24000)


class PdfAskBody(BaseModel):
    selection: str = Field(min_length=1, max_length=8000)
    question: str = Field(default="", max_length=2000)
    page: int = Field(ge=1, le=5000)
    document_id: str = Field(min_length=1, max_length=80)
    filename: str = Field(default="", max_length=240)
    history: list[PdfAskTurn] = Field(default_factory=list, max_length=20)


class RecentAssetOrderBody(BaseModel):
    project_id: str = Field(min_length=1, max_length=80)
    asset_ids: list[str] = Field(default_factory=list, max_length=8)


class PdfSummaryBody(BaseModel):
    document_id: str = Field(min_length=1, max_length=128)
    selection: str = Field(min_length=1, max_length=16_000)


class PdfTranslationBody(BaseModel):
    page: int = Field(ge=1, le=5000)


class PdfSelectionTranslationBody(PdfTranslationBody):
    selection: str = Field(min_length=1, max_length=8_000)


class TranslationSettingsBody(BaseModel):
    domains: list[Literal[
        "general", "investment_research", "financial_report", "accounting",
        "ipo_regulation", "macro_policy", "technology", "semiconductor",
        "healthcare", "consumer_internet", "legal",
    ]] = Field(default_factory=lambda: ["investment_research", "financial_report"], max_length=4)
    market: Literal["global", "china", "hong_kong", "us", "europe", "mixed"] = "global"
    mode: Literal["faithful", "research", "terminology"] = "research"
    context: str = Field(default="", max_length=2000)

    @field_validator("domains")
    @classmethod
    def validate_translation_domains(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value)) or ["general"]


class InformationKeywordBody(BaseModel):
    kind: Literal["finance_api", "finance_rss"]
    description: str = Field(min_length=1, max_length=2000)
    extra: dict = Field(default_factory=dict)


class InformationImpactBody(BaseModel):
    group_id: int = Field(ge=1)
    item_ids: list[int] = Field(default_factory=list, max_length=80)


class InformationAnalyzeBody(BaseModel):
    item_id: int = Field(ge=1)


class InformationReviewBody(BaseModel):
    group_id: int = Field(ge=1)


class ValuationTangAnalyzeBody(BaseModel):
    analysis_id: int = Field(ge=1)
    indicator_id: str | None = Field(default=None, max_length=64)  # 为空表示整体解析


class CompanyOperationBody(BaseModel):
    analysis_id: int = Field(ge=1)
    action: Literal["assumptions", "institution", "deviation"]
    model_id: str = Field(default="", max_length=80)
    period: str = Field(default="", max_length=16)
    forecast_id: int | None = Field(default=None, ge=1)
    text: str = Field(default="", max_length=40000)
    url: str = Field(default="", max_length=4096)


_log = logging.getLogger("office.pdf")


def schedule_pdf_index(document_id: str, user_id: str, path: str) -> None:
    if not pg_configured():
        return
    token = remote_token()

    def run() -> None:
        set_remote_token(token)
        try:
            status = ensure_index(document_id=document_id, user_id=user_id, path=path)
            # best-effort：把状态回写到资产元数据，便于 UI
            try:
                store = create_store()
                store.update_asset(user_id, document_id, index_status=status.get("status"))
            except Exception:
                pass
        except Exception:
            _log.exception("PDF 索引失败 %s", document_id)
            try:
                store = create_store()
                store.update_asset(user_id, document_id, index_status="failed")
            except Exception:
                pass

    _INDEX_POOL.submit(run)


def get_store(request: Request) -> Store:
    return request.app.state.store


async def user_from(request: Request, store: Store = Depends(get_store)) -> dict:
    set_remote_token(request.headers.get("x-remote-token"))
    header = request.headers.get("authorization") or ""
    if not header.lower().startswith("bearer "):
        raise HTTPException(401, "请先登录。")
    token = header.split(" ", 1)[1].strip()
    user_token = (request.headers.get("x-user-access-token") or "").strip()
    if user_token and mcp_token_matches(token):
        user = store.user_by_access_token(user_token)
        if not user:
            raise HTTPException(401, "访问令牌无效。")
        account = workspace_account(user)
        set_current_model(settings_for_user(store, account["id"]))
        return account
    if len(token) == ACCESS_TOKEN_LENGTH:
        user = store.user_by_access_token(token)
        if not user:
            raise HTTPException(401, "访问令牌无效。")
        account = workspace_account(user)
        set_current_model(settings_for_user(store, account["id"]))
        return account
    user = store.user_by_id(read_token(token))
    if not user:
        raise HTTPException(401, "请先登录。")
    account = workspace_account(user)
    set_current_model(settings_for_user(store, account["id"]))
    return account


def workspace_account(user: dict) -> dict:
    """令牌只用来找到账号。项目/表格挂在用户 id 上，对应登录邮箱，不挂在可轮换的 token 上。"""
    user_id = (user.get("id") or "").strip()
    email = (user.get("email") or "").strip().lower()
    if not user_id or not email:
        raise HTTPException(401, "令牌无法对应到登录邮箱。")
    return user


def workspace_user_id(user: dict) -> str:
    return workspace_account(user)["id"]


def owner_id(user: dict, project: dict | None = None) -> str:
    if project:
        return project["owner_id"]
    return workspace_user_id(user)


def projects_of(store: Store, user: dict) -> list[dict]:
    return store.projects(workspace_user_id(user))


def project_of(store: Store, user: dict, project_id: str) -> dict | None:
    return store.project(workspace_user_id(user), project_id)


def assets_of(store: Store, user: dict, project_id: str, kind: str | None = None) -> list[dict]:
    return store.assets(workspace_user_id(user), project_id, kind)


def asset_of(store: Store, user: dict, asset_id: str) -> dict | None:
    asset = store.asset(workspace_user_id(user), asset_id)
    return asset if asset and asset.get("kind") in KINDS else None


def file_password_of(request: Request, body_password: str | None = None) -> str:
    header = (request.headers.get("x-file-password") or "").strip()
    if header:
        header = unquote(header)
    return (body_password or "").strip() or header


def unlock_sheet_content(asset: dict, password: str) -> Any:
    try:
        return decrypt_sheet(asset.get("content"), password, asset_id=str(asset.get("id") or ""))
    except SheetCryptoError as exc:
        raise HTTPException(403 if "密码" in str(exc) else 400, str(exc)) from exc


def require_unencrypted_sheet(asset: dict) -> None:
    if is_encrypted(asset.get("content")):
        raise HTTPException(403, LOCKED_MESSAGE)


def public_sheet_chart(row: dict) -> dict:
    return {
        "id": row["id"],
        "sheet_id": row["sheet_id"],
        "name": row["name"],
        "description": row.get("description") or "",
        "chart": row["chart"],
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def outline_template_content(raw: dict | None) -> dict:
    doc = raw.get("doc") if isinstance(raw, dict) else None
    if not isinstance(raw, dict) or raw.get("format") != "pdf-outline-template-v1" or not isinstance(doc, dict) or doc.get("type") != "doc":
        raise HTTPException(400, "大纲模板内容无效。")
    return {"format": "pdf-outline-template-v1", "doc": doc}


def seed_project(store: Store, user: dict, project: dict) -> dict:
    oid = workspace_user_id(user)
    sheet = store.create_asset(oid, project["id"], "sheet", DEFAULT_SHEET_NAME, default_sheet())
    document = store.create_asset(oid, project["id"], "document", DEFAULT_DOCUMENT_NAME, default_document())
    mindmap = store.create_asset(oid, project["id"], "mindmap", DEFAULT_MINDMAP_NAME, default_mindmap())
    research = store.create_asset(oid, project["id"], "research", DEFAULT_RESEARCH_NAME, default_research())
    diagram = store.create_asset(oid, project["id"], "diagram", DEFAULT_DIAGRAM_NAME, default_diagram())
    calendar_id = store.ensure_user_tools(oid)
    return store.update_user(oid, last_project_id=project["id"],
                             last_assets={
                                 **empty_last_assets(),
                                 "sheet": sheet["id"],
                                 "document": document["id"],
                                 "pdf": None,
                                 "mindmap": mindmap["id"],
                                 "research": research["id"],
                                 "diagram": diagram["id"],
                                 "calendar": calendar_id,
                             }) or user


def _pick_last(assets: list[dict], *candidates: str | None) -> str | None:
    ids = {a["id"] for a in assets}
    for candidate in candidates:
        if candidate and candidate in ids:
            return candidate
    return assets[0]["id"] if assets else None


def refresh_last_assets(
    store: Store,
    user_id: str,
    project_id: str,
    last: dict | None = None,
    user_doc: dict | None = None,
) -> dict:
    """按目标项目恢复各类型上次打开的资产。

    优先用该项目的最近打开记录（按类型取第一条仍可见的），再回退到传入的 last，最后才用列表首项。
    避免全局 last_assets 在切项目时把上一项目的选中态带过去。
    """
    by_kind = {
        "sheet": store.assets(user_id, project_id, "sheet"),
        "document": store.assets(user_id, project_id, "document"),
        "pdf": store.assets(user_id, project_id, "pdf"),
        "strategy": store.assets(user_id, project_id, "strategy"),
        "mindmap": store.assets(user_id, project_id, "mindmap"),
        "research": store.assets(user_id, project_id, "research"),
        "diagram": store.assets(user_id, project_id, "diagram"),
        "project_plan": store.assets(user_id, project_id, "project_plan"),
        "calendar": store.assets(user_id, project_id, "calendar"),
    }
    prev = last or {}
    owner = user_doc if isinstance(user_doc, dict) else (store.user_by_id(user_id) or {})
    id_to_kind = {
        asset["id"]: kind
        for kind, assets in by_kind.items()
        for asset in assets
    }
    recent_by_kind: dict[str, str] = {}
    for asset_id in recent_asset_ids(owner, project_id):
        kind = id_to_kind.get(asset_id)
        if kind and kind not in recent_by_kind:
            recent_by_kind[kind] = asset_id
    return {
        kind: _pick_last(assets, recent_by_kind.get(kind), prev.get(kind))
        for kind, assets in by_kind.items()
    }


DEFAULT_PROJECT_NAMES = frozenset({"未命名项目", "本地项目"})
DEFAULT_PROJECT_NAME = "未命名项目"
LEGACY_GUEST_EMAIL = "guest@local.youjulab"


def _project_looks_unused(store: Store, owner_id: str, project: dict) -> bool:
    """默认空壳：名称是默认项，且没有 PDF、也没有改过 revision 的资产。"""
    if project.get("name") not in DEFAULT_PROJECT_NAMES:
        return False
    assets = store.assets(owner_id, project["id"])
    if any(a.get("kind") in {"pdf", "strategy"} for a in assets):
        return False
    if any(int(a.get("revision") or 0) > 0 for a in assets):
        return False
    return True


def prune_default_projects(store: Store, user_id: str) -> int:
    """去掉堆积的「未命名项目 / 本地项目」：有正式项目则全删；否则只留一个未命名。"""
    projects = store.projects(user_id)
    defaults = [p for p in projects if p.get("name") in DEFAULT_PROJECT_NAMES]
    others = [p for p in projects if p.get("name") not in DEFAULT_PROJECT_NAMES]
    removed = 0
    keep_id: str | None = None
    if others:
        for project in defaults:
            if store.delete_project(user_id, project["id"]) is not None:
                removed += 1
        keep_id = others[0]["id"]
    elif defaults:
        keep = defaults[0]
        keep_id = keep["id"]
        if keep.get("name") != DEFAULT_PROJECT_NAME:
            store.update_project(user_id, keep["id"], name=DEFAULT_PROJECT_NAME)
        for project in defaults[1:]:
            if store.delete_project(user_id, project["id"]) is not None:
                removed += 1
    if keep_id:
        current = store.user_by_id(user_id) or {}
        last = current.get("last_project_id")
        if last != keep_id and (not last or not store.project(user_id, last)):
            store.update_user(user_id, last_project_id=keep_id)
    return removed


def discard_unused_guest_defaults(store: Store, guest_id: str) -> int:
    """绑定前丢掉访客空壳默认项目，避免每次登录都搬进邮箱用户。"""
    removed = 0
    for project in list(store.projects(guest_id)):
        if not _project_looks_unused(store, guest_id, project):
            continue
        if store.delete_project(guest_id, project["id"]) is not None:
            removed += 1
    return removed


def _user_tool_score(asset: dict) -> tuple:
    content = asset.get("content")
    try:
        size = len(json.dumps(content, ensure_ascii=False)) if content is not None else 0
    except TypeError:
        size = 0
    return (int(asset.get("revision") or 0), size, str(asset.get("updated_at") or ""))


def prune_duplicate_user_tools(store: Store, user_id: str) -> int:
    """用户级工具（笔记本/计算器/日历）只保留内容最丰富的一份。"""
    removed = 0
    for kind in ("notebook", "calc", "calendar"):
        items = store.assets(user_id, None, kind)
        if len(items) <= 1:
            continue
        keep = max(items, key=_user_tool_score)
        for asset in items:
            if asset["id"] == keep["id"]:
                continue
            if store.delete_asset(user_id, asset["id"]) is not None:
                removed += 1
    return removed


def discard_unused_guest_tools(store: Store, guest_id: str, user_id: str) -> int:
    """绑定前：若邮箱用户已有笔记本等，丢掉访客空壳工具，避免覆盖/堆积。"""
    removed = 0
    for kind in ("notebook", "calc", "calendar"):
        user_items = store.assets(user_id, None, kind)
        user_best = max((_user_tool_score(a) for a in user_items), default=(0, 0, ""))
        for asset in list(store.assets(guest_id, None, kind)):
            if _user_tool_score(asset) > user_best:
                continue
            if store.delete_asset(guest_id, asset["id"]) is not None:
                removed += 1
    return removed


def ensure_workspace(store: Store, user: dict) -> dict:
    oid = workspace_user_id(user)
    projects = store.projects(oid)
    if projects:
        return user
    project = store.create_project(oid, DEFAULT_PROJECT_NAME)
    return seed_project(store, user, project)


class LocalPreferencesBody(BaseModel):
    pdf_dir: str = ""


_remote_me_cache: dict[tuple[str, str], tuple[float, dict]] = {}
_REMOTE_ME_TTL_SEC = 60.0


def _http_get_json(url: str, headers: dict[str, str], timeout: float = 15.0) -> tuple[int, Any]:
    """GET JSON。桌面 sidecar 的 ssl.SSLContext 会因缺少运行时 OpenSSL 配置报 Errno 2，
    因此对本机 http:// 走 http.client，避免创建 SSL 上下文；https:// 仍用 httpx。"""
    import http.client

    parsed = urlparse(url)
    scheme = (parsed.scheme or "http").lower()
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    host = parsed.hostname or "127.0.0.1"
    if scheme == "http":
        port = parsed.port or 80
        try:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            status = int(resp.status)
            conn.close()
        except OSError as exc:
            raise HTTPException(502, f"无法验证远程账号：{exc}") from None
        if not raw:
            return status, {}
        try:
            return status, json.loads(raw.decode("utf-8"))
        except Exception:
            raise HTTPException(502, "远程账号响应无效。") from None
    if scheme != "https":
        raise HTTPException(502, f"不支持的账号服务协议：{scheme}")
    try:
        response = httpx.get(url, headers=headers, timeout=timeout)
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"无法验证远程账号：{exc}") from None
    try:
        payload = response.json() if response.content else {}
    except Exception:
        payload = {}
    return int(response.status_code), payload


def fetch_remote_account(token: str) -> dict:
    """用远程 JWT 调 mcp /api/account/me，确认邮箱后再挂到本机 users。"""
    import time

    token = (token or "").strip()
    if not token:
        raise HTTPException(401, "请先登录远程账号。")
    base = mcp_remote_base().rstrip('/')
    cache_key = (base, token)
    cached = _remote_me_cache.get(cache_key)
    if cached and (time.monotonic() - cached[0]) < _REMOTE_ME_TTL_SEC:
        return dict(cached[1])
    url = f"{base}/api/account/me"
    status, payload = _http_get_json(
        url,
        {"Authorization": f"Bearer {token}", "Accept": "application/json"},
        timeout=15.0,
    )
    if status in (401, 403):
        detail = "远程账号无效或已过期。"
        if isinstance(payload, dict) and payload.get("error"):
            detail = str(payload["error"])
        raise HTTPException(401, detail)
    if status >= 400:
        detail = "远程账号无效或已过期。"
        if isinstance(payload, dict) and payload.get("error"):
            detail = str(payload["error"])
        raise HTTPException(502, detail)
    if not isinstance(payload, dict):
        raise HTTPException(502, "远程账号响应无效。")
    email = str(payload.get("email") or "").strip().lower()
    if not EMAIL.match(email):
        raise HTTPException(502, "远程账号未返回有效邮箱。")
    account = {"id": str(payload.get("id") or ""), "email": email}
    _remote_me_cache[cache_key] = (time.monotonic(), account)
    if len(_remote_me_cache) > 64:
        cutoff = time.monotonic() - _REMOTE_ME_TTL_SEC
        for key in [k for k, (ts, _) in _remote_me_cache.items() if ts < cutoff]:
            _remote_me_cache.pop(key, None)
    return dict(account)


def ensure_local_user_for_email(store: Store, email: str) -> tuple[dict, bool]:
    """按注册邮箱确保本机 users 行存在；新建时密码仅占位，日常靠远程 JWT。"""
    email = email.strip().lower()
    found = store.user_by_email(email)
    if found:
        return found, False
    user = store.create_user(email, secrets.token_urlsafe(24))
    return user, True


def bind_local_account(store: Store, remote_jwt: str, password: str | None = None) -> dict:
    remote = fetch_remote_account(remote_jwt)
    user, created = ensure_local_user_for_email(store, remote["email"])
    if password and 6 <= len(password) <= 128:
        user = store.update_user(user["id"], password_hash=hash_password(password)) or user
    claimed = 0
    # 仅迁移历史离线版本留下的访客资产；新版本不会再创建该账号。
    guest = store.user_by_email(LEGACY_GUEST_EMAIL)
    if guest and guest["id"] != user["id"]:
        # 先丢掉访客空壳默认项/空笔记本，再认领有内容的资产。
        discard_unused_guest_defaults(store, guest["id"])
        discard_unused_guest_tools(store, guest["id"], user["id"])
        claimed = store.reassign_owner(guest["id"], user["id"])
    prune_default_projects(store, user["id"])
    prune_duplicate_user_tools(store, user["id"])
    user = store.ensure_access_token(user)
    user = ensure_workspace(store, user)
    store.ensure_user_tools(user["id"])
    prune_duplicate_user_tools(store, user["id"])
    user = store.user_by_id(user["id"]) or user
    return {
        "token": create_token(user["id"]),
        "user": public_user(user),
        "created": created,
        "claimed": claimed,
        "email": remote["email"],
    }


def create_app(store: Store | None = None) -> FastAPI:
    app_store = store or create_store()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.store = app_store
        yield

    app = FastAPI(title="office-backend", lifespan=lifespan)
    app.state.store = app_store

    # Electron 打包态用本机 HTTP 托管前端；同源访问远程 mcp，并避开 /assets API 路由抢静态资源。
    desktop = os.environ.get("OFFICE_DESKTOP", "").strip() in {"1", "true", "yes"}
    web_root: Path | None = None
    raw_web = os.environ.get("OFFICE_WEB_DIST", "").strip()
    if desktop and raw_web:
        candidate = Path(raw_web).expanduser().resolve()
        if candidate.is_dir() and (candidate / "index.html").is_file():
            web_root = candidate
    if desktop:
        from desktop_proxy import register_routes as register_desktop_proxy
        register_desktop_proxy(app, mcp_remote_base)
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def sqlite_write_batch(request: Request, call_next):
        """同一请求内多次 mutation 合并成一次脏表刷盘，避免项目切换反复重写整库。"""
        store = getattr(request.app.state, "store", None)
        batch = getattr(store, "batch", None)
        if callable(batch):
            with batch():
                return await call_next(request)
        return await call_next(request)

    if web_root is not None:
        root = web_root

        @app.middleware("http")
        async def desktop_web_static(request: Request, call_next):
            if request.method in ("GET", "HEAD"):
                rel = request.url.path.lstrip("/")
                target = root / ("index.html" if rel in ("", "index.html") else rel)
                try:
                    resolved = target.resolve()
                except OSError:
                    resolved = None
                if (
                    resolved is not None
                    and resolved.is_file()
                    and resolved.is_relative_to(root)
                ):
                    # index.html 带 CSP 与入口脚本名，必须每次校验；带哈希的 assets 可长期缓存。
                    hashed = rel.startswith("assets/")
                    cache = "public, max-age=31536000, immutable" if hashed else "no-cache"
                    return FileResponse(resolved, headers={"Cache-Control": cache})
            return await call_next(request)

    @app.exception_handler(HTTPException)
    async def http_error(_, exc: HTTPException):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_, exc: RequestValidationError):
        return JSONResponse({"error": validation_message(exc)}, status_code=422)

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/local/preferences")
    def get_local_preferences():
        return {
            "pdf_dir": str(file_root()),
            "pdf_dir_default": str(default_file_root()),
        }

    @app.get('/local/screen-lock')
    def get_screen_lock(user: dict = Depends(user_from)):
        from screen_lock import preferences
        return preferences(user['id'])

    @app.put('/local/screen-lock')
    def set_screen_lock(body: ScreenLockPreferencesBody, user: dict = Depends(user_from)):
        from screen_lock import update_preferences
        return update_preferences(user['id'], **body.model_dump())

    @app.post('/local/screen-lock/unlock')
    def unlock_screen(body: ScreenUnlockBody, user: dict = Depends(user_from)):
        from screen_lock import unlock
        return unlock(user['id'], body.password)

    @app.put("/local/preferences")
    def put_local_preferences(body: LocalPreferencesBody):
        raw = body.pdf_dir.strip()
        if not raw:
            path = set_file_root_override(None)
        else:
            path = set_file_root_override(Path(raw))
        return {
            "pdf_dir": str(path),
            "pdf_dir_default": str(default_file_root()),
        }

    @app.post("/local/bind-account")
    def local_bind_account(
        request: Request,
        body: BindAccountBody | None = None,
        store: Store = Depends(get_store),
    ):
        """远程注册/登录成功后：把本机 users 与注册邮箱关联，并认领访客资产。"""
        token = (request.headers.get("x-remote-token") or "").strip()
        if not token:
            raise HTTPException(401, "请先登录远程账号。")
        set_remote_token(token)
        return bind_local_account(store, token, body.password if body else None)

    @app.put("/local/password")
    def local_sync_password(
        request: Request,
        body: LocalPasswordBody,
        user: dict = Depends(user_from),
        store: Store = Depends(get_store),
    ):
        """远程改密成功后同步本机哈希；远程令牌必须属于当前本机账号。"""
        token = (request.headers.get("x-remote-token") or "").strip()
        if not token:
            raise HTTPException(401, "请先登录远程账号。")
        remote = fetch_remote_account(token)
        if remote["email"] != str(user.get("email") or "").strip().lower():
            raise HTTPException(403, "远程账号与本机账号不一致。")
        store.update_user(user["id"], password_hash=hash_password(body.password))
        return {"ok": True}

    def mcp_service_user(request: Request, store: Store = Depends(get_store)) -> dict:
        header = request.headers.get("authorization") or ""
        if not header.lower().startswith("bearer "):
            raise HTTPException(401, "服务令牌无效。")
        token = header.split(" ", 1)[1].strip()
        if not mcp_token_matches(token):
            raise HTTPException(401, "服务令牌无效。")
        user_token = (request.headers.get("x-user-access-token") or "").strip()
        user = store.user_by_access_token(user_token)
        if not user:
            raise HTTPException(401, "访问令牌无效。")
        return workspace_account(user)

    def pdf_for_index(store: Store, user: dict, document_id: str):
        asset = store.asset(user["id"], document_id)
        if not asset or asset.get("kind") != "pdf" or not asset.get("file_path"):
            raise HTTPException(404, "PDF 不存在或尚未上传。")
        path = resolve_asset_file_path(asset.get("file_path"), asset.get("id"))
        if not path:
            raise HTTPException(404, "PDF 文件缺失。")
        return asset, path

    def remember_index(store: Store, user_id: str, asset_id: str, status: dict) -> None:
        try:
            store.update_asset(user_id, asset_id, index_status=status.get("status"))
        except Exception:
            pass

    @app.post("/internal/pdf/{document_id}/index")
    def internal_ensure_pdf_index(
        document_id: str,
        user: dict = Depends(mcp_service_user),
        store: Store = Depends(get_store),
    ):
        asset, path = pdf_for_index(store, user, document_id)
        status = ensure_index(document_id=asset["id"], user_id=user["id"], path=path)
        remember_index(store, user["id"], asset["id"], status)
        return status

    @app.get("/internal/pdf/{document_id}/index")
    def internal_pdf_index_status(
        document_id: str,
        user: dict = Depends(mcp_service_user),
        store: Store = Depends(get_store),
    ):
        pdf_for_index(store, user, document_id)
        return get_index_status(document_id.strip())

    @app.post("/internal/pdf/{document_id}/search")
    def internal_search_pdf(
        document_id: str,
        body: PdfSearchBody,
        user: dict = Depends(mcp_service_user),
        store: Store = Depends(get_store),
    ):
        asset, path = pdf_for_index(store, user, document_id)
        status = get_index_status(asset["id"])
        if status.get("status") != "ready":
            status = ensure_index(document_id=asset["id"], user_id=user["id"], path=path)
            remember_index(store, user["id"], asset["id"], status)
        hits = search_chunks(document_id=asset["id"], query=body.query, top_k=body.top_k)
        return {"document_id": asset["id"], "status": status.get("status"), "hits": hits, "count": len(hits)}

    @app.post("/auth/register")
    def register(body: AuthBody, store: Store = Depends(get_store)):
        email = body.email.strip()
        if not EMAIL.match(email):
            raise HTTPException(400, "邮箱格式不正确。")
        if store.user_by_email(email):
            raise HTTPException(409, "该邮箱已注册。")
        user = store.create_user(email, body.password)
        user = ensure_workspace(store, user)
        return {"token": create_token(user["id"]), "user": public_user(user)}

    @app.post("/auth/logout")
    def auth_logout(_user: dict = Depends(user_from)):
        return {"ok": True}

    @app.post("/auth/login")
    def login(body: AuthBody, store: Store = Depends(get_store)):
        email = body.email.strip()
        user = store.user_by_email(email)
        if not user or not verify_password(body.password, user["password_hash"]):
            raise HTTPException(401, "邮箱或密码不正确。")
        user = store.ensure_access_token(user)
        user = ensure_workspace(store, user)
        return {"token": create_token(user["id"]), "user": public_user(user)}

    @app.get("/auth/me")
    def me(user: dict = Depends(user_from), store: Store = Depends(get_store)):
        store.ensure_access_token(user)
        user = ensure_workspace(store, user)
        store.ensure_user_tools(user["id"])
        user = store.user_by_id(user["id"]) or user
        project_id = user.get("last_project_id")
        if project_id and store.project(user["id"], project_id):
            added_project_asset = False
            if not store.assets(user["id"], project_id, "research"):
                store.create_asset(user["id"], project_id, "research", DEFAULT_RESEARCH_NAME, default_research())
                added_project_asset = True
            if not store.assets(user["id"], project_id, "diagram"):
                store.create_asset(user["id"], project_id, "diagram", DEFAULT_DIAGRAM_NAME, default_diagram())
                added_project_asset = True
            if added_project_asset:
                last = (store.user_by_id(user["id"]) or {}).get("last_assets")
                store.update_user(
                    user["id"],
                    last_assets=refresh_last_assets(store, user["id"], project_id, last),
                )
                user = store.user_by_id(user["id"]) or user
        return public_user(user)

    @app.get("/auth/access-token")
    def get_access_token(user: dict = Depends(user_from), store: Store = Depends(get_store)):
        user = store.ensure_access_token(user)
        return {"access_token": user["access_token"]}

    @app.put("/auth/password")
    def change_password(body: PasswordChangeBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        account = store.user_by_id(user["id"])
        if not account or not verify_password(body.current_password, account["password_hash"]):
            raise HTTPException(400, "当前密码不正确。")
        store.update_user(user["id"], password_hash=hash_password(body.new_password))
        return {"ok": True}

    @app.get("/auth/model-config")
    def get_user_model_config(user: dict = Depends(user_from), store: Store = Depends(get_store)):
        saved = public_model_config(store.get_user_model_config(user["id"]))
        mode = llm_config_set()
        # 直接按用户解析，不依赖 ContextVar（同步路由跑在线程池时更稳）。
        settings = settings_for_user(store, user["id"])
        set_current_model(settings)
        active = bool(settings.base_url and settings.name and (settings.source == "platform" or settings.api_key))
        return {
            "ok": True,
            **saved,
            "mode": mode,
            "source": "platform" if mode == 0 else "user",
            "can_save": mode in (1, 3),
            "active_configured": active,
            "active_model": settings.name or "未配置",
            "active_error": model_configuration_error() if not active else "",
        }

    @app.put("/auth/model-config")
    def put_user_model_config(body: UserModelConfigBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        if llm_config_set() not in (1, 3):
            raise HTTPException(400, "当前服务使用平台模型，不能修改用户自有模型配置。")
        api_key = body.api_key.strip()
        if not api_key:
            raise HTTPException(400, "请填写 API Key。")
        try:
            ciphertext, nonce = encrypt_api_key(user["id"], api_key)
        except CredentialEncryptionError as exc:
            raise HTTPException(503, str(exc)) from exc
        saved = store.upsert_user_model_config(user["id"], {
            "provider": body.provider,
            "model": body.model.strip(),
            "base_url": body.base_url,
            "api_key_ciphertext": ciphertext,
            "api_key_nonce": nonce,
            "api_key_last4": api_key[-4:],
            "encryption_version": 1,
        })
        set_current_model(settings_for_user(store, user["id"]))
        return {"ok": True, **public_model_config(saved)}

    @app.delete("/auth/model-config")
    def delete_user_model_config(user: dict = Depends(user_from), store: Store = Depends(get_store)):
        if llm_config_set() not in (1, 3):
            raise HTTPException(400, "当前服务使用平台模型，不能删除用户自有模型配置。")
        deleted = store.delete_user_model_config(user["id"])
        set_current_model(settings_for_user(store, user["id"]))
        return {"ok": True, "deleted": deleted}

    @app.get("/auth/translation-settings")
    def get_translation_settings(user: dict = Depends(user_from), store: Store = Depends(get_store)):
        saved = (store.user_by_id(user["id"]) or {}).get("translation_settings") or {}
        valid_domains = {
            "general", "investment_research", "financial_report", "accounting", "ipo_regulation",
            "macro_policy", "technology", "semiconductor", "healthcare", "consumer_internet", "legal",
        }
        legacy = str(saved.get("domain") or "")
        domains = [item for item in saved.get("domains", []) if item in valid_domains] if isinstance(saved.get("domains"), list) else []
        if not domains and legacy:
            domains = [{"finance": "investment_research", "ipo": "ipo_regulation"}.get(legacy, legacy)]
        if not domains:
            domains = ["investment_research", "financial_report"]
        return {
            "domains": domains[:4],
            "market": saved.get("market") if saved.get("market") in {"global", "china", "hong_kong", "us", "europe", "mixed"} else "global",
            "mode": saved.get("mode") if saved.get("mode") in {"faithful", "research", "terminology"} else "research",
            "context": str(saved.get("context") or ""),
        }

    @app.put("/auth/translation-settings")
    def put_translation_settings(body: TranslationSettingsBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        value = {"domains": body.domains, "market": body.market, "mode": body.mode, "context": body.context.strip()}
        store.update_user(user["id"], translation_settings=value)
        return value

    @app.post("/auth/access-token/rotate")
    def rotate_access_token(user: dict = Depends(user_from), store: Store = Depends(get_store)):
        user = store.rotate_access_token(user["id"])
        if not user:
            raise HTTPException(401, "请先登录。")
        return {"access_token": user["access_token"]}

    @app.get("/auth/skills")
    def skill_catalog(_user: dict = Depends(user_from)):
        return {"skills": list_skills()}

    @app.get("/auth/skills/{skill_id}")
    def download_skill(skill_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        user = store.ensure_access_token(user)
        try:
            payload, filename, media_type = render_skill(skill_id, user["access_token"])
        except KeyError:
            raise HTTPException(404, "没有这个 skill。") from None
        except FileNotFoundError as exc:
            raise HTTPException(500, f"skill 模板缺失：{exc}") from None
        except RuntimeError as exc:
            raise HTTPException(500, str(exc)) from None
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        if isinstance(payload, (bytes, bytearray)):
            return Response(content=bytes(payload), media_type=media_type, headers=headers)
        return PlainTextResponse(payload, media_type=media_type, headers=headers)

    @app.get("/projects")
    def list_projects(user: dict = Depends(user_from), store: Store = Depends(get_store)):
        # 顺手清掉历史绑定堆积的空壳「未命名 / 本地项目」与重复笔记本
        oid = workspace_user_id(user)
        prune_default_projects(store, oid)
        prune_duplicate_user_tools(store, oid)
        return {"projects": [public_project(p) for p in projects_of(store, user)]}

    @app.post("/projects")
    def add_project(body: NameBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        oid = owner_id(user)
        owner = store.user_by_id(oid) or user
        project = store.create_project(oid, body.name.strip())
        seed_project(store, owner, project)
        return public_project(project)

    @app.patch("/projects/{project_id}")
    def rename_project(project_id: str, body: NameBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        project = store.update_project(user["id"], project_id, name=body.name.strip())
        if not project:
            raise HTTPException(404, "项目不存在。")
        return public_project(project)

    @app.delete("/projects/{project_id}")
    def remove_project(project_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        projects = store.projects(user["id"])
        if len(projects) <= 1:
            raise HTTPException(400, "至少保留一个项目。")
        nxt = next((p for p in projects if p["id"] != project_id), None)
        if not nxt:
            raise HTTPException(400, "至少保留一个项目。")
        store.promote_user_assets(user["id"])
        removed = store.delete_project(user["id"], project_id)
        if removed is None:
            raise HTTPException(404, "项目不存在。")
        root = file_root()
        for asset in removed:
            if asset.get("kind") == "pdf":
                try:
                    delete_document_index(asset["id"])
                except Exception:
                    pass
            if asset.get("file_path"):
                path = Path(asset["file_path"])
                if path.is_file() and str(path).startswith(str(root)):
                    path.unlink(missing_ok=True)
        current = store.user_by_id(user["id"])
        if current and current.get("last_project_id") == project_id:
            store.update_user(
                user["id"],
                last_project_id=nxt["id"],
                last_assets=refresh_last_assets(
                    store, user["id"], nxt["id"], current.get("last_assets"), current,
                ),
            )
        return {"ok": True}

    @app.post("/projects/{project_id}/select")
    def select_project(project_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        project = store.project(user["id"], project_id)
        if not project:
            raise HTTPException(404, "项目不存在。")
        maps = store.assets(user["id"], project_id, "mindmap")
        if not maps:
            store.create_asset(user["id"], project_id, "mindmap", DEFAULT_MINDMAP_NAME, default_mindmap())
        research = store.assets(user["id"], project_id, "research")
        if not research:
            store.create_asset(user["id"], project_id, "research", DEFAULT_RESEARCH_NAME, default_research())
        diagrams = store.assets(user["id"], project_id, "diagram")
        if not diagrams:
            store.create_asset(user["id"], project_id, "diagram", DEFAULT_DIAGRAM_NAME, default_diagram())
        store.ensure_user_tools(user["id"])
        user_doc = store.user_by_id(user["id"])
        last = (user_doc or {}).get("last_assets")
        store.update_user(
            user["id"],
            last_project_id=project_id,
            last_assets=refresh_last_assets(store, user["id"], project_id, last, user_doc),
        )
        return public_user(store.user_by_id(user["id"]))

    @app.get("/projects/{project_id}/assets")
    def list_assets(project_id: str, kind: str | None = None, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        if not project_of(store, user, project_id):
            raise HTTPException(404, "项目不存在。")
        if kind and kind not in KINDS:
            raise HTTPException(400, "资产类型无效。")
        store.promote_user_assets(workspace_user_id(user))
        return {"assets": [public_asset(a) for a in assets_of(store, user, project_id, kind)]}

    @app.get("/user-tools")
    def user_tools(user: dict = Depends(user_from), store: Store = Depends(get_store)):
        """托盘快速记录用：笔记本与日历（待办）挂在用户下，不依赖当前项目。"""
        owner = workspace_user_id(user)
        store.ensure_user_tools(owner)

        def best(kind: str) -> dict | None:
            listed = store.assets(owner, None, kind)
            if not listed:
                return None
            # 历史绑定可能堆积多本；与前端 loadUserTool 一致取 revision 最高的
            chosen = max(listed, key=lambda item: int(item.get("revision") or 0))
            full = store.asset(owner, chosen["id"]) or chosen
            return public_asset(full, include_content=True)

        return {"notebook": best("notebook"), "calendar": best("calendar")}

    @app.get("/project-groups")
    def get_project_groups(user: dict = Depends(user_from), store: Store = Depends(get_store)):
        saved = store.get_project_group_store(workspace_user_id(user))
        return {
            "configured": saved is not None,
            "folders": (saved or {}).get("folders", []),
            "placements": (saved or {}).get("placements", {}),
            "collapsed": (saved or {}).get("collapsed", {}),
        }

    @app.put("/project-groups")
    def put_project_groups(body: ProjectGroupStoreBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        from project_groups import validate_project_groups
        try:
            fields = validate_project_groups(body.model_dump(), {project["id"] for project in projects_of(store, user)})
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        store.upsert_project_group_store(workspace_user_id(user), fields)
        return {"configured": True, **fields}

    @app.get("/projects/{project_id}/pdf-folders")
    def get_pdf_folders(project_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        if not project_of(store, user, project_id):
            raise HTTPException(404, "项目不存在。")
        saved = store.get_pdf_folder_store(workspace_user_id(user), project_id)
        if not saved:
            return {"configured": False, "folders": [], "placements": {}, "collapsed": {}}
        return {
            "configured": True,
            "folders": saved.get("folders") or [],
            "placements": saved.get("placements") or {},
            "collapsed": saved.get("collapsed") or {},
        }

    @app.put("/projects/{project_id}/pdf-folders")
    def put_pdf_folders(project_id: str, body: PdfFolderStoreBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        if not project_of(store, user, project_id):
            raise HTTPException(404, "项目不存在。")
        saved = store.upsert_pdf_folder_store(workspace_user_id(user), project_id, body.model_dump())
        return {
            "configured": True,
            "folders": saved.get("folders") or [],
            "placements": saved.get("placements") or {},
            "collapsed": saved.get("collapsed") or {},
        }

    @app.get("/projects/{project_id}/document-folders")
    def get_document_folders(project_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        if not project_of(store, user, project_id):
            raise HTTPException(404, "项目不存在。")
        saved = store.get_document_folder_store(workspace_user_id(user), project_id)
        if not saved:
            return {"configured": False, "folders": [], "placements": {}, "collapsed": {}}
        return {
            "configured": True,
            "folders": saved.get("folders") or [],
            "placements": saved.get("placements") or {},
            "collapsed": saved.get("collapsed") or {},
        }

    @app.put("/projects/{project_id}/document-folders")
    def put_document_folders(project_id: str, body: DocumentFolderStoreBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        if not project_of(store, user, project_id):
            raise HTTPException(404, "项目不存在。")
        saved = store.upsert_document_folder_store(workspace_user_id(user), project_id, body.model_dump())
        return {
            "configured": True,
            "folders": saved.get("folders") or [],
            "placements": saved.get("placements") or {},
            "collapsed": saved.get("collapsed") or {},
        }

    @app.post("/projects/{project_id}/assets")
    def add_asset(project_id: str, body: CreateAssetBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        project = project_of(store, user, project_id)
        if not project:
            raise HTTPException(404, "项目不存在。")
        if body.kind not in KINDS:
            raise HTTPException(400, "资产类型无效。")
        if body.source_url is not None and body.kind != "document":
            raise HTTPException(400, "来自互联网仅支持文档资产。")
        if body.kind == "sheet":
            content = {"name": body.name.strip()}
        elif body.kind == "document":
            if body.source_url is not None:
                try:
                    content = import_web_document(body.source_url)
                except ValueError as exc:
                    raise HTTPException(400, str(exc)) from exc
            else:
                content = {"type": "doc", "content": [{"type": "paragraph"}]}
        elif body.kind == "mindmap":
            content = default_mindmap(body.name.strip())
        elif body.kind == "research":
            try:
                content = research_content(body.content) if body.content is not None else default_research()
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        elif body.kind == "strategy":
            try:
                content = strategy_content(body.content) if body.content is not None else default_strategy(body.name.strip())
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        elif body.kind == "diagram":
            try:
                content = diagram_content(body.content) if body.content is not None else default_diagram()
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        elif body.kind == "project_plan":
            content = default_project_plan()
        elif body.kind == "calendar":
            content = default_calendar()
        elif body.kind == "calc":
            content = default_calc()
        elif body.kind == "notebook":
            content = default_notebook()
        elif body.kind == "outline_template":
            content = outline_template_content(body.content)
        else:
            content = None
        oid = owner_id(user, project)
        if is_singleton_user_kind(body.kind):
            existing = store.assets(oid, None, body.kind)
            if existing:
                current = store.asset(oid, existing[0]["id"]) or existing[0]
                return public_asset(current, include_content=True)
        placed = None if is_user_kind(body.kind) or (
            supports_scoped_visibility(body.kind) and body.visibility == "user"
        ) else project_id
        asset = store.create_asset(oid, placed, body.kind, body.name.strip(), content)
        owner = store.user_by_id(oid)
        if owner and body.kind != "outline_template":
            last = {**empty_last_assets(), **dict(owner.get("last_assets") or {})}
            last[body.kind] = asset["id"]
            store.update_user(
                oid,
                last_project_id=project_id,
                last_assets=last,
                recent_assets_by_project=recent_asset_histories(owner, project_id, asset["id"]),
            )
        return public_asset(asset, include_content=True)

    @app.get("/assets/recent")
    def list_recent_assets(project_id: str | None = None, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        """Return this user's opening history for one project."""
        owner = store.user_by_id(user["id"]) or user
        scope_project_id = project_id or owner.get("last_project_id")
        if not scope_project_id or not store.project(user["id"], scope_project_id):
            raise HTTPException(404, "项目不存在。")
        rows: list[dict] = []
        for asset_id in recent_asset_ids(owner, scope_project_id):
            asset = asset_of(store, user, asset_id)
            if not asset or asset.get("kind") not in KINDS:
                continue
            asset_project_id = asset.get("project_id")
            if asset_project_id and asset_project_id != scope_project_id:
                continue
            item = public_asset(asset)
            item["project_name"] = store.project(user["id"], scope_project_id)["name"]
            rows.append(item)
        return {"assets": rows}

    @app.put("/assets/recent")
    def reorder_recent_assets(body: RecentAssetOrderBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        """Persist a manual order for the current project's recent assets."""
        owner = store.user_by_id(user["id"]) or user
        project = store.project(user["id"], body.project_id)
        if not project:
            raise HTTPException(404, "项目不存在。")

        available: list[str] = []
        for asset_id in recent_asset_ids(owner, body.project_id):
            asset = asset_of(store, user, asset_id)
            if not asset or asset.get("kind") not in KINDS:
                continue
            asset_project_id = asset.get("project_id")
            if asset_project_id and asset_project_id != body.project_id:
                continue
            available.append(asset_id)

        requested = [asset_id.strip() for asset_id in body.asset_ids if asset_id.strip()]
        if len(requested) != len(set(requested)) or set(requested) != set(available):
            raise HTTPException(400, "最近浏览列表已变化，请刷新后重试。")

        histories = dict(owner.get("recent_assets_by_project") or {})
        histories[body.project_id] = requested
        store.update_user(user["id"], recent_assets_by_project=histories)
        return list_recent_assets(body.project_id, user, store)

    @app.delete("/assets/recent/{asset_id}")
    def dismiss_recent_asset(
        asset_id: str,
        project_id: str,
        user: dict = Depends(user_from),
        store: Store = Depends(get_store),
    ):
        """从当前项目的最近打开标签中关闭一份资产。"""
        owner = store.user_by_id(user["id"]) or user
        if not store.project(user["id"], project_id):
            raise HTTPException(404, "项目不存在。")
        store.update_user(
            user["id"],
            recent_assets_by_project=dismiss_project_recent_asset(owner, project_id, asset_id),
        )
        return list_recent_assets(project_id, user, store)

    @app.get("/assets/{asset_id}")
    def get_asset(
        asset_id: str,
        request: Request,
        meta: int = 0,
        user: dict = Depends(user_from),
        store: Store = Depends(get_store),
    ):
        asset = asset_of(store, user, asset_id)
        if not asset:
            raise HTTPException(404, "文件不存在。")
        # meta=1 只回版本等元数据，供浏览器本地缓存命中时跳过整份 JSON。
        include = meta != 1
        if include and is_encrypted(asset.get("content")):
            password = file_password_of(request)
            if not password:
                return public_asset(asset, include_content=True)
            return public_asset(asset, include_content=True, plaintext=unlock_sheet_content(asset, password))
        return public_asset(asset, include_content=include)

    @app.post('/assets/{asset_id}/copy')
    def copy_asset(asset_id: str, body: CopyAssetBody, request: Request,
                   user: dict = Depends(user_from), store: Store = Depends(get_store)):
        from copy import deepcopy
        import shutil
        source = asset_of(store, user, asset_id)
        if not source:
            raise HTTPException(404, '文件不存在。')
        if source['kind'] not in {'sheet', 'document', 'pdf', 'mindmap', 'diagram', 'research', 'project_plan', 'strategy'}:
            raise HTTPException(400, '该资产不支持另存副本。')
        password = file_password_of(request)
        encrypted = is_encrypted(source.get('content'))
        if encrypted:
            if not password:
                raise HTTPException(403, LOCKED_MESSAGE)
            unlock_sheet_content(source, password)
        owner = source['owner_id']
        existing = {item['name'] for item in store.assets(owner, source.get('project_id'), source['kind'])}
        base = source['name'][:65]
        name = f'{base}（副本）'
        count = 2
        while name in existing:
            name = f'{base}（副本 {count}）'
            count += 1
        asset = store.create_asset(owner, source.get('project_id'), source['kind'], name)
        path = None
        try:
            content = deepcopy(body.content)
            if source['kind'] == 'sheet' and isinstance(content, dict):
                content['id'] = asset['id']
            result = save_asset(asset['id'], SaveAssetBody(content=content, revision=0), request, user, store)
            fields = {'visibility': source.get('visibility', 'project')}
            if encrypted:
                fields['content'] = encrypt_sheet(content, password, asset_id=asset['id'])
            if source['kind'] == 'pdf' and source.get('file_path'):
                original = resolve_asset_file_path(source['file_path'], source['id'])
                if not original or not Path(original).is_file():
                    raise HTTPException(404, 'PDF 原文件不存在，无法另存副本。')
                path = file_root() / owner / (source.get('project_id') or 'personal') / f"{asset['id']}.pdf"
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(original, path)
                fields.update(file_path=str(path), filename=source.get('filename'), size=path.stat().st_size, index_status='pending')
            updated = store.update_asset(owner, asset['id'], **fields)
            return public_asset(updated, include_content=True, **({'plaintext': content} if encrypted else {}))
        except Exception:
            store.delete_asset(owner, asset['id'])
            if path:
                path.unlink(missing_ok=True)
            raise

    @app.put("/assets/{asset_id}")
    def save_asset(
        asset_id: str,
        body: SaveAssetBody,
        request: Request,
        user: dict = Depends(user_from),
        store: Store = Depends(get_store),
    ):
        asset = asset_of(store, user, asset_id)
        if not asset:
            raise HTTPException(404, "文件不存在。")
        if body.revision is not None and body.revision != asset.get("revision", 0):
            raise HTTPException(409, "内容已在其他会话更新，请重新打开。")
        fields: dict = {"revision": asset.get("revision", 0) + 1}
        if body.name is not None:
            fields["name"] = body.name.strip()
        if body.visibility is not None:
            if not supports_scoped_visibility(str(asset.get("kind") or "")):
                raise HTTPException(400, "该资产不支持修改可见范围。")
            elif body.visibility == "user":
                fields["visibility"] = "user"
                fields["project_id"] = None
            else:
                target = asset.get("project_id") or user.get("last_project_id")
                if not target or not store.project(asset["owner_id"], str(target)):
                    raise HTTPException(400, "无法设为项目可见：缺少当前项目。")
                fields["visibility"] = "project"
                fields["project_id"] = target
        if body.content is not None and asset["kind"] == "document" and exceeds(body.content):
            archived = archive_document(store, asset["owner_id"], asset)
            fresh = public_asset(archived["asset"], include_content=True)
            fresh["archived_name"] = archived["archived_name"]
            return fresh
        plaintext = None
        if body.content is not None:
            if asset['kind'] == 'sheet' and not is_encrypted(body.content):
                from sheet_identity import sheet_content_for_asset
                try:
                    body.content = sheet_content_for_asset(asset_id, body.content)
                except ValueError as exc:
                    raise HTTPException(409, str(exc)) from exc
            if asset['kind'] == 'diagram':
                try:
                    body.content = diagram_content(body.content)
                except ValueError as exc:
                    raise HTTPException(400, str(exc)) from exc
            if asset["kind"] == "strategy":
                try:
                    body.content = strategy_content(body.content)
                except ValueError as exc:
                    raise HTTPException(400, str(exc)) from exc
            if asset["kind"] == "research":
                if not isinstance(body.content, dict):
                    raise HTTPException(400, "研究图内容必须为对象。")
                try:
                    body.content = research_content(body.content)
                except ValueError as exc:
                    raise HTTPException(400, str(exc)) from exc
            if asset["kind"] == "pdf":
                if not isinstance(body.content, dict) or not set(body.content).issubset({"notebook", "translation"}):
                    raise HTTPException(400, "PDF 仅支持保存关联笔记本或译文。")
                # 笔记与逐页译文是同一 PDF 资产的两个独立子内容，局部保存不能互相覆盖。
                body.content = {
                    **(asset.get("content") if isinstance(asset.get("content"), dict) else {}),
                    **body.content,
                }
            if is_encrypted(asset.get("content")):
                password = file_password_of(request, body.password)
                if not password:
                    raise HTTPException(403, LOCKED_MESSAGE)
                unlock_sheet_content(asset, password)
                if is_encrypted(body.content):
                    raise HTTPException(400, "请提交未加密的表格内容。")
                fields["content"] = encrypt_sheet(body.content, password, asset_id=asset_id)
                plaintext = body.content
            else:
                fields["content"] = body.content
        updated = store.update_asset(asset['owner_id'], asset_id, expected_revision=asset.get('revision', 0), **fields)
        if not updated:
            raise HTTPException(409, '内容已更新，请重新读取后合并修改。')
        if plaintext is not None:
            return public_asset(updated, include_content=True, plaintext=plaintext)
        if is_encrypted((updated or {}).get("content")):
            return public_asset(updated, include_content=True)
        return public_asset(updated, include_content=True)

    @app.post("/assets/{asset_id}/encryption")
    def set_asset_encryption(
        asset_id: str,
        body: EncryptionBody,
        user: dict = Depends(user_from),
        store: Store = Depends(get_store),
    ):
        asset = asset_of(store, user, asset_id)
        if not asset or asset["kind"] != "sheet":
            raise HTTPException(404, "表格不存在。")
        encrypted = is_encrypted(asset.get("content"))
        password = body.password
        if body.action == "enable":
            if encrypted:
                raise HTTPException(400, "表格已经加密。")
            if password != (body.password_confirm or ""):
                raise HTTPException(400, "两次输入的文件密码不一致。")
            if len(password) < MIN_PASSWORD:
                raise HTTPException(400, f"文件密码至少 {MIN_PASSWORD} 位。")
            envelope = encrypt_sheet(asset.get("content") or {}, password, asset_id=asset_id)
            updated = store.update_asset(
                asset["owner_id"], asset_id,
                content=envelope, revision=asset.get("revision", 0) + 1,
            )
            store.delete_sheet_caches(asset["owner_id"], asset_id)
            return public_asset(updated, include_content=True, plaintext=asset.get("content") or {})
        if not encrypted:
            raise HTTPException(400, "表格尚未加密。")
        plaintext = unlock_sheet_content(asset, password)
        if body.action == "disable":
            updated = store.update_asset(
                asset["owner_id"], asset_id,
                content=plaintext, revision=asset.get("revision", 0) + 1,
            )
            return public_asset(updated, include_content=True)
        new_password = body.new_password or ""
        if len(new_password) < MIN_PASSWORD:
            raise HTTPException(400, f"文件密码至少 {MIN_PASSWORD} 位。")
        if new_password != (body.password_confirm or new_password):
            raise HTTPException(400, "两次输入的文件密码不一致。")
        envelope = encrypt_sheet(plaintext, new_password, asset_id=asset_id)
        updated = store.update_asset(
            asset["owner_id"], asset_id,
            content=envelope, revision=asset.get("revision", 0) + 1,
        )
        return public_asset(updated, include_content=True, plaintext=plaintext)

    @app.delete("/assets/{asset_id}")
    def remove_asset(asset_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset = store.asset(user["id"], asset_id)
        if not asset or asset.get("kind") not in KINDS:
            raise HTTPException(404, "文件不存在。")
        visible_project = asset.get("project_id") or user.get("last_project_id")
        same = store.assets(user["id"], visible_project, asset["kind"])
        if asset["kind"] not in ("pdf", "outline_template", "strategy", "diagram") and len(same) <= 1:
            raise HTTPException(400, "该类型至少保留一份。")
        store.delete_asset(user["id"], asset_id)
        if asset["kind"] == "sheet":
            store.delete_sheet_charts(user["id"], asset_id)
        if asset["kind"] == "pdf":
            try:
                delete_document_index(asset_id)
            except Exception:
                pass
        if asset.get("file_path"):
            path = Path(asset["file_path"])
            if path.is_file() and str(path).startswith(str(file_root())):
                path.unlink(missing_ok=True)
        user_doc = store.user_by_id(user["id"])
        last = dict(user_doc["last_assets"])
        recent = remove_recent_asset(user_doc, asset_id)
        if last.get(asset["kind"]) == asset_id:
            remain = [a for a in same if a["id"] != asset_id]
            last[asset["kind"]] = remain[0]["id"] if remain else None
        store.update_user(user["id"], last_assets=last, recent_assets_by_project=recent)
        return {"ok": True}

    @app.post("/assets/{asset_id}/open")
    @app.post("/assets/{asset_id}/select")
    def select_asset(
        asset_id: str,
        track_recent: bool = True,
        user: dict = Depends(user_from),
        store: Store = Depends(get_store),
    ):
        asset = asset_of(store, user, asset_id)
        if not asset:
            raise HTTPException(404, "文件不存在。")
        last = dict(store.user_by_id(user["id"])["last_assets"])
        last[asset["kind"]] = asset["id"]
        owner = store.user_by_id(user["id"]) or user
        scope_project_id = asset.get("project_id") or owner.get("last_project_id")
        fields = {"last_project_id": scope_project_id, "last_assets": last}
        if track_recent:
            if scope_project_id:
                fields["recent_assets_by_project"] = recent_asset_histories(owner, scope_project_id, asset["id"])
        store.update_user(user["id"], **fields)
        return public_user(store.user_by_id(user["id"]))

    @app.put("/assets/{asset_id}/file")
    async def upload_pdf(asset_id: str, file: UploadFile = File(...), user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset = store.asset(user["id"], asset_id)
        if not asset:
            raise HTTPException(404, "文件不存在。")
        if asset["kind"] != "pdf":
            raise HTTPException(400, "只有 PDF 可以上传文件。")
        dest = file_root() / user["id"] / asset["project_id"]
        dest.mkdir(parents=True, exist_ok=True)
        path = dest / f"{asset_id}.pdf"
        size = await save_uploaded_pdf(file, path)
        name = file.filename or asset["name"]
        if name.lower().endswith(".pdf"):
            name = name[:-4] or asset["name"]
        updated = store.update_asset(user["id"], asset_id, file_path=str(path), filename=file.filename or f"{name}.pdf",
                                     size=size, name=name, revision=asset.get("revision", 0) + 1,
                                     index_status="pending")
        last = dict(store.user_by_id(user["id"])["last_assets"])
        last["pdf"] = asset_id
        store.update_user(user["id"], last_assets=last)
        schedule_pdf_index(asset_id, user["id"], str(path))
        return public_asset(updated)

    def pdf_file(asset_id: str, user: dict, store: Store):
        asset = store.asset(user["id"], asset_id)
        if not asset or asset["kind"] != "pdf" or not asset.get("file_path"):
            raise HTTPException(404, "尚未上传 PDF。")
        path = resolve_asset_file_path(asset.get("file_path"), asset_id)
        if not path:
            raise HTTPException(404, "尚未上传 PDF。")
        # 旧绝对路径失效时，写回当前根目录，避免每次都靠兜底。
        if str(path) != str(asset.get("file_path") or ""):
            try:
                store.update_asset(user["id"], asset_id, file_path=str(path))
                asset["file_path"] = str(path)
            except Exception:
                pass
        return asset, path

    @app.get("/assets/{asset_id}/index")
    def asset_pdf_index(asset_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset, _path = pdf_file(asset_id, user, store)
        if not pg_configured():
            return {
                "document_id": asset["id"],
                "status": "missing",
                "asset_status": asset.get("index_status") or "",
                "page_count": 0,
                "chunk_count": 0,
                "phase": "",
                "progress_done": 0,
                "progress_total": 0,
                "batch_size": 256,
                "error": "",
            }
        status = dict(get_index_status(asset["id"]))
        status["asset_status"] = asset.get("index_status") or ""
        status.setdefault("batch_size", 256)
        return status

    def save_pdf_file(user: dict, asset: dict, path: Path, store: Store):
        size = path.stat().st_size
        if size > MAX_PDF:
            raise HTTPException(400, "PDF 不能超过 200 MB。")
        return public_asset(store.update_asset(user["id"], asset["id"], size=size, revision=asset.get("revision", 0) + 1))

    @app.post("/assets/{asset_id}/annotations")
    def annotate_pdf(asset_id: str, body: PdfAnnotBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset, path = pdf_file(asset_id, user, store)
        try:
            created = add_pdf_annotation(path, body.kind, body.page, body.boxes, body.content)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        saved = save_pdf_file(user, asset, path, store)
        annot = { "xref": created["xref"], "kind": body.kind, "page": body.page }
        if created.get("mark_xref"):
            annot["mark_xref"] = created["mark_xref"]
        return { **saved, "annot": annot }

    @app.patch("/assets/{asset_id}/annotations/{xref}")
    def update_pdf_annot(asset_id: str, xref: int, body: PdfAnnotUpdateBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset, path = pdf_file(asset_id, user, store)
        try:
            update_pdf_annotation(path, xref, body.content)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return save_pdf_file(user, asset, path, store)

    @app.delete("/assets/{asset_id}/annotations/{xref}")
    def delete_pdf_annot(asset_id: str, xref: int, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset, path = pdf_file(asset_id, user, store)
        try:
            deleted = delete_pdf_annotation(path, xref)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        saved = save_pdf_file(user, asset, path, store)
        return { **saved, "deleted": deleted }

    @app.get("/assets/{asset_id}/file")
    def download_pdf(asset_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset, path = pdf_file(asset_id, user, store)
        revision = str(asset.get("revision", 0))
        return FileResponse(
            path,
            media_type="application/pdf",
            filename=asset.get("filename") or f"{asset['name']}.pdf",
            headers={
                "Cache-Control": "no-store",
                "ETag": f'"{asset_id}-{revision}"',
                "X-Asset-Revision": revision,
                "Accept-Ranges": "bytes",
            },
        )

    @app.get("/assistant/status")
    def assistant_status(user: dict = Depends(user_from), store: Store = Depends(get_store)):
        settings = settings_for_user(store, user["id"])
        set_current_model(settings)
        configured = bool(settings.base_url and settings.name and (settings.source == "platform" or settings.api_key))
        return {
            "ok": True,
            "configured": configured,
            "has_api_key": bool(settings.api_key),
            "model_name": settings.name or "未配置",
            "error": model_configuration_error() if not configured else "",
        }

    def _sheet_asset(asset_id: str, user: dict, store: Store) -> tuple[dict, str]:
        asset = asset_of(store, user, asset_id)
        if not asset or asset["kind"] != "sheet":
            raise HTTPException(404, "表格不存在。")
        return asset, owner_id(user)

    @app.get("/assets/{asset_id}/sheet-cache")
    def get_sheet_cache(asset_id: str, sheet_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset, oid = _sheet_asset(asset_id, user, store)
        require_unencrypted_sheet(asset)
        found = store.get_sheet_cache(oid, asset_id, sheet_id)
        if not found:
            raise HTTPException(404, "尚未缓存表结构。")
        return public_sheet_cache(found)

    @app.put("/assets/{asset_id}/sheet-cache")
    def put_sheet_cache(asset_id: str, body: SheetCachePutBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset, oid = _sheet_asset(asset_id, user, store)
        require_unencrypted_sheet(asset)
        try:
            fields = normalize_cache_body(body.model_dump(), revision=body.revision)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        existing = store.get_sheet_cache(oid, asset_id, fields["sheet_id"])
        fingerprint = structure_fingerprint(fields)
        if existing and existing.get("profile_fingerprint") == fingerprint and (existing.get("profile") or "").strip():
            fields["profile"] = existing.get("profile") or ""
            fields["profile_fingerprint"] = fingerprint
        else:
            fields["profile"] = ""
            fields["profile_fingerprint"] = ""
        saved = store.upsert_sheet_cache(oid, asset_id, fields)
        return public_sheet_cache(saved)

    @app.patch("/assets/{asset_id}/sheet-cache")
    def patch_sheet_cache(asset_id: str, body: SheetCachePatchBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset, oid = _sheet_asset(asset_id, user, store)
        require_unencrypted_sheet(asset)
        existing = store.get_sheet_cache(oid, asset_id, body.sheet_id)
        if not existing:
            raise HTTPException(404, "尚未缓存表结构。")
        saved = store.upsert_sheet_cache(oid, asset_id, apply_cache_patch(existing, body.model_dump()))
        return public_sheet_cache(saved)

    @app.post("/assets/{asset_id}/sheet-cache/profile")
    async def post_sheet_profile(asset_id: str, body: SheetCacheProfileBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset, oid = _sheet_asset(asset_id, user, store)
        require_unencrypted_sheet(asset)
        if not model_configured():
            raise HTTPException(503, model_configuration_error())
        cache = store.get_sheet_cache(oid, asset_id, body.sheet_id)
        if not cache:
            raise HTTPException(404, "尚未缓存表结构。")
        try:
            profile, fingerprint = await generate_sheet_profile(cache)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        saved = store.upsert_sheet_cache(oid, asset_id, {
            **cache,
            "profile": profile,
            "profile_fingerprint": fingerprint,
        })
        return public_sheet_cache(saved)

    @app.post("/assets/{asset_id}/assistant/chart")
    async def post_sheet_chart(
        asset_id: str,
        body: SheetChartBody,
        user: dict = Depends(user_from),
        store: Store = Depends(get_store),
    ):
        asset, oid = _sheet_asset(asset_id, user, store)
        require_unencrypted_sheet(asset)
        if not model_configured():
            raise HTTPException(503, model_configuration_error())
        cache = store.get_sheet_cache(oid, asset_id, body.sheet_id)
        if not cache:
            raise HTTPException(404, "尚未缓存表结构，请稍后重试。")
        try:
            return await generate_sheet_chart(cache, body.description, body.selection)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/assets/{asset_id}/assistant/chart/stream")
    async def stream_sheet_chart(
        asset_id: str,
        body: SheetChartBody,
        user: dict = Depends(user_from),
        store: Store = Depends(get_store),
    ):
        asset, oid = _sheet_asset(asset_id, user, store)
        require_unencrypted_sheet(asset)
        if not model_configured():
            raise HTTPException(503, model_configuration_error())
        cache = store.get_sheet_cache(oid, asset_id, body.sheet_id)
        if not cache:
            raise HTTPException(404, "尚未缓存表结构，请稍后重试。")

        async def events():
            try:
                async for event in iter_sheet_chart_events(cache, body.description, body.selection):
                    yield sse_pack(event)
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                yield sse_pack({"type": "error", "error": "图表生成失败，请检查模型配置与服务日志。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })

    @app.get("/assets/{asset_id}/sheet-charts")
    def list_saved_sheet_charts(
        asset_id: str,
        sheet_id: str,
        user: dict = Depends(user_from),
        store: Store = Depends(get_store),
    ):
        asset, oid = _sheet_asset(asset_id, user, store)
        require_unencrypted_sheet(asset)
        rows = store.list_sheet_charts(oid, asset_id, sheet_id)
        return {"charts": [public_sheet_chart(row) for row in rows]}

    @app.post("/assets/{asset_id}/sheet-charts")
    def save_sheet_chart(
        asset_id: str,
        body: SheetChartSaveBody,
        user: dict = Depends(user_from),
        store: Store = Depends(get_store),
    ):
        asset, oid = _sheet_asset(asset_id, user, store)
        require_unencrypted_sheet(asset)
        try:
            chart = validate_chart_plan(body.chart)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        name = body.name.strip() or chart["title"] or "未命名图表"
        row = store.create_sheet_chart(oid, asset_id, body.sheet_id, {
            "name": name,
            "description": body.description.strip(),
            "chart": chart,
        })
        return public_sheet_chart(row)

    @app.put("/assets/{asset_id}/sheet-charts/{chart_id}")
    def rename_sheet_chart(
        asset_id: str,
        chart_id: str,
        body: SheetChartRenameBody,
        user: dict = Depends(user_from),
        store: Store = Depends(get_store),
    ):
        _, oid = _sheet_asset(asset_id, user, store)
        found = store.get_sheet_chart(oid, chart_id)
        if not found or found.get("document_id") != asset_id:
            raise HTTPException(404, "图表不存在。")
        name = body.name.strip()
        if not name:
            raise HTTPException(400, "图表名称不能为空。")
        updated = store.update_sheet_chart(oid, chart_id, {"name": name})
        return public_sheet_chart(updated or found)

    @app.post("/assistant/run")
    async def assistant_run(body: RunBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        if not model_configured():
            raise HTTPException(503, model_configuration_error())

        async def events():
            try:
                context = body.context
                if body.use_sheet_cache and context.get("surface") == "sheet":
                    doc_id = str(context.get("document_id") or "")
                    sheet_asset = store.asset(owner_id(user), doc_id)
                    if sheet_asset and is_encrypted(sheet_asset.get("content")):
                        # 加密表不落明文 cache；已在编辑器解锁时仍可用客户端选区继续问答。
                        pass
                    else:
                        sheet_id = str((context.get("selection") or {}).get("sheet_id") or "")
                        cache = store.get_sheet_cache(owner_id(user), doc_id, sheet_id)
                        context = bind_sheet_context(context, cache, body.intent)
                history = [item.model_dump() for item in body.history]
                async for event in iter_assistant_events(
                    context, body.intent, body.task, history, summary=body.summary,
                ):
                    yield sse_pack(event)
            except ValidationError:
                yield sse_pack({"type": "error", "error": "选区无效。"})
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except FileNotFoundError as exc:
                _log.exception("协作助手缺少技能文件")
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                _log.exception("协作助手请求失败")
                yield sse_pack({"type": "error", "error": "模型请求失败，请检查接口配置与服务日志。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })

    @app.post("/assistant/pdf-ask")
    async def assistant_pdf_ask(body: PdfAskBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        if not model_configured():
            raise HTTPException(503, model_configuration_error())
        if body.document_id.strip() == "":
            raise HTTPException(400, "缺少 document_id。")
        asset, path = pdf_file(body.document_id, user, store)
        if not body.question.strip():
            raise HTTPException(400, "请填写问题。")

        async def events():
            try:
                async for event in iter_pdf_ask_events(
                    selection=body.selection,
                    question=body.question,
                    page=body.page,
                    document_id=asset["id"],
                    user_id=user["id"],
                    path=str(path),
                    filename=body.filename or asset.get("filename") or asset.get("name") or "",
                    history=[item.model_dump() for item in body.history],
                ):
                    yield sse_pack(event)
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                _log.exception("PDF 问 AI 失败")
                yield sse_pack({"type": "error", "error": "模型请求失败，请检查接口配置与服务日志。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })

    async def information_account(user: dict = Depends(user_from)):
        token = remote_token()
        if not token:
            raise HTTPException(401, "请先登录远程账号。")
        account = await asyncio.to_thread(fetch_remote_account, token)
        if account["email"] != str(user.get("email") or "").strip().lower():
            raise HTTPException(403, "远程账号与当前本地账号不一致。")
        return user

    @app.post("/assistant/information/keywords")
    async def assistant_information_keywords(body: InformationKeywordBody, _user: dict = Depends(information_account)):
        if not model_configured():
            raise HTTPException(503, model_configuration_error())

        async def events():
            try:
                async for event in iter_keyword_events(body.kind, body.description, body.extra):
                    yield sse_pack(event)
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                yield sse_pack({"type": "error", "error": "生成关键字失败，请检查模型配置与服务日志。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })

    @app.post("/assistant/information/impact")
    async def assistant_information_impact(body: InformationImpactBody, _user: dict = Depends(information_account)):
        if not model_configured():
            raise HTTPException(503, model_configuration_error())

        async def events():
            try:
                async for event in iter_impact_events(body.group_id, body.item_ids):
                    yield sse_pack(event)
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                yield sse_pack({"type": "error", "error": "初步判断失败，请检查模型配置与服务日志。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })

    @app.post("/assistant/information/analyze")
    async def assistant_information_analyze(body: InformationAnalyzeBody, _user: dict = Depends(information_account)):
        if not model_configured():
            raise HTTPException(503, model_configuration_error())

        async def events():
            try:
                async for event in iter_analyze_events(body.item_id):
                    yield sse_pack(event)
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                yield sse_pack({"type": "error", "error": "深入分析失败，请检查模型配置与服务日志。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })

    @app.post("/assistant/information/review")
    async def assistant_information_review(body: InformationReviewBody, _user: dict = Depends(information_account)):
        if not model_configured():
            raise HTTPException(503, model_configuration_error())

        async def events():
            try:
                async for event in iter_review_events(body.group_id):
                    yield sse_pack(event)
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                yield sse_pack({"type": "error", "error": "深入点评失败，请检查模型配置与服务日志。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })

    @app.post("/assistant/company/operation")
    async def assistant_company_operation(body: CompanyOperationBody, _user: dict = Depends(information_account)):
        if not model_configured():
            raise HTTPException(503, model_configuration_error())

        async def events():
            try:
                async for event in iter_operation_events(body.model_dump()):
                    yield sse_pack(event)
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                _log.exception("Company operation skill failed")
                yield sse_pack({"type": "error", "error": "经营预测失败，请检查模型配置及远程数据。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/assistant/valuation/tang/analyze")
    async def assistant_valuation_tang_analyze(body: ValuationTangAnalyzeBody, _user: dict = Depends(information_account)):
        if not model_configured():
            raise HTTPException(503, model_configuration_error())

        async def events():
            try:
                async for event in iter_tang_analyze_events(body.analysis_id, body.indicator_id):
                    yield sse_pack(event)
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                yield sse_pack({"type": "error", "error": "AI 解析失败，请检查模型配置与服务日志。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })

    @app.post("/assistant/pdf-summary")
    async def assistant_pdf_summary(body: PdfSummaryBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        pdf_file(body.document_id, user, store)

        async def events():
            try:
                async for event in iter_pdf_selection_summary_events(body.selection):
                    yield sse_pack(event)
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                yield sse_pack({"type": "error", "error": "摘要生成失败，请检查模型配置与服务日志。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
        })

    @app.post("/assets/{asset_id}/translation/pages")
    async def translate_pdf_page(asset_id: str, body: PdfTranslationBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        if not model_configured():
            raise HTTPException(503, model_configuration_error())
        asset, path = pdf_file(asset_id, user, store)
        settings = (store.user_by_id(user["id"]) or {}).get("translation_settings") or {}

        async def events():
            try:
                async for event in iter_pdf_page_translation_events(
                    str(path), body.page, settings if isinstance(settings, dict) else {},
                ):
                    yield sse_pack(event)
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                yield sse_pack({"type": "error", "error": "翻译失败，请检查模型配置与服务日志。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
        })

    @app.post("/assets/{asset_id}/translation/selection")
    async def translate_pdf_selection(asset_id: str, body: PdfSelectionTranslationBody, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        if not model_configured():
            raise HTTPException(503, model_configuration_error())
        asset, path = pdf_file(asset_id, user, store)
        settings = (store.user_by_id(user["id"]) or {}).get("translation_settings") or {}

        async def events():
            try:
                async for event in iter_pdf_selection_translation_events(
                    str(path), body.page, body.selection, settings if isinstance(settings, dict) else {},
                ):
                    yield sse_pack(event)
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                yield sse_pack({"type": "error", "error": "划词翻译失败，请检查模型配置与服务日志。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
        })

    @app.post("/assets/{asset_id}/outline/generate")
    async def generate_pdf_outline(asset_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        """Generate a native-PDF outline without exposing cross-project assets."""
        if not model_configured():
            raise HTTPException(503, model_configuration_error())
        asset, path = pdf_file(asset_id, user, store)

        async def events():
            try:
                status = get_index_status(asset["id"])
                if status.get("status") != "ready":
                    yield sse_pack({"type": "progress", "stage": "index", "message": "正在准备 PDF 索引…"})
                    status = ensure_index(document_id=asset["id"], user_id=user["id"], path=path)
                    remember_index(store, user["id"], asset["id"], status)
                if status.get("empty"):
                    yield sse_pack({"type": "error", "error": "未提取到可用文本层，扫描件暂不支持生成大纲。"})
                    return
                async for event in iter_outline_events(asset["id"], str(path)):
                    yield sse_pack(event)
            except ValueError as exc:
                yield sse_pack({"type": "error", "error": str(exc)})
            except Exception:
                yield sse_pack({"type": "error", "error": "生成大纲失败，请检查模型配置与服务日志。"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })

    @app.get("/assets/{asset_id}/assistant-sessions")
    def list_assistant_sessions(asset_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset = asset_of(store, user, asset_id)
        if not asset or asset["kind"] not in ("sheet", "mindmap"):
            raise HTTPException(404, "工作区不存在。")
        oid = owner_id(user)
        rows = store.list_assistant_sessions(oid, asset_id)
        return {"ok": True, "sessions": [public_session_list_item(row) for row in rows]}

    @app.post("/assets/{asset_id}/assistant-sessions")
    def create_assistant_session(asset_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store)):
        asset = asset_of(store, user, asset_id)
        if not asset or asset["kind"] not in ("sheet", "mindmap"):
            raise HTTPException(404, "工作区不存在。")
        oid = owner_id(user)
        saved = store.upsert_assistant_session(oid, asset_id, {
            "title": "新对话",
            "anchor": {},
            "turns": [],
            "summary": "",
        })
        return {"ok": True, "session": public_session(saved)}

    @app.get("/assets/{asset_id}/assistant-sessions/{session_id}")
    def get_assistant_session(
        asset_id: str, session_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store),
    ):
        asset = asset_of(store, user, asset_id)
        if not asset or asset["kind"] not in ("sheet", "mindmap"):
            raise HTTPException(404, "工作区不存在。")
        oid = owner_id(user)
        found = store.get_assistant_session(oid, session_id)
        if not found or found.get("document_id") != asset_id:
            raise HTTPException(404, "会话不存在。")
        return {"ok": True, "session": public_session(found)}

    @app.put("/assets/{asset_id}/assistant-sessions/{session_id}")
    def put_assistant_session(
        asset_id: str,
        session_id: str,
        body: AssistantSessionBody,
        user: dict = Depends(user_from),
        store: Store = Depends(get_store),
    ):
        asset = asset_of(store, user, asset_id)
        if not asset or asset["kind"] not in ("sheet", "mindmap"):
            raise HTTPException(404, "工作区不存在。")
        oid = owner_id(user)
        existing = store.get_assistant_session(oid, session_id)
        if not existing or existing.get("document_id") != asset_id:
            raise HTTPException(404, "会话不存在。")
        fields: dict = {"id": session_id}
        if body.title is not None:
            fields["title"] = body.title.strip() or "新对话"
        if body.anchor is not None:
            if not isinstance(body.anchor, dict):
                raise HTTPException(400, "anchor 格式无效。")
            fields["anchor"] = body.anchor
        if body.turns is not None:
            try:
                fields["turns"] = validate_session_turns([item.model_dump() for item in body.turns])
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            if not fields.get("title"):
                current_title = (existing.get("title") or "").strip()
                if not current_title or current_title == "新对话":
                    fields["title"] = session_title(fields["turns"])
        if body.summary is not None:
            fields["summary"] = body.summary.strip()
        saved = store.upsert_assistant_session(oid, asset_id, {**existing, **fields})
        return {"ok": True, "session": public_session(saved)}

    @app.delete("/assets/{asset_id}/assistant-sessions/{session_id}")
    def delete_assistant_session(
        asset_id: str, session_id: str, user: dict = Depends(user_from), store: Store = Depends(get_store),
    ):
        asset = asset_of(store, user, asset_id)
        if not asset or asset["kind"] not in ("sheet", "mindmap"):
            raise HTTPException(404, "工作区不存在。")
        oid = owner_id(user)
        existing = store.get_assistant_session(oid, session_id)
        if not existing or existing.get("document_id") != asset_id:
            raise HTTPException(404, "会话不存在。")
        store.delete_assistant_session(oid, session_id)
        return {"ok": True, "deleted": session_id}

    @app.post("/assistant/validate")
    def assistant_validate(body: ValidateBody, _user: dict = Depends(user_from)):
        try:
            return validate_office_patch(body.patch, body.context)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except ValidationError:
            raise HTTPException(400, "文档或选区已改变，请重新生成建议。")

    register_quant_routes(app, user_from, get_store, asset_of, public_asset)
    from agent_tools.mount import mount_agent_tools  # noqa: E402

    mount_agent_tools(app)
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(create_app(), host=api_host(), port=api_port(), reload=False)

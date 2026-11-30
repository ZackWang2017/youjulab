"""把用户访问令牌写入外部 Agent skill 模板。"""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

from config import ROOT, office_api_base

PLACEHOLDER = "__ACCESS_TOKEN__"
OFFICE_BASE_PLACEHOLDER = "__OFFICE_BASE_URL__"
# 兼容旧模板占位符；渲染时一并替换为 office 基址。
LEGACY_MCP_BASE_PLACEHOLDER = "__MCP_BASE_URL__"
TEXT_SUFFIXES = {".md", ".py", ".txt", ".json", ".yml", ".yaml", ".toml"}

SKILLS = (
    {
        "id": "office",
        "name": "外部 Agent Skill",
        "filename": "youjulab-skill.md",
        "path": "youju-skills/SKILL.md",
        "kind": "file",
    },
    {
        "id": "workbuddy",
        "name": "WorkBuddy Skill",
        "filename": "youjulab.zip",
        "path": "youju-skills/workbuddy",
        "kind": "skill-dir",
        # WorkBuddy 只收 zip，并要求压缩包根目录就有 SKILL.md。
        "package_root": "",
    },
)


def list_skills() -> list[dict]:
    return [{"id": item["id"], "name": item["name"], "filename": item["filename"]} for item in SKILLS]


def skill_template_path(rel: str) -> Path:
    """开发态读仓库根；打包态读 PyInstaller _MEIPASS。"""
    relative = Path(rel)
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        meipass = Path(getattr(sys, "_MEIPASS", "") or "")
        if meipass.is_dir():
            candidates.append(meipass / relative)
    candidates.append(ROOT / relative)
    candidates.append(Path(__file__).resolve().parent / relative)
    for path in candidates:
        if path.exists():
            return path
    raise FileNotFoundError(f"找不到 skill 模板：{rel}")


def _replace_placeholders(text: str, access_token: str, base: str) -> str:
    return (
        text.replace(PLACEHOLDER, access_token)
        .replace(OFFICE_BASE_PLACEHOLDER, base)
        .replace(LEGACY_MCP_BASE_PLACEHOLDER, base)
    )


def _validate_placeholders(text: str) -> None:
    if PLACEHOLDER not in text:
        raise RuntimeError("skill 模板缺少令牌占位符。")
    if OFFICE_BASE_PLACEHOLDER not in text and LEGACY_MCP_BASE_PLACEHOLDER not in text:
        raise RuntimeError("skill 模板缺少 office 地址占位符。")


def _render_file_skill(path: Path, access_token: str) -> str:
    text = path.read_text(encoding="utf-8")
    _validate_placeholders(text)
    return _replace_placeholders(text, access_token, office_api_base())


def _render_skill_dir(path: Path, access_token: str, package_root: str) -> bytes:
    skill_md = path / "SKILL.md"
    if not skill_md.is_file():
        raise FileNotFoundError(f"skill 目录缺少 SKILL.md：{path}")
    _validate_placeholders(skill_md.read_text(encoding="utf-8"))
    base = office_api_base()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file_path in sorted(path.rglob("*")):
            if not file_path.is_file():
                continue
            if file_path.name.startswith(".") or "__pycache__" in file_path.parts:
                continue
            rel = file_path.relative_to(path).as_posix()
            arcname = f"{package_root}/{rel}" if package_root else rel
            raw = file_path.read_bytes()
            if file_path.suffix.lower() in TEXT_SUFFIXES:
                text = raw.decode("utf-8")
                raw = _replace_placeholders(text, access_token, base).encode("utf-8")
            archive.writestr(arcname, raw)
    return buffer.getvalue()


def render_skill(skill_id: str, access_token: str) -> tuple[str | bytes, str, str]:
    """返回 (内容, 下载文件名, media_type)。内容为 str 表示文本，bytes 表示 zip 包。"""
    spec = next((item for item in SKILLS if item["id"] == skill_id), None)
    if not spec:
        raise KeyError(skill_id)
    path = skill_template_path(spec["path"])
    if spec.get("kind") == "skill-dir":
        if not path.is_dir():
            raise FileNotFoundError(f"skill 目录不存在：{path}")
        payload = _render_skill_dir(path, access_token, spec.get("package_root", "youjulab"))
        return payload, spec["filename"], "application/zip"
    if not path.is_file():
        raise FileNotFoundError(f"skill 文件不存在：{path}")
    return _render_file_skill(path, access_token), spec["filename"], "text/markdown; charset=utf-8"

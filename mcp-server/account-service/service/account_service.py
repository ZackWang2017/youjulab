"""注册、登录、改密。密码哈希与本地办公库同一套 PBKDF2，但账号表独立。"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
from uuid import uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import account_repository as repo
from account_jwt import issue

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AccountError(Exception):
    def __init__(self, message: str, status: int = 400):
        self.status = status
        super().__init__(message)


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$", 1)
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()
    return secrets.compare_digest(check, digest)


def public_account(row: dict) -> dict:
    return {"id": row["id"], "email": row["email"]}


def register(body: dict) -> dict:
    email = str(body.get("email") or "").strip().lower()
    password = str(body.get("password") or "")
    if not _EMAIL.match(email):
        raise AccountError("邮箱格式不正确。")
    if len(password) < 6:
        raise AccountError("密码至少 6 位。")
    repo.ensure_schema()
    if repo.get_by_email(email):
        raise AccountError("该邮箱已注册。", 409)
    row = repo.insert(uuid4().hex, email, hash_password(password))
    token = issue(row["id"], row["email"])
    return {"token": token, "user": public_account(row)}


def login(body: dict) -> dict:
    email = str(body.get("email") or "").strip().lower()
    password = str(body.get("password") or "")
    repo.ensure_schema()
    row = repo.get_by_email(email)
    if not row or not verify_password(password, row["password_hash"]):
        raise AccountError("邮箱或密码不正确。", 401)
    token = issue(row["id"], row["email"])
    return {"token": token, "user": public_account(row)}


def change_password(account_id: str, current_password: str, new_password: str) -> None:
    if len(new_password) < 6:
        raise AccountError("新密码至少 6 位。")
    repo.ensure_schema()
    row = repo.get_by_id(account_id)
    if not row or not verify_password(current_password, row["password_hash"]):
        raise AccountError("当前密码不正确。", 400)
    repo.update_password(account_id, hash_password(new_password))


def issue_agent_token(account_id: str) -> dict:
    repo.ensure_schema()
    row = repo.get_by_id(account_id)
    if not row:
        raise AccountError("请先登录。", 401)
    token = issue(row["id"], row["email"], days=90, kind="agent")
    return {"access_token": token, "expires_in_days": 90}


def me(account_id: str) -> dict:
    repo.ensure_schema()
    row = repo.get_by_id(account_id)
    if not row:
        raise AccountError("请先登录。", 401)
    return public_account(row)


def _model_key() -> bytes:
    secret = (os.environ.get("ACCOUNT_JWT_SECRET") or "").strip()
    if len(secret) < 16:
        raise AccountError("服务未配置账号密钥，不能保存模型配置。", 503)
    return hashlib.sha256(b"youju-account-model:" + secret.encode()).digest()


def _load_model(account_id: str) -> dict | None:
    raw = repo.get_model_config(account_id)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _decrypt_key(account_id: str, record: dict) -> str:
    try:
        ciphertext = base64.urlsafe_b64decode(str(record.get("api_key_ciphertext") or ""))
        nonce = base64.urlsafe_b64decode(str(record.get("api_key_nonce") or ""))
        return AESGCM(_model_key()).decrypt(nonce, ciphertext, account_id.encode()).decode()
    except AccountError:
        raise
    except Exception as exc:
        raise AccountError("已保存的模型密钥无法读取，请重新保存。") from exc


def public_model_config(account_id: str) -> dict:
    record = _load_model(account_id)
    configured = bool(record and record.get("api_key_ciphertext"))
    provider = (record or {}).get("provider") or "deepseek"
    model = (record or {}).get("model") or "deepseek-flash"
    base_url = (record or {}).get("base_url") or "https://api.deepseek.com"
    active = False
    error = ""
    if configured:
        try:
            active = bool(_decrypt_key(account_id, record or {}) and model and base_url)
        except AccountError as exc:
            error = str(exc)
    else:
        error = "请先在设置中保存自有 DeepSeek API Key。"
    return {
        "ok": True,
        "configured": configured,
        "provider": provider,
        "model": model,
        "base_url": base_url,
        "key_last4": (record or {}).get("api_key_last4") or "",
        "mode": 1,
        "source": "user",
        "can_save": True,
        "active_configured": active,
        "active_model": model if active else "未配置",
        "active_error": "" if active else error,
    }


def save_model_config(account_id: str, body: dict) -> dict:
    provider = str(body.get("provider") or "deepseek").strip()
    model = str(body.get("model") or "").strip()
    base_url = str(body.get("base_url") or "").strip().rstrip("/")
    api_key = str(body.get("api_key") or "").strip()
    if provider != "deepseek":
        raise AccountError("自有模型当前只支持 DeepSeek。")
    if not model or not base_url:
        raise AccountError("请填写模型名称和 API 地址。")
    if not api_key:
        raise AccountError("请填写 API Key。")
    nonce = os.urandom(12)
    encrypted = AESGCM(_model_key()).encrypt(nonce, api_key.encode(), account_id.encode())
    repo.set_model_config(account_id, json.dumps({
        "provider": provider,
        "model": model,
        "base_url": base_url,
        "api_key_ciphertext": base64.urlsafe_b64encode(encrypted).decode(),
        "api_key_nonce": base64.urlsafe_b64encode(nonce).decode(),
        "api_key_last4": api_key[-4:],
    }, ensure_ascii=False))
    return public_model_config(account_id)


def delete_model_config(account_id: str) -> dict:
    repo.set_model_config(account_id, None)
    return {"ok": True, "deleted": True}


def model_credentials(account_id: str) -> tuple[str, str, str]:
    record = _load_model(account_id)
    if not record or not record.get("api_key_ciphertext"):
        raise AccountError("请先在设置中保存自有 DeepSeek API Key。", 503)
    return (
        str(record.get("base_url") or "").rstrip("/"),
        str(record.get("model") or "").strip(),
        _decrypt_key(account_id, record),
    )

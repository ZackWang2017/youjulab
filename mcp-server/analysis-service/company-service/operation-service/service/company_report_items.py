"""Company-only display overlays. Stable IDs and original statement values are never rewritten."""
from copy import deepcopy
from uuid import uuid4

from company_operation_table import CATEGORIES
from valuation_tang_service import ValuationError

MAX_COMPANY_ITEMS = 200


def apply_profile(table, profile):
    result = deepcopy(table)
    definitions = profile.get("items", [])
    by_id = {item["id"]: item for item in definitions}
    rows = result.setdefault("rows", [])
    for row in rows:
        override = by_id.get(row["id"], {})
        row["original_name"] = row.get("original_name") or row["name"]
        row["name"] = override.get("name", row["original_name"])
        row["hidden"] = override.get("hidden", False)
        row["source_type"] = "company" if override.get("type") == "company" else "model" if row["id"].startswith("model:") else "standard"
    known = {row["id"] for row in rows}
    for item in definitions:
        if item.get("type") == "company" and item["id"] not in known:
            rows.append({"id": item["id"], "name": item["name"], "original_name": item["original_name"],
                         "category": item["category"], "hidden": item.get("hidden", False),
                         "source_type": "company", "cells": {}})
    return result


def _name(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 128:
        raise ValuationError("项目名称须为1至128个字符。")
    return value.strip()


def update_profile(table, profile, body):
    updates, additions = body.get("updates", []), body.get("additions", [])
    if not isinstance(updates, list) or not isinstance(additions, list) or len(updates) > 1000 or len(additions) > MAX_COMPANY_ITEMS:
        raise ValuationError("报表项目请求格式或数量无效。")
    rows = {row["id"]: row for row in table.get("rows", [])}
    result = deepcopy(profile)
    result.setdefault("items", [])
    definitions = {item["id"]: item for item in result["items"]}
    seen = set()
    for change in updates:
        if not isinstance(change, dict) or set(change) - {"id", "name", "hidden"}:
            raise ValuationError("只能修改项目显示名及删除状态，编号、项目类型和所属报表不可修改。")
        item_id = change.get("id")
        if not isinstance(item_id, str) or item_id not in rows or item_id in seen:
            raise ValuationError("报表项目不存在、重复或不属于当前用户的公司。")
        seen.add(item_id)
        definition = definitions.setdefault(item_id, {"id": item_id})
        if "name" in change:
            definition["name"] = _name(change["name"])
        if "hidden" in change:
            if type(change["hidden"]) is not bool:
                raise ValuationError("项目删除状态必须是开关。")
            definition["hidden"] = change["hidden"]
    if sum(item.get("type") == "company" for item in definitions.values()) + len(additions) > MAX_COMPANY_ITEMS:
        raise ValuationError(f"每家公司最多创建{MAX_COMPANY_ITEMS}个自有报表项目（含已删除项目）。")
    for addition in additions:
        if not isinstance(addition, dict) or set(addition) - {"name", "category"} or addition.get("category") not in CATEGORIES:
            raise ValuationError("请选择新增项目所属的三大报表，编号由服务端分配。")
        name = _name(addition.get("name"))
        item_id = "C" + uuid4().hex
        definitions[item_id] = {"id": item_id, "name": name, "original_name": name, "category": addition["category"],
                                "type": "company", "hidden": False}
    result["items"] = list(definitions.values())
    return result

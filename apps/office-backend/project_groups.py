"""Validate user-owned project menu groups without changing project identity."""
from __future__ import annotations


def validate_project_groups(fields: dict, project_ids: set[str]) -> dict:
    ids: set[str] = set()

    def folders(rows, depth=0):
        if not isinstance(rows, list) or (rows and depth > 8):
            raise ValueError("分组最多支持 8 层子分组。")
        result = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("分组格式不正确。")
            identifier, name = row.get("id"), row.get("name")
            if not isinstance(identifier, str) or not identifier or len(identifier) > 100 or identifier in ids:
                raise ValueError("分组 ID 为空、重复或过长。")
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
                raise ValueError("分组名称须为 1 至 80 个字符。")
            ids.add(identifier)
            if len(ids) > 300:
                raise ValueError("最多支持 300 个分组。")
            result.append({"id": identifier, "name": name.strip(), "children": folders(row.get("children", []), depth + 1)})
        return result

    tree = folders(fields.get("folders", []))
    placements = fields.get("placements", {})
    if any(project not in project_ids or group not in ids for project, group in placements.items()):
        raise ValueError("项目或目标分组不存在，或无权访问该项目。")
    return {
        "folders": tree,
        "placements": dict(placements),
        "collapsed": {key: bool(value) for key, value in fields.get("collapsed", {}).items() if key in ids},
    }

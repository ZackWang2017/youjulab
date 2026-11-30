---
name: youjulab
description: "读写 youjulab 桌面端里的表格、文档、导图、draw.io 绘图、项目计划和 PDF 大纲。当用户提到 youjulab、办公资产、项目表格、资料库文档、思维导图、draw.io、项目计划，或要在 youjulab 里创建、读取、写入这些资产时使用。通过本机 office-backend 的 MCP 或 REST 操作，不要走腾讯文档、本地 Office/WPS 磁盘文件或远程财务 MCP。"
description_zh: "youjulab 办公资产"
description_en: "Read and write youjulab office assets"
display_name_zh: "youjulab 办公资产"
version: "1.0.0"
---

# youjulab 办公资产（WorkBuddy）

> 操作的是 **youjulab 桌面端资料库资产**，不是本机 Word/Excel 文件，也不是腾讯文档。
> 财务指标 / 公告解析 / 资讯抓取走远程 mcp-server，不在本 Skill 范围。

## 触发场景

- 「在 youjulab 里建一张表 / 写一篇文档 / 改导图」
- 「把内容写进资料库的某某项目」
- 「读取 youjulab 项目计划 / draw.io 绘图」

## 连接

| 项 | 值 |
| --- | --- |
| Base | `__OFFICE_BASE_URL__` |
| Token | `__ACCESS_TOKEN__` |
| Header | `Authorization: Bearer <token>` |

令牌只用来定位登录邮箱账号；项目与资产挂在账号下。重新下载 Skill 后请用新包覆盖旧包。

优先连 MCP（同进程）：

| 能力 | MCP | REST 前缀 |
| --- | --- | --- |
| 表格 | `__OFFICE_BASE_URL__/mcp/sheets` | `/api/spreadsheets/` |
| 文档 | `__OFFICE_BASE_URL__/mcp/documents` | `/api/documents/` |
| 导图 | `__OFFICE_BASE_URL__/mcp/mindmaps` | `/api/mindmaps/` |
| 绘图 | `__OFFICE_BASE_URL__/mcp/diagrams` | `/api/diagrams/` |
| 项目计划 | `__OFFICE_BASE_URL__/mcp/project-plans` | `/api/project-plans/` |

不能用 MCP 时，用本包脚本走 REST：

```bash
python3 scripts/youju_office.py ping
python3 scripts/youju_office.py call spreadsheets/read '{"project_name":"演示","table_name":"销售","sheet_name":"Sheet1"}'
```

鉴权与排错见 [references/auth.md](references/auth.md)。接口细节见 [references/api.md](references/api.md)。

## 强制流程

1. **确认目标**：项目名 + 资产名（表/文档/导图/绘图/计划）。名称定位，不要臆造 ID；绘图也可用返回的 `asset_id`。
2. **先读后写**：改已有资产前先 `read_*`；写入成功后再告诉用户已保存。
3. **版本冲突**：绘图整图覆盖必须带 `expected_revision`；409 时重新读取，不要盲目换版本号重试覆盖。
4. **边界**：不要调用远程财务 `/mcp`；不要用本 Skill 编辑本机 docx/xlsx（那是 WorkBuddy 本地文档 Skill）。

## 快速能力对照

| 用户意图 | 首选操作 |
| --- | --- |
| 新建/读写表格 | `create/read/write_spreadsheet`，样式用 merge/background/border/font |
| 写文档 | `write_document`（markdown + mode） |
| 改导图 | 整树用 `write_mindmap`；增量用 add/update/delete/move_node |
| 改 draw.io | 先 `read_diagram(include_xml=true)`，再 `write_diagram` |
| 项目计划 | `read_project_plan` 后按 `task_id` 增量改 |
| PDF 大纲 | 仅 `generate_pdf_outline(document_id)`，限文本型 PDF |

## 资源

| 路径 | 何时用 |
| --- | --- |
| `scripts/youju_office.py` | 无 MCP 时发 REST；`ping` / `call` |
| `references/auth.md` | 鉴权失败、地址不对、令牌轮换 |
| `references/api.md` | 查某类资产的参数与限制 |

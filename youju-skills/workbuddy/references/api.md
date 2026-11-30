# youjulab API 速查

所有 REST：`POST __OFFICE_BASE_URL__/api/...`，Header：`Authorization: Bearer __ACCESS_TOKEN__`。
MCP 工具名与下表「函数」列一致；参数同名。

## 表格 `/api/spreadsheets`

公共参数：`project_name`、`table_name`、`sheet_name`。范围：`start_cell`（默认 A1）、`end_cell`。

| 函数 | 路径 | 要点 |
| --- | --- | --- |
| create_spreadsheet | /create | 同名 sheet 已存在则失败 |
| read_spreadsheet | /read | 返回 values、sheet_names、revision；不自动创建 |
| write_spreadsheet | /write | 二维 `values`；名称不存在会创建；保留已有样式 |
| merge_cells | /merge | start_cell → end_cell |
| unmerge_cells | /unmerge | 取消与区域重叠的合并 |
| set_cell_background | /background | color=`#RRGGBB` 或颜色名；空/none 清除 |
| set_cell_border | /border | style、sides、color |
| set_cell_font | /font | 只改提供的字体字段 |

一次约 10000 单元格上限；大表分块读写。

## 文档 `/api/documents`

参数：`project_name`、`document_name`。

| 函数 | 路径 | 要点 |
| --- | --- | --- |
| create_document | /create | 同名失败 |
| read_document | /read | markdown + blocks |
| write_document | /write | mode=`replace\|append\|prepend\|insert\|update` |
| format_document | /format | 按 block_index 改块类型/加粗等 |

正文用 Markdown（标题、列表、引用、代码、加粗斜体等）。

## 导图 `/api/mindmaps`

参数：`project_name`、`mindmap_name`。节点用稳定 `node_id`。

| 函数 | 路径 | 要点 |
| --- | --- | --- |
| create_mindmap | /create | 可选 root_topic |
| read_mindmap | /read | root + 扁平 nodes |
| write_mindmap | /write | 嵌套 root 整树替换 |
| add_mindmap_node | /add-node | parent_id + topic |
| update_mindmap_node | /update-node | 按 node_id 改字段 |
| delete_mindmap_node | /delete-node | 不可删根 |
| move_mindmap_node | /move-node | new_parent_id + index |

## draw.io 绘图 `/api/diagrams`

| 函数 | 路径 | 要点 |
| --- | --- | --- |
| create_diagram | /create | project_name + diagram_name；graph 或 xml |
| read_diagram | /read | asset_id 或名称；`include_xml=true` 取完整 XML |
| write_diagram | /write | **必填 expected_revision**；graph 或 xml 整图替换 |

已有复杂图先读 XML 再改，勿用概览 nodes 重建。最多约 20 页 / 5000 单元 / 2MB。

## 项目计划 `/api/project-plans`

参数：`project_name`、`plan_name`。事项用 `task_id`。

| 函数 | 路径 | 要点 |
| --- | --- | --- |
| create_project_plan | /create | 空计划 |
| read_project_plan | /read | tasks + revision |
| add_project_plan_task | /add-task | 可指定 parent_id、日期、进度 |
| update_project_plan_task | /update-task | 有子项的父节点勿直接改日期/进度 |
| move_project_plan_task | /move-task | parent_id + index |
| delete_project_plan_task | /delete-task | 含全部子项 |

## PDF 大纲

仅 MCP：`generate_pdf_outline(document_id)`。限有文本层的 PDF；扫描件/OCR/摘要不在此列。

## 脚本示例

```bash
python3 scripts/youju_office.py call spreadsheets/write '{
  "project_name":"年度预算",
  "table_name":"销售表",
  "sheet_name":"Q1",
  "start_cell":"A1",
  "values":[["月份","金额"],["1月",100]]
}'
```

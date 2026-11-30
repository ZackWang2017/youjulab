# 外部 Agent 用的表格和文档 skill。与仓库根目录 skills/（协作助手提示词）分开。

入口进程：桌面端 office-backend（默认 http://127.0.0.1:8100），不是远程 mcp-server。

鉴权：下载时把当前 access token 与 `__OFFICE_BASE_URL__` 写入模板。令牌只用来找到登录邮箱账号。

## 下载物

| 设置页按钮 | 文件 | 适用 |
| --- | --- | --- |
| 外部 Agent Skill | `youjulab-skill.md` | 通用 Agent：单文件 self-contained Markdown |
| WorkBuddy Skill | `youjulab.zip` | WorkBuddy：zip 根目录含 SKILL.md（YAML 的 name 与 description），可直接选择导入 |

WorkBuddy 格式说明：下载的是 zip，根目录就是 `SKILL.md`。文件开头的 YAML 必须有 `name` 和 `description`。详细 API 放在 `references/`，REST 封装在 `scripts/youju_office.py`。解压后的目录可放到 `~/.codebuddy/skills/youjulab/`。

## 源文件

```
youju-skills/
  SKILL.md                 # 通用单文件模板
  workbuddy/
    SKILL.md               # WorkBuddy 入口
    scripts/youju_office.py
    references/auth.md
    references/api.md
  README.md
```

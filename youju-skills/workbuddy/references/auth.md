# 鉴权与连接

## 默认值（下载时已写入）

- Base URL：`__OFFICE_BASE_URL__`
- Access Token：`__ACCESS_TOKEN__`

可用环境变量覆盖（调试或令牌轮换后临时使用）：

```bash
export YOUJU_OFFICE_BASE="http://127.0.0.1:8100"
export YOUJU_OFFICE_TOKEN="<新令牌>"
python3 scripts/youju_office.py ping
```

## 常见错误

| 现象 | 处理 |
| --- | --- |
| 无法连接 / Connection refused | 确认 youjulab 桌面端已启动，office-backend 在监听 Base URL |
| HTTP 401 | 令牌失效：在 youjulab 设置 → 外部 Agent 重新生成并重新下载本 Skill |
| HTTP 404 资产不存在 | 核对项目名、表名/文档名/导图名是否与资料库一致 |
| HTTP 409 revision | 重新 `read_*`，用返回的新 revision 再写；不要只改数字重试 |
| 写错到腾讯文档或本地 docx | 停用本 Skill 的目标；那些走其它 WorkBuddy Skill |

## 安装

1. 在 youjulab 设置 → 外部 Agent 下载 `youjulab.zip`
2. WorkBuddy 设置中导入该 Skill 包
3. 或解压到 `~/.codebuddy/skills/youjulab/`

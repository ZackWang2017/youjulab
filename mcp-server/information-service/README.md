# 远程资讯

资讯是与持仓同级的独立功能，按登录用户管理资讯组，不属于项目或 Office 文件资产。
顶部为资讯组下拉菜单，提供新建、编辑、删除；右侧为“今日资讯”和“深入点评”。
每个用户有一个“资讯收藏栏”。不记录到资料库的最近打开资产中。

## 代码与数据

- `repository/`：PostgreSQL 资讯仓库、来源目录、RSS / 公告适配器、用户级微信读书会话存储。
- `service/`：资讯组、抓取、日期过滤、去重、收藏、点评持久化和扫码流程。
- `endpoints/`：`/api/information/*`，复用 MCP 的账号 JWT 认证。
- 新闻来源共享 `local-tools` 的财经接口和订阅实现。

沿用 MCP 的 `FINANCE_STORE=postgres`、`FINANCE_DATABASE_URL` 或 `FINANCE_DB_*`。
资讯保存在现有数据库的 `information_groups`、`information_items`、`information_reviews`。
仓库首次访问时执行幂等建表，兼容已有远程资讯结构，不导入桌面 SQLite、Cookie 或旧资产。
此次不执行数据迁移或删除历史数据。已有远程记录继续按其原有用户归属使用。

部署代码后，由操作者按现有方式重启 MCP。开发过程中不启动或重启真实服务。
RSSHub 的 `DIGEST_RSSHUB_BASE` 等来源配置放在 MCP 主机，不再传给桌面后台。

## 微信读书

只有用户请求获取且登录失效，或明确点击登录时才发起扫码。
二维码轮询、Cookie 与浏览器资料均按经过认证的用户隔离，不能跨用户读取扫码会话。
`INFORMATION_WEREAD_ROOT` 指定服务器私有会话目录，默认 `mcp-server/data/information-weread`，
其下使用用户 ID 的 SHA-256 目录。建议限制目录权限并纳入服务器私有数据管理。

默认使用 HTTP 扫码。可选浏览器回退需在服务端配置：

```dotenv
INFORMATION_WEREAD_BROWSER=1
INFORMATION_WEREAD_BROWSER_CHANNEL=chrome
# 或 INFORMATION_WEREAD_BROWSER_EXECUTABLE=/absolute/path/to/chrome
```

服务端需自行安装 Playwright 和浏览器。不会复用旧全局微信读书会话，需按用户重新扫码。

## AI 与桌面边界

资讯采集、数据和来源配置在远程 MCP；桌面不再提供本地资讯 CRUD、SQLite 仓库或微信 Bot 桥。
AI 关键字、分析与点评仍通过 Office 的流式模型编排，沿用当前用户已有的模型配置。
它只用远程用户 JWT 读取资讯并写回结果，不保存本地资讯副本；提示词随桌面 sidecar 打包。
正文读取请求由远程单页工具执行。

旧本地资讯表与资产保留在原数据库中，但不再出现在资料库或最近打开，也不会上传。
新的桌面备份不再收录这些旧记录；旧备份中的资讯字段被忽略，不影响远程资讯。
Weixin Bot 的接入设置、密钥、适配器、接口和同步代码均已删除，本期没有替代入口。

## 验证

```sh
.venv/bin/python -m unittest discover -s mcp-server/tests -p 'test_information*.py'
.venv/bin/python -m unittest discover -s apps/office-backend/tests -p test_information_skills.py
```

测试使用假仓库、临时目录和进程内 HTTP，不访问真实 PostgreSQL 或微信公众号。

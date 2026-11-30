# allocation-service 设计方案

状态：设计稿，待评审后实现。目标是把前几轮「行业 Beta 测算 + 风险平价配置 + 500 万四层配置」固化为可复用服务，接入 `analysis-service-web` 侧边栏「分析库 → 配置管理」页面。

## 一、目录与分层（严格遵循 endpoints / service / repository）

位置：`mcp-server/analysis-service/allocation-service/`（与 `company-service` 平级）。内部按三层拆：

```
allocation-service/
├── README.md
├── endpoints/
│   └── allocation_endpoint.py     # 对外 REST：/api/analysis/allocation/*；JWT owner、body 校验、路由注册
├── service/
│   ├── allocation_service.py      # 业务编排：参数校验 → 取数 → 算 Beta → 算配置 → 组装响应
│   ├── beta_calculator.py         # 纯计算：收益率对齐、OLS 回归、相关性矩阵、多窗口稳健性
│   ├── portfolio_allocator.py     # 纯计算：风险平价 ERC、压力测试、四层资金分配、能力验证阶梯
│   └── market_data.py             # 取数：AKShare 申万行业 + 沪深300，缓存读写，分红口径标注
└── repository/
    └── allocation_repository.py   # 持久化：配置方案快照、参数、结果 JSON；首次访问自动建表
```

依赖方向单向：`endpoints → service → repository`。`market_data.py` / `beta_calculator.py` / `portfolio_allocator.py` 是纯函数或带缓存的取数层，不碰数据库、不碰 HTTP，便于单测。

注册方式（与现有服务一致，改 `server.py` 三处）：
1. `sys.path` 加 `analysis-service/allocation-service/{repository,service,endpoints}`
2. `import allocation_endpoint`
3. `allocation_endpoint.register_routes(app, _CORS)`

鉴权：路径前缀 `/api/analysis` 已在 `server.py` 的 `_JWT_PREFIXES` 中，自动走 JWT；endpoint 内用 `current_sub()` / `verify_bearer` 取 owner（与 valuation-tang 相同）。所有数据按 owner 隔离。

## 二、数据与持久化

**数据源**：AKShare `index_hist_sw`（申万一级 31 行业日线）+ `index_zh_daily_sina('sh000300')`（基准）。服务端已装 akshare 1.20.70。注意口径：石油石化/环保/美容护理为 2021 版新分类，历史约 5 年，共同窗口从 2021-12 起；年化贴水需分红调整。

**缓存策略**（避免每次请求重新下载）：`market_data.py` 用文件缓存 `data/cache/{symbol}_{window}_{enddate}.csv`，按交易日更新。Beta 重算很快（纯 numpy），不缓存结果，只缓存原始行情。

**持久化表**（`db.connection.get_connection`，Postgres/SQLite 双模式，首次访问 `ensure_schema()` 自动建表，照搬 valuation_tang_repository 风格）：

```sql
CREATE TABLE allocation_plans (
    id            BIGSERIAL PRIMARY KEY,
    owner_id      TEXT NOT NULL,
    name          VARCHAR(120) NOT NULL,
    params        TEXT NOT NULL DEFAULT '{}',   -- 资金量/回撤阈值/市场权重等 JSON
    result        TEXT NOT NULL DEFAULT '{}',   -- 计算结果 JSON（行业Beta、配置权重、压力测试）
    window        VARCHAR(16) NOT NULL DEFAULT '3Y',
    data_as_of    DATE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_allocation_plans_owner
    ON allocation_plans (owner_id, updated_at DESC);
```

一张表即可：方案 = 参数快照 + 结果快照。不需要像 company-service 那样做多版本不可变快照（配置方案允许覆盖更新，符合「调参重算」的心智）。

## 三、REST API 设计

Base：`/api/analysis/allocation`。同步计算，沿用 `asyncio.to_thread` 包装（与现有 endpoint 一致），计算量小（几十毫秒），不需要流式。

| 方法 | 路径 | 说明 | 请求体 / 响应 |
|---|---|---|---|
| GET | `/meta` | 元数据：行业列表、可用窗口、数据截止日、口径说明 | `{industries, windows, data_as_of, notes}` |
| GET | `/plans` | 列出当前用户的配置方案 | `{plans: PlanSummary[]}` |
| POST | `/plans` | 创建方案（按参数实时计算并保存） | `{name, params} → Plan` |
| GET | `/plans/{id}` | 读取方案详情 | `→ Plan` |
| PUT | `/plans/{id}` | 改参数并重算（覆盖 result） | `{params} → Plan` |
| DELETE | `/plans/{id}` | 删除方案 | `→ {ok:true}` |
| POST | `/preview` | 只算不存（前端调参实时预览） | `{params} → Result` |

`GET /meta` 单独暴露是因为行业列表、数据截止日是页面初始化必需，且很少变化，前端可缓存。

**参数结构 `params`**（前后端共享的契约）：

```json
{
  "capital": 5000000,
  "max_drawdown": 0.25,
  "window": "3Y",
  "us_weight": 0.30,
  "cn_core_weight": 0.35,
  "sector_etf_weight": 0.15,
  "active_value_weight": 0.20,
  "active_start_weight": 0.03
}
```

权重之和应为 1，服务端强校验；不合法返回 400。

**结果结构 `result`**：

```json
{
  "beta_rows": [{"industry":"银行","code":"801780","beta":0.255,"alpha_annual_pct":12.6,"vol_annual_pct":16.5,"r2":0.31,"idio_vol_pct":14.2}],
  "corr_matrix": {"labels":[...],"values":[[...]]},
  "allocation": {"us":1500000,"cn_core":1750000,"sector_etf":750000,"active_value":1000000},
  "erc_sectors": [{"industry":"银行","weight":0.1805}, ...],
  "stress_test": {"mild":-0.19,"extreme":-0.33},
  "milestones": [{"level":1,"capital":150000,"condition":"连续12个月跑赢对应ETF"}],
  "data_as_of": "2026-11-27",
  "warnings": ["IC历史回撤-52.4%，超出阈值，不建议替代宽基"]
}
```

压力测试、能力验证阶梯、滚 IC 提示这些「分析结论」作为 `warnings` / `milestones` 由 service 层生成，前端只做展示——保证逻辑不散落在 UI。

## 四、前端交互流程

页面挂到已加好的「配置管理」占位上（`apps/analysis-service-web/src/main.ts` 增加 `allocation` view + `AllocationController`，复用现有 `mountXxx` 模式）。新建 `apps/office-copilot-web/src/allocation/`：`index.ts`（mount/render）+ `api.ts`（remoteJson 封装，照抄 valuation/api.ts）。

**交互路径**：

1. 进入页面 → 并行请求 `GET /meta` + `GET /plans`
2. 左侧：方案列表（可新建/删除），当前方案高亮；无方案时显示引导「新建第一份配置方案」
3. 右侧上部：参数面板（资金量、回撤阈值、四层权重滑块）。**改参数即时调 `POST /preview`（debounce 300ms）**，右侧图表实时刷新，不落库——这是「调参试算」的核心体验
4. 右侧下部：结果区
   - 四层资金卡片（金额自动算）
   - 行业 Beta 表（可排序）+ 行业 ERC 权重条形图
   - 压力测试双情境数字卡（温和/极端回撤，超阈值红色提示）
   - 能力验证阶梯时间线
5. 点「保存方案」→ `POST /plans`（或 `PUT /plans/{id}`）落库，左侧列表刷新
6. 所有读接口带 loading/empty/error 三态，错误用现有 `fail()` 机制显示

**关键交互原则**：试算（`preview`）与保存（`plans`）分离。用户调参时不会污染已保存方案；只有显式点保存才写入。这符合配置管理「反复试算、确定后固化」的使用心智。

**图表**：复用项目里现有的图表方案（ECharts，参见已生成的 HTML 研报），不引入新图表库。

## 五、实现步骤（评审通过后）

1. 服务端：建三层目录 + 四个 Python 文件 + `allocation_endpoint.py`；改 `server.py` 三处注册
2. 移植计算逻辑：从 `sw_beta_analysis.py` / `sw_allocation.py` 提取纯函数到 `beta_calculator.py` / `portfolio_allocator.py`；`market_data.py` 加缓存
3. 单测：`tests/test_allocation.py` — Beta 计算正确性（用固定数据集）、权重校验、压力测试边界；不连生产数据库（照现有约定）
4. 前端：新建 `allocation/` 模块 + `allocationApi`；改 `main.ts` 接入 view/controller；把占位页替换为真实页面
5. 联调：启动 mcp-server（8000）+ dev server，跑通「新建方案 → 调参预览 → 保存 → 刷新仍在」
6. 更新 README：写明表结构、API、数据口径、部署需重启 mcp-server

## 六、明确不做（本次范围外）

- 不做定时自动更新（后续可接 scheduler，先手动触发计算）
- 不做主动价值持仓台账（另一类数据，后续单独设计）
- 不做用户自定义行业/指数（固定 31 申万一级 + 沪深300）
- 不做回滚 IC 策略的实盘交易接口（只输出风险提示，不接期货账户）
- 不引入新的图表库、新的 Python 依赖（AKShare/pandas/numpy 已够）

## 待你确认

1. 参数面板的默认值是否就用当前这套（500 万 / 25% 回撤 / 30-35-15-20）？还是做成空表单让用户填？
2. 方案是否需要共享（多用户可见）？默认按 owner 私有，与现有服务一致。
3. `preview` 每次调参都重算 Beta 是否可接受？计算很快（纯 numpy 回归），但每次都要确认行情缓存新鲜度。若介意，可改为「参数变化只重算配置层，Beta 结果用上次快照」。

import { remoteJson } from '../remote/client';

/** 证券搜索结果；security_type 为「基金」表示 ETF。 */
export interface SecurityHit {
  ticker_code: string;
  name: string;
  security_type?: string | null;
}

export type PortfolioKind = 'holding' | 'paper';

export interface Portfolio {
  id: number;
  owner_id: string;
  name: string;
  base_currency: string;
  /** holding 是真实持仓，paper 是模拟仓。旧服务端没有这个字段。 */
  kind?: PortfolioKind;
  created_at: string;
  updated_at: string;
}

/** 「全部持仓统计」虚拟组合的 id：不在数据库里，由后端跨组合聚合。 */
export const ALL_PORTFOLIOS_ID = 0;
export const ALL_PORTFOLIOS_NAME = '全部持仓统计';
export const isAllPortfolios = (id: number | null): id is number => id === ALL_PORTFOLIOS_ID;

/** 持仓 / 统计响应里的组合信息；聚合视图带 aggregate 标记。 */
export interface PortfolioRef {
  id: number;
  name: string;
  aggregate?: boolean;
  portfolio_count?: number;
  portfolio_names?: string[];
}

export type PriceSource = 'live' | 'cache_today' | 'cache_last' | 'cash' | 'none' | 'manual';

export interface Holding {
  asset_type?: 'fixed_income' | 'fund' | null;
  id: number;
  ticker_code: string;
  stock_code: string;
  market_code: string;
  market_name: string;
  name: string;
  currency: string;
  shares: string;
  avg_cost: string;
  status: string;
  opened_at: string;
  current_price: string | null;
  price_source: PriceSource;
  price_trade_date: string | null;
  /** 实时价的取得时间；收盘价不使用 */
  price_as_of?: string | null;
  /** 相对上一收盘价的涨跌额（行情源提供） */
  change: string | null;
  /** 涨跌幅，小数 */
  change_pct: string | null;
  /** 年初至今涨跌幅，小数（行情源提供；源未给时用上年末收盘价推算） */
  year_change_pct: string | null;
  market_value: string | null;
  profit: string | null;
  return_rate: string | null;
  market_value_cny: string | null;
  profit_cny: string | null;
  current_allocation_pct: string | null;
  target_allocation_pct: string | null;
  /** 聚合视图：该资产来自哪些组合 */
  portfolios?: string[] | null;
}

export interface HoldingsSummary {
  total_market_value_cny: string;
  total_cost_cny: string;
  total_profit_cny: string;
  overall_return_rate: string | null;
  /** 组合市值相对上一收盘的增加额（人民币） */
  total_change_cny: string | null;
  /** 组合市值日涨跌幅，小数 */
  total_change_pct: string | null;
  /** 组合市值年涨跌幅，小数 */
  total_year_change_pct: string | null;
  total_target_allocation_pct: string;
  total_current_allocation_pct: string;
  holdings_count: number;
}

export interface FxRates { usd_cny: string; hkd_cny: string; fetched_at: string; }

export interface HoldingsOverview {
  portfolio: PortfolioRef;
  holdings: Holding[];
  summary: HoldingsSummary;
  fx: FxRates;
}

export interface Transaction {
  id: number;
  holding_id: number | null;
  ticker_code: string;
  currency: string;
  action: string;
  price: string;
  shares: string;
  amount: string;
  external_flow: string;
  occurred_at: string;
  note: string | null;
}

export interface NavPoint {
  date: string;
  nav: string;
  daily_return: string | null;
  total_value_cny: string;
  net_flow_cny: string;
  /** 截至当日的净投入（累计投入 − 累计取出），旧服务端可能没有 */
  net_invested_cny?: string;
  xirr: string | null;
}

export interface PortfolioStats {
  portfolio: PortfolioRef;
  nav: {
    current: string | null;
    previous: string | null;
    growth_rate: string | null;
    as_of: string | null;
    /** close=收盘价；live=实时行情 */
    as_of_source?: 'close' | 'live';
    /** 实时行情的取得时刻 */
    as_of_at?: string | null;
    previous_date: string | null;
    computed_at: string | null;
    /** 年初净值：上一年最后一条净值；今年建仓则为建仓日净值 1 */
    year_start: string | null;
    year_start_date: string | null;
    ytd_growth_rate: string | null;
    /** true 表示组合今年才建仓，「年初」实际是建仓日 */
    ytd_since_inception: boolean;
  };
  totals: {
    cum_invested_cny: string;
    cum_withdrawn_cny: string;
    total_market_value_cny: string;
    net_invested_cny: string;
    total_profit_cny: string;
    year_start_value_cny: string | null;
    ytd_inflow_cny: string | null;
    ytd_outflow_cny: string | null;
    ytd_profit_cny: string | null;
  };
  xirr: {
    current: string | null;
    as_of: string;
    /** 从首次按市值入账到今天的天数 */
    span_days?: number;
    /** false 时 current 是区间收益，不满一年不年化 */
    annualized?: boolean;
  };
  /** 年化波动率与夏普比率（基于每日净值收益率，252 个交易日年化） */
  risk: {
    volatility: string | null;
    sharpe: string | null;
    annualized_return: string | null;
    observations: number;
    min_observations: number;
    /** 无风险利率：中国 10 年期国债收益率 */
    risk_free: { rate: string; as_of: string; source: string; fetched_at: string } | null;
  };
  series: NavPoint[];
  previous_trading_day: string;
  year: number;
  dividends: DividendSummary;
}

export interface ScheduledTask {
  name: string;
  description: string;
  at: string;
  weekdays_only: boolean;
  depends_on: string[];
  timezone: string;
  today: string;
  today_status: string | null;
  today_detail: string | null;
  today_finished_at: string | null;
  running: boolean;
}

export type HoldingAction = 'add' | 'reduce' | 'close' | 'deposit' | 'withdraw' | 'dividend' | 'valuation';

/** 分红统计：按来源标的分组，yield_rate = 今年分红 / 当前持仓成本。 */
export interface DividendItem {
  ticker_code: string;
  name: string;
  total_cny: string;
  year_cny: string;
  count: number;
  last_date: string | null;
  cost_cny: string | null;
  yield_rate: string | null;
}

export interface DividendSummary {
  total_cny: string;
  year_cny: string;
  items: DividendItem[];
}

export interface BuyBody {
  asset_type?: 'fixed_income' | 'fund';
  currency?: string;
  amount?: string;
  ticker_code: string;
  name?: string;
  price?: string;
  shares: string;
  occurred_at?: string;
  note?: string;
  target_allocation_pct?: string;
  settle_with_cash?: boolean;
  /** 用组合现金结算时的扣款／入账币种；异于报价币种时服务端按汇率换汇 */
  settle_currency?: string;
}

export interface BasketLine {
  ticker_code: string;
  name?: string;
  price: string;
  /** ratio：按资金比例计算数量；shares：按填写的数量反推比例。 */
  basis: 'ratio' | 'shares';
  ratio?: string;
  shares?: string;
}

export interface BasketBody {
  total: string;
  occurred_at?: string;
  lines: BasketLine[];
}

export interface QuotePrice {
  ticker_code: string;
  currency: string;
  price: string | null;
}

export interface TransactionBody {
  amount?: string;
  action: HoldingAction;
  price?: string;
  shares: string;
  occurred_at?: string;
  note?: string;
  target_allocation_pct?: string;
  settle_with_cash?: boolean;
  settle_currency?: string;
  /** 分红来源标的，仅 action=dividend 时使用 */
  source_ticker?: string;
}

const base = '/api/portfolio/portfolios';
const overview = '/api/portfolio/overview';
/** 普通组合走 /portfolios/{id}/...，全部持仓统计走 /overview/... */
const scope = (id: number, tail: string) => (isAllPortfolios(id) ? `${overview}/${tail}` : `${base}/${id}/${tail}`);

export const portfolioApi = {
  list: async (kind: PortfolioKind = 'holding') => {
    const response = await remoteJson<{ portfolios: Portfolio[]; kind?: string }>(`${base}?kind=${kind}`);
    if (kind === 'paper' && response.kind !== 'paper') {
      throw new Error('远程服务还没有模拟仓接口，请重启 mcp-server 后再试。');
    }
    return response.portfolios;
  },
  create: (name: string, kind: PortfolioKind = 'holding') => remoteJson<Portfolio>(base, { method: 'POST', body: JSON.stringify({ name, kind }) }),
  rename: (id: number, name: string) => remoteJson<Portfolio>(`${base}/${id}`, { method: 'PUT', body: JSON.stringify({ name }) }),
  remove: (id: number) => remoteJson<{ ok: boolean }>(`${base}/${id}`, { method: 'DELETE' }),
  holdings: (id: number, refresh = true) => remoteJson<HoldingsOverview>(`${scope(id, 'holdings')}?refresh=${refresh ? 1 : 0}`),
  buy: (id: number, body: BuyBody) => remoteJson<Holding>(`${base}/${id}/holdings`, { method: 'POST', body: JSON.stringify(body) }),
  transact: (id: number, holdingId: number, body: TransactionBody) =>
    remoteJson<Holding>(`${base}/${id}/holdings/${holdingId}/transactions`, { method: 'POST', body: JSON.stringify(body) }),
  transactions: (id: number, holdingId?: number) =>
    remoteJson<{ transactions: Transaction[] }>(
      holdingId ? `${base}/${id}/holdings/${holdingId}/transactions` : `${base}/${id}/transactions`,
    ).then(r => r.transactions),
  stats: (id: number) => remoteJson<PortfolioStats>(scope(id, 'stats')),
  refreshStats: (id: number) => remoteJson<PortfolioStats>(scope(id, 'stats/refresh'), { method: 'POST' }),
  tasks: () => remoteJson<{ tasks: ScheduledTask[]; history: Array<Record<string, string | null>> }>('/api/scheduler/tasks'),
  runTask: (name: string) => remoteJson<Record<string, unknown>>(`/api/scheduler/tasks/${encodeURIComponent(name)}/run`, { method: 'POST' }),
  searchSecurities: (q: string) => remoteJson<{ data?: { items?: SecurityHit[] } }>(`/api/financial/securities/search?q=${encodeURIComponent(q)}`).then(r => r.data?.items || []),
  quotes: (tickers: string[]) => remoteJson<{ quotes: QuotePrice[] }>(`/api/portfolio/quotes?tickers=${encodeURIComponent(tickers.join(','))}`).then(r => r.quotes),
  openBasket: (id: number, body: BasketBody) => remoteJson<{ ok: boolean; count: number }>(`${base}/${id}/basket`, { method: 'POST', body: JSON.stringify(body) }),
  backtests: (id: number) => remoteJson<{ backtests: BacktestSaved[] }>(`${base}/${id}/backtests`).then(r => r.backtests),
  createBacktest: (id: number, body: BacktestRequest) => remoteJson<BacktestResult>(`${base}/${id}/backtests`, { method: 'POST', body: JSON.stringify(body) }),
  backtest: (id: number, backtestId: number) => remoteJson<BacktestResult>(`${base}/${id}/backtests/${backtestId}`),
  deleteBacktest: (id: number, backtestId: number) => remoteJson<{ ok: boolean }>(`${base}/${id}/backtests/${backtestId}`, { method: 'DELETE' }),
};

export type BacktestMode = 'months' | 'years' | 'calendar';

export type BacktestRebalance = 'month' | 'quarter' | 'year';

export interface BacktestRequest {
  name?: string;
  mode: BacktestMode;
  months?: number;
  years?: number;
  start_year?: number;
  end_year?: number;
  rebalance?: BacktestRebalance;
  lot_size?: number;
}

export interface BacktestSaved {
  id: number;
  name: string;
  mode: BacktestMode;
  months: number | null;
  years: number | null;
  start_year: number | null;
  end_year: number | null;
  rebalance?: BacktestRebalance | null;
  lot_size?: number | null;
  created_at: string;
}

export interface BacktestPoint {
  date: string;
  nav: string;
  daily_return: string | null;
  cumulative_return: string;
  total_value_cny: string;
}

export interface BacktestResult {
  backtest: BacktestSaved;
  period_label: string;
  window: { start: string; end: string; actual_start: string };
  source: string;
  weights: Array<{ ticker_code: string; name: string; market_code: string; weight: string; kind: 'security' | 'cash' }>;
  summary: {
    nav: string;
    total_value_cny: string;
    initial_value_cny: string;
    period_return: string;
    annualized_return: string | null;
    max_drawdown: string;
    volatility: string | null;
    trading_days: number;
    rebalance_count?: number;
  };
  series: BacktestPoint[];
  notes: string[];
}

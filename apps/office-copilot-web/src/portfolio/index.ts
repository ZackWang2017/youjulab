import { createIcons, icons } from 'lucide';
import * as echarts from 'echarts/core';
import { LineChart } from 'echarts/charts';
import { GridComponent, TooltipComponent, MarkLineComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { EChartsType } from 'echarts/core';
import { ALL_PORTFOLIOS_NAME, isAllPortfolios, portfolioApi, type BacktestResult, type BacktestSaved, type Holding, type HoldingAction, type HoldingsOverview, type PortfolioStats } from './api';
import { backtestHtml, drawBacktestCharts } from './backtest-view';
import { askPortfolioConfirm, openAdjustDialog, openBacktestDialog, openBatchDialog, openBuyDialog, openDividendDialog, openSchedulerDialog, openTransactionsDialog } from './dialogs';
import {
  formatClock, formatDate, formatDateTime, formatMoney, formatMoneyWithCurrency, formatPercent, formatPercentPoint, formatShares, signClass, toNumber,
} from './format';
import './style.css';

echarts.use([LineChart, GridComponent, TooltipComponent, MarkLineComponent, CanvasRenderer]);

export type PortfolioView = 'holdings' | 'stats' | 'backtest';

const esc = (value: string) => value.replace(/[&<>'"]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]!));

const SOURCE_LABEL: Record<string, { label: string; cls: string }> = {
  live: { label: '实时', cls: 'is-ok' },
  cache_today: { label: '收盘价', cls: '' },
  cache_last: { label: '收盘价', cls: '' },
  cash: { label: '现金', cls: '' },
  none: { label: '无报价', cls: '' },
};

function navAsOfLabel(nav: PortfolioStats['nav']): string {
  if (!nav.as_of) return '';
  if (nav.as_of_source === 'live') {
    const clock = formatClock(nav.as_of_at);
    const day = formatDate(nav.as_of_at || nav.as_of);
    return clock ? `净值日期 ${day} ${clock}` : `净值日期 ${day}`;
  }
  if (nav.as_of_source === 'close') return `净值日期 ${formatDate(nav.as_of)} 收盘`;
  return `净值日期 ${formatDate(nav.as_of)}`;
}

export interface PortfolioController {
  show(portfolioId: number | null, view: PortfolioView): Promise<void>;
  refresh(): Promise<void>;
  destroy(): void;
}

export interface PortfolioMountOptions {
  /** 持仓才有「全部持仓统计」；模拟仓没有。 */
  aggregate: boolean;
  /** 界面上对一个组合的叫法。 */
  noun: string;
  /** 模拟仓一次买入多只。真实持仓不提供。 */
  batchOpen?: boolean;
  /** 模拟仓在净值统计之后提供回测。 */
  backtest?: boolean;
}

export function mountPortfolio(
  section: HTMLElement,
  onError: (error: unknown) => void,
  options: PortfolioMountOptions = { aggregate: true, noun: '投资组合' },
): PortfolioController {
  section.innerHTML = '<div class="portfolio-shell" data-shell></div>';
  const shell = section.querySelector<HTMLElement>('[data-shell]')!;
  let portfolioId: number | null = null;
  let view: PortfolioView = 'holdings';
  let overview: HoldingsOverview | null = null;
  let stats: PortfolioStats | null = null;
  let backtests: BacktestSaved[] = [];
  let backtestId: number | null = null;
  let backtestResult: BacktestResult | null = null;
  let computingBacktest = false;
  let loading = false;
  let charts: EChartsType[] = [];
  let seq = 0;

  const disposeCharts = () => { charts.forEach(c => c.dispose()); charts = []; };
  const resize = () => charts.forEach(c => c.resize());
  window.addEventListener('resize', resize);

  const cashBalances = () => {
    const out: Record<string, number> = {};
    overview?.holdings.filter(h => h.market_code === 'CASH').forEach(h => { out[h.currency] = toNumber(h.shares) ?? 0; });
    return out;
  };

  async function load() {
    if (portfolioId === null) { render(); return; }
    const current = ++seq;
    loading = true;
    render();
    try {
      if (view === 'backtest' && options.backtest) {
        backtests = await portfolioApi.backtests(portfolioId);
        if (!backtests.some(item => item.id === backtestId)) backtestId = backtests[0]?.id ?? null;
        backtestResult = backtestId === null ? null : await portfolioApi.backtest(portfolioId, backtestId);
      } else if (view === 'holdings') overview = await portfolioApi.holdings(portfolioId);
      else {
        const [s, o] = await Promise.all([portfolioApi.stats(portfolioId), portfolioApi.holdings(portfolioId, false)]);
        stats = s;
        overview = o;
      }
    } catch (error) {
      if (current === seq) {
        if (view === 'backtest') backtestResult = null;
        const missing = error instanceof Error && /404/.test(error.message);
        onError(missing ? new Error('远程服务还没有回测接口，请重启 mcp-server 后再试。') : error);
      }
    } finally {
      if (current === seq) { loading = false; render(); }
    }
  }

  function render() {
    disposeCharts();
    if (portfolioId === null) {
      const hint = options.aggregate
        ? `在上方「${options.noun}」下拉菜单里新建一个组合，然后记录买入与现金进出。有了组合之后，下拉菜单里会出现「${ALL_PORTFOLIOS_NAME}」。`
        : `在上方「${options.noun}」下拉菜单里新建一个组合，然后记录买入与现金进出。`;
      shell.innerHTML = `<div class="portfolio-empty"><i data-lucide="${options.aggregate ? 'briefcase-business' : 'flask-conical'}"></i><h2>还没有${options.noun}</h2><p>${hint}</p></div>`;
      createIcons({ icons });
      return;
    }
    shell.innerHTML = view === 'holdings' ? holdingsHtml() : view === 'backtest' && options.backtest ? backtestHtml(backtests, backtestId, backtestResult, loading, computingBacktest) : statsHtml();
    createIcons({ icons });
    bind();
    if (view === 'stats' && stats) drawCharts();
    if (view === 'backtest' && backtestResult) drawBacktestCharts(shell, backtestResult, charts);
  }

  /** 全部持仓统计：跨组合聚合、只读，不能买卖。 */
  const aggregate = () => options.aggregate && isAllPortfolios(portfolioId);

  function aggregateNote() {
    const p = overview?.portfolio ?? stats?.portfolio;
    const count = p?.portfolio_count ?? 0;
    return count ? `合并 ${count} 个组合：${esc((p?.portfolio_names ?? []).join('、'))}` : '合并所有组合的持仓';
  }

  function holdingsHtml() {
    const fx = overview?.fx;
    const rows = overview?.holdings ?? [];
    const summary = overview?.summary;
    const all = aggregate();
    const fxLine = fx ? `汇率（兑人民币）：USD ${formatMoney(fx.usd_cny, 4)} · HKD ${formatMoney(fx.hkd_cny, 4)}<span class="portfolio-muted">更新 ${formatDateTime(fx.fetched_at)}</span>` : '<span class="portfolio-muted">正在获取行情…</span>';
    const head = `<header class="portfolio-head ${all ? 'is-aggregate' : ''}">
      <div><h1>${all ? `${ALL_PORTFOLIOS_NAME} · 实时市值` : '实时组合市值'}</h1><p>${all ? `<span class="portfolio-aggregate-note"><i data-lucide="layers"></i>${aggregateNote()}</span>` : ''}${fxLine}</p></div>
      <div class="portfolio-head-actions">
        ${all ? '' : '<button type="button" data-tx title="查看组合全部流水"><i data-lucide="receipt-text"></i>流水</button>'}
        <button type="button" data-tasks title="收盘后计划任务"><i data-lucide="clock"></i>计划任务</button>
        <button type="button" data-refresh ${loading ? 'disabled' : ''}><i data-lucide="refresh-ccw" class="${loading ? 'is-spinning' : ''}"></i>刷新行情</button>
        ${all || !options.batchOpen ? '' : '<button type="button" data-batch title="按总金额和比例一次买入多只证券"><i data-lucide="layers"></i>组合建仓</button>'}
        ${all ? '' : '<button type="button" class="primary" data-buy><i data-lucide="plus"></i>买入 / 存入</button>'}
      </div>
    </header>`;
    if (loading && !overview) return `${head}<div class="portfolio-state">正在加载持仓…</div>`;
    if (!rows.length) {
      return all
        ? `${head}<div class="portfolio-state"><p>所有组合都还没有持仓</p></div>`
        : `${head}<div class="portfolio-state"><p>暂无持仓</p><div class="portfolio-head-actions">${options.batchOpen ? '<button type="button" data-batch><i data-lucide="layers"></i>组合建仓</button>' : ''}<button type="button" data-buy><i data-lucide="plus"></i>新增买入 / 存入现金</button></div></div>`;
    }
    const body = rows.map(h => holdingRow(h, all)).join('');
    const dayChange = summary?.total_change_cny ?? null;
    const dayPct = summary?.total_change_pct ?? null;
    const yearPct = summary?.total_year_change_pct ?? null;
    const dayCell = summary && dayPct !== null
      ? `<td class="num ${signClass(dayPct)}">¥${formatMoney(dayChange, 2)}<div class="portfolio-sub">${formatPercent(dayPct, 2, true)}</div></td>`
      : '<td class="num">—</td>';
    const yearCell = summary && yearPct !== null
      ? `<td class="num ${signClass(yearPct)}">${formatPercent(yearPct, 2, true)}</td>`
      : '<td class="num">—</td>';
    const foot = summary ? `<tfoot><tr>
      <td colspan="${all ? 5 : 4}">合计（折算人民币）<small class="portfolio-muted">成本 ¥${formatMoney(summary.total_cost_cny, 2)}</small></td>
      ${dayCell}
      ${yearCell}
      <td></td>
      <td class="num strong">¥${formatMoney(summary.total_market_value_cny, 2)}</td>
      <td class="num ${signClass(summary.total_profit_cny)}">¥${formatMoney(summary.total_profit_cny, 2)}</td>
      <td class="num ${signClass(summary.overall_return_rate)}">${formatPercent(summary.overall_return_rate)}</td>
      <td class="num">${formatPercentPoint(summary.total_current_allocation_pct)}</td>
      ${all ? '' : `<td class="num portfolio-muted">${formatPercentPoint(summary.total_target_allocation_pct)}</td><td></td>`}</tr></tfoot>` : '';
    const columns = all
      ? '<th>资产</th><th>所属组合</th><th class="num">买入均价</th><th class="num">数量</th><th class="num">现价</th><th class="num">涨跌</th><th class="num">年涨跌</th><th class="num">市值</th><th class="num">市值(¥)</th><th class="num">盈亏</th><th class="num">收益率</th><th class="num">当前占比</th>'
      : '<th>资产</th><th class="num">买入均价</th><th class="num">数量</th><th class="num">现价</th><th class="num">涨跌</th><th class="num">年涨跌</th><th class="num">市值</th><th class="num">市值(¥)</th><th class="num">盈亏</th><th class="num">收益率</th><th class="num">当前占比</th><th class="num">目标占比</th><th class="center">操作</th>';
    return `${head}<div class="portfolio-body"><div class="portfolio-table-wrap"><table class="portfolio-table portfolio-holdings-table ${all ? 'is-aggregate' : ''}">
      <thead><tr>${columns}</tr></thead>
      <tbody>${body}</tbody>${foot}</table></div></div>`;
  }

  function holdingRow(h: Holding, all = false) {
    const cash = h.market_code === 'CASH';
    const product = Boolean(h.asset_type);
    const fixed = h.asset_type === 'fixed_income';
    const source = SOURCE_LABEL[h.price_source] ?? SOURCE_LABEL.none;
    const priceStamp = h.price_source === 'live'
      ? formatClock(h.price_as_of)
      : (h.price_trade_date ? formatDate(h.price_trade_date).slice(0, 10) : '');
    const profitSign = signClass(h.profit_cny ?? h.profit);
    const sources = (h.portfolios ?? []).map(name => `<span class="portfolio-chip-small">${esc(name)}</span>`).join('');
    return `<tr data-holding="${h.id ?? ''}">
      <td class="${all ? 'portfolio-aggregate-asset-cell' : ''}"><div class="portfolio-asset-name" title="${esc(h.name)}">${esc(h.name)}</div><div class="portfolio-asset-meta">${product ? '' : `<span>${esc(h.stock_code)}</span>`}<span class="portfolio-badge market-${esc(h.market_code.toLowerCase())}">${esc(h.market_name)}</span><span>${esc(h.currency)}</span></div></td>
      ${all ? `<td class="portfolio-sources">${sources || '—'}</td>` : ''}
      <td class="num">${fixed ? '—' : formatMoneyWithCurrency(h.avg_cost, h.currency, 4)}</td>
      <td class="num">${fixed ? '—' : cash ? formatMoney(h.shares, 2) : formatShares(h.shares)}</td>
      <td class="num"><div>${fixed ? '—' : formatMoneyWithCurrency(h.current_price, h.currency, 4)}</div>${cash ? '' : `<div class="portfolio-asset-meta right"><span class="portfolio-badge ${source.cls}">${product ? '手动估值' : source.label}</span>${priceStamp ? `<span>${priceStamp}</span>` : ''}</div>`}</td>
      <td class="num ${signClass(h.change_pct)}">${cash || h.change_pct === null ? '—' : `${formatMoney(h.change, 3)}<div class="portfolio-sub">${formatPercent(h.change_pct, 2, true)}</div>`}</td>
      <td class="num ${signClass(h.year_change_pct)}">${cash || h.year_change_pct === null ? '—' : formatPercent(h.year_change_pct, 2, true)}</td>
      <td class="num">${formatMoneyWithCurrency(h.market_value, h.currency, 2)}</td>
      <td class="num strong">${formatMoney(h.market_value_cny, 2)}</td>
      <td class="num ${profitSign}"><div>${formatMoneyWithCurrency(h.profit, h.currency, 2)}</div>${h.currency !== 'CNY' && h.profit_cny != null ? `<div class="portfolio-sub">¥${formatMoney(h.profit_cny, 2)}</div>` : ''}</td>
      <td class="num ${signClass(h.return_rate)}" ${product ? `title="${fixed ? '简单累计收益率＝（持有金额＋累计转出－累计转入）÷累计转入' : '净值增长率＝最新单位净值÷剩余持仓加权买入净值－1'}"` : ''}>${formatPercent(h.return_rate)}</td>
      <td class="num">${formatPercentPoint(h.current_allocation_pct)}</td>
      ${all ? '' : `<td class="num portfolio-muted">${formatPercentPoint(h.target_allocation_pct)}</td>
      <td class="center"><div class="portfolio-row-actions">
        <button type="button" data-action="${cash ? 'deposit' : 'add'}" data-holding-id="${h.id}">${product ? '转入' : cash ? '存入' : '增持'}</button>
        <button type="button" data-action="${cash ? 'withdraw' : 'reduce'}" data-holding-id="${h.id}">${product ? '转出' : cash ? '取出' : '减持'}</button>
        ${product ? `<button type="button" data-action="valuation" data-holding-id="${h.id}">${fixed ? '金额' : '净值'}</button>` : ''}
        ${cash ? `<button type="button" data-dividend="${h.id}">分红</button>` : ''}
        ${cash || product ? '' : `<button type="button" data-action="close" data-holding-id="${h.id}" class="portfolio-danger">清仓</button>`}
        <button type="button" data-holding-tx="${h.id}" title="交易流水"><i data-lucide="receipt-text"></i></button>
      </div></td>`}
    </tr>`;
  }

  function statsHtml() {
    const all = aggregate();
    const note = all
      ? `<span class="portfolio-aggregate-note"><i data-lucide="layers"></i>${aggregateNote()}</span>把所有组合的资金流水合并后按净值法即时计算，不落库。`
      : `已收盘用收盘价，交易时段用实时价；工作日 17:00 自动把当天收盘计入净值${stats?.nav.computed_at ? `，最近计算 ${formatDateTime(stats.nav.computed_at)}` : ''}。`;
    const head = `<header class="portfolio-head ${all ? 'is-aggregate' : ''}">
      <div><h1>${all ? `${ALL_PORTFOLIOS_NAME} · 净值和收益` : '净值和收益统计'}</h1><p class="portfolio-muted">${note}</p></div>
      <div class="portfolio-head-actions">
        <button type="button" data-tasks title="收盘后计划任务"><i data-lucide="clock"></i>计划任务</button>
        <button type="button" class="primary" data-refresh-stats ${loading ? 'disabled' : ''}><i data-lucide="refresh-ccw" class="${loading ? 'is-spinning' : ''}"></i>立即更新</button>
      </div>
    </header>`;
    if (loading && !stats) return `${head}<div class="portfolio-state">正在计算…</div>`;
    if (!stats) return `${head}<div class="portfolio-state">暂无数据</div>`;
    const nav = stats.nav;
    const t = stats.totals;
    const hasSeries = stats.series.length > 0;
    const growth = toNumber(nav.growth_rate);
    const xirrNow = toNumber(stats.xirr.current);
    const xirrAnnualized = stats.xirr.annualized !== false;
    const xirrTitle = xirrAnnualized ? 'XIRR 年化收益' : '持有期收益';
    const xirrNote = xirrAnnualized
      ? `截至 ${formatDate(stats.xirr.as_of)}（按实时市值）`
      : `截至 ${formatDate(stats.xirr.as_of)} · 持有 ${stats.xirr.span_days ?? 0} 天，未满一年不年化`;
    const ytdGrowth = toNumber(nav.ytd_growth_rate);
    const yearLabel = `${stats.year} 年`;
    const yearStartLabel = nav.ytd_since_inception ? '年初净值 <small>建仓日</small>' : `年初净值${nav.year_start_date ? ` <small>${formatDate(nav.year_start_date)}</small>` : ''}`;
    const risk = stats.risk;
    const vol = toNumber(risk.volatility);
    const sharpe = toNumber(risk.sharpe);
    const riskReady = risk.observations >= risk.min_observations;
    const riskHint = riskReady ? '' : `样本 ${risk.observations}/${risk.min_observations} 日`;
    const rf = risk.risk_free;
    const metric = (label: string, value: string, cls = '', hint = '') =>
      `<div class="portfolio-metric"><span>${label}</span><b class="${cls}">${value}</b>${hint ? `<small>${hint}</small>` : ''}</div>`;
    return `${head}<div class="portfolio-body portfolio-stats">
      <section class="portfolio-card portfolio-card-nav">
        <div class="portfolio-card-title"><i data-lucide="gauge"></i>${all ? '全部持仓净值' : '组合净值'}<span class="portfolio-card-title-aside">${navAsOfLabel(nav)}</span></div>
        <div class="portfolio-nav-main"><span class="portfolio-big ${signClass(growth)}">${nav.current ? formatMoney(nav.current, 4) : '—'}</span><span class="portfolio-chip ${signClass(growth)}">${growth === null ? '—' : formatPercent(growth, 2, true)}</span><span class="portfolio-muted">日增长率</span></div>
        <div class="portfolio-metrics">
          ${metric(`前一日净值${nav.previous_date ? ` <small>${formatDate(nav.previous_date)}</small>` : ''}`, nav.previous ? formatMoney(nav.previous, 4) : '—')}
          ${metric('净值增长率', growth === null ? '—' : formatPercent(growth, 2, true), signClass(growth))}
          ${metric(yearStartLabel, nav.year_start ? formatMoney(nav.year_start, 4) : '—')}
          ${metric(`${yearLabel}净值增长率`, ytdGrowth === null ? '—' : formatPercent(ytdGrowth, 2, true), signClass(ytdGrowth))}
          ${metric('年化波动率', vol === null ? '—' : formatPercent(vol, 2), '', riskHint)}
          ${metric('夏普比率', sharpe === null ? '—' : sharpe.toFixed(2), sharpe === null ? '' : signClass(sharpe), riskReady && rf === null ? '无风险利率未获取' : riskHint)}
        </div>
        <p class="portfolio-footnote">${rf
          ? `无风险利率取中国 10 年期国债收益率 <b>${formatPercent(rf.rate, 3)}</b>（${formatDate(rf.as_of)}，${esc(rf.source)}，获取于 ${formatDateTime(rf.fetched_at)}）；波动率与夏普按 252 个交易日年化。`
          : '无风险利率（中国 10 年期国债收益率）暂未获取到，夏普比率不显示；波动率按 252 个交易日年化。'}</p>
        ${hasSeries ? '' : '<p class="portfolio-hint">记录第一笔买入或存入后，这里会出现净值。</p>'}
      </section>
      <section class="portfolio-card portfolio-card-totals">
        <div class="portfolio-card-title"><i data-lucide="wallet"></i>资金与市值</div>
        <div class="portfolio-totals">
          <div class="is-wide is-key"><span>当前总市值</span><b class="strong">¥${formatMoney(t.total_market_value_cny, 2)}</b></div>
          <div><span>累计投入成本</span><b>¥${formatMoney(t.cum_invested_cny, 2)}</b></div>
          <div><span>累计取出</span><b>¥${formatMoney(t.cum_withdrawn_cny, 2)}</b></div>
          <div><span>净投入</span><b>¥${formatMoney(t.net_invested_cny, 2)}</b></div>
          <div><span>累计收益</span><b class="${signClass(t.total_profit_cny)}">¥${formatMoney(t.total_profit_cny, 2)}</b><small>市值 − 净投入</small></div>
        </div>
        <div class="portfolio-totals-year"><i data-lucide="calendar-range"></i>${yearLabel}${nav.ytd_since_inception ? '（自建仓起）' : ''}</div>
        <div class="portfolio-totals">
          <div><span>年初市值</span><b>${t.year_start_value_cny === null ? '—' : `¥${formatMoney(t.year_start_value_cny, 2)}`}</b></div>
          <div><span>今年新增</span><b>${t.ytd_inflow_cny === null ? '—' : `¥${formatMoney(t.ytd_inflow_cny, 2)}`}</b></div>
          <div><span>今年取出</span><b>${t.ytd_outflow_cny === null ? '—' : `¥${formatMoney(t.ytd_outflow_cny, 2)}`}</b></div>
          <div><span>今年净浮盈</span><b class="${signClass(t.ytd_profit_cny)}">${t.ytd_profit_cny === null ? '—' : `¥${formatMoney(t.ytd_profit_cny, 2)}`}</b><small>市值 − 年初 − 新增 + 取出</small></div>
        </div>
        ${dividendSection(stats, yearLabel)}
      </section>
      <section class="portfolio-card portfolio-card-chart">
        <div class="portfolio-card-title"><i data-lucide="chart-line"></i>净值曲线</div>
        <div class="portfolio-chart" data-chart="nav">${hasSeries ? '' : '<p class="portfolio-hint">暂无数据</p>'}</div>
      </section>
      <section class="portfolio-card portfolio-card-value">
        <div class="portfolio-card-title"><i data-lucide="chart-area"></i>总市值曲线<span class="portfolio-card-title-aside">虚线为净投入</span></div>
        <div class="portfolio-chart portfolio-chart-medium" data-chart="value">${hasSeries ? '' : '<p class="portfolio-hint">暂无数据</p>'}</div>
      </section>
      <section class="portfolio-card portfolio-card-xirr">
        <div class="portfolio-card-title"><i data-lucide="trending-up"></i>${xirrTitle}</div>
        <div class="portfolio-nav-main"><span class="portfolio-big ${signClass(xirrNow)}">${xirrNow === null ? '—' : formatPercent(xirrNow, 2, true)}</span><span class="portfolio-muted">${xirrNote}</span></div>
        <div class="portfolio-chart portfolio-chart-small" data-chart="xirr">${hasSeries ? '' : '<p class="portfolio-hint">建仓次日起显示收益曲线</p>'}</div>
      </section>
    </div>`;
  }

  function dividendSection(data: PortfolioStats, yearLabel: string) {
    const d = data.dividends;
    const rows = d.items.map(item => `<tr>
      <td><div class="portfolio-asset-name">${esc(item.name || '未标明标的')}</div>${item.ticker_code ? `<div class="portfolio-asset-meta"><span>${esc(item.ticker_code)}</span></div>` : ''}</td>
      <td class="num">${item.count} 次${item.last_date ? `<div class="portfolio-sub">最近 ${formatDate(item.last_date)}</div>` : ''}</td>
      <td class="num">¥${formatMoney(item.year_cny, 2)}</td>
      <td class="num">¥${formatMoney(item.total_cny, 2)}</td>
      <td class="num ${signClass(item.yield_rate)}">${item.yield_rate === null ? '—' : formatPercent(item.yield_rate, 2)}</td>
    </tr>`).join('');
    return `<div class="portfolio-totals-year"><i data-lucide="hand-coins"></i>分红<span class="portfolio-totals-year-aside">${d.items.length} 只标的</span></div>
      <div class="portfolio-totals">
        <div><span>${yearLabel}累计分红</span><b class="${signClass(toNumber(d.year_cny) ? d.year_cny : null)}">¥${formatMoney(d.year_cny, 2)}</b></div>
        <div><span>累计分红</span><b>¥${formatMoney(d.total_cny, 2)}</b></div>
      </div>
      ${rows ? `<table class="portfolio-table portfolio-dividend-table">
        <thead><tr><th>标的</th><th class="num">次数</th><th class="num">${yearLabel}分红</th><th class="num">累计分红</th><th class="num">股息率</th></tr></thead>
        <tbody>${rows}</tbody></table>` : '<p class="portfolio-hint">还没有分红记录。在「实时组合市值」的现金账户行点「分红」，选择来源标的与金额即可。</p>'}
      <p class="portfolio-footnote">股息率 = ${yearLabel}该标的分红 ÷ 当前持仓成本（均折算人民币）；已清仓标的无持仓成本，股息率显示为 —。</p>`;
  }

  function drawCharts() {
    if (!stats || !stats.series.length) return;
    const dates = stats.series.map(p => p.date);
    const navHost = shell.querySelector<HTMLElement>('[data-chart="nav"]');
    if (navHost) {
      const chart = echarts.init(navHost);
      const navs = stats.series.map(p => toNumber(p.nav));
      const values = stats.series.map(p => toNumber(p.total_value_cny));
      chart.setOption({
        grid: { left: 52, right: 16, top: 18, bottom: 32 },
        tooltip: {
          trigger: 'axis',
          formatter: (params: any) => {
            const idx = params[0].dataIndex;
            const p = stats!.series[idx];
            return `${p.date}<br>净值 <b>${formatMoney(p.nav, 4)}</b><br>日收益 ${p.daily_return == null ? '-' : formatPercent(p.daily_return, 2, true)}<br>总市值 ¥${formatMoney(values[idx], 2)}${toNumber(p.net_flow_cny) ? `<br>资金${toNumber(p.net_flow_cny)! > 0 ? '流入' : '流出'} ¥${formatMoney(Math.abs(toNumber(p.net_flow_cny)!), 2)}` : ''}`;
          },
        },
        xAxis: { type: 'category', data: dates, boundaryGap: false, axisLabel: { color: '#78858d', fontSize: 11 }, axisLine: { lineStyle: { color: '#dfe4e7' } } },
        yAxis: { type: 'value', scale: true, axisLabel: { color: '#78858d', fontSize: 11, formatter: (v: number) => v.toFixed(3) }, splitLine: { lineStyle: { color: '#eef1f3' } } },
        series: [{
          type: 'line', data: navs, smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#147c6e' },
          areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(20,124,110,.28)' }, { offset: 1, color: 'rgba(20,124,110,.02)' }] } },
          markLine: { silent: true, symbol: 'none', lineStyle: { color: '#b9c2c7', type: 'dashed' }, label: { show: false }, data: [{ yAxis: 1 }] },
        }],
      });
      charts.push(chart);
    }
    const valueHost = shell.querySelector<HTMLElement>('[data-chart="value"]');
    if (valueHost) {
      const chart = echarts.init(valueHost);
      const values = stats.series.map(p => toNumber(p.total_value_cny));
      const invested = stats.series.map(p => (p.net_invested_cny == null ? null : toNumber(p.net_invested_cny)));
      const hasInvested = invested.some(v => v !== null);
      const compact = (v: number) => (Math.abs(v) >= 1e8 ? `${(v / 1e8).toFixed(2)}亿` : Math.abs(v) >= 1e4 ? `${(v / 1e4).toFixed(1)}万` : v.toFixed(0));
      chart.setOption({
        grid: { left: 60, right: 16, top: 18, bottom: 32 },
        tooltip: {
          trigger: 'axis',
          formatter: (params: any) => {
            const idx = params[0].dataIndex;
            const p = stats!.series[idx];
            const value = values[idx];
            const base = invested[idx];
            const profit = value !== null && base !== null ? value - base : null;
            const flow = toNumber(p.net_flow_cny);
            return `${p.date}<br>总市值 <b>¥${formatMoney(value, 2)}</b>`
              + (base === null ? '' : `<br>净投入 ¥${formatMoney(base, 2)}`)
              + (profit === null ? '' : `<br>浮盈 <span style="color:${profit > 0 ? '#c73b3b' : profit < 0 ? '#1d8a5a' : 'inherit'}">¥${formatMoney(profit, 2)}</span>`)
              + (flow ? `<br>资金${flow > 0 ? '流入' : '流出'} ¥${formatMoney(Math.abs(flow), 2)}` : '');
          },
        },
        xAxis: { type: 'category', data: dates, boundaryGap: false, axisLabel: { color: '#78858d', fontSize: 11 }, axisLine: { lineStyle: { color: '#dfe4e7' } } },
        yAxis: { type: 'value', scale: true, axisLabel: { color: '#78858d', fontSize: 11, formatter: compact }, splitLine: { lineStyle: { color: '#eef1f3' } } },
        series: [
          {
            type: 'line', name: '总市值', data: values, smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#c2862b' },
            areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(194,134,43,.26)' }, { offset: 1, color: 'rgba(194,134,43,.02)' }] } },
          },
          ...(hasInvested ? [{
            type: 'line', name: '净投入', data: invested, step: 'end', showSymbol: false, connectNulls: true,
            lineStyle: { width: 1.5, color: '#7b8a92', type: 'dashed' },
          }] : []),
        ],
      });
      charts.push(chart);
    }
    const xirrHost = shell.querySelector<HTMLElement>('[data-chart="xirr"]');
    if (xirrHost) {
      const xirrAnnualized = stats.xirr.annualized !== false;
      const points = stats.series.map(p => toNumber(p.xirr));
      if (points.some(v => v !== null)) {
        const chart = echarts.init(xirrHost);
        chart.setOption({
          grid: { left: 52, right: 16, top: 14, bottom: 28 },
          tooltip: { trigger: 'axis', valueFormatter: (v: number | null) => (v == null ? '-' : formatPercent(v, 2, true)) },
          xAxis: { type: 'category', data: dates, boundaryGap: false, axisLabel: { color: '#78858d', fontSize: 11 }, axisLine: { lineStyle: { color: '#dfe4e7' } } },
          yAxis: { type: 'value', scale: true, axisLabel: { color: '#78858d', fontSize: 11, formatter: (v: number) => `${(v * 100).toFixed(0)}%` }, splitLine: { lineStyle: { color: '#eef1f3' } } },
          series: [{
            type: 'line', name: xirrAnnualized ? 'XIRR' : '区间收益', data: points, smooth: true, showSymbol: false, connectNulls: true, lineStyle: { width: 2, color: '#2f6fed' },
            markLine: { silent: true, symbol: 'none', lineStyle: { color: '#b9c2c7', type: 'dashed' }, label: { show: false }, data: [{ yAxis: 0 }] },
          }],
        });
        charts.push(chart);
      } else {
        xirrHost.innerHTML = '<p class="portfolio-hint">建仓次日起显示收益曲线</p>';
      }
    }
  }

  function bind() {
    const pid = portfolioId;
    if (pid === null) return;
    const all = aggregate();
    if (!all) {
      shell.querySelectorAll<HTMLButtonElement>('[data-buy]').forEach(button => {
        button.onclick = async () => { if (await openBuyDialog(pid, cashBalances(), overview?.fx)) await load(); };
      });
      shell.querySelectorAll<HTMLButtonElement>('[data-batch]').forEach(button => {
        button.onclick = async () => { if (await openBatchDialog(pid, overview?.fx)) await load(); };
      });
      shell.querySelector<HTMLButtonElement>('[data-tx]')?.addEventListener('click', () => { void openTransactionsDialog(pid); });
    }
    shell.querySelectorAll<HTMLButtonElement>('[data-backtest-add]').forEach(button => {
      button.onclick = async () => {
        const body = await openBacktestDialog();
        if (!body || portfolioId !== pid) return;
        const current = ++seq;
        loading = true;
        computingBacktest = true;
        backtestResult = null;
        render();
        try {
          const created = await portfolioApi.createBacktest(pid, body);
          if (current !== seq) return;
          backtestId = created.backtest.id;
          backtestResult = created;
          backtests = [created.backtest, ...backtests.filter(item => item.id !== created.backtest.id)];
        } catch (error) {
          if (current === seq) onError(error);
        } finally {
          if (current === seq) { loading = false; computingBacktest = false; render(); }
        }
      };
    });
    shell.querySelectorAll<HTMLButtonElement>('[data-backtest]').forEach(button => {
      button.onclick = () => {
        const id = Number(button.dataset.backtest);
        if (!id || id === backtestId) return;
        backtestId = id;
        void load();
      };
    });
    shell.querySelector<HTMLButtonElement>('[data-backtest-delete]')?.addEventListener('click', async () => {
      if (backtestId === null) return;
      const currentItem = backtests.find(item => item.id === backtestId);
      if (!await askPortfolioConfirm('删除回测', `删除「${currentItem?.name || '这次回测'}」？已保存的曲线和统计会一并删除。`, '删除')) return;
      try {
        await portfolioApi.deleteBacktest(pid, backtestId);
        backtestId = null;
        backtestResult = null;
        await load();
      } catch (error) {
        onError(error);
      }
    });
    shell.querySelector<HTMLButtonElement>('[data-refresh]')?.addEventListener('click', () => { void load(); });
    shell.querySelectorAll<HTMLButtonElement>('[data-tasks]').forEach(button => { button.onclick = () => { void openSchedulerDialog(); }; });
    shell.querySelector<HTMLButtonElement>('[data-refresh-stats]')?.addEventListener('click', async () => {
      const current = ++seq;
      loading = true;
      render();
      try {
        stats = await portfolioApi.refreshStats(pid);
        overview = await portfolioApi.holdings(pid, false);
      } catch (error) {
        onError(error);
      } finally {
        if (current === seq) { loading = false; render(); }
      }
    });
    if (all) return;  // 聚合视图只读，没有增减持 / 流水按钮
    shell.querySelectorAll<HTMLButtonElement>('[data-dividend]').forEach(button => {
      button.onclick = async () => {
        const cash = overview?.holdings.find(h => String(h.id) === button.dataset.dividend);
        const sources = (overview?.holdings ?? []).filter(h => h.market_code !== 'CASH');
        if (!cash) return;
        if (!sources.length) { onError(new Error('组合里还没有证券持仓，无法记录分红。')); return; }
        if (await openDividendDialog(pid, cash, sources)) await load();
      };
    });
    shell.querySelectorAll<HTMLButtonElement>('[data-action]').forEach(button => {
      button.onclick = async () => {
        const holding = overview?.holdings.find(h => String(h.id) === button.dataset.holdingId);
        if (!holding) return;
        if (await openAdjustDialog(pid, holding, button.dataset.action as HoldingAction, cashBalances())) await load();
      };
    });
    shell.querySelectorAll<HTMLButtonElement>('[data-holding-tx]').forEach(button => {
      button.onclick = () => {
        const holding = overview?.holdings.find(h => String(h.id) === button.dataset.holdingTx);
        if (holding) void openTransactionsDialog(pid, holding);
      };
    });
  }

  return {
    async show(id, nextView) {
      const changed = id !== portfolioId;
      portfolioId = id;
      view = nextView === 'backtest' && !options.backtest ? 'stats' : nextView;
      if (changed) { overview = null; stats = null; backtests = []; backtestId = null; backtestResult = null; }
      await load();
    },
    refresh: () => load(),
    destroy() {
      disposeCharts();
      window.removeEventListener('resize', resize);
    },
  };
}

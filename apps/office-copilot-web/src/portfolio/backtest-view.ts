import * as echarts from 'echarts/core';
import { LineChart } from 'echarts/charts';
import { GridComponent, TooltipComponent, MarkLineComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { EChartsType } from 'echarts/core';
import type { BacktestResult, BacktestSaved } from './api';
import { formatDate, formatMoney, formatPercent, signClass, toNumber } from './format';

echarts.use([LineChart, GridComponent, TooltipComponent, MarkLineComponent, CanvasRenderer]);

const esc = (value: string) => value.replace(/[&<>'"]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]!));

const REBALANCE_LABEL: Record<string, string> = { month: '月度', quarter: '季度', year: '年度' };

function rebalanceLabel(result: BacktestResult): string {
  const frequency = result.backtest.rebalance;
  if (!frequency) return '不调整';
  const count = result.summary.rebalance_count ?? 0;
  return `${REBALANCE_LABEL[frequency] || frequency} · ${result.backtest.lot_size || 1} 股 · ${count} 次`;
}

export function backtestHtml(items: BacktestSaved[], selectedId: number | null, result: BacktestResult | null, loading: boolean, computing = false): string {
  const picks = items.map(item => `<button type="button" class="portfolio-backtest-pick${item.id === selectedId ? ' is-on' : ''}" data-backtest="${item.id}">${esc(item.name)}</button>`).join('');
  const head = `<header class="portfolio-head">
    <div><h1>净值和收益回测</h1><p>按目标配置计算净值、总市值和收益率。算完的曲线会保存，再次打开直接读取。</p></div>
    <div class="portfolio-head-actions">
      <button type="button" data-backtest-delete ${selectedId === null ? 'disabled' : ''}><i data-lucide="trash-2"></i>删除</button>
      <button type="button" class="primary" data-backtest-add ${loading ? 'disabled' : ''}><i data-lucide="plus"></i>增加回测</button>
    </div>
  </header>`;
  if (!items.length && !loading) {
    return `${head}<div class="portfolio-state"><p>还没有回测</p><button type="button" class="primary" data-backtest-add><i data-lucide="plus"></i>增加回测</button></div>`;
  }
  const list = picks ? `<div class="portfolio-backtest-picks">${picks}</div>` : '';
  if (loading && !result) return `${head}<div class="portfolio-body">${list}<div class="portfolio-state">${computing ? '正在拉取行情并计算…' : '正在读取已保存的回测…'}</div></div>`;
  if (!result) return `${head}<div class="portfolio-body">${list}<div class="portfolio-state">选择一次回测查看曲线</div></div>`;
  const s = result.summary;
  const weights = result.weights.map(item => `<tr>
    <td><div class="portfolio-asset-name">${esc(item.name)}</div><div class="portfolio-asset-meta"><span>${esc(item.ticker_code)}</span></div></td>
    <td class="num">${formatPercent(item.weight, 2)}</td>
  </tr>`).join('');
  return `${head}<div class="portfolio-body"><div class="portfolio-backtest">
    ${list}
    <section class="portfolio-card portfolio-card-nav">
      <div class="portfolio-card-title"><i data-lucide="gauge"></i>${esc(result.backtest.name)}</div>
      <div class="portfolio-nav-main"><span class="portfolio-big ${signClass(s.period_return)}">${formatPercent(s.period_return, 2, true)}</span><span class="portfolio-muted">${formatDate(result.window.actual_start)} – ${formatDate(result.window.end)}</span></div>
      <div class="portfolio-kv"><span>期末净值</span><b>${formatMoney(s.nav, 4)}</b></div>
      <div class="portfolio-kv"><span>年化收益率</span><b class="${signClass(s.annualized_return)}">${s.annualized_return === null ? '—' : formatPercent(s.annualized_return, 2, true)}</b></div>
      <div class="portfolio-kv"><span>最大回撤</span><b class="is-down">${formatPercent(s.max_drawdown, 2)}</b></div>
      <div class="portfolio-kv"><span>年化波动率</span><b>${s.volatility === null ? '—' : formatPercent(s.volatility, 2)}</b></div>
      <div class="portfolio-kv"><span>期初总市值</span><b>¥${formatMoney(s.initial_value_cny, 2)}</b></div>
      <div class="portfolio-kv"><span>期末总市值</span><b>¥${formatMoney(s.total_value_cny, 2)}</b></div>
      <div class="portfolio-kv"><span>交易日</span><b>${s.trading_days}</b></div>
      <div class="portfolio-kv"><span>再平衡</span><b>${rebalanceLabel(result)}</b></div>
      <table class="portfolio-table portfolio-backtest-weights"><thead><tr><th>目标比例</th><th class="num">权重</th></tr></thead><tbody>${weights}</tbody></table>
    </section>
    <section class="portfolio-card portfolio-card-chart">
      <div class="portfolio-card-title"><i data-lucide="chart-line"></i>净值曲线</div>
      <div class="portfolio-chart" data-chart="backtest-nav"></div>
    </section>
    <section class="portfolio-card portfolio-card-value">
      <div class="portfolio-card-title"><i data-lucide="chart-area"></i>总市值曲线</div>
      <div class="portfolio-chart portfolio-chart-medium" data-chart="backtest-value"></div>
    </section>
    <section class="portfolio-card portfolio-card-xirr">
      <div class="portfolio-card-title"><i data-lucide="percent"></i>累计收益率</div>
      <div class="portfolio-chart portfolio-chart-small" data-chart="backtest-return"></div>
    </section>
    <p class="portfolio-backtest-notes">${result.notes.map(note => esc(note)).join('<br>')}</p>
  </div></div>`;
}

export function drawBacktestCharts(root: ParentNode, result: BacktestResult, charts: EChartsType[]) {
  const dates = result.series.map(point => point.date);
  const axis = {
    xAxis: { type: 'category', data: dates, boundaryGap: false, axisLabel: { color: '#78858d', fontSize: 11 }, axisLine: { lineStyle: { color: '#dfe4e7' } } },
  };
  const mount = (selector: string, option: Record<string, unknown>) => {
    const host = root.querySelector<HTMLElement>(selector);
    if (!host) return;
    const chart = echarts.init(host);
    chart.setOption(option);
    charts.push(chart);
  };
  mount('[data-chart="backtest-nav"]', {
    grid: { left: 52, right: 16, top: 18, bottom: 32 },
    tooltip: { trigger: 'axis', formatter: (params: Array<{ dataIndex: number }>) => {
      const point = result.series[params[0].dataIndex];
      return `${point.date}<br>净值 <b>${formatMoney(point.nav, 4)}</b><br>日收益 ${point.daily_return == null ? '—' : formatPercent(point.daily_return, 2, true)}`;
    } },
    ...axis,
    yAxis: { type: 'value', scale: true, axisLabel: { color: '#78858d', fontSize: 11, formatter: (v: number) => v.toFixed(3) }, splitLine: { lineStyle: { color: '#eef1f3' } } },
    series: [{
      type: 'line', data: result.series.map(point => toNumber(point.nav)), smooth: true, showSymbol: false,
      lineStyle: { width: 2, color: '#147c6e' },
      areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(20,124,110,.28)' }, { offset: 1, color: 'rgba(20,124,110,.02)' }] } },
      markLine: { silent: true, symbol: 'none', lineStyle: { color: '#b9c2c7', type: 'dashed' }, label: { show: false }, data: [{ yAxis: 1 }] },
    }],
  });
  const compact = (v: number) => (Math.abs(v) >= 1e8 ? `${(v / 1e8).toFixed(2)}亿` : Math.abs(v) >= 1e4 ? `${(v / 1e4).toFixed(1)}万` : v.toFixed(0));
  mount('[data-chart="backtest-value"]', {
    grid: { left: 60, right: 16, top: 18, bottom: 32 },
    tooltip: { trigger: 'axis', formatter: (params: Array<{ dataIndex: number }>) => {
      const point = result.series[params[0].dataIndex];
      return `${point.date}<br>总市值 <b>¥${formatMoney(point.total_value_cny, 2)}</b>`;
    } },
    ...axis,
    yAxis: { type: 'value', scale: true, axisLabel: { color: '#78858d', fontSize: 11, formatter: compact }, splitLine: { lineStyle: { color: '#eef1f3' } } },
    series: [{
      type: 'line', data: result.series.map(point => toNumber(point.total_value_cny)), smooth: true, showSymbol: false,
      lineStyle: { width: 2, color: '#c2862b' },
      areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(194,134,43,.26)' }, { offset: 1, color: 'rgba(194,134,43,.02)' }] } },
    }],
  });
  mount('[data-chart="backtest-return"]', {
    grid: { left: 52, right: 16, top: 14, bottom: 28 },
    tooltip: { trigger: 'axis', valueFormatter: (v: number | null) => (v == null ? '—' : formatPercent(v, 2, true)) },
    ...axis,
    yAxis: { type: 'value', scale: true, axisLabel: { color: '#78858d', fontSize: 11, formatter: (v: number) => `${(v * 100).toFixed(0)}%` }, splitLine: { lineStyle: { color: '#eef1f3' } } },
    series: [{
      type: 'line', data: result.series.map(point => toNumber(point.cumulative_return)), smooth: true, showSymbol: false,
      lineStyle: { width: 2, color: '#2f6fed' },
      markLine: { silent: true, symbol: 'none', lineStyle: { color: '#b9c2c7', type: 'dashed' }, label: { show: false }, data: [{ yAxis: 0 }] },
    }],
  });
}

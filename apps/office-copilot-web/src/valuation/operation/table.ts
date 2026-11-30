import type { DisplayMode, Forecast, Operation, Period } from './api';

export const esc = (value: unknown) => String(value ?? '').replace(/[&<>'"]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]!));
export const amount = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '-' : (value / 1e8).toLocaleString('zh-CN', { maximumFractionDigits: 3 });
export const percentage = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '-' : `${value.toLocaleString('zh-CN', { maximumFractionDigits: 2 })}%`;

export function periodState(period: Period, year: number, now = new Date()) {
  if (period.reported) return 'actual';
  if (period.year < year) return 'missing';
  const currentQuarter = Math.floor(now.getMonth() / 3) + 1;
  return period.quarter === currentQuarter ? 'upcoming' : 'future';
}

export function financialTable(item: Operation, forecast?: Forecast, category = '利润表', mode: DisplayMode = 'amount') {
  const periods = item.snapshot.periods || [];
  const rows = item.snapshot.rows || [];
  const comparisons = forecast ? forecast.comparisons : item.snapshot.comparisons;
  const unit = mode === 'amount' ? '亿元' : `${mode === 'yoy' ? '同比' : '环比'} %`;
  return `<div class="op-table-scroll"><table class="op-table"><thead><tr><th>财报项目 <small>${unit}</small></th>${periods.map(p => `<th${p.quarter === 0 ? ' class="op-annual"' : ''}>${esc(p.label)}</th>`).join('')}</tr></thead><tbody>${rows.filter(row => row.category === category && !row.hidden).map(row => `<tr><th title="${esc(`${row.id} · ${row.original_name || row.name}`)}">${esc(row.name)}${row.source_type === 'company' ? '<small class="op-company-item">公司</small>' : ''}</th>${periods.map(p => {
    const cell = row.cells[p.id];
    const point = forecast?.snapshot.points.find(point => point.row_id === row.id && point.period === p.id);
    const actual = cell?.value != null;
    const state = actual ? 'actual' : periodState(p, item.snapshot.year || new Date().getFullYear());
    const rate = mode === 'amount' ? undefined : comparisons?.rows[row.id]?.[p.id]?.[mode];
    const text = mode === 'amount' ? amount(actual ? cell.value : point?.value) : percentage(rate?.value);
    const title = mode === 'amount' ? (actual ? `${cell.status === 'derived' ? '推导值 · ' : ''}${cell.note || cell.source || '财报数据库'}` : point ? '点击查看预测详情' : '未披露或缺少数据')
      : rate ? [rate.note || `基期：${rate.base_period}；基期金额：${amount(rate.base_value)}亿元`, rate.forecast ? '含预测数据' : ''].filter(Boolean).join('；') : comparisons ? '本期数据或可比基期缺失' : '尚未计算，请补全财报数据';
    return `<td class="op-${state}${p.quarter === 0 ? ' op-annual' : ''}${point && !actual ? ' op-predicted' : ''}" title="${esc(title)}">${point && !actual ? `<button data-point="${esc(row.id)}" data-period="${esc(p.id)}">${text}<small>预</small></button>` : text}</td>`;
  }).join('')}</tr>`).join('')}</tbody></table></div>`;
}

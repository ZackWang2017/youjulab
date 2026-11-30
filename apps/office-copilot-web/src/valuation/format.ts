import type { IndicatorValue } from './api';

const trim = (text: string) => text.replace(/\.?0+$/, '');

/** 金额换成易读的量级；原值的单位是元。 */
export function formatAmount(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1e12) return `${trim((value / 1e12).toFixed(2))} 万亿`;
  if (abs >= 1e8) return `${trim((value / 1e8).toFixed(2))} 亿`;
  if (abs >= 1e4) return `${trim((value / 1e4).toFixed(2))} 万`;
  return trim(value.toFixed(2));
}

/** 按指标单位显示数值：百分比、倍数或金额。 */
export function formatValue(value: number | null | undefined, unit: string): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '-';
  if (unit === '%') return `${value.toFixed(2)}%`;
  if (unit === 'x') return value.toFixed(2);
  return formatAmount(value);
}

/** 没有数值的单元格显示原因，而不是空白或 0。 */
export function formatCell(cell: IndicatorValue | undefined, unit: string): { text: string; title: string; missing: boolean } {
  if (!cell) return { text: '-', title: '', missing: true };
  if (cell.status === 'ok' && cell.value !== null) {
    const text = typeof cell.value === 'string' ? cell.value : formatValue(cell.value, unit);
    return { text, title: '', missing: false };
  }
  if (cell.status === 'missing_inputs') {
    return { text: '缺数据', title: `报表中没有：${cell.missing.join('、')}`, missing: true };
  }
  return { text: '无法计算', title: '分母为 0 或数值异常', missing: true };
}

export function formatTime(iso: string): string {
  if (!iso) return '';
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${pad(at.getHours())}:${pad(at.getMinutes())}`;
}

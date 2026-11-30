import { expect, it } from 'vitest';
import { amount, financialTable, percentage, periodState } from './table';
import type { Operation, Period, Forecast } from './api';

it('distinguishes actual, missing, upcoming and future periods', () => {
  const p: Period = { id: '2026Q2', year: 2026, quarter: 2, label: '2026 Q2', reported: false };
  expect(periodState(p, 2026, new Date(2026, 4, 1))).toBe('upcoming');
  expect(periodState({ ...p, quarter: 4 }, 2026, new Date(2026, 4, 1))).toBe('future');
  expect(periodState({ ...p, year: 2025 }, 2026)).toBe('missing');
  expect(periodState({ ...p, reported: true }, 2026)).toBe('actual');
});

it('never paints a forecast over an actual and escapes names', () => {
  const operation = { snapshot: { year: 2026, periods: [{ id: '2026Q1', year: 2026, quarter: 1, label: 'Q1', reported: true }], rows: [{ id: 'r', name: '<收入>', category: '利润表', cells: { '2026Q1': { value: 1e8, status: 'actual' } } }] } } as unknown as Operation;
  const forecast = { snapshot: { points: [{ row_id: 'r', period: '2026Q1', value: 5e8 }] } } as Forecast;
  const html = financialTable(operation, forecast);
  expect(html).toContain('&lt;收入&gt;');
  expect(html).not.toContain('data-point=');
  operation.snapshot.rows![0].cells['2026Q1'].value = null;
  expect(financialTable(operation, forecast)).toContain('data-point="r"');
});

it('uses a short dash and highlights annual columns', () => {
  expect(amount(null)).toBe('-');
  expect(percentage(undefined)).toBe('-');
  const item = { snapshot: { periods: [{ id: '2026FY', year: 2026, quarter: 0, label: '2026 全年', reported: false }], rows: [{ id: 'r', name: '收入', category: '利润表', cells: {} }] } } as unknown as Operation;
  const html = financialTable(item);
  expect(html).toContain('<th class="op-annual">');
  expect(html).toContain('op-annual');
  expect(html).not.toContain('—');
});

it('displays server-calculated percentages without recalculating from adjacent columns', () => {
  const item = { snapshot: { periods: [{ id: '2026Q1', year: 2026, quarter: 1, label: 'Q1', reported: true }], rows: [{ id: 'r', name: '收入', category: '利润表', cells: { '2026Q1': { value: 9e8 } } }], comparisons: { rows: { r: { '2026Q1': { yoy: { value: 25, note: '', base_period: '2025Q1', base_value: 1e8 }, qoq: { value: null, note: '基期为零或负数，增长率不适用' } } } } } } } as unknown as Operation;
  expect(financialTable(item, undefined, '利润表', 'yoy')).toContain('25%');
  expect(financialTable(item, undefined, '利润表', 'qoq')).toContain('基期为零或负数');
  expect(financialTable(item, undefined, '利润表')).not.toContain('25%');
});

it('uses renamed display labels and stable IDs while omitting deleted rows', () => {
  const operation = { snapshot: { periods: [{ id: '2026Q1', year: 2026, quarter: 1, label: 'Q1', reported: false }], rows: [
    { id: 'r', name: '腾讯收入', original_name: '营业收入', category: '利润表', cells: {} },
    { id: 'hidden', name: '已删除项目', category: '利润表', hidden: true, cells: {} },
    { id: 'Ctest', name: '公司收入', source_type: 'company', category: '利润表', cells: {} },
  ] } } as unknown as Operation;
  const forecast = { snapshot: { points: [{ row_id: 'r', period: '2026Q1', value: 5e8 }] } } as Forecast;
  const html = financialTable(operation, forecast);
  expect(html).toContain('腾讯收入');
  expect(html).toContain('data-point="r"');
  expect(html).toContain('r · 营业收入');
  expect(html).not.toContain('已删除项目');
  expect(html).toContain('op-company-item');
});

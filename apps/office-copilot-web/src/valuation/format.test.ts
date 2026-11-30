import { describe, expect, it } from 'vitest';
import { formatAmount, formatCell, formatValue } from './format';

describe('formatAmount', () => {
  it('scales yuan to readable units', () => {
    expect(formatAmount(231717000000)).toBe('2317.17 亿');
    expect(formatAmount(-43544479810.11)).toBe('-435.44 亿');
    expect(formatAmount(3042676145600)).toBe('3.04 万亿');
    expect(formatAmount(371000000)).toBe('3.71 亿');
    expect(formatAmount(52300)).toBe('5.23 万');
    expect(formatAmount(120)).toBe('120');
    expect(formatAmount(0)).toBe('0');
  });
});

describe('formatValue', () => {
  it('formats by indicator unit', () => {
    expect(formatValue(19.481143, '%')).toBe('19.48%');
    expect(formatValue(1.3, 'x')).toBe('1.30');
    expect(formatValue(141041000000, '元')).toBe('1410.41 亿');
    expect(formatValue(null, '%')).toBe('-');
    expect(formatValue(Number.NaN, 'x')).toBe('-');
  });
});

describe('formatCell', () => {
  it('explains why a value is missing instead of showing zero', () => {
    expect(formatCell({ value: 20, status: 'ok', missing: [], inputs: [] }, '%')).toEqual({ text: '20.00%', title: '', missing: false });
    expect(formatCell({ value: null, status: 'missing_inputs', missing: ['存货', '流动负债'], inputs: [] }, 'x'))
      .toEqual({ text: '缺数据', title: '报表中没有：存货、流动负债', missing: true });
    expect(formatCell({ value: null, status: 'calc_error', missing: [], inputs: [] }, 'x').text).toBe('无法计算');
    expect(formatCell(undefined, '%').text).toBe('-');
  });

  it('shows a text result such as the cash flow profile as is', () => {
    expect(formatCell({ value: '奶牛型', status: 'ok', missing: [], inputs: [] }, '')).toEqual({ text: '奶牛型', title: '', missing: false });
  });
});

import { describe, expect, it } from 'vitest';
import { applyRef, evaluateCalcFormula, parseNumericInput } from './calc-formula';

describe('applyRef', () => {
  it('builds A1+A2 from click then plus then click', () => {
    expect(applyRef('=', 'A3', false)).toBe('=A3');
    expect(applyRef('=A3+', 'A4', false)).toBe('=A3+A4');
    expect(applyRef('=A3-', 'A4', false)).toBe('=A3-A4');
  });

  it('wraps bare Shift+click ranges with SUM', () => {
    expect(applyRef('=A7', 'A8', true)).toBe('=SUM(A7:A8)');
  });

  it('extends ranges inside SUM without double-wrapping', () => {
    expect(applyRef('=SUM(A7', 'A8', true)).toBe('=SUM(A7:A8');
  });
});

describe('evaluateCalcFormula', () => {
  const cells: Record<string, string> = {
    A3: '1,989.09',
    A4: '177.24',
    A5: '=A3+A4',
    A7: '1656.66',
    A8: '173.53',
    B1: '10',
    B2: '2',
  };
  const read = (ref: string) => cells[ref.toUpperCase()] ?? '';

  it('adds and subtracts cell references', () => {
    expect(evaluateCalcFormula('=A3+A4', read)).toBeCloseTo(2166.33, 6);
    expect(evaluateCalcFormula('=A7-A8', read)).toBeCloseTo(1483.13, 6);
    expect(evaluateCalcFormula('=A5-A8', read)).toBeCloseTo(1992.8, 6);
  });

  it('supports *, /, parentheses and literal numbers', () => {
    expect(evaluateCalcFormula('=(A7-A8)*2', read)).toBeCloseTo(2966.26, 6);
    expect(evaluateCalcFormula('=B1/B2', read)).toBe(5);
    expect(evaluateCalcFormula('=1989.09-177.24', read)).toBeCloseTo(1811.85, 6);
  });

  it('sums ranges and SUM()', () => {
    expect(evaluateCalcFormula('=A7:A8', read)).toBeCloseTo(1830.19, 6);
    expect(evaluateCalcFormula('=SUM(A7:A8)', read)).toBeCloseTo(1830.19, 6);
  });

  it('parses accounting-style inputs', () => {
    expect(parseNumericInput('(1,234.50)')).toBe(-1234.5);
    expect(parseNumericInput('1,656.66')).toBe(1656.66);
  });
});

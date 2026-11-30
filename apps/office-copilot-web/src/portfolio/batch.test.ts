import { describe, expect, it } from 'vitest';
import { formatRatio, ratioFromShares, ratiosCloseToOne, sharesFromRatio } from './batch';

describe('paper basket sizing', () => {
  it('turns a fund ratio into shares and the reverse', () => {
    expect(sharesFromRatio(10000, 0.4, 100, 1)).toBe(40);
    expect(sharesFromRatio(10000, 0.6, 400, 0.92)).toBe(16.3043);
    expect(ratioFromShares(1000, 40, 10, 1)).toBe(0.4);
    expect(ratioFromShares(1000, 30, 20, 1)).toBe(0.6);
  });

  it('accepts ratios that sum to 1 and rejects the rest', () => {
    expect(ratiosCloseToOne(0.4 + 0.6)).toBe(true);
    expect(ratiosCloseToOne(0.4 + 0.4)).toBe(false);
    expect(formatRatio(0.4 + 0.6)).toBe('1');
  });
});

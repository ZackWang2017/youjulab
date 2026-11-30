import { toNumber } from './format';

/** 各行资金比例与 1 的允许误差，和后端一致。 */
export const RATIO_TOLERANCE = 0.0001;

export function rateToCny(currency: string, fx?: { usd_cny: string; hkd_cny: string } | null): number | null {
  if (currency === 'CNY') return 1;
  if (!fx) return null;
  if (currency === 'USD') return toNumber(fx.usd_cny);
  if (currency === 'HKD') return toNumber(fx.hkd_cny);
  return null;
}

/** 数量 = 总金额 × 比例 ÷ 汇率 ÷ 价格。汇率是 1 单位报价币种兑人民币。 */
export function sharesFromRatio(total: number, ratio: number, price: number, rateToCnyValue: number): number | null {
  if (!(total > 0) || !(ratio > 0) || !(price > 0) || !(rateToCnyValue > 0)) return null;
  return round4(total * ratio / rateToCnyValue / price);
}

/** 比例 = 数量 × 价格 × 汇率 ÷ 总金额。 */
export function ratioFromShares(total: number, shares: number, price: number, rateToCnyValue: number): number | null {
  if (!(total > 0) || !(shares > 0) || !(price > 0) || !(rateToCnyValue > 0)) return null;
  return shares * price * rateToCnyValue / total;
}

export function ratiosCloseToOne(sum: number): boolean {
  return Math.abs(sum - 1) <= RATIO_TOLERANCE;
}

export function round4(value: number): number {
  return Math.round((value + Number.EPSILON) * 10000) / 10000;
}

export function formatRatio(value: number): string {
  return String(round4(value));
}

"""纯计算：行业收益率对基准的 OLS 回归、相关性矩阵、多窗口稳健性。

不依赖 AKShare 或数据库，输入是收盘价 DataFrame/Series，便于单测。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from market_data import CODE_TO_NAME, WINDOWS


def regress(r_i: pd.Series, r_m: pd.Series) -> dict:
    """r_i = alpha + beta * r_m + eps，日收益率对齐后回归。"""
    x = np.asarray(r_m, dtype=float)
    y = np.asarray(r_i, dtype=float)
    n = len(x)
    if n < 30:
        raise ValueError("回归样本不足 30 个交易日。")
    xm, ym = x.mean(), y.mean()
    var = ((x - xm) ** 2).sum() / (n - 1)
    if var <= 0:
        raise ValueError("基准收益率无波动，无法回归。")
    cov = ((x - xm) * (y - ym)).sum() / (n - 1)
    beta = cov / var
    alpha_daily = ym - beta * xm
    resid = y - (alpha_daily + beta * x)
    corr = float(np.corrcoef(x, y)[0, 1]) if y.std() > 0 else 0.0
    return {
        "beta": round(float(beta), 4),
        "alpha_annual_pct": round(float(alpha_daily * 252 * 100), 2),
        "r2": round(float(corr ** 2), 4),
        "corr_bench": round(float(corr), 4),
        "vol_annual_pct": round(float(y.std(ddof=1) * np.sqrt(252) * 100), 2),
        "idio_vol_pct": round(float(resid.std(ddof=1) * np.sqrt(252) * 100), 2),
        "n_obs": n,
    }


def compute_window(px: pd.DataFrame, bench: pd.Series, start: str, end: str) -> dict:
    """计算单窗口的 Beta 表、相关性矩阵和平均相关。"""
    sub_px = px.loc[(px.index >= start) & (px.index <= end)].dropna(axis=1, how="any")
    sub_b = bench.loc[(bench.index >= start) & (bench.index <= end)].dropna()
    rets = sub_px.pct_change().dropna()
    b_rets = sub_b.reindex(rets.index).dropna()
    rets = rets.reindex(b_rets.index)

    rows = []
    for name in rets.columns:
        row = regress(rets[name], b_rets)
        row["industry"] = name
        row["code"] = next((c for c, n in CODE_TO_NAME.items() if n == name), "")
        rows.append(row)
    rows.sort(key=lambda d: d["beta"])

    corr = rets.corr()
    avg_corr = {}
    for name in corr.columns:
        others = [c for c in corr.columns if c != name]
        avg_corr[name] = round(float(corr.loc[name, others].mean()), 4) if others else 0.0

    return {
        "start_date": start,
        "end_date": end,
        "n_obs": len(rets),
        "rows": rows,
        "avg_cross_corr": avg_corr,
        "corr_matrix": {n: {m: round(float(corr.loc[n, m]), 4) for m in corr.columns} for n in corr.columns},
    }


def compute_all_windows(px: pd.DataFrame, bench: pd.Series) -> dict:
    """跑 1Y/3Y/5Y 三个窗口，返回以窗口名为 key 的结果。"""
    from market_data import window_slice

    out = {}
    for label in WINDOWS:
        sub_px, sub_b, start, end = window_slice(px, bench, label)
        if len(sub_px) < 30:
            continue
        out[label] = compute_window(sub_px, sub_b, start, end)
    return out

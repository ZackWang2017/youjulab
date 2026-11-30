"""纯计算：风险平价 ERC 配置、组合统计、资金分层与压力测试。

输入是 Beta 窗口结果和参数字典，输出配置明细。不碰数据库与 HTTP。
"""
from __future__ import annotations

import numpy as np


def score_candidate(c: dict) -> float:
    """分散化评分：低β + 低相关 + 正α + 高特质风险占比。"""
    beta_adj = (1.0 - min(c["beta"], 1.5)) / 1.5
    corr_adj = (0.7 - min(c["avgcorr"], 0.7)) / 0.7
    alpha_adj = float(np.clip(c["alpha"] / 15, -1, 1)) * 0.5 + 0.5
    purity = c["idio"] / c["vol"] if c["vol"] > 0 else 0.0
    return round(0.30 * beta_adj + 0.30 * corr_adj + 0.25 * alpha_adj + 0.15 * purity, 4)


def build_candidates(window: dict) -> list[dict]:
    avg = window.get("avg_cross_corr", {})
    rows = window.get("rows", [])
    out = []
    for r in rows:
        item = {
            "industry": r["industry"], "code": r["code"],
            "beta": r["beta"], "alpha": r["alpha_annual_pct"],
            "vol": r["vol_annual_pct"], "r2": r["r2"], "idio": r["idio_vol_pct"],
            "avgcorr": float(avg.get(r["industry"], 0.0)),
        }
        item["score"] = score_candidate(item)
        out.append(item)
    return sorted(out, key=lambda c: -c["score"])


def erc_weights(cov: np.ndarray) -> np.ndarray:
    """迭代求解等风险贡献权重 w_i ∝ 1/RC_i。"""
    n = cov.shape[0]
    w = np.ones(n) / n
    for _ in range(5000):
        rc = w * (cov @ w)
        nxt = w * (1.0 / np.maximum(rc, 1e-12))
        nxt /= nxt.sum()
        if np.max(np.abs(nxt - w)) < 1e-9:
            return nxt
        w = nxt
    return w


def portfolio_stats(weights: np.ndarray, cov: np.ndarray, betas: list[float]) -> dict:
    vol = float(np.sqrt(weights @ cov @ weights))
    beta = float(sum(w * b for w, b in zip(weights, betas)))
    return {"vol_annual_pct": round(vol * 100, 2), "beta": round(beta, 3)}


def compute_erc(cov: np.ndarray, candidates: list[dict], k: int = 10) -> tuple[list[dict], dict]:
    """在评分前 k 个行业上做 ERC，返回配置明细和组合统计。"""
    selected = candidates[:k]
    names = [c["industry"] for c in selected]
    idx = list(range(len(cov)))
    # cov 是全集协方差矩阵，按 selected 在 candidates 里的原始顺序取子集
    full_names = [c["industry"] for c in candidates]
    sel_idx = [full_names.index(n) for n in names]
    sub = cov[np.ix_(sel_idx, sel_idx)]
    w = erc_weights(sub)
    stats = portfolio_stats(w, sub, [c["beta"] for c in selected])
    port_vol = stats["vol_annual_pct"] / 100
    rc = w * (sub @ w) / (port_vol ** 2) if port_vol > 0 else np.zeros_like(w)

    alloc = []
    for i, c in enumerate(selected):
        alloc.append({
            "industry": c["industry"], "code": c["code"],
            "beta": c["beta"], "alpha": c["alpha"], "vol": c["vol"],
            "avgcorr": c["avgcorr"], "score": c["score"],
            "risk_contrib": round(float(rc[i] * 100), 2),
            "name": c["industry"], "weight": round(float(w[i] * 100), 2),
        })
    eq = np.ones(len(selected)) / len(selected)
    eq_stats = portfolio_stats(eq, sub, [c["beta"] for c in selected])
    return alloc, {"erc": stats, "equal_weight": eq_stats}


def split_capital(params: dict) -> dict:
    capital = float(params.get("capital") or 0)
    keys = ("us_weight", "cn_core_weight", "sector_etf_weight", "active_value_weight")
    weights = {k: float(params.get(k) or 0) for k in keys}
    total = sum(weights.values())
    if abs(total - 1.0) > 1e-6:
        raise ValueError("四层权重之和必须等于 1。")
    if capital <= 0:
        raise ValueError("资金量必须大于 0。")
    amounts = {
        "us": round(capital * weights["us_weight"], 2),
        "cn_core": round(capital * weights["cn_core_weight"], 2),
        "sector_etf": round(capital * weights["sector_etf_weight"], 2),
        "active_value": round(capital * weights["active_value_weight"], 2),
    }
    return {"total": capital, "weights": weights, "amounts": amounts}


def stress_test(params: dict) -> dict:
    """两档压力情境：各层按比例下跌，算组合层面回撤。"""
    w = {k: float(params.get(k) or 0) for k in
         ("us_weight", "cn_core_weight", "sector_etf_weight", "active_value_weight")}
    mild = {"us": 0.15, "cn_core": 0.20, "sector_etf": 0.25, "active_value": 0.25}
    extreme = {"us": 0.30, "cn_core": 0.35, "sector_etf": 0.40, "active_value": 0.40}
    def drawdown(shocks: dict) -> float:
        total = sum(w[k] * shocks[k] for k in w)
        return -round(float(total), 4)
    return {"mild": drawdown(mild), "extreme": drawdown(extreme)}


def milestone_steps(params: dict) -> list[dict]:
    capital = float(params.get("capital") or 0)
    cap = float(params.get("active_value_weight") or 0) * capital
    start = float(params.get("active_start_weight") or 0) * capital
    levels = [start]
    target = cap
    while levels[-1] < target * 0.999:
        levels.append(min(levels[-1] * 2, target))
    return [
        {"level": i + 1, "amount": round(v, 2),
         "condition": "首年建仓，边学边验证能力圈" if i == 0 else "连续12个月跑赢对应宽基ETF后升级"}
        for i, v in enumerate(levels)
    ]


def risk_warnings(params: dict) -> list[str]:
    out: list[str] = []
    dd = float(params.get("max_drawdown") or 0)
    stress = stress_test(params)
    if abs(stress["extreme"]) > dd and dd > 0:
        out.append(f"极端情境回撤 {-stress['extreme']*100:.0f}% 超过设定阈值 {dd*100:.0f}%，建议下调权益敞口。")
    out.append("股指期货滚贴水（IC/IF）历史最大回撤 -52.4%，不建议替代宽基ETF底仓。")
    out.append("A股与H股高度相关（约80%-90%），不构成独立分散；真正的分散轴是中国 vs 美国。")
    return out

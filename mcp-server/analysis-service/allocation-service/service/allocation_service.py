"""配置管理业务编排：参数校验 → 取数 → Beta → ERC → 资金分层 → 组装响应。

纯逻辑放在 beta_calculator / portfolio_allocator / market_data，这里只编排和校验。
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

import allocation_repository as repository
import beta_calculator as calculator
import market_data
import portfolio_allocator as allocator


class AllocationError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


DEFAULT_PARAMS: dict[str, Any] = {
    "capital": 0,
    "max_drawdown": 0.25,
    "window": market_data.DEFAULT_WINDOW,
    "us_weight": 0.30,
    "cn_core_weight": 0.35,
    "sector_etf_weight": 0.15,
    "active_value_weight": 0.20,
    "active_start_weight": 0.03,
}
MAX_NAME = 120


def normalize_params(raw: dict) -> dict:
    """合并默认值、校验类型与权重，返回规范化参数。空表单允许 capital=0 只预览元数据。"""
    params = {**DEFAULT_PARAMS, **(raw or {})}
    window = str(params.get("window") or DEFAULT_PARAMS["window"])
    if window not in market_data.WINDOWS:
        raise AllocationError(f"未知窗口：{window}")
    params["window"] = window
    try:
        for key in ("capital", "max_drawdown", "us_weight", "cn_core_weight", "sector_etf_weight", "active_value_weight", "active_start_weight"):
            params[key] = float(params.get(key) or 0)
    except (TypeError, ValueError):
        raise AllocationError("参数必须是数字。") from None
    if params["capital"] < 0:
        raise AllocationError("资金量不能为负。")
    if params["max_drawdown"] < 0 or params["max_drawdown"] > 1:
        raise AllocationError("回撤阈值应在 0 到 1 之间。")
    return params


def meta() -> dict:
    """页面初始化元数据：行业列表、可用窗口、数据截止日、口径说明。"""
    industries = [{"code": c, "name": n} for c, n in market_data.INDUSTRIES]
    return {
        "industries": industries,
        "windows": list(market_data.WINDOWS.keys()),
        "default_window": market_data.DEFAULT_WINDOW,
        "data_as_of": market_data.data_as_of(),
        "notes": [
            "数据源：AKShare 申万一级行业指数 + 沪深300（sh000300）基准。",
            "日收益率 OLS 回归 r_i = α + β·r_m，年化按 252 交易日。",
            "石油石化/环保/美容护理为 2021 版新分类，历史约 5 年。",
            "按风险贡献（ERC）配置，资金等权不等于风险等权。",
        ],
    }


def _compute(params: dict) -> tuple[dict, pd.DataFrame]:
    """核心计算，返回 (result, 收盘价 DataFrame) 供 ERC 复用。"""
    px, bench = market_data.load_prices()
    windows = calculator.compute_all_windows(px, bench)
    if not windows:
        raise AllocationError("可用的行情窗口不足，无法计算。")
    window_key = params["window"] if params["window"] in windows else next(iter(windows))
    win = windows[window_key]

    candidates = allocator.build_candidates(win)
    rets = px.pct_change().dropna()
    b_rets = bench.reindex(rets.index).dropna()
    rets = rets.reindex(b_rets.index)
    start, end = pd.Timestamp(win["start_date"]), pd.Timestamp(win["end_date"])
    rets = rets.loc[(rets.index >= start) & (rets.index <= end)]

    # 协方差矩阵按候选池全集顺序构造（build_candidates 按 score 排序，需对齐）
    ordered = [c["industry"] for c in candidates]
    cov = rets[ordered].cov().values * 252 if all(n in rets.columns for n in ordered) else np.eye(len(ordered)) * 0.04
    erc_alloc, port_stats = allocator.compute_erc(cov, candidates, k=min(10, len(candidates)))

    capital = allocator.split_capital(params)
    stress = allocator.stress_test(params)
    milestones = allocator.milestone_steps(params)
    warnings = allocator.risk_warnings(params)

    result = {
        "window": window_key,
        "window_detail": {"start": win["start_date"], "end": win["end_date"], "n_obs": win["n_obs"]},
        "beta_rows": win["rows"],
        "corr_matrix": win["corr_matrix"],
        "avg_cross_corr": win["avg_cross_corr"],
        "ranked_all": candidates,
        "allocation_erc": erc_alloc,
        "port_stats": port_stats,
        "windows_summary": {
            k: {"start": v["start_date"], "end": v["end_date"], "n": v["n_obs"],
                "beta_range": [min(r["beta"] for r in v["rows"]), max(r["beta"] for r in v["rows"])]}
            for k, v in windows.items()
        },
        "capital_split": capital,
        "stress_test": stress,
        "milestones": milestones,
        "warnings": warnings,
        "data_as_of": market_data.data_as_of(),
    }
    return result, px


def preview(params: dict) -> dict:
    """试算：只计算不落库。用于前端调参实时预览。"""
    normalized = normalize_params(params)
    if normalized["capital"] <= 0:
        raise AllocationError("请先填写资金量再试算。")
    result, _ = _compute(normalized)
    return result


def create_plan(owner_id: str, name: str, raw_params: dict) -> dict:
    params = normalize_params(raw_params)
    if params["capital"] <= 0:
        raise AllocationError("请填写资金量。")
    name = str(name or "").strip()[:MAX_NAME] or "未命名配置方案"
    result, _ = _compute(params)
    return repository.create_plan(owner_id, name, params, result, params["window"], result["data_as_of"])


def list_plans(owner_id: str) -> dict:
    return {"plans": repository.list_plans(owner_id)}


def get_plan(owner_id: str, plan_id: int) -> dict:
    plan = repository.get_plan(owner_id, plan_id)
    if plan is None:
        raise AllocationError("配置方案不存在。", 404)
    return plan


def update_plan(owner_id: str, plan_id: int, raw_params: dict) -> dict:
    params = normalize_params(raw_params)
    if params["capital"] <= 0:
        raise AllocationError("请填写资金量。")
    result, _ = _compute(params)
    plan = repository.update_plan(owner_id, plan_id, params, result, params["window"], result["data_as_of"])
    if plan is None:
        raise AllocationError("配置方案不存在。", 404)
    return plan


def delete_plan(owner_id: str, plan_id: int) -> dict:
    if not repository.delete_plan(owner_id, plan_id):
        raise AllocationError("配置方案不存在。", 404)
    return {"ok": True}

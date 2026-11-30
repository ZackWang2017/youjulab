"""行情取数与本地文件缓存：申万一级行业指数 + 沪深300基准。

只负责把原始日线整理成对齐的收盘价 DataFrame，不做任何回归或配置计算。
缓存按「品种 + 结束交易日」存 CSV，避免每次请求重新下载；交易日由行业数据决定。
"""
from __future__ import annotations

import os
import threading
import warnings
from datetime import date
from pathlib import Path

import pandas as pd

warnings.filterwarnings("ignore")

INDUSTRIES = [
    ("801010", "农林牧渔"), ("801030", "基础化工"), ("801040", "钢铁"), ("801050", "有色金属"),
    ("801080", "电子"), ("801110", "家用电器"), ("801120", "食品饮料"), ("801130", "纺织服饰"),
    ("801140", "轻工制造"), ("801150", "医药生物"), ("801160", "公用事业"), ("801170", "交通运输"),
    ("801180", "房地产"), ("801200", "商贸零售"), ("801210", "社会服务"), ("801230", "综合"),
    ("801710", "建筑材料"), ("801720", "建筑装饰"), ("801730", "电力设备"), ("801740", "国防军工"),
    ("801750", "计算机"), ("801760", "传媒"), ("801770", "通信"), ("801780", "银行"),
    ("801790", "非银金融"), ("801880", "汽车"), ("801890", "机械设备"), ("801950", "煤炭"),
    ("801960", "石油石化"), ("801970", "环保"), ("801980", "美容护理"),
]
CODE_TO_NAME = dict(INDUSTRIES)

# 单窗口Needed Trading Days
WINDOWS = {"1Y": 252, "3Y": 756, "5Y": 1260}
DEFAULT_WINDOW = "3Y"

_CACHE_LOCK = threading.Lock()


def cache_dir() -> Path:
    raw = (os.environ.get("ALLOCATION_CACHE_DIR") or "").strip()
    path = Path(raw).expanduser() if raw else Path(__file__).resolve().parents[3] / "data" / "allocation-cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cached_csv(name: str, fetch) -> pd.Series:
    """按品种名缓存收盘价 Series；缓存文件按最新交易日命名，过期自动重取。"""
    cache = cache_dir()
    marker = cache / f"{name}_latest.txt"
    with _CACHE_LOCK:
        if marker.exists():
            target = cache / f"{name}_{marker.read_text(encoding='utf-8').strip()}.csv"
            if target.exists():
                s = pd.read_csv(target, index_col=0, parse_dates=True).iloc[:, 0]
                s.name = name
                return s
        series = fetch()
        if series is None or series.empty:
            raise RuntimeError(f"取数失败：{name}")
        as_of = series.index.max().strftime("%Y%m%d")
        target = cache / f"{name}_{as_of}.csv"
        series.to_csv(target, encoding="utf-8-sig")
        marker.write_text(as_of, encoding="utf-8")
        return series


def _fetch_benchmark() -> pd.Series:
    import akshare as ak
    df = ak.index_zh_daily_sina(symbol="sh000300")
    df["date"] = pd.to_datetime(df["date"])
    return df.set_index("date")["close"].astype(float).sort_index().rename("沪深300")


def _fetch_industry(code: str, name: str):
    import akshare as ak
    df = ak.index_hist_sw(symbol=code, period="day")
    df["日期"] = pd.to_datetime(df["日期"].astype(str))
    return df.set_index("日期")["收盘"].astype(float).sort_index().rename(name)


def load_prices() -> tuple[pd.DataFrame, pd.Series]:
    """返回 (行业收盘价 DataFrame, 基准收盘价 Series)，按共同交易日对齐。"""
    bench = _cached_csv("hs300", _fetch_benchmark)
    prices: dict[str, pd.Series] = {}
    for code, name in INDUSTRIES:
        try:
            prices[name] = _cached_csv(code, lambda c=code, n=name: _fetch_industry(c, n))
        except Exception:
            continue
    if not prices:
        raise RuntimeError("申万行业行情取数失败，请检查网络或 AKShare 数据源。")
    px = pd.DataFrame(prices)
    common = px.dropna().index
    if len(common) == 0:
        raise RuntimeError("行业行情没有共同交易日。")
    px = px.loc[common]
    bench = bench.reindex(common).dropna()
    return px, bench


def window_slice(px: pd.DataFrame, bench: pd.Series, window: str) -> tuple[pd.DataFrame, pd.Series, str, str]:
    """按窗口截取数据，返回 (行业收盘, 基准收盘, 起始日, 结束日)。"""
    days = WINDOWS.get(window)
    if days is None:
        raise ValueError(f"未知窗口：{window}")
    start = px.index[-days - 1] if len(px) > days else px.index[0]
    sub_px = px.loc[px.index >= start]
    sub_b = bench.reindex(sub_px.index).dropna()
    sub_px = sub_px.reindex(sub_b.index)
    return sub_px, sub_b, str(sub_px.index.min().date()), str(sub_px.index.max().date())


def data_as_of() -> str:
    marker = cache_dir() / "hs300_latest.txt"
    if marker.exists():
        return date(int(marker.read_text(encoding="utf-8").strip()[:4]),
                    int(marker.read_text(encoding="utf-8").strip()[4:6]),
                    int(marker.read_text(encoding="utf-8").strip()[6:8])).isoformat()
    return ""

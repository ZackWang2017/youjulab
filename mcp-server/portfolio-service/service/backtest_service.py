"""模拟仓净值回测。

按持仓上填写的目标配置建仓。不选再平衡时股数持有到结束；选了月度、季度或年度，
才在对应交易日卖出高于目标的部分、买入低于目标的部分。行情从互联网临时获取，
不写入本地行情库；算完的曲线和统计写入这条回测，再次打开直接读取。
"""
from __future__ import annotations

import calendar
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from statistics import stdev
from typing import Any

import market_quote_repository as market
import portfolio_repository as repo
import portfolio_service as service

ZERO = Decimal("0")
ONE = Decimal("1")
Q2 = Decimal("0.01")
Q4 = Decimal("0.0001")
Q6 = Decimal("0.000001")
MANUAL_MARKETS = {"FIXED", "FUND"}
MODES = ("months", "years", "calendar")
REBALANCE_FREQUENCIES = ("month", "quarter", "year")
REBALANCE_LABELS = {"month": "月度", "quarter": "季度", "year": "年度"}
MAX_MONTHS = 120
MAX_YEARS = 30
MIN_YEAR = 1991
SOURCE = "腾讯行情 · 前复权日K"


class BacktestError(service.PortfolioError):
    pass


def _int(value: Any, label: str, *, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise BacktestError(f"请填写{label}。") from None
    if number < low or number > high:
        raise BacktestError(f"{label}需在 {low} 到 {high} 之间。")
    return number


def _shift_months(day: date, months: int) -> date:
    month_index = day.year * 12 + day.month - 1 - months
    year, month = divmod(month_index, 12)
    month += 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last))


def _shift_years(day: date, years: int) -> date:
    year = day.year - years
    last = calendar.monthrange(year, day.month)[1]
    return date(year, day.month, min(day.day, last))


def resolve_window(body: dict, today: date | None = None) -> tuple[date, date, str]:
    """把按月、按年、整年三种区间解析成起止日期和期间文案。"""
    today = today or date.today()
    mode = str(body.get("mode") or "").strip()
    if mode not in MODES:
        raise BacktestError("请选择按月、按年或整年回测。")
    if mode == "months":
        months = _int(body.get("months"), "月数", low=1, high=MAX_MONTHS)
        start = _shift_months(today, months)
        return start, today, f"近{months}个月"
    if mode == "years":
        years = _int(body.get("years"), "年数", low=1, high=MAX_YEARS)
        return _shift_years(today, years), today, f"近{years}年"
    start_year = _int(body.get("start_year"), "起始年份", low=MIN_YEAR, high=today.year)
    end_year = _int(body.get("end_year"), "结束年份", low=MIN_YEAR, high=today.year)
    if start_year > end_year:
        raise BacktestError("起始年份不能晚于结束年份。")
    start = date(start_year, 1, 1)
    end = min(date(end_year, 12, 31), today)
    if start > end:
        raise BacktestError("回测区间还没有开始。")
    label = f"{start_year}年" if start_year == end_year else f"{start_year}–{end_year}年"
    return start, end, label


def default_name(portfolio_name: str, period_label: str, rebalance_label: str | None = None) -> str:
    parts = [portfolio_name, period_label]
    if rebalance_label:
        parts.append(f"{rebalance_label}再平衡")
    return " ".join(part for part in parts if part).strip()[:80]


def _money(value: Decimal) -> Decimal:
    return value.quantize(Q2, ROUND_HALF_UP)


def _ratio(value: Decimal) -> Decimal:
    return value.quantize(Q6, ROUND_HALF_UP)


def _decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def parse_rebalance(body: dict) -> tuple[str | None, int | None]:
    """空表示不调仓。选了频率就必须填买入数量倍数。"""
    raw = str(body.get("rebalance") or "").strip()
    if raw in {"", "none"}:
        return None, None
    if raw not in REBALANCE_FREQUENCIES:
        raise BacktestError("再平衡请选择月度、季度或年度。")
    try:
        lot_size = int(body.get("lot_size"))
    except (TypeError, ValueError):
        raise BacktestError("选择再平衡时，请填写买入数量倍数。") from None
    if lot_size < 1 or lot_size > 100000:
        raise BacktestError("买入数量倍数需为 1 到 100000 的整数。")
    return raw, lot_size


def allocation_from_overview(overview: dict) -> tuple[list[dict], Decimal, Decimal, list[str]]:
    """目标配置。返回证券腿、现金权重、可投资市值、说明。"""
    notes: list[str] = []
    securities: list[dict] = []
    cash = ZERO
    skipped: list[str] = []
    missing_target: list[str] = []
    for holding in overview.get("holdings") or []:
        market_code = str(holding.get("market_code") or "")
        name = str(holding.get("name") or holding.get("ticker_code") or "")
        value = _decimal(holding.get("market_value_cny"))
        shares = _decimal(holding.get("shares")) or ZERO
        if market_code in MANUAL_MARKETS:
            if shares > 0:
                skipped.append(name)
            continue
        if market_code == "CASH":
            if value is not None and value > 0:
                cash += value
            continue
        if value is None or value <= 0:
            if shares > 0:
                skipped.append(name)
            continue
        target_pct = _decimal(holding.get("target_allocation_pct"))
        if target_pct is None or target_pct <= 0:
            missing_target.append(name)
            continue
        securities.append({
            "ticker_code": holding["ticker_code"],
            "name": name,
            "market_code": market_code,
            "market_value_cny": value,
            "target": target_pct / Decimal(100),
        })
    if skipped:
        notes.append("以下持仓没有股票或场内 ETF 行情，未计入：" + "、".join(skipped))
    if missing_target:
        notes.append("以下持仓没有目标配置，未计入：" + "、".join(missing_target))
    if not securities:
        raise BacktestError("请先为股票或场内 ETF 填写目标配置。")
    total = cash + sum((item["market_value_cny"] for item in securities), ZERO)
    if total <= 0:
        raise BacktestError("当前组合没有可回测的市值。")
    target_sum = sum((item["target"] for item in securities), ZERO)
    if target_sum > ONE:
        notes.append("目标配置合计超过 100%，已等比缩放到 100%。")
        for item in securities:
            item["weight"] = item["target"] / target_sum
        cash_weight = ZERO
    else:
        for item in securities:
            item["weight"] = item["target"]
        cash_weight = ONE - target_sum
    return securities, cash_weight, total, notes


def _histories(tickers: list[str], start: date, end: date) -> dict[str, list[tuple[date, Decimal]]]:
    if not tickers:
        return {}

    def one(ticker: str) -> tuple[str, list[tuple[date, Decimal]]]:
        return ticker, market.fetch_close_history(ticker, start, end)

    out: dict[str, list[tuple[date, Decimal]]] = {}
    workers = min(6, len(tickers))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for ticker, rows in pool.map(one, tickers):
            out[ticker] = rows
    return out


def _drop_missing(
    legs: list[dict], cash_weight: Decimal, histories: dict[str, list], notes: list[str],
) -> tuple[list[dict], Decimal]:
    missing = [leg for leg in legs if not histories.get(leg["ticker_code"])]
    if not missing:
        return legs, cash_weight
    notes.append("以下标的在区间内没有行情，已从比例中去掉：" + "、".join(leg["name"] for leg in missing))
    kept = [leg for leg in legs if histories.get(leg["ticker_code"])]
    if not kept:
        raise BacktestError("区间内没有可用行情，无法回测。")
    security_weight = sum((leg["weight"] for leg in kept), ZERO)
    scale = security_weight + cash_weight
    if scale <= 0:
        raise BacktestError("区间内没有可用行情，无法回测。")
    for leg in kept:
        leg["weight"] = leg["weight"] / scale
    return kept, cash_weight / scale


def round_to_lot(shares: Decimal, lot: int | None) -> Decimal:
    """按买入数量倍数四舍五入。正好半个倍数时进位。倍数为空则不取整。"""
    if lot is None or shares == 0:
        return shares
    lot_d = Decimal(lot)
    units = (abs(shares) / lot_d).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    magnitude = units * lot_d
    return magnitude if shares > 0 else -magnitude


def _period_key(day: date, frequency: str) -> tuple[int, ...]:
    if frequency == "month":
        return (day.year, day.month)
    if frequency == "quarter":
        return (day.year, (day.month - 1) // 3)
    return (day.year,)


def _lot_floor(shares: Decimal, lot: int | None) -> Decimal:
    if shares <= 0:
        return ZERO
    if lot is None:
        return shares
    return (shares // Decimal(lot)) * Decimal(lot)


def _fit_buys(orders: list[dict], cash: Decimal, lot: int | None) -> None:
    """现金不够时，从偏离最小的买入里每次少买一个倍数。"""
    step = Decimal(lot) if lot is not None else None
    while True:
        cost = sum((order["qty"] * order["price"] for order in orders), ZERO)
        if cost <= cash:
            return
        candidates = [order for order in orders if order["qty"] > 0]
        if not candidates or step is None:
            for order in orders:
                order["qty"] = ZERO
            return
        victim = min(candidates, key=lambda order: (order["deviation"], order["ticker"]))
        victim["qty"] = max(ZERO, victim["qty"] - step)


def _allocate(
    shares: dict[str, Decimal],
    cash: Decimal,
    prices: dict[str, Decimal],
    legs: list[dict],
    lot: int | None,
) -> tuple[dict[str, Decimal], Decimal]:
    """按当日收盘价把持仓调回目标。高于目标的先卖，低于目标的再买。"""
    value = cash + sum((shares.get(leg["ticker_code"], ZERO) * prices[leg["ticker_code"]] for leg in legs), ZERO)
    sells: list[dict] = []
    buys: list[dict] = []
    for leg in legs:
        ticker = leg["ticker_code"]
        price = prices[ticker]
        held = shares.get(ticker, ZERO)
        current_value = held * price
        target_value = value * leg["weight"]
        qty = round_to_lot((target_value - current_value) / price, lot)
        deviation = abs(target_value - current_value)
        if qty < 0:
            qty = max(qty, -_lot_floor(held, lot))
            if qty < 0:
                sells.append({"ticker": ticker, "qty": qty, "price": price, "deviation": deviation})
        elif qty > 0:
            buys.append({"ticker": ticker, "qty": qty, "price": price, "deviation": deviation})
    held_now = dict(shares)
    for order in sells:
        held_now[order["ticker"]] = held_now.get(order["ticker"], ZERO) + order["qty"]
        cash += (-order["qty"]) * order["price"]
    _fit_buys(buys, cash, lot)
    for order in buys:
        if order["qty"] <= 0:
            continue
        held_now[order["ticker"]] = held_now.get(order["ticker"], ZERO) + order["qty"]
        cash -= order["qty"] * order["price"]
    return held_now, cash


def build_series(
    legs: list[dict],
    cash_weight: Decimal,
    histories: dict[str, list[tuple[date, Decimal]]],
    initial: Decimal,
    start: date,
    end: date,
    *,
    rebalance: str | None = None,
    lot_size: int | None = None,
) -> tuple[list[dict], date, int]:
    """期初按目标比例建仓。选了再平衡频率才在对应交易日调整股数。"""
    maps = {
        leg["ticker_code"]: {day: price for day, price in histories[leg["ticker_code"]] if start <= day <= end}
        for leg in legs
    }
    first = max(min(points) for points in maps.values())
    aligned: list[tuple[date, dict[str, Decimal]]] = []
    tickers = [leg["ticker_code"] for leg in legs]
    cursor: dict[str, Decimal | None] = {ticker: None for ticker in tickers}
    all_days = sorted({day for points in maps.values() for day in points})
    for day in all_days:
        for ticker in tickers:
            price = maps[ticker].get(day)
            if price is not None:
                cursor[ticker] = price
        if day >= first and all(cursor[ticker] is not None for ticker in tickers):
            aligned.append((day, {ticker: cursor[ticker] for ticker in tickers}))  # type: ignore[misc]
    if len(aligned) < 2:
        raise BacktestError("有效交易日不足，无法画出回测曲线。")

    shares = {ticker: ZERO for ticker in tickers}
    cash = initial
    rebalance_count = 0
    points: list[dict] = []
    previous_value: Decimal | None = None
    previous_day: date | None = None
    for day, prices in aligned:
        if previous_value is None:
            shares, cash = _allocate(shares, cash, prices, legs, lot_size if rebalance else None)
            value = cash + sum((shares[ticker] * prices[ticker] for ticker in tickers), ZERO)
            daily = None
        else:
            value = cash + sum((shares[ticker] * prices[ticker] for ticker in tickers), ZERO)
            daily = value / previous_value - ONE if previous_value > 0 else None
            if (
                rebalance
                and previous_day is not None
                and _period_key(day, rebalance) != _period_key(previous_day, rebalance)
            ):
                shares, cash = _allocate(shares, cash, prices, legs, lot_size)
                rebalance_count += 1
        nav = value / initial if initial > 0 else ONE
        points.append({
            "date": day,
            "nav": nav,
            "daily_return": daily,
            "cumulative_return": nav - ONE,
            "total_value_cny": value,
        })
        previous_value = value
        previous_day = day
    return points, aligned[0][0], rebalance_count


def _max_drawdown(navs: list[Decimal]) -> Decimal:
    peak = navs[0]
    worst = ZERO
    for nav in navs:
        if nav > peak:
            peak = nav
        if peak > 0:
            drop = nav / peak - ONE
            if drop < worst:
                worst = drop
    return worst


def _annualized(end_nav: Decimal, observations: int) -> Decimal | None:
    if observations <= 0 or end_nav <= 0:
        return None
    return Decimal(repr(float(end_nav) ** (252 / observations) - 1))


def _volatility(daily: list[Decimal]) -> Decimal | None:
    if len(daily) < 2:
        return None
    return Decimal(repr(stdev(float(item) for item in daily) * (252 ** 0.5)))


def _paper(owner_id: str, portfolio_id: int) -> dict:
    portfolio = repo.get_portfolio(owner_id, portfolio_id)
    if portfolio is None:
        raise BacktestError("组合不存在。", 404)
    if portfolio.get("kind") != "paper":
        raise BacktestError("净值和收益回测只用于模拟仓。")
    return portfolio


def _public(row: dict) -> dict:
    return {
        "id": int(row["id"]),
        "portfolio_id": int(row["portfolio_id"]),
        "name": row["name"],
        "mode": row["mode"],
        "months": row.get("months"),
        "years": row.get("years"),
        "start_year": row.get("start_year"),
        "end_year": row.get("end_year"),
        "rebalance": row.get("rebalance") or None,
        "lot_size": row.get("lot_size"),
        "created_at": row.get("created_at"),
    }


def _spec(row: dict) -> dict:
    return {
        "mode": row["mode"],
        "months": row.get("months"),
        "years": row.get("years"),
        "start_year": row.get("start_year"),
        "end_year": row.get("end_year"),
        "rebalance": row.get("rebalance") or None,
        "lot_size": row.get("lot_size"),
    }


def list_backtests(owner_id: str, portfolio_id: int) -> dict:
    _paper(owner_id, portfolio_id)
    return service._json({"backtests": [_public(row) for row in repo.list_backtests(portfolio_id)]})


def delete_saved(owner_id: str, portfolio_id: int, backtest_id: int) -> dict:
    _paper(owner_id, portfolio_id)
    if not repo.delete_backtest(portfolio_id, backtest_id):
        raise BacktestError("回测不存在。", 404)
    return {"ok": True}


def _run(portfolio: dict, spec: dict, *, backtest: dict | None) -> dict:
    start, end, label = resolve_window(spec)
    overview = service.holdings_overview(portfolio["owner_id"], int(portfolio["id"]), refresh_live=True)
    legs, cash_weight, initial, notes = allocation_from_overview(overview)
    histories = _histories([leg["ticker_code"] for leg in legs], start, end)
    legs, cash_weight = _drop_missing(legs, cash_weight, histories, notes)
    frequency, lot_size = parse_rebalance(spec)
    points, actual_start, rebalance_count = build_series(
        legs, cash_weight, histories, initial, start, end, rebalance=frequency, lot_size=lot_size,
    )
    if actual_start > start:
        notes.append(f"部分标的在 {actual_start.isoformat()} 之后才有行情，曲线从这一天开始。")
    daily = [point["daily_return"] for point in points if point["daily_return"] is not None]
    end_nav = points[-1]["nav"]
    summary = {
        "nav": _ratio(end_nav),
        "total_value_cny": _money(points[-1]["total_value_cny"]),
        "initial_value_cny": _money(initial),
        "period_return": _ratio(end_nav - ONE),
        "annualized_return": _ratio(annualized) if (annualized := _annualized(end_nav, len(daily))) is not None else None,
        "max_drawdown": _ratio(_max_drawdown([point["nav"] for point in points])),
        "volatility": _ratio(volatility) if (volatility := _volatility(daily)) is not None else None,
        "trading_days": len(points),
        "rebalance_count": rebalance_count,
    }
    weights = [
        {
            "ticker_code": leg["ticker_code"],
            "name": leg["name"],
            "market_code": leg["market_code"],
            "weight": _ratio(leg["weight"]),
            "kind": "security",
        }
        for leg in legs
    ]
    if cash_weight > 0:
        weights.append({"ticker_code": "CNY.CASH", "name": "现金", "market_code": "CASH", "weight": _ratio(cash_weight), "kind": "cash"})
    if frequency:
        rebalance_note = (
            f"{REBALANCE_LABELS[frequency]}再平衡 {rebalance_count} 次，买卖股数按 {lot_size} 股取整。"
            "再平衡日卖出高于目标比例的部分，买入低于目标比例的部分。"
        )
    else:
        rebalance_note = "未选择再平衡，期初按目标配置建仓后持有到结束。"
    notes.extend([
        "目标比例取持仓上填写的目标配置。证券目标不足 100% 的差额记为现金。期初资金是这些证券和现金的当前市值，净值从 1 起。",
        rebalance_note,
        "行情从腾讯前复权日K临时获取，包含股票和场内 ETF，覆盖沪深京、B 股、港股和美股，不写入本地行情库。",
        "现金收益按 0 计。港股、美股和 B 股收益按报价货币涨跌计算，未计入历史汇率和手续费。",
        "曲线、统计和说明已保存。再次打开直接读取，不再重新计算。",
    ])
    return service._json({
        "backtest": backtest,
        "period_label": label,
        "window": {"start": start, "end": end, "actual_start": actual_start},
        "source": SOURCE,
        "weights": weights,
        "summary": summary,
        "series": points,
        "notes": notes,
    })


_RESULT_KEYS = ("period_label", "window", "source", "weights", "summary", "series", "notes")


def _snapshot(payload: dict) -> dict:
    return {key: payload[key] for key in _RESULT_KEYS}


def _stored_result(row: dict) -> dict | None:
    raw = row.get("result")
    if raw is None or raw == "":
        return None
    if isinstance(raw, dict):
        return raw
    loaded = json.loads(raw)
    if not isinstance(loaded, dict):
        raise BacktestError("已保存的回测结果无法读取。")
    return loaded


def _with_backtest(snapshot: dict, saved: dict) -> dict:
    return service._json({**snapshot, "backtest": _public(saved)})


def create_backtest(owner_id: str, portfolio_id: int, body: dict) -> dict:
    portfolio = _paper(owner_id, portfolio_id)
    _, _, label = resolve_window(body)
    frequency, lot_size = parse_rebalance(body)
    rebalance_label = REBALANCE_LABELS[frequency] if frequency else None
    name = str(body.get("name") or "").strip() or default_name(portfolio["name"], label, rebalance_label)
    if len(name) > 80:
        raise BacktestError("名称不超过 80 个字。")
    spec = {
        "mode": body.get("mode"),
        "months": body.get("months") if body.get("mode") == "months" else None,
        "years": body.get("years") if body.get("mode") == "years" else None,
        "start_year": body.get("start_year") if body.get("mode") == "calendar" else None,
        "end_year": body.get("end_year") if body.get("mode") == "calendar" else None,
        "rebalance": frequency,
        "lot_size": lot_size,
    }
    snapshot = _snapshot(_run(portfolio, spec, backtest=None))
    saved = repo.insert_backtest(
        portfolio_id,
        {"name": name, **spec, "result": json.dumps(snapshot, ensure_ascii=False)},
    )
    return _with_backtest(snapshot, saved)


def run_backtest(owner_id: str, portfolio_id: int, backtest_id: int) -> dict:
    portfolio = _paper(owner_id, portfolio_id)
    saved = repo.get_backtest(portfolio_id, backtest_id)
    if saved is None:
        raise BacktestError("回测不存在。", 404)
    stored = _stored_result(saved)
    if stored is None:
        stored = _snapshot(_run(portfolio, _spec(saved), backtest=None))
        repo.save_backtest_result(portfolio_id, backtest_id, json.dumps(stored, ensure_ascii=False))
    return _with_backtest(stored, saved)

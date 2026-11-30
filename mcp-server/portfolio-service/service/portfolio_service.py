"""投资组合业务：组合增删改、持仓买卖与现金进出、实时市值、净值与收益统计。"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

import market_quote_repository as market
import portfolio_repository as repo
import manual_product_service as products
from market_session import after_bell, last_closed_session_date, mark_price, session_in_progress
from nav_service import (
    ANNUALIZE_AFTER_DAYS, MIN_RISK_OBSERVATIONS, DatedSeries, NavPoint, PricingContext,
    annualize, book_cashflows, compute_nav_series, portfolio_return, previous_weekday, risk_metrics,
)

log = logging.getLogger("portfolio.service")

ZERO = Decimal("0")
ONE = Decimal("1")
Q2 = Decimal("0.01")
Q4 = Decimal("0.0001")
Q6 = Decimal("0.000001")
SECURITY_ACTIONS = {"add", "reduce", "close"}
CASH_ACTIONS = {"deposit", "withdraw", "dividend"}
MAX_PORTFOLIOS = 30


class PortfolioError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _decimal(value: Any, field: str, *, positive: bool = True) -> Decimal:
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError):
        raise PortfolioError(f"{field} 不是有效数字。") from None
    if not number.is_finite():
        raise PortfolioError(f"{field} 不是有效数字。")
    if positive and number <= 0:
        raise PortfolioError(f"{field} 必须大于 0。")
    return number


def _when(value: Any) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            try:
                moment = datetime.strptime(text, "%Y-%m-%d")
            except ValueError:
                raise PortfolioError("发生时间格式无效。") from None
    if moment.tzinfo is None:
        from zoneinfo import ZoneInfo

        moment = moment.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    if moment > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise PortfolioError("发生时间不能晚于现在。")
    return moment


def _json(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(v) for v in value]
    return value


def _q(value: Decimal | None, quantum: Decimal = Q4) -> Decimal | None:
    return value.quantize(quantum, ROUND_HALF_UP) if value is not None else None


def cash_ticker(currency: str) -> str:
    return f"{currency.upper()}.CASH"


def is_cash_ticker(ticker: str) -> bool:
    return (ticker or "").upper().endswith(".CASH")


# ---------------------------------------------------------------------------
# 组合
# ---------------------------------------------------------------------------

PORTFOLIO_KINDS = ("holding", "paper")


def normalize_kind(value: str | None) -> str:
    kind = (value or "holding").strip() or "holding"
    if kind not in PORTFOLIO_KINDS:
        raise PortfolioError("组合类型无效。")
    return kind


def list_portfolios(owner_id: str, kind: str = "holding") -> list[dict]:
    return [_json(row) for row in repo.list_portfolios(owner_id, normalize_kind(kind))]


def create_portfolio(owner_id: str, name: str, kind: str = "holding") -> dict:
    name = (name or "").strip()
    kind = normalize_kind(kind)
    if not name:
        raise PortfolioError("组合名称不能为空。")
    if len(name) > 80:
        raise PortfolioError("组合名称最多 80 个字符。")
    if len(repo.list_portfolios(owner_id, kind)) >= MAX_PORTFOLIOS:
        raise PortfolioError(f"最多创建 {MAX_PORTFOLIOS} 个组合。")
    return _json(repo.create_portfolio(owner_id, name, kind=kind))


def rename_portfolio(owner_id: str, portfolio_id: int, name: str) -> dict:
    name = (name or "").strip()
    if not name:
        raise PortfolioError("组合名称不能为空。")
    row = repo.rename_portfolio(owner_id, portfolio_id, name[:80])
    if not row:
        raise PortfolioError("组合不存在。", 404)
    return _json(row)


def delete_portfolio(owner_id: str, portfolio_id: int) -> None:
    if not repo.delete_portfolio(owner_id, portfolio_id):
        raise PortfolioError("组合不存在。", 404)


def _portfolio(owner_id: str, portfolio_id: int) -> dict:
    row = repo.get_portfolio(owner_id, portfolio_id)
    if not row:
        raise PortfolioError("组合不存在。", 404)
    return row


# ---------------------------------------------------------------------------
# 证券解析
# ---------------------------------------------------------------------------

def resolve_security(ticker_code: str, name: str | None = None) -> dict:
    """把用户选中的 ticker 变成 {ticker_code, name, market_code, currency}。"""
    code, market_code = market.split_ticker(ticker_code)
    if not code:
        raise PortfolioError("请选择证券或现金品种。")
    if market_code == market.CASH_MARKET:
        currency = code.upper()
        if currency not in market.CASH_CURRENCIES:
            raise PortfolioError("现金币种仅支持 CNY / HKD / USD。")
        return {
            "ticker_code": cash_ticker(currency),
            "name": market.CASH_NAMES[currency],
            "market_code": market.CASH_MARKET,
            "currency": currency,
        }
    if market_code not in market.MARKET_NAMES:
        raise PortfolioError(f"不支持的市场：{market_code}")
    ticker = f"{code}.{market_code}"
    display = (name or "").strip()
    if not display:
        try:
            import security_search_repository as securities

            found = securities.fetch_by_tickers([ticker])
            if found:
                display = found[0]["name"]
        except Exception as exc:  # noqa: BLE001
            log.warning("securities lookup failed: %s", exc)
    if not display and market_code != "US":
        # A/H 股必须能在证券表里找到，防止手滑输错代码；美股 / ETF 允许手动输入（证券表可能未同步）
        raise PortfolioError(f"未找到证券 {ticker}，请从搜索结果中选择。", 404)
    return {
        "ticker_code": ticker,
        "name": display or code,
        "market_code": market_code,
        "currency": market.currency_of(market_code, code),
    }


# ---------------------------------------------------------------------------
# 现金结算
# ---------------------------------------------------------------------------

def _cash_holding(portfolio_id: int, currency: str, *, create: bool, when: datetime) -> dict | None:
    ticker = cash_ticker(currency)
    holding = repo.find_open_holding(portfolio_id, ticker)
    if holding or not create:
        return holding
    return repo.insert_holding(
        portfolio_id,
        {
            "ticker_code": ticker,
            "name": market.CASH_NAMES.get(currency, f"{currency} 现金"),
            "market_code": market.CASH_MARKET,
            "currency": currency,
            "shares": ZERO,
            "avg_cost": ONE,
            "opened_at": when,
        },
    )


def _fx_cross_rate(quote_currency: str, settle_currency: str) -> Decimal:
    """1 单位报价币种可兑换多少结算币种（经人民币中间价交叉）。"""
    quote = quote_currency.upper()
    settle = settle_currency.upper()
    if quote == settle:
        return ONE
    fx = market.get_fx_rates()
    quote_cny = fx.rate_to_cny(quote)
    settle_cny = fx.rate_to_cny(settle)
    if quote_cny <= 0 or settle_cny <= 0:
        raise PortfolioError(f"暂无 {quote}/{settle} 可用汇率，请稍后重试或改用同币种现金结算。")
    return (quote_cny / settle_cny).quantize(Q6)


def _settle_currency(body: dict | None, quote_currency: str) -> str:
    raw = (body or {}).get("settle_currency")
    settle = str(raw or quote_currency).strip().upper()
    if settle not in market.CASH_CURRENCIES:
        raise PortfolioError("结算币种仅支持 CNY、HKD、USD。")
    return settle


def _fx_note(
    *,
    quote_currency: str,
    quote_amount: Decimal,
    settle_currency: str,
    settle_amount: Decimal,
    rate: Decimal,
    purpose: str | None,
    note: str | None,
) -> str:
    text = (
        f"换汇：{quote_amount.quantize(Q2)} {quote_currency} → {settle_amount.quantize(Q2)} {settle_currency}，"
        f"汇率 1 {quote_currency} = {rate} {settle_currency}"
    )
    if purpose:
        text = f"{text}；{purpose}"
    if note:
        text = f"{text}；{note}"
    return text[:500]


def _settle_cash(
    portfolio_id: int,
    quote_currency: str,
    quote_amount: Decimal,
    *,
    direction: str,
    when: datetime,
    note: str | None,
    settle_currency: str | None = None,
    purpose: str | None = None,
) -> None:
    """用组合现金结算：同币种记 cash_in/out；异币种按当前汇率换汇并记 fx_in/fx_out。"""
    quote = quote_currency.upper()
    settle = (settle_currency or quote).upper()
    if settle not in market.CASH_CURRENCIES:
        raise PortfolioError("结算币种仅支持 CNY、HKD、USD。")
    rate = _fx_cross_rate(quote, settle)
    amount = (quote_amount * rate).quantize(Q6) if rate != ONE else quote_amount
    holding = _cash_holding(portfolio_id, settle, create=direction == "in", when=when)
    if direction == "out":
        if not holding or Decimal(holding["shares"]) < amount:
            have = Decimal(holding["shares"]) if holding else ZERO
            raise PortfolioError(
                f"{settle} 现金不足（现有 {have.quantize(Q2)}，需要 {amount.quantize(Q2)}）。"
                f"请先存入现金，或更换结算币种 / 取消「用组合现金结算」。"
            )
        repo.update_holding(holding["id"], shares=Decimal(holding["shares"]) - amount)
    else:
        repo.update_holding(holding["id"], shares=Decimal(holding["shares"]) + amount)

    cross = quote != settle
    action = ("fx_out" if direction == "out" else "fx_in") if cross else ("cash_out" if direction == "out" else "cash_in")
    repo.insert_transaction(
        portfolio_id,
        {
            "holding_id": holding["id"],
            "ticker_code": holding["ticker_code"],
            "currency": settle,
            "action": action,
            "price": rate if cross else ONE,
            "shares": amount,
            "amount": amount,
            "external_flow": ZERO,
            "occurred_at": when,
            "note": _fx_note(
                quote_currency=quote,
                quote_amount=quote_amount,
                settle_currency=settle,
                settle_amount=amount,
                rate=rate,
                purpose=purpose,
                note=note,
            )
            if cross
            else note,
        },
    )


# ---------------------------------------------------------------------------
# 买入 / 增减持 / 清仓 / 现金进出
# ---------------------------------------------------------------------------

def _refresh_nav_quietly(portfolio_id: int) -> None:
    """流水变化后顺手重算净值，失败不影响交易本身。"""
    try:
        recompute_nav(portfolio_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("nav refresh after transaction failed portfolio=%s: %s", portfolio_id, exc)


def buy(owner_id: str, portfolio_id: int, body: dict) -> dict:
    result = _buy(owner_id, portfolio_id, body)
    _refresh_nav_quietly(portfolio_id)
    return result


RATIO_TOLERANCE = Decimal("0.0001")
MAX_BASKET_LINES = 30


def quote_prices(tickers: list[str]) -> dict:
    """给组合建仓填「当前市价」。拿不到的价格为空，不报错。"""
    cleaned: list[str] = []
    for raw in tickers:
        code, market_code = market.split_ticker(str(raw or ""))
        if not code or market_code not in market.MARKET_NAMES or market_code == market.CASH_MARKET:
            continue
        ticker = f"{code}.{market_code}"
        if ticker not in cleaned:
            cleaned.append(ticker)
    if len(cleaned) > MAX_BASKET_LINES:
        raise PortfolioError(f"一次最多查询 {MAX_BASKET_LINES} 只。")
    live = market.fetch_live_quotes(cleaned) if cleaned else {}
    quotes = []
    for ticker in cleaned:
        code, market_code = market.split_ticker(ticker)
        quote = live.get(ticker)
        quotes.append({
            "ticker_code": ticker,
            "currency": market.currency_of(market_code, code),
            "price": _json(quote.price) if quote else None,
        })
    return {"quotes": quotes}


def _record_basket_cash(portfolio_id: int, signed_cny: Decimal, when: datetime) -> None:
    """把建仓差额记入人民币现金。正数是存入，负数让现金余额降到零以下，留给手工调整。"""
    holding = _cash_holding(portfolio_id, "CNY", create=True, when=when)
    if holding is None:
        raise PortfolioError("无法记入现金差额。")
    balance = Decimal(holding["shares"]) + signed_cny
    repo.update_holding(holding["id"], shares=balance)
    magnitude = abs(signed_cny)
    repo.insert_transaction(
        portfolio_id,
        {
            "holding_id": holding["id"],
            "ticker_code": holding["ticker_code"],
            "currency": "CNY",
            "action": "deposit" if signed_cny > 0 else "withdraw",
            "price": ONE,
            "shares": magnitude,
            "amount": magnitude,
            "external_flow": signed_cny,
            "occurred_at": when,
            "note": "组合建仓差额",
        },
    )


def open_basket(owner_id: str, portfolio_id: int, body: dict) -> dict:
    """模拟仓一次建仓。总金额是人民币；填写比例时数量＝总金额×比例÷汇率÷价格。

    比例合计不是 1 时，差额（可正可负）记入人民币现金。每一行买入和这笔现金都进入流水。
    """
    portfolio = _portfolio(owner_id, portfolio_id)
    if portfolio.get("kind") != "paper":
        raise PortfolioError("组合建仓只用于模拟仓。")
    total = _decimal(body.get("total"), "总金额")
    lines = body.get("lines")
    if not isinstance(lines, list) or not lines:
        raise PortfolioError("请至少添加一只代码。")
    if len(lines) > MAX_BASKET_LINES:
        raise PortfolioError(f"一次最多 {MAX_BASKET_LINES} 只。")
    when = _when(body.get("occurred_at"))
    fx = market.get_fx_rates()
    prepared: list[dict] = []
    seen: set[str] = set()
    for raw in lines:
        if not isinstance(raw, dict):
            raise PortfolioError("建仓明细格式无效。")
        security = resolve_security(str(raw.get("ticker_code") or ""), raw.get("name"))
        if security["market_code"] in {market.CASH_MARKET, *products.MARKETS}:
            raise PortfolioError("组合建仓只支持证券代码。")
        ticker = security["ticker_code"]
        if ticker in seen:
            raise PortfolioError(f"{ticker} 重复，请合并为一行。")
        seen.add(ticker)
        price = _decimal(raw.get("price"), "价格")
        rate = fx.rate_to_cny(security["currency"])
        if rate <= 0:
            raise PortfolioError(f"缺少 {security['currency']} 汇率，无法按人民币总金额计算数量。")
        basis = str(raw.get("basis") or "").strip()
        ratio_raw = raw.get("ratio")
        shares_raw = raw.get("shares")
        use_ratio = basis == "ratio" or (basis != "shares" and ratio_raw not in (None, ""))
        if use_ratio:
            if ratio_raw in (None, ""):
                raise PortfolioError(f"{ticker} 请填写资金比例。")
            ratio = _decimal(ratio_raw, "资金比例")
            shares = (total * ratio / rate / price).quantize(Q4, ROUND_HALF_UP)
        else:
            if shares_raw in (None, ""):
                raise PortfolioError(f"{ticker} 请填写资金比例或数量。")
            shares = _decimal(shares_raw, "数量")
            ratio = shares * price * rate / total
        if shares <= 0:
            raise PortfolioError(f"{ticker} 计算出的数量过小。")
        prepared.append({"security": security, "price": price, "shares": shares, "ratio": ratio})
    ratio_sum = sum((item["ratio"] for item in prepared), ZERO)
    cash_cny = (total * (ONE - ratio_sum)).quantize(Q2, ROUND_HALF_UP)
    if abs(ratio_sum - ONE) <= RATIO_TOLERANCE:
        cash_cny = ZERO
    with repo.atomic_product(portfolio_id):
        for item in prepared:
            target = (item["ratio"] * Decimal("100")).quantize(Q2, ROUND_HALF_UP)
            if target > Decimal("100"):
                target = Decimal("100")
            if target < ZERO:
                target = ZERO
            _buy(owner_id, portfolio_id, {
                "ticker_code": item["security"]["ticker_code"],
                "name": item["security"]["name"],
                "price": format(item["price"], "f"),
                "shares": format(item["shares"], "f"),
                "occurred_at": when,
                "note": "组合建仓",
                "target_allocation_pct": format(target, "f"),
            })
        if cash_cny != 0:
            _record_basket_cash(portfolio_id, cash_cny, when)
    _refresh_nav_quietly(portfolio_id)
    return {"ok": True, "count": len(prepared), "cash_cny": format(cash_cny.quantize(Q2), "f")}


def transact(owner_id: str, portfolio_id: int, holding_id: int, body: dict) -> dict:
    result = _transact(owner_id, portfolio_id, holding_id, body)
    _refresh_nav_quietly(portfolio_id)
    return result


def _buy(owner_id: str, portfolio_id: int, body: dict) -> dict:
    if body.get('asset_type'):
        return products.create(owner_id, portfolio_id, body)
    _portfolio(owner_id, portfolio_id)
    security = resolve_security(str(body.get("ticker_code") or ""), body.get("name"))
    when = _when(body.get("occurred_at"))
    note = (body.get("note") or "").strip() or None
    is_cash = security["market_code"] == market.CASH_MARKET
    shares = _decimal(body.get("shares"), "金额" if is_cash else "数量")
    price = ONE if is_cash else _decimal(body.get("price"), "价格")
    target = body.get("target_allocation_pct")
    target_pct = _decimal(target, "目标占比", positive=False) if target not in (None, "") else None
    if target_pct is not None and not (ZERO <= target_pct <= Decimal("100")):
        raise PortfolioError("目标占比需在 0-100 之间。")

    existing = repo.find_open_holding(portfolio_id, security["ticker_code"])
    if is_cash:
        holding = existing or _cash_holding(portfolio_id, security["currency"], create=True, when=when)
        return _apply_cash(portfolio_id, holding, "deposit", shares, when, note, target_pct)

    settle = bool(body.get("settle_with_cash"))
    amount = price * shares
    settle_ccy = _settle_currency(body, security["currency"]) if settle else security["currency"]
    if settle:
        _settle_cash(
            portfolio_id,
            security["currency"],
            amount,
            direction="out",
            when=when,
            note=note,
            settle_currency=settle_ccy,
            purpose=f"买入 {security['ticker_code']}",
        )
    if existing:
        if target_pct is not None:
            repo.update_holding(existing["id"], target_allocation_pct=target_pct)
        return _apply_security(
            portfolio_id, existing, "add", price, shares, when, note, settle, settle_currency=settle_ccy,
        )
    holding = repo.insert_holding(
        portfolio_id,
        {**security, "shares": shares, "avg_cost": price, "target_allocation_pct": target_pct, "opened_at": when},
    )
    repo.insert_transaction(
        portfolio_id,
        {
            "holding_id": holding["id"],
            "ticker_code": holding["ticker_code"],
            "currency": holding["currency"],
            "action": "buy",
            "price": price,
            "shares": shares,
            "amount": amount,
            "external_flow": ZERO if settle else amount,
            "occurred_at": when,
            "note": note,
        },
    )
    return _json(repo.get_holding(portfolio_id, holding["id"]))


def _transact(owner_id: str, portfolio_id: int, holding_id: int, body: dict) -> dict:
    _portfolio(owner_id, portfolio_id)
    holding = repo.get_holding(portfolio_id, holding_id)
    if not holding:
        raise PortfolioError("持仓不存在。", 404)
    if holding['market_code'] in products.MARKETS:
        return products.transact(owner_id, portfolio_id, holding_id, body)
    action = str(body.get("action") or "").strip()
    when = _when(body.get("occurred_at"))
    note = (body.get("note") or "").strip() or None
    target = body.get("target_allocation_pct")
    target_pct = _decimal(target, "目标占比", positive=False) if target not in (None, "") else None
    if holding["market_code"] == market.CASH_MARKET:
        if action not in CASH_ACTIONS:
            raise PortfolioError("现金品种只能存入、取出或记分红。")
        amount = _decimal(body.get("shares", body.get("amount")), "金额")
        if action == "dividend":
            return _apply_dividend(portfolio_id, holding, amount, when, body.get("source_ticker"), note)
        return _apply_cash(portfolio_id, holding, action, amount, when, note, target_pct)
    if action not in SECURITY_ACTIONS:
        raise PortfolioError("action 必须是 add / reduce / close。")
    shares = _decimal(body.get("shares"), "数量")
    price = _decimal(body.get("price"), "价格")
    settle = bool(body.get("settle_with_cash"))
    settle_ccy = _settle_currency(body, holding["currency"]) if settle else holding["currency"]
    if action == "add" and settle:
        _settle_cash(
            portfolio_id,
            holding["currency"],
            price * shares,
            direction="out",
            when=when,
            note=note,
            settle_currency=settle_ccy,
            purpose=f"增持 {holding['ticker_code']}",
        )
    if target_pct is not None:
        repo.update_holding(holding["id"], target_allocation_pct=target_pct)
    return _apply_security(
        portfolio_id, holding, action, price, shares, when, note, settle, settle_currency=settle_ccy,
    )


def _apply_dividend(portfolio_id: int, holding: dict, amount: Decimal, when: datetime, source_ticker: str | None, note: str | None) -> dict:
    """分红入账：现金增加，但不计外部资金流入（外部投入只在建仓时计一次，分红是持仓收益）。

    分红来源标的写进流水备注 ``分红：名称（代码）``，统计时按备注归集到该标的。
    """
    source = _dividend_source(portfolio_id, source_ticker)
    label = f"分红：{source['name']}（{source['ticker_code']}）"
    text = f"{label}；{note}" if note else label
    if len(text) > 200:
        text = text[:200]
    balance = Decimal(holding["shares"]) + amount
    repo.update_holding(holding["id"], shares=balance)
    repo.insert_transaction(
        portfolio_id,
        {
            "holding_id": holding["id"],
            "ticker_code": holding["ticker_code"],
            "currency": holding["currency"],
            "action": "dividend",
            "price": ONE,
            "shares": amount,
            "amount": amount,
            "external_flow": ZERO,
            "occurred_at": when,
            "note": text,
        },
    )
    return _json(repo.get_holding(portfolio_id, holding["id"]))


_DIVIDEND_NOTE = re.compile(r"^分红：(.+)（([0-9A-Za-z]+\.[A-Z]+)）")


def _dividend_source(portfolio_id: int, source_ticker: str | None) -> dict:
    ticker = (source_ticker or "").strip().upper()
    if not ticker:
        raise PortfolioError("请选择分红来源标的。")
    code, market_code = market.split_ticker(ticker)
    ticker = f"{code}.{market_code}"
    held = repo.find_open_holding(portfolio_id, ticker)
    if held:
        return {"ticker_code": ticker, "name": held["name"]}
    # 已清仓的标的也可能补记历史分红
    for row in repo.list_holdings(portfolio_id, status=None):
        if row["ticker_code"] == ticker:
            return {"ticker_code": ticker, "name": row["name"]}
    raise PortfolioError(f"该组合没有持有 {ticker}，无法记分红。", 404)


def dividend_summary(transactions: list[dict], *, year: int, fx: "market.FxRates") -> dict:
    """从分红流水归集统计：累计 / 今年，按来源标的分组，金额折算人民币。

    股息率 = 今年该标的分红(CNY) / 当前持仓成本(CNY)，由调用方用持仓成本补齐。
    """
    groups: dict[str, dict] = {}
    total = year_total = ZERO
    for tx in transactions:
        if tx["action"] != "dividend":
            continue
        match = _DIVIDEND_NOTE.match(tx.get("note") or "")
        name, ticker = (match.group(1), match.group(2)) if match else ("未标明标的", "")
        amount = Decimal(tx["amount"])
        amount_cny = amount * fx.rate_to_cny(tx["currency"])
        day = tx["occurred_at"].date() if hasattr(tx["occurred_at"], "date") else tx["occurred_at"]
        group = groups.setdefault(ticker, {"ticker_code": ticker, "name": name, "total_cny": ZERO, "year_cny": ZERO, "count": 0, "last_date": None})
        group["total_cny"] += amount_cny
        group["count"] += 1
        if group["last_date"] is None or day > group["last_date"]:
            group["last_date"] = day
        total += amount_cny
        if day.year == year:
            group["year_cny"] += amount_cny
            year_total += amount_cny
    items = sorted(groups.values(), key=lambda g: g["year_cny"], reverse=True)
    return {"total_cny": total, "year_cny": year_total, "items": items}


def _apply_cash(portfolio_id: int, holding: dict, action: str, amount: Decimal, when: datetime, note: str | None, target_pct: Decimal | None) -> dict:
    balance = Decimal(holding["shares"])
    if action == "withdraw":
        if amount > balance:
            raise PortfolioError(f"取出金额不能超过现有现金 {balance.quantize(Q2)}。")
        balance -= amount
        flow = -amount
    else:
        balance += amount
        flow = amount
    fields: dict[str, Any] = {"shares": balance}
    if target_pct is not None:
        fields["target_allocation_pct"] = target_pct
    repo.update_holding(holding["id"], **fields)
    repo.insert_transaction(
        portfolio_id,
        {
            "holding_id": holding["id"],
            "ticker_code": holding["ticker_code"],
            "currency": holding["currency"],
            "action": action,
            "price": ONE,
            "shares": amount,
            "amount": amount,
            "external_flow": flow,
            "occurred_at": when,
            "note": note,
        },
    )
    return _json(repo.get_holding(portfolio_id, holding["id"]))


def _apply_security(
    portfolio_id: int,
    holding: dict,
    action: str,
    price: Decimal,
    shares: Decimal,
    when: datetime,
    note: str | None,
    settle: bool,
    *,
    settle_currency: str | None = None,
) -> dict:
    if holding["status"] != "open":
        raise PortfolioError("持仓已清仓。")
    current = Decimal(holding["shares"])
    avg_cost = Decimal(holding["avg_cost"])
    amount = price * shares
    fields: dict[str, Any] = {}
    if action == "add":
        total = current + shares
        fields["avg_cost"] = ((current * avg_cost + amount) / total).quantize(Q6) if total > 0 else ZERO
        fields["shares"] = total
        flow = ZERO if settle else amount
    elif action == "reduce":
        if shares >= current:
            raise PortfolioError("减持数量不能大于等于现有数量，请使用清仓。")
        fields["shares"] = current - shares
        flow = ZERO if settle else -amount
    else:  # close
        shares = current
        amount = price * shares
        fields.update(shares=ZERO, status="closed", closed_at=when)
        flow = ZERO if settle else -amount
    if action in ("reduce", "close") and settle:
        label = "减持" if action == "reduce" else "清仓"
        _settle_cash(
            portfolio_id,
            holding["currency"],
            amount,
            direction="in",
            when=when,
            note=note,
            settle_currency=settle_currency or holding["currency"],
            purpose=f"{label} {holding['ticker_code']}",
        )
    repo.update_holding(holding["id"], **fields)
    repo.insert_transaction(
        portfolio_id,
        {
            "holding_id": holding["id"],
            "ticker_code": holding["ticker_code"],
            "currency": holding["currency"],
            "action": action,
            "price": price,
            "shares": shares,
            "amount": amount,
            "external_flow": flow,
            "occurred_at": when,
            "note": note,
        },
    )
    return _json(repo.get_holding(portfolio_id, holding["id"]))


def list_transactions(owner_id: str, portfolio_id: int, holding_id: int | None = None, limit: int = 200) -> list[dict]:
    _portfolio(owner_id, portfolio_id)
    return [_json(row) for row in repo.list_transactions(portfolio_id, holding_id=holding_id, limit=limit)]


# ---------------------------------------------------------------------------
# 实时市值
# ---------------------------------------------------------------------------

_CASH_ORDER = ("CNY", "HKD", "USD")


def _security_types(tickers: list[str]) -> dict[str, str]:
    """证券表里的类型（股票 / 基金），用来把 ETF 标成「美股ETF」/「场内基金」。查不到不影响展示。"""
    if not tickers:
        return {}
    try:
        import security_search_repository as securities

        return {row["ticker_code"]: row.get("security_type") or "" for row in securities.fetch_by_tickers(tickers)}
    except Exception as exc:  # noqa: BLE001
        log.warning("security type lookup failed: %s", exc)
        return {}


def _market_label(market_code: str, security_type: str | None) -> str:
    base = market.MARKET_NAMES.get(market_code, market_code)
    if security_type != "基金":
        return base
    if market_code == "US":
        return f"{base}ETF"
    if market_code in ("SH", "SZ"):
        return "场内基金"  # 沪深 ETF / LOF
    return base


ALL_PORTFOLIOS_NAME = "全部持仓统计"


def _aggregate_payload(portfolios: list[dict]) -> dict:
    return {
        "id": 0,
        "name": ALL_PORTFOLIOS_NAME,
        "aggregate": True,
        "portfolio_count": len(portfolios),
        "portfolio_names": [p["name"] for p in portfolios],
    }


def _merge_holdings(portfolios: list[dict]) -> list[dict]:
    """把所有组合的在持仓按 ticker 合并：数量相加、成本按数量加权，并记录来源组合。"""
    merged: dict[str, dict] = {}
    for portfolio in portfolios:
        for h in repo.list_holdings(int(portfolio["id"]), status="open"):
            shares = Decimal(h["shares"])
            if shares <= 0 and h['market_code'] != 'FIXED':
                continue
            cost = shares * Decimal(h["avg_cost"])
            item = merged.get(h["ticker_code"])
            if item is None:
                merged[h["ticker_code"]] = {
                    **h,
                    "id": None,
                    "_manual_holding_id": h['id'],
                    "shares": shares,
                    "_cost": cost,
                    "target_allocation_pct": None,
                    "portfolios": [portfolio["name"]],
                }
                continue
            item["shares"] += shares
            item["_cost"] += cost
            item["opened_at"] = min(item["opened_at"], h["opened_at"])
            if portfolio["name"] not in item["portfolios"]:
                item["portfolios"].append(portfolio["name"])
    for item in merged.values():
        cost = item.pop('_cost')
        item["avg_cost"] = cost / item["shares"] if item['shares'] else ZERO
    return list(merged.values())


def _year_start_prices(tickers: list[str], year: int) -> dict[str, Decimal]:
    """上年末收盘价。库里没有时向行情源补一条，供港股、美股计算年涨跌。"""
    if not tickers:
        return {}
    bases = repo.year_start_closes(tickers, year)
    fetched: list[tuple[str, date, Decimal]] = []
    for ticker in tickers:
        if ticker in bases:
            continue
        found = market.fetch_previous_year_close(ticker, year)
        if found is None:
            continue
        day, close = found
        bases[ticker] = close
        fetched.append((ticker, day, close))
    if fetched:
        repo.upsert_close_prices(fetched)
    return bases


def _quote_as_of(quote: market.LiveQuote) -> datetime:
    """行情取到的时刻，带上海时区，供现价列只显示时分。"""
    fetched = quote.fetched_at
    if fetched.tzinfo is None:
        fetched = fetched.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    return fetched.astimezone(ZoneInfo("Asia/Shanghai"))


def _shanghai_today(now: datetime) -> date:
    return now.astimezone(ZoneInfo("Asia/Shanghai")).date()


def _close_as_of(closes: list[tuple[date, Decimal]], day: date) -> Decimal | None:
    return DatedSeries(closes).at(day) if closes else None


def _session_mark(
    market_code: str,
    now: datetime,
    quote: market.LiveQuote | None,
    closes: list[tuple[date, Decimal]],
) -> tuple[Decimal | None, str, date | None, Decimal | None, Decimal | None, Decimal | None]:
    """返回 (现价, 来源, 交易日, 涨跌额, 涨跌幅, 对比用的收盘价)。"""
    live = quote.price if quote else None
    prev = quote.prev_close if quote else None
    price, price_date, is_live = mark_price(market_code, now, live=live, prev_close=prev, closes=closes)
    if is_live:
        source = "live"
    elif price is None:
        source = "none"
    elif price_date == _shanghai_today(now):
        source = "cache_today"
    else:
        source = "cache_last"
    if price is None:
        return None, source, price_date, None, None, None
    today = _shanghai_today(now)
    closed_today = after_bell(market_code, now) and last_closed_session_date(market_code, now) == today
    if session_in_progress(market_code, now) or closed_today:
        base = prev if prev is not None else _close_as_of(closes, previous_weekday(today))
    else:
        # 今天的交易还没开始：现价已经是最近收盘，对比价用同一个收盘，今天的涨跌为 0。
        base = price
    change = change_pct = None
    if base is not None and base > 0:
        change = price - base
        change_pct = change / base
    return price, source, price_date, change, change_pct, base


def _read_price_overrides(
    tickers: list[str],
    close_points: dict[str, list[tuple[date, Decimal]]],
    end: date,
    now: datetime,
) -> dict[date, dict[str, Decimal]]:
    """读取净值时，把当天和上一估值日的价格换成与持仓涨跌相同的取价。不写回数据库。"""
    if not tickers or end < _shanghai_today(now):
        return {}
    quotes = market.fetch_live_quotes(tickers)
    baseline = previous_weekday(end)
    overrides: dict[date, dict[str, Decimal]] = {}
    for ticker in tickers:
        _code, market_code = market.split_ticker(ticker)
        points = close_points.get(ticker) or []
        price, _source, _price_date, _change, _change_pct, base = _session_mark(
            market_code, now, quotes.get(ticker), points,
        )
        if price is None:
            continue
        current = _close_as_of(points, end)
        if price != current:
            overrides.setdefault(end, {})[ticker] = price
        stored_base = _close_as_of(points, baseline)
        if base is not None and base != stored_base:
            overrides.setdefault(baseline, {})[ticker] = base
    return overrides


def holdings_overview(owner_id: str, portfolio_id: int, *, refresh_live: bool = True) -> dict:
    portfolio = _portfolio(owner_id, portfolio_id)
    rows = repo.list_holdings(portfolio_id, status="open")
    return _render_overview(portfolio, rows, refresh_live=refresh_live)


def all_holdings_overview(owner_id: str, *, refresh_live: bool = True) -> dict:
    """「全部持仓统计」：用户所有组合的在持仓合并后的实时市值。"""
    portfolios = repo.list_portfolios(owner_id)
    rows = _merge_holdings(portfolios)
    return _render_overview(_aggregate_payload(portfolios), rows, refresh_live=refresh_live)


def _render_overview(portfolio: dict, rows: list[dict], *, refresh_live: bool) -> dict:
    fx = market.get_fx_rates()
    fx_out = {"usd_cny": fx.usd_cny, "hkd_cny": fx.hkd_cny, "fetched_at": fx.fetched_at}
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    today = _shanghai_today(now)

    live: dict[str, market.LiveQuote] = {}
    security_tickers = [r["ticker_code"] for r in rows if r["market_code"] != market.CASH_MARKET and r['market_code'] not in products.MARKETS]
    if refresh_live:
        live = market.fetch_live_quotes(security_tickers)
    recent_closes = repo.close_prices_between(security_tickers, today - timedelta(days=14), today) if security_tickers else {}
    security_types = _security_types(security_tickers)
    # 交易时段优先用行情源的年初至今；已收盘或未开盘时现价可能不是行情现价，改用上年末收盘价重算
    need_year_base = [
        r["ticker_code"] for r in rows
        if r["market_code"] != market.CASH_MARKET and r['market_code'] not in products.MARKETS
        and (
            not session_in_progress(r["market_code"], now)
            or not (live.get(r["ticker_code"]) and live[r["ticker_code"]].year_change_pct is not None)
        )
    ]
    year_bases = _year_start_prices(need_year_base, today.year)

    rendered: list[dict] = []
    total_value_cny = ZERO
    total_cost_cny = ZERO
    # 组合级涨跌：由各标的市值与涨跌幅反推「上一收盘 / 年初」市值后加总
    day_change_cny = ZERO
    year_change_cny = ZERO
    had_day_change = False
    had_year_change = False
    for h in rows:
        currency = h["currency"]
        shares = Decimal(h["shares"])
        avg_cost = Decimal(h["avg_cost"])
        is_cash = h["market_code"] == market.CASH_MARKET
        manual = h['market_code'] in products.MARKETS
        fixed = h['market_code'] == 'FIXED'
        product = products.product_info(h) if manual else None
        price: Decimal | None
        source = "none"
        trade_date: date | None = None
        quote = live.get(h["ticker_code"])
        change = change_pct = year_change_pct = None
        if manual:
            price, source, trade_date = (ONE if fixed else product['price']), 'manual', product['as_of'].date()
        elif is_cash:
            price, source, trade_date = ONE, "cash", today
        else:
            price, source, trade_date, change, change_pct, _base = _session_mark(
                h["market_code"], now, quote, recent_closes.get(h["ticker_code"]) or [],
            )
        if not is_cash and not manual and price is not None:
            if session_in_progress(h["market_code"], now) and quote and quote.year_change_pct is not None:
                year_change_pct = quote.year_change_pct
            elif year_bases.get(h["ticker_code"]):
                year_change_pct = price / year_bases[h["ticker_code"]] - ONE
            elif quote and quote.year_change_pct is not None and price == quote.price:
                year_change_pct = quote.year_change_pct
        rate = fx.rate_to_cny(currency)
        market_value = shares * price if price is not None else None
        cost = shares * avg_cost
        profit = (market_value - cost) if market_value is not None else None
        return_rate = (profit / cost) if profit is not None and cost > 0 else None
        if fixed:
            profit = market_value + product['withdrawn'] - product['invested']
            cost = product['invested'] - product['withdrawn']
            return_rate = profit / product['invested'] if product['invested'] > 0 else None
        market_value_cny = market_value * rate if market_value is not None else None
        profit_cny = profit * rate if profit is not None else None
        cost_cny = cost * rate
        if market_value_cny is not None:
            total_value_cny += market_value_cny
            if change_pct is not None and change_pct > -ONE:
                day_change_cny += market_value_cny * change_pct / (ONE + change_pct)
                had_day_change = True
            if year_change_pct is not None and year_change_pct > -ONE:
                year_change_cny += market_value_cny * year_change_pct / (ONE + year_change_pct)
                had_year_change = True
        total_cost_cny += cost_cny
        rendered.append(
            {
                "id": h["id"],
                "ticker_code": h["ticker_code"],
                "stock_code": market.split_ticker(h["ticker_code"])[0],
                "market_code": h["market_code"],
                "market_name": ('固收' if fixed else '基金产品') if manual else _market_label(h["market_code"], security_types.get(h["ticker_code"])),
                "name": h["name"],
                "currency": currency,
                "shares": shares,
                "avg_cost": avg_cost,
                "status": h["status"],
                "opened_at": h["opened_at"],
                "current_price": _q(price),
                "price_source": source,
                "price_trade_date": trade_date,
                "price_as_of": _quote_as_of(quote) if source == "live" and quote is not None else None,
                "change": _q(change),
                "change_pct": _q(change_pct, Q6),
                "year_change_pct": _q(year_change_pct, Q6),
                "market_value": _q(market_value),
                "profit": _q(profit),
                "return_rate": _q(return_rate),
                "asset_type": 'fixed_income' if fixed else 'fund' if manual else None,
                "market_value_cny": _q(market_value_cny),
                "profit_cny": _q(profit_cny),
                "current_allocation_pct": None,
                "target_allocation_pct": _q(Decimal(h["target_allocation_pct"]), Q2) if h.get("target_allocation_pct") is not None else None,
                "portfolios": h.get("portfolios"),
                "_mv_cny": market_value_cny,
            }
        )

    total_target = ZERO
    total_current = ZERO
    for item in rendered:
        mv = item.pop("_mv_cny")
        if mv is not None and total_value_cny > 0:
            pct = mv / total_value_cny * Decimal("100")
            item["current_allocation_pct"] = _q(pct, Q2)
            total_current += pct
        if item["target_allocation_pct"] is not None:
            total_target += item["target_allocation_pct"]

    securities = [i for i in rendered if i["market_code"] != market.CASH_MARKET]
    cash = sorted(
        [i for i in rendered if i["market_code"] == market.CASH_MARKET],
        key=lambda i: _CASH_ORDER.index(i["currency"]) if i["currency"] in _CASH_ORDER else 9,
    )
    total_profit = total_value_cny - total_cost_cny
    day_base = total_value_cny - day_change_cny
    year_base = total_value_cny - year_change_cny
    summary = {
        "total_market_value_cny": _q(total_value_cny),
        "total_cost_cny": _q(total_cost_cny),
        "total_profit_cny": _q(total_profit),
        "overall_return_rate": _q(total_profit / total_cost_cny) if total_cost_cny > 0 else None,
        # 组合市值相对上一收盘的增加额与涨跌幅（含现金拖累）
        "total_change_cny": _q(day_change_cny) if had_day_change else None,
        "total_change_pct": _q(day_change_cny / day_base, Q6) if had_day_change and day_base > 0 else None,
        # 组合市值相对年初（或上年末收盘）的涨跌幅
        "total_year_change_pct": _q(year_change_cny / year_base, Q6) if had_year_change and year_base > 0 else None,
        "total_target_allocation_pct": _q(total_target, Q2),
        "total_current_allocation_pct": _q(total_current, Q2),
        "holdings_count": len(rendered),
    }
    return _json({"portfolio": portfolio, "holdings": securities + cash, "summary": summary, "fx": fx_out})


# ---------------------------------------------------------------------------
# 净值 / 收益统计
# ---------------------------------------------------------------------------

def recompute_nav(portfolio_id: int, *, end: date | None = None) -> int:
    """按流水 + 已存收盘价 + 汇率重算该组合的全部每日净值，并落库。"""
    transactions = repo.transactions_in_order(portfolio_id)
    if not transactions:
        repo.replace_nav_series(portfolio_id, [])
        return 0
    points = _nav_points(transactions, end=end)
    return repo.replace_nav_series(portfolio_id, [p.as_row() for p in points])


def _nav_points(transactions: list[dict], *, end: date | None = None, live_overlay: bool = False) -> list[NavPoint]:
    """对任意一组流水（可跨组合）按净值法计算每日净值，不落库。

    live_overlay 为真时，当天按交易时段取实时价、其余时间取已收盘价，并与持仓涨跌用同一个对比价。
    落库的重算不打开它，避免把盘中价写成当天净值。
    """
    if not transactions:
        return []
    end = end or date.today()
    first = min(t["occurred_at"] for t in transactions).date() - timedelta(days=7)
    tickers = sorted({t["ticker_code"] for t in transactions if not is_cash_ticker(t["ticker_code"]) and not products.is_manual(t['ticker_code'])})
    close_points = repo.close_prices_between(tickers, first, end)
    closes = {t: DatedSeries(points) for t, points in close_points.items()}
    fx_rows = repo.fx_rates_between(first, end)
    live_fx = market.get_fx_rates()
    pricing = PricingContext(
        closes=closes,
        fx={currency: DatedSeries(points) for currency, points in fx_rows.items()},
        fallback_fx=live_fx.as_dict(),
    )
    overrides = None
    if live_overlay:
        overrides = _read_price_overrides(tickers, close_points, end, datetime.now(ZoneInfo("Asia/Shanghai")))
    return compute_nav_series(
        transactions, pricing, end=end, is_cash=is_cash_ticker, price_overrides=overrides,
    )


def stats(owner_id: str, portfolio_id: int, *, refresh: bool = False) -> dict:
    portfolio = _portfolio(owner_id, portfolio_id)
    if refresh:
        recompute_nav(portfolio_id)
    transactions = repo.transactions_in_order(portfolio_id)
    computed = datetime.now(timezone.utc)
    series = []
    for point in _nav_points(transactions, live_overlay=True):
        row = point.as_row()
        row["computed_at"] = computed
        series.append(row)
    overview = holdings_overview(owner_id, portfolio_id, refresh_live=True)
    return _stats_payload(
        portfolio, series, Decimal(overview["summary"]["total_market_value_cny"]),
        dividends=_dividends(transactions, overview), overview=overview,
    )


def all_stats(owner_id: str) -> dict:
    """「全部持仓统计」：把用户所有组合的流水合在一起按净值法即时计算，不落库。"""
    portfolios = repo.list_portfolios(owner_id)
    transactions: list[dict] = []
    for portfolio in portfolios:
        transactions.extend(repo.transactions_in_order(int(portfolio["id"])))
    series = [p.as_row() for p in _nav_points(transactions, live_overlay=True)]
    now = datetime.now(timezone.utc)
    for row in series:
        row["computed_at"] = now
    overview = all_holdings_overview(owner_id, refresh_live=True)
    return _stats_payload(
        _aggregate_payload(portfolios), series, Decimal(overview["summary"]["total_market_value_cny"]),
        dividends=_dividends(transactions, overview), overview=overview,
    )


def _year_to_date(series: list[dict], nav_now: Decimal | None, total_value_live: Decimal, *, today: date | None = None) -> dict:
    """今年以来的统计，全部由每日净值记录推出，不需要额外存表。

    年初基准 = 上一年最后一条净值记录（净值、总市值）；组合是今年才建仓的则以建仓日为基准
    （净值 1、市值 0，``since_inception=True``）。今年新增 / 取出 = 今年各日外部资金流入 / 流出之和；
    今年净浮盈 = 当前市值 − 年初市值 − 今年新增 + 今年取出。
    """
    today = today or date.today()
    year_start = date(today.year, 1, 1)
    baseline = None
    for row in series:
        if row["nav_date"] < year_start:
            baseline = row
        else:
            break
    inflow = ZERO
    outflow = ZERO
    for row in series:
        if row["nav_date"] < year_start:
            continue
        flow = Decimal(row["net_flow_cny"])
        if flow > 0:
            inflow += flow
        elif flow < 0:
            outflow += -flow
    if baseline is not None:
        start_nav = Decimal(baseline["nav"])
        start_value = Decimal(baseline["total_value_cny"])
        start_date = baseline["nav_date"]
        since_inception = False
    else:
        start_nav = ONE if series else None
        start_value = ZERO
        start_date = series[0]["nav_date"] if series else None
        since_inception = bool(series)
    growth = (nav_now / start_nav - ONE) if nav_now is not None and start_nav else None
    profit = (total_value_live - start_value - inflow + outflow) if series else None
    return {
        "year": today.year,
        "start_date": start_date,
        "start_nav": start_nav,
        "start_value_cny": start_value if series else None,
        "growth_rate": growth,
        "inflow_cny": inflow if series else None,
        "outflow_cny": outflow if series else None,
        "profit_cny": profit,
        "since_inception": since_inception,
    }


def _dividends(transactions: list[dict], overview: dict) -> dict:
    """分红统计：按来源标的分组，并按当前持仓成本算股息率（今年分红 / 持仓成本）。"""
    summary = dividend_summary(transactions, year=date.today().year, fx=market.get_fx_rates())
    cost_by_ticker: dict[str, Decimal] = {}
    for h in overview["holdings"]:
        if h["market_code"] == market.CASH_MARKET or h["market_value_cny"] is None:
            continue
        cost = Decimal(h["shares"]) * Decimal(h["avg_cost"]) * market.get_fx_rates().rate_to_cny(h["currency"])
        cost_by_ticker[h["ticker_code"]] = cost
    for item in summary["items"]:
        cost = cost_by_ticker.get(item["ticker_code"])
        item["cost_cny"] = _q(cost) if cost else None
        item["yield_rate"] = _q(item["year_cny"] / cost, Q6) if cost and cost > 0 else None
        item["total_cny"] = _q(item["total_cny"])
        item["year_cny"] = _q(item["year_cny"])
    summary["total_cny"] = _q(summary["total_cny"])
    summary["year_cny"] = _q(summary["year_cny"])
    return summary


def _nav_quote_stamp(overview: dict | None) -> tuple[str, datetime | None]:
    """组合净值用了任一持仓的实时价则取最新行情时刻，否则视为收盘价。"""
    stamps: list[datetime] = []
    for holding in (overview or {}).get("holdings") or []:
        if not isinstance(holding, dict) or holding.get("price_source") != "live":
            continue
        stamp = holding.get("price_as_of")
        if isinstance(stamp, datetime):
            stamps.append(stamp)
        elif isinstance(stamp, str) and stamp:
            try:
                stamps.append(datetime.fromisoformat(stamp))
            except ValueError:
                continue
    if not stamps:
        return "close", None
    latest = max(stamps)
    if latest.tzinfo is None:
        latest = latest.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    return "live", latest.astimezone(ZoneInfo("Asia/Shanghai"))


def _shown_return(period, day: date, anchor: date | None, annualized: bool):
    """曲线与大数字用同一口径：不满一年是区间收益，满一年才换成从入账日起的年化。"""
    if period is None or anchor is None:
        return None
    span = (day - anchor).days
    if span < 1:
        return None
    if not annualized:
        return period
    if span < ANNUALIZE_AFTER_DAYS:
        return None
    return annualize(Decimal(period), span)


def _stats_payload(
    portfolio: dict,
    series: list[dict],
    total_value_live: Decimal,
    *,
    dividends: dict | None = None,
    overview: dict | None = None,
) -> dict:
    latest = series[-1] if series else None
    previous = series[-2] if len(series) >= 2 else None
    nav_now = Decimal(latest["nav"]) if latest else None
    nav_prev = Decimal(previous["nav"]) if previous else None
    growth = (nav_now / nav_prev - ONE) if nav_now is not None and nav_prev else None

    cum_in = Decimal(latest["cum_invested_cny"]) if latest else ZERO
    cum_out = Decimal(latest["cum_withdrawn_cny"]) if latest else ZERO

    # 当前收益按实时市值重算。不满一年用区间收益，满一年才年化。
    anchor_day = next((row["nav_date"] for row in series if Decimal(row["total_value_cny"]) > 0), None)
    span_days = (date.today() - anchor_day).days if anchor_day else 0
    annualized = span_days >= ANNUALIZE_AFTER_DAYS
    live_flows = book_cashflows(series, date.today(), total_value_live) if series else []
    live_period = portfolio_return(live_flows) if live_flows else None
    live_xirr = annualize(live_period, span_days) if annualized else live_period
    ytd = _year_to_date(series, nav_now, total_value_live)
    as_of_source, as_of_at = _nav_quote_stamp(overview)

    # 波动率 / 夏普：日收益率来自每日净值；无风险利率取 10 年期国债收益率
    risk_free = market.get_risk_free_rate()
    risk = risk_metrics(
        [Decimal(row["daily_return"]) if row.get("daily_return") is not None else None for row in series],
        risk_free.rate if risk_free else None,
    )

    payload = {
        "portfolio": portfolio,
        "nav": {
            "current": _q(nav_now, Q4),
            "previous": _q(nav_prev, Q4),
            "growth_rate": _q(growth, Q6),
            "as_of": latest["nav_date"] if latest else None,
            "as_of_source": as_of_source,
            "as_of_at": as_of_at,
            "previous_date": previous["nav_date"] if previous else None,
            "computed_at": latest["computed_at"] if latest else None,
            "year_start": _q(ytd["start_nav"], Q4),
            "year_start_date": ytd["start_date"],
            "ytd_growth_rate": _q(ytd["growth_rate"], Q6),
            "ytd_since_inception": ytd["since_inception"],
        },
        "totals": {
            "cum_invested_cny": _q(cum_in),
            "cum_withdrawn_cny": _q(cum_out),
            "total_market_value_cny": _q(total_value_live),
            "net_invested_cny": _q(cum_in - cum_out),
            "total_profit_cny": _q(total_value_live - (cum_in - cum_out)),
            "year_start_value_cny": _q(ytd["start_value_cny"]),
            "ytd_inflow_cny": _q(ytd["inflow_cny"]),
            "ytd_outflow_cny": _q(ytd["outflow_cny"]),
            "ytd_profit_cny": _q(ytd["profit_cny"]),
        },
        "year": ytd["year"],
        "dividends": dividends or {"total_cny": ZERO, "year_cny": ZERO, "items": []},
        "xirr": {
            "current": _q(live_xirr, Q6),
            "as_of": date.today(),
            "span_days": span_days,
            "annualized": annualized,
        },
        "risk": {
            "volatility": _q(risk["volatility"], Q6),
            "sharpe": _q(risk["sharpe"], Q4),
            "annualized_return": _q(risk["annualized_return"], Q6),
            "observations": risk["observations"],
            "min_observations": MIN_RISK_OBSERVATIONS,
            "risk_free": risk_free.as_dict() if risk_free else None,
        },
        "series": [
            {
                "date": row["nav_date"],
                "nav": row["nav"],
                "daily_return": row["daily_return"],
                "total_value_cny": row["total_value_cny"],
                "net_flow_cny": row["net_flow_cny"],
                # 当日为止的净投入（累计投入 − 累计取出），总市值曲线用它对照本金
                "net_invested_cny": _q(Decimal(row["cum_invested_cny"]) - Decimal(row["cum_withdrawn_cny"])),
                "xirr": _shown_return(row.get("xirr"), row["nav_date"], anchor_day, annualized),
            }
            for row in series
        ],
        "previous_trading_day": previous_weekday(date.today()),
    }
    return _json(payload)

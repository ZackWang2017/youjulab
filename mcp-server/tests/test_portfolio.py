"""持仓管理：净值法、XIRR、行情解析、计划任务调度与 REST 入口。全部不访问数据库和外网。"""
from __future__ import annotations

import json
import sys
import unittest
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import httpx

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "portfolio-service" / "repository"))
sys.path.insert(0, str(HERE / "portfolio-service" / "service"))
sys.path.insert(0, str(HERE / "portfolio-service" / "endpoints"))
sys.path.insert(0, str(HERE / "account-service" / "service"))
sys.path.insert(0, str(HERE / "financial-data-service" / "repository"))

import account_jwt  # noqa: E402
import market_quote_repository as market  # noqa: E402
import market_sync_service  # noqa: E402
import backtest_service as backtests  # noqa: E402
import portfolio_endpoint  # noqa: E402
import portfolio_repository as portfolio_repo  # noqa: E402
import portfolio_service as service  # noqa: E402
from market_session import last_closed_session_date, mark_price, session_in_progress  # noqa: E402
from nav_service import DatedSeries, PricingContext, annualize, compute_nav_series, portfolio_return, previous_weekday, xirr  # noqa: E402
from scheduler.daily_scheduler import DailyTask, DailyTaskScheduler, MemoryRunStore  # noqa: E402

TZ = timezone.utc


def tx(day: str, ticker: str, action: str, shares: str, price: str = "1", flow: str = "0", currency: str = "CNY", **extra):
    return {
        "id": extra.get("id", 0),
        "occurred_at": datetime.fromisoformat(f"{day}T03:00:00").replace(tzinfo=TZ),
        "ticker_code": ticker,
        "currency": currency,
        "action": action,
        "shares": D(shares),
        "price": D(price),
        "external_flow": D(flow),
    }


class CloseSyncTests(unittest.TestCase):
    def test_recent_closes_are_refetched_even_when_that_day_is_already_stored(self):
        end = date(2026, 10, 22)
        held = [{"ticker_code": "00700.HK", "market_code": "HK", "first_date": date(2026, 10, 1)}]
        refreshed = [(date(2026, 10, 21), D("393.8")), (end, D("382.4"))]
        closed = datetime(2026, 10, 22, 17, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        with patch.object(market_sync_service.repo, "held_tickers_everywhere", return_value=held), \
             patch.object(market_sync_service.repo, "last_close_date", return_value=end), \
             patch.object(market_sync_service.market, "fetch_daily_closes", return_value=refreshed) as fetch, \
             patch.object(market_sync_service.repo, "upsert_close_prices", return_value=2) as upsert, \
             patch.object(market_sync_service.time, "sleep"):
            result = market_sync_service.sync_close_prices(end, now=closed)
        fetch.assert_called_once_with("00700.HK", date(2026, 10, 12), end)
        self.assertEqual(
            list(upsert.call_args.args[0]),
            [("00700.HK", day, close) for day, close in refreshed],
        )
        self.assertEqual(result["rows_inserted"], 2)

    def test_open_session_bar_is_not_stored_as_close(self):
        end = date(2026, 10, 22)
        held = [{"ticker_code": "00700.HK", "market_code": "HK", "first_date": date(2026, 10, 1)}]
        refreshed = [(date(2026, 10, 21), D("393.8")), (end, D("390"))]
        trading = datetime(2026, 10, 22, 10, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        with patch.object(market_sync_service.repo, "held_tickers_everywhere", return_value=held), \
             patch.object(market_sync_service.repo, "last_close_date", return_value=end), \
             patch.object(market_sync_service.market, "fetch_daily_closes", return_value=refreshed), \
             patch.object(market_sync_service.repo, "upsert_close_prices", return_value=1) as upsert, \
             patch.object(market_sync_service.time, "sleep"):
            market_sync_service.sync_close_prices(end, now=trading)
        self.assertEqual(list(upsert.call_args.args[0]), [("00700.HK", date(2026, 10, 21), D("393.8"))])


class SessionPriceTests(unittest.TestCase):
    def test_session_clocks_follow_each_exchange(self):
        sh = ZoneInfo("Asia/Shanghai")
        # 沪深 15:00 已收盘，港股 16:00 才收盘
        afternoon = datetime(2026, 10, 22, 15, 30, tzinfo=sh)
        self.assertFalse(session_in_progress("SH", afternoon))
        self.assertTrue(session_in_progress("HK", afternoon))
        self.assertEqual(last_closed_session_date("SH", afternoon), date(2026, 10, 22))
        self.assertEqual(last_closed_session_date("HK", afternoon), date(2026, 10, 21))
        # 开盘前和周末都用上一个已结束的交易日
        self.assertEqual(last_closed_session_date("SZ", datetime(2026, 10, 26, 9, 0, tzinfo=sh)), date(2026, 10, 23))
        self.assertFalse(session_in_progress("SH", datetime(2026, 10, 24, 11, 0, tzinfo=sh)))
        # 美股按纽约时间，夏令时和冬令时都从 9:30 起算
        self.assertTrue(session_in_progress("US", datetime(2026, 7, 15, 21, 30, tzinfo=sh)))
        self.assertFalse(session_in_progress("US", datetime(2026, 7, 15, 21, 0, tzinfo=sh)))
        self.assertTrue(session_in_progress("US", datetime(2026, 1, 15, 22, 30, tzinfo=sh)))
        self.assertFalse(session_in_progress("US", datetime(2026, 1, 15, 22, 0, tzinfo=sh)))

    def test_mark_uses_live_only_while_the_session_is_open(self):
        sh = ZoneInfo("Asia/Shanghai")
        trading = datetime(2026, 10, 22, 10, 0, tzinfo=sh)
        price, _day, is_live = mark_price(
            "SH", trading, live=D("11"), prev_close=D("10"), closes=[(date(2026, 10, 22), D("9"))],
        )
        self.assertEqual((price, is_live), (D("11"), True))

        before_open = datetime(2026, 10, 22, 9, 0, tzinfo=sh)
        price, day, is_live = mark_price(
            "SH", before_open, live=D("11"), prev_close=D("10"), closes=[(date(2026, 10, 21), D("9"))],
        )
        self.assertEqual((price, day, is_live), (D("10"), date(2026, 10, 21), False))

        after_close = datetime(2026, 10, 22, 15, 30, tzinfo=sh)
        price, day, is_live = mark_price(
            "SH", after_close, live=D("10.5"), prev_close=D("10"), closes=[(date(2026, 10, 22), D("9"))],
        )
        self.assertEqual((price, day, is_live), (D("10.5"), date(2026, 10, 22), False))

        ny = ZoneInfo("America/New_York")
        us_after = datetime(2026, 10, 22, 16, 30, tzinfo=ny)
        price, day, is_live = mark_price(
            "US", us_after, live=D("105"), prev_close=D("100"), closes=[(date(2026, 10, 22), D("102"))],
        )
        self.assertEqual((price, day, is_live), (D("102"), date(2026, 10, 22), False))

        # 美股：纽约时间过零点到开盘前，腾讯 prev_close 仍是再前一日；应优先用入库收盘，其次用现价字段。
        us_preopen = datetime(2026, 11, 6, 1, 17, tzinfo=ny)
        price, day, is_live = mark_price(
            "US", us_preopen, live=D("344.17"), prev_close=D("349.51"),
            closes=[(date(2026, 11, 5), D("344.17")), (date(2026, 11, 4), D("349.51"))],
        )
        self.assertEqual((price, day, is_live), (D("344.17"), date(2026, 11, 5), False))
        price, day, is_live = mark_price(
            "US", us_preopen, live=D("344.17"), prev_close=D("349.51"), closes=[],
        )
        self.assertEqual((price, day, is_live), (D("344.17"), date(2026, 11, 5), False))

    def test_holding_change_uses_the_same_prices_as_the_session_rule(self):
        sh = ZoneInfo("Asia/Shanghai")
        quote = market.LiveQuote("600000.SH", D("11"), datetime(2026, 10, 22, 10, 0, tzinfo=sh), prev_close=D("10"))
        price, source, _day, _change, change_pct, base = service._session_mark("SH", quote.fetched_at, quote, [])
        self.assertEqual((price, source, base, change_pct), (D("11"), "live", D("10"), D("0.1")))

        early = datetime(2026, 10, 22, 9, 0, tzinfo=sh)
        price, source, _day, _change, change_pct, base = service._session_mark(
            "SH", early, quote, [(date(2026, 10, 21), D("9"))],
        )
        self.assertEqual((price, source, base, change_pct), (D("10"), "cache_last", D("10"), D("0")))

    def test_nav_override_replaces_only_the_given_day(self):
        rows = [
            tx("2026-01-05", "CNY.CASH", "deposit", "1000", flow="1000", id=1),
            tx("2026-01-05", "CNY.CASH", "cash_out", "1000", id=2),
            tx("2026-01-05", "600000.SH", "buy", "100", price="10", id=3),
        ]
        pricing = PricingContext(closes={"600000.SH": DatedSeries([
            (date(2026, 1, 5), D("10")), (date(2026, 1, 6), D("10")),
        ])})
        points = compute_nav_series(
            rows, pricing, end=date(2026, 1, 7),
            price_overrides={date(2026, 1, 7): {"600000.SH": D("12")}},
        )
        by_date = {p.nav_date: p for p in points}
        self.assertEqual(by_date[date(2026, 1, 6)].total_value_cny, D("1000.0000"))
        self.assertEqual(by_date[date(2026, 1, 7)].total_value_cny, D("1200.0000"))
        self.assertEqual(by_date[date(2026, 1, 7)].daily_return, D("0.20000000"))


class NavMethodTests(unittest.TestCase):
    def test_units_follow_flows_and_nav_follows_value(self):
        rows = [
            tx("2026-01-05", "CNY.CASH", "deposit", "10000", flow="10000", id=1),
            tx("2026-01-05", "CNY.CASH", "cash_out", "5000", id=2),
            tx("2026-01-05", "600000.SH", "buy", "500", price="10", id=3),
            tx("2026-01-07", "CNY.CASH", "deposit", "1000", flow="1000", id=4),
        ]
        pricing = PricingContext(closes={"600000.SH": DatedSeries([
            (date(2026, 1, 5), D("10")), (date(2026, 1, 6), D("11")), (date(2026, 1, 7), D("12")),
        ])})
        points = compute_nav_series(rows, pricing, end=date(2026, 1, 7))
        self.assertEqual([p.nav_date for p in points], [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7)])
        self.assertEqual(points[0].nav, D("1.000000"))
        self.assertEqual(points[0].total_value_cny, D("10000.0000"))
        # 第二天股价 10→11：5000 现金 + 500×11 = 10500 → 净值 1.05
        self.assertEqual(points[1].nav, D("1.050000"))
        self.assertEqual(points[1].daily_return, D("0.05000000"))
        # 第三天追加 1000 元：按前一日净值 1.05 折算份额，不抬高净值
        self.assertEqual(points[2].units, (D("10000") + D("1000") / D("1.05")).quantize(D("0.00000001")))
        self.assertEqual(points[2].total_value_cny, D("12000.0000"))
        self.assertEqual(points[2].cum_invested_cny, D("11000.0000"))
        self.assertEqual(points[2].net_flow_cny, D("1000.0000"))

    def test_withdrawal_reduces_units_and_price_carries_forward(self):
        rows = [
            tx("2026-02-02", "00700.HK", "buy", "100", price="400", flow="40000", currency="HKD", id=1),
            tx("2026-02-10", "00700.HK", "reduce", "50", price="440", flow="-22000", currency="HKD", id=2),
        ]
        pricing = PricingContext(
            closes={"00700.HK": DatedSeries([(date(2026, 2, 2), D("400")), (date(2026, 2, 9), D("440"))])},
            fx={"HKD": DatedSeries([(date(2026, 2, 1), D("0.9"))])},
        )
        points = compute_nav_series(rows, pricing, end=date(2026, 2, 10))
        by_date = {p.nav_date: p for p in points}
        self.assertEqual(by_date[date(2026, 2, 2)].total_value_cny, D("36000.0000"))
        self.assertEqual(by_date[date(2026, 2, 9)].nav, D("1.100000"))
        last = by_date[date(2026, 2, 10)]
        # 2-10 没有收盘价，沿用 2-9 的 440：剩余 50 股 × 440 × 0.9 = 19800
        self.assertEqual(last.total_value_cny, D("19800.0000"))
        self.assertEqual(last.cum_withdrawn_cny, D("19800.0000"))
        self.assertEqual(last.nav, D("1.100000"))

    def test_inception_day_units_equal_market_value_and_nav_is_one(self):
        # 建仓日成本 371.687，当日收盘 417.8：份额 = 当日总市值，净值恒为 1；累计投入仍按实际资金
        rows = [tx("2026-10-17", "00700.HK", "buy", "4400", price="371.687", flow="1635422.8", currency="HKD", id=1)]
        pricing = PricingContext(
            closes={"00700.HK": DatedSeries([(date(2026, 10, 16), D("417.8")), (date(2026, 10, 19), D("440"))])},
            fallback_fx={"HKD": D("0.852028")},
        )
        points = compute_nav_series(rows, pricing, end=date(2026, 10, 19))
        first = points[0]
        market_value = D("4400") * D("417.8") * D("0.852028")
        self.assertEqual(first.nav, D("1.000000"))
        self.assertIsNone(first.daily_return)
        self.assertEqual(first.total_value_cny, market_value.quantize(D("0.0001")))
        self.assertEqual(first.units, market_value.quantize(D("0.00000001")))
        self.assertEqual(first.cum_invested_cny, (D("1635422.8") * D("0.852028")).quantize(D("0.0001")))
        self.assertEqual(points[-1].nav, (D("440") / D("417.8")).quantize(D("0.000001")))

    def test_missing_close_falls_back_to_last_transaction_price(self):
        rows = [tx("2026-03-02", "AAPL.US", "buy", "10", price="200", flow="2000", currency="USD", id=1)]
        pricing = PricingContext(fallback_fx={"USD": D("7")})
        points = compute_nav_series(rows, pricing, end=date(2026, 3, 3))
        self.assertEqual(points[-1].total_value_cny, D("14000.0000"))
        self.assertEqual(points[-1].nav, D("1.000000"))

    def test_empty_transactions_produce_no_points(self):
        self.assertEqual(compute_nav_series([], PricingContext(), end=date.today()), [])


class XirrTests(unittest.TestCase):
    def test_single_year_double_is_100_percent(self):
        rate = xirr([(date(2025, 1, 1), D("-100")), (date(2026, 1, 1), D("200"))])
        self.assertAlmostEqual(float(rate), 1.0, places=4)

    def test_mixed_flows(self):
        rate = xirr([
            (date(2025, 1, 1), D("-1000")),
            (date(2025, 7, 1), D("-1000")),
            (date(2026, 1, 1), D("2200")),
        ])
        self.assertTrue(0.12 < float(rate) < 0.14)

    def test_requires_both_signs_and_minimum_span(self):
        self.assertIsNone(xirr([(date(2025, 1, 1), D("-100")), (date(2025, 6, 1), D("-50"))]))
        self.assertIsNone(xirr([(date(2025, 1, 1), D("-100")), (date(2025, 1, 3), D("150"))]))
        self.assertIsNone(xirr([(date(2025, 1, 1), D("-100"))]))

    def test_short_book_uses_opening_market_value_and_skips_annualizing(self):
        """入账日按历史成本记投入、按更高的收盘价估值时，不把这笔浮盈年化进几十天。"""
        rows = [tx("2026-10-17", "QQQ.US", "buy", "100", price="100", flow="10000")]
        pricing = PricingContext(closes={
            "QQQ.US": DatedSeries([(date(2026, 10, 17), D("125")), (date(2026, 11, 26), D("114"))]),
        })
        points = compute_nav_series(rows, pricing, end=date(2026, 11, 26))
        self.assertEqual(points[0].cum_invested_cny, D("10000.0000"))
        self.assertEqual(points[0].total_value_cny, D("12500.0000"))
        self.assertIsNone(points[0].xirr)
        self.assertAlmostEqual(float(points[-1].xirr), 114 / 125 - 1, places=4)
        # 同一笔现金流若按成本起算再年化，会变成数百个百分点
        distorted = xirr([(date(2026, 10, 17), D("-10000")), (date(2026, 11, 26), D("11400"))])
        self.assertGreater(float(distorted), 1)
        self.assertLess(abs(float(points[-1].xirr)), 0.2)

    def test_period_return_annualizes_only_after_a_year(self):
        period = portfolio_return([(date(2026, 1, 1), D("-100")), (date(2026, 2, 1), D("110"))])
        self.assertAlmostEqual(float(period), 0.1, places=4)
        blown_up = annualize(period, 31)
        self.assertIsNotNone(blown_up)
        self.assertGreater(float(blown_up), 1)
        self.assertAlmostEqual(float(annualize(D("0.05"), 365)), 0.05, places=6)

    def test_previous_weekday_skips_weekend(self):
        self.assertEqual(previous_weekday(date(2026, 10, 19)), date(2026, 10, 16))  # 周一 → 上周五
        self.assertEqual(previous_weekday(date(2026, 10, 17)), date(2026, 10, 16))  # 周六 → 周五
        self.assertEqual(previous_weekday(date(2026, 10, 14)), date(2026, 10, 13))


class MarketParsingTests(unittest.TestCase):
    def test_split_ticker_and_currency(self):
        self.assertEqual(market.split_ticker("600000.SH"), ("600000", "SH"))
        self.assertEqual(market.split_ticker("00700"), ("00700", "HK"))
        self.assertEqual(market.split_ticker("000001"), ("000001", "SZ"))
        self.assertEqual(market.split_ticker("aapl"), ("AAPL", "US"))
        self.assertEqual(market.currency_of("HK", "00700"), "HKD")
        self.assertEqual(market.currency_of("SH", "900901"), "USD")
        self.assertEqual(market.currency_of("SZ", "200002"), "HKD")
        self.assertEqual(market.currency_of("CASH", "USD"), "USD")
        self.assertEqual(market.currency_of("SZ", "000001"), "CNY")

    def test_tencent_symbols(self):
        self.assertEqual(market.tencent_symbols("600000.SH"), ["sh600000"])
        self.assertEqual(market.tencent_symbols("700.HK"), ["hk00700"])
        # 美股实时报价只认裸代码；日 K 需要带交易所后缀
        self.assertEqual(market.tencent_symbols("spy.US"), ["usSPY"])
        self.assertEqual(market.tencent_kline_symbols("SPY.US"), ["usSPY.OQ", "usSPY.N", "usSPY.AM", "usSPY"])
        self.assertEqual(market.tencent_kline_symbols("600000.SH"), ["sh600000"])
        self.assertEqual(market.tencent_symbols("CNY.CASH"), [])

    def test_us_kline_picks_suffix_with_full_history_and_remembers_it(self):
        full = [["2026-10-15", "770", "771.5"], ["2026-10-16", "771", "773.24"]]
        latest_only = [["2026-10-16", "771", "773.24"]]
        calls: list[str] = []

        def fake_get(url, params=None, headers=None, timeout=None):
            symbol = params["param"].split(",")[0]
            calls.append(symbol)
            rows = full if symbol == "usSPY.AM" else latest_only
            payload = {"code": 0, "data": {symbol: {"qfqday": rows}}}
            return httpx.Response(200, json=payload, request=httpx.Request("GET", url))

        market._us_kline_symbol.pop("SPY.US", None)
        with patch.object(market.httpx, "get", fake_get):
            closes = market.fetch_daily_closes("SPY.US", date(2026, 10, 15), date(2026, 10, 16))
            self.assertEqual(closes, [(date(2026, 10, 15), D("771.5")), (date(2026, 10, 16), D("773.24"))])
            self.assertEqual(calls, ["usSPY.OQ", "usSPY.N", "usSPY.AM"])
            calls.clear()
            market.fetch_daily_closes("SPY.US", date(2026, 10, 15), date(2026, 10, 16))
            self.assertEqual(calls, ["usSPY.AM"])  # 记住了正确后缀
        market._us_kline_symbol.pop("SPY.US", None)

    def test_live_quotes_parse_gbk_payload(self):
        body = 'v_sh600000="1~浦发银行~600000~9.73~9.64~";\nv_hk00700="100~腾讯控股~00700~417.800~";\nv_usAAPL="";\n'

        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def get(self, url):
                return httpx.Response(200, content=body.encode("gbk"), request=httpx.Request("GET", url))

        with patch.object(market.httpx, "Client", FakeClient):
            quotes = market.fetch_live_quotes(["600000.SH", "00700.HK", "AAPL.US", "CNY.CASH"])
        self.assertEqual(quotes["600000.SH"].price, D("9.73"))
        self.assertEqual(quotes["00700.HK"].price, D("417.800"))
        self.assertNotIn("AAPL.US", quotes)

    def test_daily_closes_parse_kline(self):
        payload = {"code": 0, "data": {"sh600000": {"qfqday": [
            ["2026-10-15", "9.650", "9.640", "9.700", "9.530", "685743.000"],
            ["2026-10-16", "9.600", "9.730", "9.790", "9.530", "922942.000"],
            ["2026-10-20", "9.700", "9.800", "9.900", "9.600", "1.000"],
        ]}}}

        def fake_get(url, params=None, headers=None, timeout=None):
            return httpx.Response(200, json=payload, request=httpx.Request("GET", url))

        with patch.object(market.httpx, "get", fake_get):
            closes = market.fetch_daily_closes("600000.SH", date(2026, 10, 15), date(2026, 10, 17))
        self.assertEqual(closes, [(date(2026, 10, 15), D("9.640")), (date(2026, 10, 16), D("9.730"))])


class UsUniverseTests(unittest.TestCase):
    def test_parse_nasdaq_traded_marks_etf_as_fund_and_skips_junk(self):
        import securities_repository as universe

        text = "\n".join([
            "Nasdaq Traded|Symbol|Security Name|Listing Exchange|Market Category|ETF|Round Lot Size|Test Issue|Financial Status|CQS Symbol|NASDAQ Symbol|NextShares",
            "Y|AAPL|Apple Inc. - Common Stock|Q|Q|N|100|N|N||AAPL|N",
            "Y|SPY|State Street SPDR S&P 500 ETF Trust|P| |Y|40|N||SPY|SPY|N",
            "Y|ZTEST|Test Issue|Q|Q|N|100|Y|N||ZTEST|N",
            "Y|BRK.A|Berkshire Hathaway Class A|N| |N|1|N||BRK.A|BRK.A|N",
            "File Creation Time: 1017202620:00||||||||||",
        ])
        records = universe.parse_nasdaq_traded(text)
        by_ticker = {r.ticker_code: r for r in records}
        self.assertEqual(set(by_ticker), {"AAPL.US", "SPY.US"})
        self.assertEqual(by_ticker["AAPL.US"].security_type, "股票")
        self.assertEqual(by_ticker["AAPL.US"].name, "Apple Inc. - Common Stock [NASDAQ]")
        self.assertEqual(by_ticker["SPY.US"].security_type, "基金")
        self.assertEqual(by_ticker["SPY.US"].name, "State Street SPDR S&P 500 ETF Trust [NYSE ARCA]")

    def test_market_label_marks_us_etf(self):
        self.assertEqual(service._market_label("US", "基金"), "美股ETF")
        self.assertEqual(service._market_label("US", "股票"), "美股")
        self.assertEqual(service._market_label("SZ", "基金"), "场内基金")
        self.assertEqual(service._market_label("SZ", "股票"), "深交所")
        self.assertEqual(service._market_label("HK", "基金"), "港交所")


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryRunStore()
        self.scheduler = DailyTaskScheduler(self.store, tz="Asia/Shanghai", enabled=True)
        self.calls: list[tuple[str, date]] = []

    def _task(self, name: str, **kwargs):
        def run(day: date):
            self.calls.append((name, day))
            return {"ok": name}
        return self.scheduler.register(DailyTask(name=name, run=run, at=time(17, 0), **kwargs))

    def _at(self, text: str) -> datetime:
        return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo("Asia/Shanghai"))

    def test_runs_once_after_trigger_time_on_weekdays(self):
        task = self._task("a")
        self.store.mark("a", date(2026, 10, 13), "success")
        self.assertFalse(self.scheduler.is_due(task, self._at("2026-10-14T16:59:00")), "前一交易日已跑过，17:00 前不触发")
        self.assertTrue(self.scheduler.is_due(task, self._at("2026-10-14T17:00:00")))
        self.scheduler.tick(self._at("2026-10-14T17:00:30"))
        self.assertEqual(self.calls, [("a", date(2026, 10, 14))])
        self.scheduler.tick(self._at("2026-10-14T18:00:00"))
        self.assertEqual(len(self.calls), 1, "同一天不会重复执行")
        self.assertTrue(self.scheduler.is_due(task, self._at("2026-10-15T17:00:00")))
        self.store.mark("a", date(2026, 10, 16), "success")
        self.assertFalse(self.scheduler.is_due(task, self._at("2026-10-17T18:00:00")), "周五已跑过，周六不触发")

    def test_late_start_catches_up_same_day(self):
        self._task("a")
        self.scheduler.tick(self._at("2026-10-14T22:30:00"))
        self.assertEqual(self.calls, [("a", date(2026, 10, 14))])

    def test_missed_trading_day_catches_up_on_next_start(self):
        task = self._task("a")
        self.store.mark("a", date(2026, 10, 21), "success")
        # 周五晚上服务没开，周六上午启动：补跑周五，而不是等到下周一 17:00
        self.assertEqual(self.scheduler.due_date(task, self._at("2026-10-24T10:00:00")), date(2026, 10, 23))
        self.scheduler.tick(self._at("2026-10-24T10:00:00"))
        self.assertEqual(self.calls, [("a", date(2026, 10, 23))])
        # 周一 17:00 前不再重复补跑，17:00 后跑当天
        self.scheduler.tick(self._at("2026-10-26T09:00:00"))
        self.assertEqual(len(self.calls), 1)
        self.scheduler.tick(self._at("2026-10-26T17:01:00"))
        self.assertEqual(self.calls[-1], ("a", date(2026, 10, 26)))

    def test_dependency_chain_runs_in_order_within_one_tick(self):
        self._task("fx")
        self._task("closes")
        self._task("nav", depends_on=("fx", "closes"))
        self.scheduler.tick(self._at("2026-10-14T17:00:00"))
        self.assertEqual([c[0] for c in self.calls], ["fx", "closes", "nav"])

    def test_dependency_blocks_when_upstream_failed(self):
        def boom(day: date):
            raise RuntimeError("network down")
        self.scheduler.register(DailyTask(name="fx", run=boom, at=time(17, 0)))
        self._task("nav", depends_on=("fx",))
        results = self.scheduler.tick(self._at("2026-10-14T17:00:00"))
        self.assertEqual(results[0]["status"], "failed")
        self.assertIn("network down", results[0]["detail"])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.store.get("fx", date(2026, 10, 14)).status, "failed")

    def test_failed_task_retries_after_interval_up_to_max_attempts(self):
        attempts = {"n": 0}

        def flaky(day: date):
            attempts["n"] += 1
            raise RuntimeError("flaky")
        task = self.scheduler.register(DailyTask(name="flaky", run=flaky, at=time(17, 0), retry_after=timedelta(minutes=30), max_attempts=2))
        self.scheduler.tick(self._at("2026-10-14T17:00:00"))
        self.assertFalse(self.scheduler.is_due(task, self._at("2026-10-14T17:10:00")))
        record = self.store.get("flaky", date(2026, 10, 14))
        record.finished_at = datetime(2026, 10, 14, 17, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        self.assertTrue(self.scheduler.is_due(task, self._at("2026-10-14T17:31:00")))
        self.scheduler.tick(self._at("2026-10-14T17:31:00"))
        record = self.store.get("flaky", date(2026, 10, 14))
        record.finished_at = datetime(2026, 10, 14, 17, 31, tzinfo=ZoneInfo("Asia/Shanghai"))
        self.assertFalse(self.scheduler.is_due(task, self._at("2026-10-14T19:00:00")), "达到最大尝试次数后不再自动重试")
        self.assertEqual(attempts["n"], 2)

    def test_manual_run_skips_when_done_unless_forced(self):
        self._task("a")
        self.scheduler.run_task("a")
        skipped = self.scheduler.run_task("a", force=False)
        self.assertTrue(skipped.get("skipped"))
        forced = self.scheduler.run_task("a", force=True)
        self.assertEqual(forced["status"], "success")
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.scheduler.describe()[0]["today_status"], "success")
        with self.assertRaises(KeyError):
            self.scheduler.run_task("missing")

    def test_register_rejects_unknown_dependency(self):
        with self.assertRaises(ValueError):
            self._task("nav", depends_on=("fx",))


class RiskMetricsTests(unittest.TestCase):
    def test_volatility_and_sharpe(self):
        from nav_service import risk_metrics

        returns = [D(x) for x in ("0.01", "-0.005", "0.012", "0.0", "-0.01", "0.02", "0.003", "-0.012", "0.008", "-0.004", "0.006", "-0.016")]
        out = risk_metrics(returns, D("0.01648"))
        self.assertEqual(out["observations"], 12)
        mean = sum(float(r) for r in returns) / 12
        std = (sum((float(r) - mean) ** 2 for r in returns) / 11) ** 0.5
        self.assertAlmostEqual(float(out["volatility"]), std * 252 ** 0.5, places=9)
        self.assertAlmostEqual(float(out["sharpe"]), (mean - 0.01648 / 252) / std * 252 ** 0.5, places=9)
        self.assertAlmostEqual(float(out["annualized_return"]), mean * 252, places=9)

    def test_too_few_samples_or_missing_rate(self):
        from nav_service import risk_metrics

        few = risk_metrics([D("0.01")] * 5 + [None, None], D("0.02"))
        self.assertEqual(few["observations"], 5)
        self.assertIsNone(few["volatility"])
        self.assertIsNone(few["sharpe"])
        no_rf = risk_metrics([D("0.01"), D("-0.01")] * 6, None)
        self.assertIsNotNone(no_rf["volatility"])
        self.assertIsNone(no_rf["sharpe"])

    def test_quote_changes_from_tencent_fields(self):
        fields = [""] * 63
        fields[3], fields[4], fields[31], fields[32], fields[62] = "5.16", "5.23", "-0.07", "-1.34", "-27.63"
        long_fields = fields + [""] * 25  # 沪深北约 88 列，[62] 才是年初至今
        prev, change, pct, year_pct = market._quote_changes(long_fields, market="SH")
        self.assertEqual((prev, change, pct, year_pct), (D("5.23"), D("-0.07"), D("-0.0134"), D("-0.2763")))
        # 港股正好 78 列，[62] 是近 5 日涨跌，不能当成年涨跌
        hk = fields + [""] * 15
        self.assertEqual(market._quote_changes(hk, market="HK")[3], None)
        self.assertEqual(market._quote_changes(fields, market="US")[3], None)
        self.assertEqual(market._quote_changes(["5.16"], market="SH"), (None, None, None, None))

    def test_year_start_price_fetches_missing_prior_close(self):
        with patch.object(service.repo, "year_start_closes", return_value={"600519.SH": D("1349")}), \
             patch.object(service.market, "fetch_previous_year_close", return_value=(date(2025, 12, 31), D("599"))) as fetch, \
             patch.object(service.repo, "upsert_close_prices", return_value=1) as saved:
            bases = service._year_start_prices(["600519.SH", "00700.HK"], 2026)
        fetch.assert_called_once_with("00700.HK", 2026)
        saved.assert_called_once_with([("00700.HK", date(2025, 12, 31), D("599"))])
        self.assertEqual(bases["00700.HK"], D("599"))
        self.assertEqual(bases["600519.SH"], D("1349"))

    def test_eastmoney_cgb_10y_parse(self):
        payload = {"result": {"data": [{"SOLAR_DATE": "2026-10-16 00:00:00", "EMM00588704": 1.2547, "EMM00166466": 1.648}]}}

        def fake_get(url, params=None, headers=None, timeout=None):
            return httpx.Response(200, json=payload, request=httpx.Request("GET", url))

        with patch.object(market.httpx, "get", fake_get):
            rf = market._fetch_eastmoney_cgb_10y()
        self.assertEqual(rf.rate, D("0.01648"))
        self.assertEqual(rf.as_of, date(2026, 10, 16))


class NavQuoteStampTests(unittest.TestCase):
    def test_close_when_no_live_holding(self):
        source, stamp = service._nav_quote_stamp({
            "holdings": [
                {"price_source": "cache_today", "price_as_of": None},
                {"price_source": "cash", "price_as_of": None},
            ],
        })
        self.assertEqual(source, "close")
        self.assertIsNone(stamp)

    def test_live_uses_latest_quote_time(self):
        earlier = datetime(2026, 10, 23, 10, 15, tzinfo=ZoneInfo("Asia/Shanghai"))
        later = datetime(2026, 10, 23, 14, 32, tzinfo=ZoneInfo("Asia/Shanghai"))
        source, stamp = service._nav_quote_stamp({
            "holdings": [
                {"price_source": "live", "price_as_of": earlier},
                {"price_source": "cache_today", "price_as_of": None},
                {"price_source": "live", "price_as_of": later},
            ],
        })
        self.assertEqual(source, "live")
        self.assertEqual(stamp, later)


class YearToDateTests(unittest.TestCase):
    @staticmethod
    def _row(day: str, nav: str, value: str, flow: str = "0"):
        return {"nav_date": date.fromisoformat(day), "nav": D(nav), "total_value_cny": D(value), "net_flow_cny": D(flow)}

    def test_uses_last_point_of_previous_year_as_baseline(self):
        series = [
            self._row("2025-06-02", "1.000000", "100000", "100000"),
            self._row("2025-12-30", "1.200000", "120000"),
            self._row("2025-12-31", "1.250000", "125000"),
            self._row("2026-03-10", "1.300000", "180000", "50000"),   # 今年新增 5 万
            self._row("2026-07-01", "1.280000", "157000", "-20000"),  # 今年取出 2 万
            self._row("2026-10-16", "1.375000", "168000"),
        ]
        ytd = service._year_to_date(series, D("1.375"), D("170000"), today=date(2026, 10, 17))
        self.assertEqual(ytd["year"], 2026)
        self.assertEqual(ytd["start_date"], date(2025, 12, 31))
        self.assertEqual(ytd["start_nav"], D("1.25"))
        self.assertEqual(ytd["start_value_cny"], D("125000"))
        self.assertEqual(ytd["growth_rate"], D("1.375") / D("1.25") - 1)  # +10%
        self.assertEqual(ytd["inflow_cny"], D("50000"))
        self.assertEqual(ytd["outflow_cny"], D("20000"))
        # 170000 − 125000 − 50000 + 20000
        self.assertEqual(ytd["profit_cny"], D("15000"))
        self.assertFalse(ytd["since_inception"])

    def test_portfolio_started_this_year_uses_inception(self):
        series = [
            self._row("2026-10-17", "1.000000", "3348313.75", "3507314.90"),
        ]
        ytd = service._year_to_date(series, D("1.0"), D("3400000"), today=date(2026, 10, 17))
        self.assertTrue(ytd["since_inception"])
        self.assertEqual(ytd["start_nav"], D("1"))
        self.assertEqual(ytd["start_value_cny"], D("0"))
        self.assertEqual(ytd["start_date"], date(2026, 10, 17))
        self.assertEqual(ytd["inflow_cny"], D("3507314.90"))
        self.assertEqual(ytd["profit_cny"], D("3400000") - D("3507314.90"))

    def test_empty_series(self):
        ytd = service._year_to_date([], None, D("0"), today=date(2026, 10, 17))
        self.assertIsNone(ytd["start_nav"])
        self.assertIsNone(ytd["profit_cny"])
        self.assertFalse(ytd["since_inception"])


class StatsPayloadTests(unittest.TestCase):
    def test_series_carries_daily_net_invested_for_market_value_chart(self):
        def row(day, nav, value, flow, cum_in, cum_out):
            return {
                "nav_date": date.fromisoformat(day), "nav": D(nav), "daily_return": None,
                "total_value_cny": D(value), "net_flow_cny": D(flow), "units": D(value),
                "cum_invested_cny": D(cum_in), "cum_withdrawn_cny": D(cum_out), "xirr": None,
                "computed_at": datetime(2026, 10, 20, tzinfo=TZ),
            }
        series = [
            row("2026-10-16", "1.000000", "100000", "100000", "100000", "0"),
            row("2026-10-19", "1.020000", "132000", "30000", "130000", "0"),
            row("2026-10-20", "1.010000", "111000", "-20000", "130000", "20000"),
        ]
        with patch.object(service.market, "get_risk_free_rate", return_value=None):
            payload = service._stats_payload({"id": 1, "name": "测试"}, series, D("111000"))
        self.assertEqual([D(p["net_invested_cny"]) for p in payload["series"]], [D("100000"), D("130000"), D("110000")])
        self.assertEqual(D(payload["series"][-1]["total_value_cny"]), D("111000"))


class ServiceValidationTests(unittest.TestCase):
    def test_merge_holdings_sums_shares_and_weights_cost(self):
        opened = datetime(2026, 10, 1, tzinfo=TZ)
        by_portfolio = {
            1: [
                {"id": 11, "ticker_code": "00700.HK", "name": "腾讯", "currency": "HKD", "market_code": "HK", "shares": D("100"),
                 "avg_cost": D("400"), "status": "open", "opened_at": opened, "target_allocation_pct": D("30")},
                {"id": 12, "ticker_code": "CNY.CASH", "name": "现金", "currency": "CNY", "market_code": "CASH", "shares": D("1000"),
                 "avg_cost": D("1"), "status": "open", "opened_at": opened, "target_allocation_pct": None},
            ],
            2: [
                {"id": 21, "ticker_code": "00700.HK", "name": "腾讯", "currency": "HKD", "market_code": "HK", "shares": D("300"),
                 "avg_cost": D("440"), "status": "open", "opened_at": opened - timedelta(days=3), "target_allocation_pct": None},
            ],
        }
        with patch.object(service.repo, "list_holdings", side_effect=lambda pid, status="open": by_portfolio[pid]):
            merged = {h["ticker_code"]: h for h in service._merge_holdings([{"id": 1, "name": "甲"}, {"id": 2, "name": "乙"}])}
        tencent = merged["00700.HK"]
        self.assertEqual(tencent["shares"], D("400"))
        self.assertEqual(tencent["avg_cost"], D("430"))  # (100×400 + 300×440) / 400
        self.assertEqual(tencent["portfolios"], ["甲", "乙"])
        self.assertEqual(tencent["opened_at"], opened - timedelta(days=3))
        self.assertIsNone(tencent["id"])
        self.assertIsNone(tencent["target_allocation_pct"])
        self.assertEqual(merged["CNY.CASH"]["portfolios"], ["甲"])

    def test_dividend_note_groups_by_source_and_year(self):
        from datetime import timezone as tz

        def tx(day: str, amount: str, note: str, currency: str = "CNY"):
            return {"action": "dividend", "amount": D(amount), "currency": currency,
                    "occurred_at": datetime.fromisoformat(day).replace(tzinfo=tz.utc), "note": note}

        rows = [
            tx("2026-06-01", "1200", "分红：贵州茅台（600519.SH）；2025 年度"),
            tx("2025-06-01", "800", "分红：贵州茅台（600519.SH）"),
            tx("2026-09-01", "1000", "分红：腾讯控股（00700.HK）", currency="HKD"),
            {"action": "deposit", "amount": D("5000"), "currency": "CNY",
             "occurred_at": datetime(2026, 1, 1, tzinfo=tz.utc), "note": None},
        ]

        class Fx:
            def rate_to_cny(self, currency: str) -> D:
                return D("0.9") if currency == "HKD" else D("1")

        summary = service.dividend_summary(rows, year=2026, fx=Fx())
        self.assertEqual(summary["year_cny"], D("1200") + D("900"))
        self.assertEqual(summary["total_cny"], D("2000") + D("900"))
        by_ticker = {i["ticker_code"]: i for i in summary["items"]}
        self.assertEqual(by_ticker["600519.SH"]["count"], 2)
        self.assertEqual(by_ticker["600519.SH"]["year_cny"], D("1200"))
        self.assertEqual(by_ticker["00700.HK"]["year_cny"], D("900"))

    def test_resolve_cash_and_unknown_market(self):
        cash = service.resolve_security("hkd.cash")
        self.assertEqual(cash["ticker_code"], "HKD.CASH")
        self.assertEqual(cash["currency"], "HKD")
        with self.assertRaises(service.PortfolioError):
            service.resolve_security("JPY.CASH")
        with self.assertRaises(service.PortfolioError):
            service.resolve_security("600000.XX")

    def test_resolve_security_requires_known_a_share(self):
        with patch("security_search_repository.fetch_by_tickers", return_value=[]):
            with self.assertRaises(service.PortfolioError):
                service.resolve_security("600000.SH")
        with patch("security_search_repository.fetch_by_tickers", return_value=[{"ticker_code": "600000.SH", "name": "浦发银行"}]):
            found = service.resolve_security("600000")
        self.assertEqual(found, {"ticker_code": "600000.SH", "name": "浦发银行", "market_code": "SH", "currency": "CNY"})
        us = service.resolve_security("AAPL.US")
        self.assertEqual(us["currency"], "USD")

    def test_decimal_and_time_validation(self):
        with self.assertRaises(service.PortfolioError):
            service._decimal("abc", "价格")
        with self.assertRaises(service.PortfolioError):
            service._decimal("-1", "价格")
        self.assertEqual(service._decimal("0", "目标", positive=False), D("0"))
        when = service._when("2026-10-01")
        self.assertEqual(when.tzinfo.key, "Asia/Shanghai")
        with self.assertRaises(service.PortfolioError):
            service._when("2999-01-01")
        self.assertEqual(service._json({"a": D("1.50"), "d": date(2026, 1, 1)}), {"a": "1.50", "d": "2026-01-01"})

    def test_fx_cross_rate_via_cny(self):
        fx = market.FxRates(usd_cny=D("7.20"), hkd_cny=D("0.90"), fetched_at=datetime.now())
        with patch.object(market, "get_fx_rates", return_value=fx):
            self.assertEqual(service._fx_cross_rate("HKD", "HKD"), D("1"))
            self.assertEqual(service._fx_cross_rate("HKD", "CNY"), D("0.900000"))
            # 1 USD = 7.2 CNY, 1 HKD = 0.9 CNY → 1 USD = 8 HKD
            self.assertEqual(service._fx_cross_rate("USD", "HKD"), D("8.000000"))

    def test_settle_cash_same_currency_keeps_cash_out(self):
        cash = {"id": 9, "ticker_code": "HKD.CASH", "shares": D("50000")}
        updates: list[tuple] = []
        txs: list[dict] = []
        with patch.object(service.repo, "find_open_holding", return_value=cash), \
             patch.object(service.repo, "update_holding", side_effect=lambda *a, **k: updates.append((a, k))), \
             patch.object(service.repo, "insert_transaction", side_effect=lambda _pid, fields: txs.append(fields)):
            service._settle_cash(1, "HKD", D("40000"), direction="out", when=datetime.now(TZ), note=None)
        self.assertEqual(updates[0][1]["shares"], D("10000"))
        self.assertEqual(txs[0]["action"], "cash_out")
        self.assertEqual(txs[0]["currency"], "HKD")
        self.assertEqual(txs[0]["amount"], D("40000"))

    def test_settle_cash_cross_currency_writes_fx_out(self):
        cash = {"id": 3, "ticker_code": "CNY.CASH", "shares": D("100000")}
        fx = market.FxRates(usd_cny=D("7.20"), hkd_cny=D("0.90"), fetched_at=datetime.now())
        updates: list[tuple] = []
        txs: list[dict] = []
        with patch.object(market, "get_fx_rates", return_value=fx), \
             patch.object(service.repo, "find_open_holding", return_value=cash), \
             patch.object(service.repo, "update_holding", side_effect=lambda *a, **k: updates.append((a, k))), \
             patch.object(service.repo, "insert_transaction", side_effect=lambda _pid, fields: txs.append(fields)):
            service._settle_cash(
                1, "HKD", D("40000"), direction="out", when=datetime.now(TZ), note="自测",
                settle_currency="CNY", purpose="买入 00700.HK",
            )
        # 40000 HKD * 0.9 = 36000 CNY
        self.assertEqual(updates[0][1]["shares"], D("64000"))
        self.assertEqual(txs[0]["action"], "fx_out")
        self.assertEqual(txs[0]["currency"], "CNY")
        self.assertEqual(txs[0]["amount"], D("36000.000000"))
        self.assertEqual(txs[0]["price"], D("0.900000"))
        self.assertIn("换汇：40000.00 HKD → 36000.00 CNY", txs[0]["note"])
        self.assertIn("买入 00700.HK", txs[0]["note"])
        self.assertIn("自测", txs[0]["note"])

    def test_nav_reconstructs_fx_cash_moves(self):
        rows = [
            tx("2026-01-01", "CNY.CASH", "deposit", "100000", flow="100000", id=1),
            tx("2026-01-02", "CNY.CASH", "fx_out", "36000", price="0.9", id=2),
            tx("2026-01-02", "00700.HK", "buy", "100", price="400", currency="HKD", id=3),
        ]
        pricing = PricingContext(
            closes={"00700.HK": DatedSeries([(date(2026, 1, 2), D("400"))])},
            fx={"HKD": DatedSeries([(date(2026, 1, 1), D("0.9"))])},
            fallback_fx={"HKD": D("0.9")},
        )
        points = compute_nav_series(rows, pricing, end=date(2026, 1, 2))
        # 现金 64000 + 港股 40000*0.9 = 100000，无外部流出
        self.assertEqual(points[-1].total_value_cny, D("100000.0000"))
        self.assertEqual(points[-1].net_flow_cny, D("0.0000"))


class BasketTests(unittest.TestCase):
    def _open(self, body, kind="paper"):
        from contextlib import contextmanager

        @contextmanager
        def atomic(_portfolio_id):
            yield

        fx = market.FxRates(usd_cny=D("7.2"), hkd_cny=D("0.92"), fetched_at=datetime.now(timezone.utc))

        def resolve(ticker, name=None):
            text = str(ticker)
            if text.startswith("00700"):
                return {"ticker_code": "00700.HK", "name": name or "腾讯", "market_code": "HK", "currency": "HKD"}
            code = text.split(".", 1)[0]
            market_code = "HK" if text.endswith(".HK") else "SZ" if text.endswith(".SZ") else "SH"
            return {"ticker_code": f"{code}.{market_code}", "name": name or code, "market_code": market_code, "currency": "HKD" if market_code == "HK" else "CNY"}

        with patch.object(service, "_portfolio", return_value={"id": 3, "kind": kind}), \
             patch.object(service, "resolve_security", side_effect=resolve), \
             patch.object(market, "get_fx_rates", return_value=fx), \
             patch.object(service, "_buy", return_value={"id": 1}) as bought, \
             patch.object(service, "_refresh_nav_quietly") as refreshed, \
             patch.object(service.repo, "atomic_product", atomic):
            result = service.open_basket("u1", 3, body)
        return result, bought, refreshed

    def test_ratio_lines_buy_at_computed_shares_and_record_each(self):
        result, bought, refreshed = self._open({
            "total": "10000",
            "lines": [
                {"ticker_code": "600519.SH", "price": "100", "ratio": "0.4", "basis": "ratio"},
                {"ticker_code": "00700.HK", "price": "400", "ratio": "0.6", "basis": "ratio"},
            ],
        })
        self.assertEqual(result, {"ok": True, "count": 2, "cash_cny": "0.00"})
        first, second = (call.args[2] for call in bought.call_args_list)
        self.assertEqual(first["shares"], "40.0000")
        self.assertEqual(first["note"], "组合建仓")
        self.assertEqual(first["target_allocation_pct"], "40.00")
        # 10000 * 0.6 / 0.92 / 400
        self.assertEqual(second["shares"], "16.3043")
        self.assertEqual(second["ticker_code"], "00700.HK")
        refreshed.assert_called_once_with(3)

    def test_share_lines_imply_ratios_and_keep_the_entered_quantity(self):
        result, bought, _refreshed = self._open({
            "total": "1000",
            "lines": [
                {"ticker_code": "600519.SH", "price": "10", "shares": "40", "basis": "shares"},
                {"ticker_code": "000858.SZ", "price": "20", "shares": "30", "basis": "shares"},
            ],
        })
        self.assertEqual(result["count"], 2)
        bodies = [call.args[2] for call in bought.call_args_list]
        self.assertEqual([item["shares"] for item in bodies], ["40", "30"])
        self.assertEqual([item["note"] for item in bodies], ["组合建仓", "组合建仓"])

    def test_ratio_gap_is_parked_in_cash_either_sign(self):
        with patch.object(service, "_record_basket_cash") as cash:
            short, _bought, _refreshed = self._open({
                "total": "1000",
                "lines": [
                    {"ticker_code": "600519.SH", "price": "10", "ratio": "0.4"},
                    {"ticker_code": "00700.HK", "price": "400", "ratio": "0.4"},
                ],
            })
            self.assertEqual(short["cash_cny"], "200.00")
            over, _bought, _refreshed = self._open({
                "total": "1000",
                "lines": [{"ticker_code": "600519.SH", "price": "10", "ratio": "1.2"}],
            })
            self.assertEqual(over["cash_cny"], "-200.00")
        self.assertEqual([call.args[1] for call in cash.call_args_list], [D("200.00"), D("-200.00")])

    def test_rejects_real_portfolios(self):
        with self.assertRaises(service.PortfolioError) as kind_error:
            self._open({
                "total": "1000",
                "lines": [{"ticker_code": "600519.SH", "price": "10", "ratio": "1"}],
            }, kind="holding")
        self.assertIn("模拟仓", str(kind_error.exception))


class EndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from starlette.applications import Starlette

        self.app = Starlette()
        portfolio_endpoint._scheduler = DailyTaskScheduler(MemoryRunStore(), enabled=False)
        portfolio_endpoint.register_routes(self.app, {"Access-Control-Allow-Origin": "*"})

    async def _client(self):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")

    async def test_requires_user_header(self):
        async with await self._client() as client:
            response = await client.get("/api/portfolio/portfolios")
        self.assertEqual(response.status_code, 401)
        self.assertIn("登录", response.json()["error"])

    async def test_list_and_create_delegate_to_service_with_owner(self):
        with patch.object(service, "list_portfolios", return_value=[{"id": 1, "name": "A"}]) as listed, \
             patch.object(service, "create_portfolio", return_value={"id": 2, "name": "B"}) as created:
            async with await self._client() as client:
                response = await client.get("/api/portfolio/portfolios", headers={"Authorization": f"Bearer {account_jwt.issue('u1', 'u1@example.com')}"})
                self.assertEqual(response.json(), {"kind": "holding", "portfolios": [{"id": 1, "name": "A"}]})
                response = await client.post("/api/portfolio/portfolios", headers={"Authorization": f"Bearer {account_jwt.issue('u1', 'u1@example.com')}"}, json={"name": "B", "kind": "paper"})
                self.assertEqual(response.json()["id"], 2)
        listed.assert_called_once_with("u1", "holding")
        created.assert_called_once_with("u1", "B", "paper")

    async def test_service_errors_map_to_status(self):
        with patch.object(service, "rename_portfolio", side_effect=service.PortfolioError("组合不存在。", 404)):
            async with await self._client() as client:
                response = await client.put("/api/portfolio/portfolios/9", headers={"Authorization": f"Bearer {account_jwt.issue('u1', 'u1@example.com')}"}, json={"name": "x"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"error": "组合不存在。"})
        async with await self._client() as client:
            response = await client.get("/api/portfolio/portfolios/abc/holdings", headers={"Authorization": f"Bearer {account_jwt.issue('u1', 'u1@example.com')}"})
        self.assertEqual(response.status_code, 400)

    async def test_overview_routes_aggregate_for_owner(self):
        with patch.object(service, "all_holdings_overview", return_value={"portfolio": {"id": 0, "aggregate": True}}) as holdings, \
             patch.object(service, "all_stats", return_value={"nav": {}}) as stats:
            async with await self._client() as client:
                response = await client.get("/api/portfolio/overview/holdings?refresh=0", headers={"Authorization": f"Bearer {account_jwt.issue('u1', 'u1@example.com')}"})
                self.assertEqual(response.json()["portfolio"]["aggregate"], True)
                response = await client.get("/api/portfolio/overview/stats", headers={"Authorization": f"Bearer {account_jwt.issue('u1', 'u1@example.com')}"})
                self.assertEqual(response.status_code, 200)
        holdings.assert_called_once_with("u1", refresh_live=False)
        stats.assert_called_once_with("u1")

    async def test_scheduler_routes(self):
        portfolio_endpoint._scheduler.register(DailyTask(name="demo", run=lambda day: {"day": day.isoformat()}))
        async with await self._client() as client:
            listed = await client.get("/api/scheduler/tasks")
            self.assertEqual(listed.json()["tasks"][0]["name"], "demo")
            ran = await client.post("/api/scheduler/tasks/demo/run")
            self.assertEqual(ran.json()["status"], "success")
            missing = await client.post("/api/scheduler/tasks/nope/run")
        self.assertEqual(missing.status_code, 404)

    async def test_basket_and_quotes_delegate(self):
        quote = market.LiveQuote(ticker_code="600519.SH", price=D("1500"), fetched_at=datetime.now(timezone.utc))
        with patch.object(service, "open_basket", return_value={"ok": True, "count": 1}) as opened, \
             patch.object(market, "fetch_live_quotes", return_value={"600519.SH": quote}):
            async with await self._client() as client:
                response = await client.post(
                    "/api/portfolio/portfolios/3/basket",
                    headers={"Authorization": f"Bearer {account_jwt.issue('u1', 'u1@example.com')}"},
                    json={"total": "1000", "lines": []},
                )
                self.assertEqual(response.json(), {"ok": True, "count": 1})
                quotes = await client.get(
                    "/api/portfolio/quotes?tickers=600519.SH,CNY.CASH",
                    headers={"Authorization": f"Bearer {account_jwt.issue('u1', 'u1@example.com')}"},
                )
        opened.assert_called_once()
        self.assertEqual(opened.call_args.args[0], "u1")
        self.assertEqual(quotes.json()["quotes"], [{"ticker_code": "600519.SH", "currency": "CNY", "price": "1500"}])

    async def test_backtest_routes_delegate(self):
        with patch.object(backtests, "list_backtests", return_value={"backtests": []}) as listed, \
             patch.object(backtests, "create_backtest", return_value={"backtest": {"id": 4}}) as created, \
             patch.object(backtests, "run_backtest", return_value={"backtest": {"id": 4}}) as ran, \
             patch.object(backtests, "delete_saved", return_value={"ok": True}) as removed:
            async with await self._client() as client:
                headers = {"Authorization": f"Bearer {account_jwt.issue('u1', 'u1@example.com')}"}
                listed_response = await client.get("/api/portfolio/portfolios/3/backtests", headers=headers)
                created_response = await client.post("/api/portfolio/portfolios/3/backtests", headers=headers, json={"mode": "months", "months": 6})
                ran_response = await client.get("/api/portfolio/portfolios/3/backtests/4", headers=headers)
                removed_response = await client.delete("/api/portfolio/portfolios/3/backtests/4", headers=headers)
        self.assertEqual(listed_response.json(), {"backtests": []})
        self.assertEqual(created_response.json()["backtest"]["id"], 4)
        self.assertEqual(ran_response.json()["backtest"]["id"], 4)
        self.assertEqual(removed_response.json(), {"ok": True})
        self.assertEqual(listed.call_args.args, ("u1", 3))
        self.assertEqual(created.call_args.args[0], "u1")
        self.assertEqual(ran.call_args.args, ("u1", 3, 4))
        self.assertEqual(removed.call_args.args, ("u1", 3, 4))


class BacktestTests(unittest.TestCase):
    def test_windows(self):
        today = date(2026, 11, 23)
        start, end, label = backtests.resolve_window({"mode": "months", "months": 12}, today)
        self.assertEqual((start, end, label), (date(2025, 11, 23), today, "近12个月"))
        start, end, label = backtests.resolve_window({"mode": "years", "years": 3}, today)
        self.assertEqual((start, end, label), (date(2023, 11, 23), today, "近3年"))
        start, end, label = backtests.resolve_window({"mode": "calendar", "start_year": 2020, "end_year": 2024}, today)
        self.assertEqual((start, end, label), (date(2020, 1, 1), date(2024, 12, 31), "2020–2024年"))
        start, end, label = backtests.resolve_window({"mode": "calendar", "start_year": 2026, "end_year": 2026}, today)
        self.assertEqual((start, end, label), (date(2026, 1, 1), today, "2026年"))
        self.assertEqual(backtests.default_name("稳健", "近3年"), "稳健 近3年")
        self.assertEqual(backtests.default_name("稳健", "近3年", "月度"), "稳健 近3年 月度再平衡")
        with self.assertRaises(backtests.BacktestError):
            backtests.resolve_window({"mode": "calendar", "start_year": 2024, "end_year": 2020}, today)

    def test_close_history_is_stitched_without_storage(self):
        def fake(ticker, start, end, timeout=15.0):
            if start <= date(2020, 6, 1) <= end:
                return [(date(2020, 6, 1), D("10"))]
            if start <= date(2021, 8, 2) <= end:
                return [(date(2021, 8, 2), D("12"))]
            return []

        with patch.object(market, "fetch_daily_closes", side_effect=fake) as fetch:
            rows = market.fetch_close_history("510300.SH", date(2020, 1, 1), date(2021, 12, 31))
        self.assertGreaterEqual(fetch.call_count, 2)
        self.assertEqual(rows, [(date(2020, 6, 1), D("10")), (date(2021, 8, 2), D("12"))])

    def test_kline_uses_the_next_source_when_tencent_blocks_the_first(self):
        calls: list[str] = []

        def fake_get(url, params=None, headers=None, timeout=15.0):
            calls.append(url)
            request = httpx.Request("GET", url)
            if url == market._TENCENT_KLINE_URLS[0]:
                return httpx.Response(501, text="waf", request=request)
            return httpx.Response(200, json={"code": 0, "data": {"sh511520": {"qfqday": [["2026-11-20", "1", "118.145", "1", "1", "1"]]}}}, request=request)

        with patch.object(market.httpx, "get", side_effect=fake_get):
            rows = market.fetch_daily_closes("511520.SH", date(2026, 11, 1), date(2026, 11, 23))
        self.assertEqual(calls[0], market._TENCENT_KLINE_URLS[0])
        self.assertEqual(calls[1], market._TENCENT_KLINE_URLS[1])
        self.assertEqual(rows, [(date(2026, 11, 20), D("118.145"))])

    def test_constant_weight_compounds_cash_as_zero(self):
        legs = [
            {"ticker_code": "600519.SH", "name": "茅台", "market_code": "SH", "weight": D("0.5")},
            {"ticker_code": "510300.SH", "name": "沪深300ETF", "market_code": "SH", "weight": D("0.3")},
        ]
        histories = {
            "600519.SH": [(date(2026, 11, 20), D("10")), (date(2026, 11, 21), D("11"))],
            "510300.SH": [(date(2026, 11, 20), D("4")), (date(2026, 11, 21), D("4"))],
        }
        points, actual, count = backtests.build_series(legs, D("0.2"), histories, D("1000"), date(2026, 11, 1), date(2026, 11, 23))
        self.assertEqual(count, 0)
        self.assertEqual(actual, date(2026, 11, 20))
        self.assertEqual(points[0]["nav"], D("1"))
        self.assertEqual(points[1]["daily_return"], D("0.05"))
        self.assertEqual(points[1]["nav"], D("1.05"))
        self.assertEqual(points[1]["total_value_cny"], D("1050"))

    def test_create_uses_current_weights_and_rejects_real_portfolios(self):
        overview = {"holdings": [
            {"ticker_code": "600519.SH", "name": "茅台", "market_code": "SH", "shares": "10", "market_value_cny": "800", "target_allocation_pct": "80"},
            {"ticker_code": "CNY.CASH", "name": "现金", "market_code": "CASH", "shares": "200", "market_value_cny": "200"},
            {"ticker_code": "X.FUND", "name": "手工基金", "market_code": "FUND", "shares": "1", "market_value_cny": "50"},
        ]}
        history = [(date(2026, 11, 20), D("10")), (date(2026, 11, 21), D("11"))]
        paper = {"id": 8, "owner_id": "u", "name": "模拟一号", "kind": "paper"}

        class Day(date):
            @classmethod
            def today(cls):
                return date(2026, 11, 23)

        with patch.object(backtests, "date", Day), \
             patch.object(portfolio_repo, "get_portfolio", return_value=paper), \
             patch.object(service, "holdings_overview", return_value=overview), \
             patch.object(backtests.market, "fetch_close_history", return_value=history), \
             patch.object(portfolio_repo, "insert_backtest", return_value={"id": 4, "portfolio_id": 8, "name": "模拟一号 近1个月", "mode": "months", "months": 1, "years": None, "start_year": None, "end_year": None, "created_at": datetime(2026, 11, 23, 6, 0, tzinfo=timezone.utc)}) as inserted:
            result = backtests.create_backtest("u", 8, {"mode": "months", "months": 1})
        self.assertEqual(inserted.call_args.args[1]["name"], "模拟一号 近1个月")
        self.assertEqual(result["summary"]["period_return"], "0.080000")
        self.assertEqual(result["summary"]["initial_value_cny"], "1000.00")
        self.assertEqual(result["weights"][0]["weight"], "0.800000")
        self.assertEqual(result["weights"][1]["kind"], "cash")
        self.assertIn("手工基金", result["notes"][0])
        self.assertEqual(result["backtest"]["created_at"], "2026-11-23T06:00:00+00:00")
        json.dumps(result)
        stored = json.loads(inserted.call_args.args[1]["result"])
        self.assertEqual(stored["summary"]["period_return"], "0.080000")
        self.assertEqual(stored["series"][1]["nav"], "1.08")
        self.assertNotIn("backtest", stored)
        with patch.object(portfolio_repo, "get_portfolio", return_value={**paper, "kind": "holding"}):
            with self.assertRaises(backtests.BacktestError) as error:
                backtests.create_backtest("u", 8, {"mode": "years", "years": 1})
        self.assertIn("模拟仓", str(error.exception))

    def test_lot_rounds_half_up_and_monthly_rebalance_changes_shares(self):
        self.assertEqual(backtests.round_to_lot(D("150"), 100), D("200"))
        self.assertEqual(backtests.round_to_lot(D("140"), 100), D("100"))
        self.assertEqual(backtests.round_to_lot(D("50"), 100), D("100"))
        self.assertEqual(backtests.round_to_lot(D("49"), 100), D("0"))
        self.assertEqual(backtests.round_to_lot(D("-250"), 100), D("-300"))
        legs = [{"ticker_code": "600519.SH", "name": "茅台", "market_code": "SH", "weight": D("0.5")}]
        histories = {"600519.SH": [
            (date(2026, 1, 30), D("10")),
            (date(2026, 2, 2), D("20")),
            (date(2026, 2, 3), D("22")),
        ]}
        held, _, held_count = backtests.build_series(
            legs, D("0.5"), histories, D("20000"), date(2026, 1, 1), date(2026, 2, 3),
        )
        tuned, _, tuned_count = backtests.build_series(
            legs, D("0.5"), histories, D("20000"), date(2026, 1, 1), date(2026, 2, 3),
            rebalance="month", lot_size=100,
        )
        self.assertEqual(held_count, 0)
        self.assertEqual(held[-1]["total_value_cny"], D("32000"))
        self.assertEqual(tuned_count, 1)
        self.assertEqual(tuned[-1]["total_value_cny"], D("31400"))

    def test_rebalance_requires_lot_size(self):
        with self.assertRaises(backtests.BacktestError):
            backtests.parse_rebalance({"rebalance": "month"})
        self.assertEqual(backtests.parse_rebalance({}), (None, None))
        self.assertEqual(backtests.parse_rebalance({"rebalance": "quarter", "lot_size": 100}), ("quarter", 100))

    def test_saved_result_is_read_without_fetching_quotes(self):
        paper = {"id": 8, "owner_id": "u", "name": "模拟一号", "kind": "paper"}
        payload = {
            "period_label": "近1个月", "window": {"start": "2026-10-23", "end": "2026-11-23", "actual_start": "2026-11-20"},
            "source": "腾讯行情 · 前复权日K", "weights": [], "summary": {"period_return": "0.080000"},
            "series": [{"date": "2026-11-20", "nav": "1"}], "notes": ["曲线、统计和说明已保存。再次打开直接读取，不再重新计算。"],
        }
        row = {
            "id": 4, "portfolio_id": 8, "name": "模拟一号 近1个月", "mode": "months", "months": 1,
            "years": None, "start_year": None, "end_year": None, "rebalance": None, "lot_size": None,
            "created_at": datetime(2026, 11, 23, 6, 0, tzinfo=timezone.utc), "result": json.dumps(payload, ensure_ascii=False),
        }
        with patch.object(portfolio_repo, "get_portfolio", return_value=paper), \
             patch.object(portfolio_repo, "get_backtest", return_value=row), \
             patch.object(service, "holdings_overview", side_effect=AssertionError("不应重算")) as overview, \
             patch.object(backtests.market, "fetch_close_history", side_effect=AssertionError("不应拉行情")) as fetch:
            result = backtests.run_backtest("u", 8, 4)
        overview.assert_not_called()
        fetch.assert_not_called()
        self.assertEqual(result["summary"]["period_return"], "0.080000")
        self.assertEqual(result["backtest"]["id"], 4)
        self.assertEqual(result["series"][0]["nav"], "1")
        json.dumps(result)

    def test_missing_result_is_computed_once_then_saved(self):
        overview = {"holdings": [
            {"ticker_code": "600519.SH", "name": "茅台", "market_code": "SH", "shares": "10", "market_value_cny": "800", "target_allocation_pct": "80"},
            {"ticker_code": "CNY.CASH", "name": "现金", "market_code": "CASH", "shares": "200", "market_value_cny": "200"},
        ]}
        history = [(date(2026, 11, 20), D("10")), (date(2026, 11, 21), D("11"))]
        paper = {"id": 8, "owner_id": "u", "name": "模拟一号", "kind": "paper"}
        row = {
            "id": 4, "portfolio_id": 8, "name": "模拟一号 近1个月", "mode": "months", "months": 1,
            "years": None, "start_year": None, "end_year": None, "rebalance": None, "lot_size": None,
            "created_at": "2026-11-23", "result": None,
        }

        class Day(date):
            @classmethod
            def today(cls):
                return date(2026, 11, 23)

        with patch.object(backtests, "date", Day), \
             patch.object(portfolio_repo, "get_portfolio", return_value=paper), \
             patch.object(portfolio_repo, "get_backtest", return_value=row), \
             patch.object(service, "holdings_overview", return_value=overview), \
             patch.object(backtests.market, "fetch_close_history", return_value=history) as fetch, \
             patch.object(portfolio_repo, "save_backtest_result") as saved:
            result = backtests.run_backtest("u", 8, 4)
        fetch.assert_called()
        stored = json.loads(saved.call_args.args[2])
        self.assertEqual(stored["summary"]["period_return"], "0.080000")
        self.assertEqual(result["summary"]["period_return"], "0.080000")
        self.assertEqual(saved.call_args.args[0], 8)
        self.assertEqual(saved.call_args.args[1], 4)


if __name__ == "__main__":
    unittest.main()

"""抓取美股三大报表，写入 financial_statements（与 A 股、港股同一张表）。

数据源是东方财富 datacenter 的美股 F10 报表，结构和港股一样是「一科目一行」的长表，
科目带标准编码（STD_ITEM_CODE），金额为列报币种的元，币种随行返回（中概股多为 CNY）。
利润表和现金流量表同时给出累计值和单季值，这里只取累计口径，与 A 股、港股保持一致。

用法（在 mcp-server 目录下）：
  ../.venv/bin/python financial-data-service/repository/us_statement_repository.py --ticker AAPL
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import eastmoney_repository as em  # noqa: E402

MARKET_US = "US"
US_FILTER_FIELD = "SECURITY_CODE"
US_REPORTS: dict[str, str] = {
    "资产负债表": "RPT_USF10_FN_BALANCE",
    "利润表": "RPT_USF10_FN_INCOME",
    "现金流量表": "RPT_USSK_FN_CASHFLOW",
}
# 001 年报、002 中报（累计）、003 一季报、004 三季报（累计）；006 / 007 / 008 是单季值，不入库。
US_DATE_TYPE_TO_PERIOD = em.DATE_TYPE_TO_PERIOD
# 请求时就把单季值过滤掉，利润表和现金流量表的页数能少一半。
US_PERIOD_FILTER = "(DATE_TYPE_CODE in ({}))".format(",".join(f'"{code}"' for code in US_DATE_TYPE_TO_PERIOD))


def normalize_us_ticker(code: str) -> tuple[str, str]:
    """返回 (ticker_code, 东方财富的证券代码)。库内写成 AAPL.US，查询用 AAPL；BRK.B 查询用 BRK_B。"""
    text = code.strip().upper()
    if not text:
        raise ValueError("美股代码为空")
    symbol = text[:-3] if text.endswith(".US") else text
    if not symbol:
        raise ValueError(f"无法识别的美股代码：{code}")
    return f"{symbol}.US", symbol.replace(".", "_")


def fiscal_year_of(row: dict) -> int | None:
    """优先用东方财富标注的财年（REPORT 形如 2026/FY），避免财年不在自然年结束时错年。"""
    label = str(row.get("REPORT") or "").split("/", 1)[0].strip()
    if label.isdigit() and len(label) == 4:
        return int(label)
    report_dt = em.parse_report_date(row.get("REPORT_DATE"))
    return report_dt.year if report_dt else None


def us_row_to_record(row: dict, *, ticker_code: str, item_category: str) -> em.FinancialStatementRecord | None:
    name = str(row.get("ITEM_NAME") or "").strip()
    period = US_DATE_TYPE_TO_PERIOD.get(str(row.get("DATE_TYPE_CODE") or "").strip())
    year = fiscal_year_of(row)
    if not name or period is None or year is None:
        return None
    amount = em.to_decimal(row.get("AMOUNT"))
    return em.FinancialStatementRecord(
        ticker_code=ticker_code,
        market_code=MARKET_US,
        fiscal_year=year,
        report_period=period,
        item_category=item_category,
        source_item_name=name,
        standard_item_name=name,
        source_value=amount,
        standard_value=amount,
        source_unit=em.UNIT_YUAN,
        standard_unit=em.UNIT_YUAN,
        source_item_code=str(row.get("STD_ITEM_CODE") or "").strip() or None,
        currency=em.currency_code(row.get("CURRENCY_ABBR"), row.get("CURRENCY")),
    )


def dedupe_records(records: list[em.FinancialStatementRecord]) -> list[em.FinancialStatementRecord]:
    """同一期同名科目只留一条；重名但编码不同的科目在名称后附编码，避免撞唯一键。"""
    seen: dict[tuple, str | None] = {}
    result: list[em.FinancialStatementRecord] = []
    for record in records:
        key = (record.fiscal_year, record.report_period, record.item_category, record.source_item_name)
        if key not in seen:
            seen[key] = record.source_item_code
            result.append(record)
            continue
        if seen[key] == record.source_item_code or not record.source_item_code:
            continue
        renamed = f"{record.source_item_name}（{record.source_item_code}）"
        renamed_key = (*key[:3], renamed)
        if renamed_key in seen:
            continue
        seen[renamed_key] = record.source_item_code
        result.append(
            em.FinancialStatementRecord(
                ticker_code=record.ticker_code,
                market_code=record.market_code,
                fiscal_year=record.fiscal_year,
                report_period=record.report_period,
                item_category=record.item_category,
                source_item_name=renamed,
                standard_item_name=renamed,
                source_value=record.source_value,
                standard_value=record.standard_value,
                source_unit=record.source_unit,
                standard_unit=record.standard_unit,
                source_item_code=record.source_item_code,
                currency=record.currency,
            )
        )
    return result


def fetch_us_financial_statements(
    ticker: str,
    *,
    client: em.EastMoneyHkClient | None = None,
) -> list[em.FinancialStatementRecord]:
    ticker_code, symbol = normalize_us_ticker(ticker)
    records: list[em.FinancialStatementRecord] = []

    def _collect(active: em.EastMoneyHkClient) -> None:
        for category, report_name in US_REPORTS.items():
            for row in active.iter_statement_rows(
                secucode=symbol,
                item_category=category,
                report_name=report_name,
                filter_field=US_FILTER_FIELD,
                extra_filter=US_PERIOD_FILTER,
            ):
                record = us_row_to_record(row, ticker_code=ticker_code, item_category=category)
                if record is not None:
                    records.append(record)

    if client is not None:
        _collect(client)
    else:
        with em.EastMoneyHkClient() as owned:
            _collect(owned)
    return dedupe_records(records)


def sync_us_financial_statements(ticker: str) -> dict[str, int | str]:
    ticker_code, _symbol = normalize_us_ticker(ticker)
    records = fetch_us_financial_statements(ticker_code)
    saved = em.save_financial_statements(records)
    by_category: dict[str, int] = {}
    for record in records:
        by_category[record.item_category] = by_category.get(record.item_category, 0) + 1
    return {
        "ticker_code": ticker_code,
        "data_source": em.DATA_SOURCE,
        "fetched": len(records),
        "saved": saved,
        "balance_sheet": by_category.get("资产负债表", 0),
        "income_statement": by_category.get("利润表", 0),
        "cash_flow": by_category.get("现金流量表", 0),
    }


def probe_latest_period(ticker: str, *, client: em.EastMoneyHkClient) -> tuple[int, str] | None:
    """远程最新的报告期。资产负债表没有单季口径，取它的第一行即可。"""
    _ticker_code, symbol = normalize_us_ticker(ticker)
    row = client.fetch_latest_row(
        report_name=US_REPORTS["资产负债表"], secucode=symbol, filter_field=US_FILTER_FIELD,
    )
    if not row:
        return None
    period = US_DATE_TYPE_TO_PERIOD.get(str(row.get("DATE_TYPE_CODE") or "").strip())
    year = fiscal_year_of(row)
    if period is None or year is None:
        return None
    return year, period


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync US financial statements from East Money")
    parser.add_argument("--ticker", required=True, help="美股代码，如 AAPL 或 AAPL.US")
    args = parser.parse_args(argv)
    try:
        summary = sync_us_financial_statements(args.ticker)
    except Exception as exc:  # noqa: BLE001
        print(f"sync failed: {exc}", file=sys.stderr)
        return 1
    print(f"ticker: {summary['ticker_code']}")
    print(f"source: {summary['data_source']}")
    print(f"fetched: {summary['fetched']}")
    print(f"saved/updated: {summary['saved']}")
    print(f"  资产负债表: {summary['balance_sheet']}")
    print(f"  利润表: {summary['income_statement']}")
    print(f"  现金流量表: {summary['cash_flow']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

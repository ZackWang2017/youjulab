"""价投初步分析的指标：按市场选用各自的标准报表项目，再套同一组公式。

指标项和公式沿用原 financial-data-service/service/indicators_service.py：12 项指标，
港股科目与原实现一致。原实现只配了港股，且有息负债、生产资产、银票、三费四项留空待确认；
A 股、美股的科目和这四项的组成是在此基础上补的。另按评价表加了一项现金流画像。

三个市场的报表科目不同，这里用「标准报表项目」的名称声明每个输入由哪些项目组成，
加载时换成项目编号，计算时只按编号取数。某个输入在该期报表里找不到时，
依赖它的指标标记为缺少数据，不猜测取值。

金额单位是元，币种随财报数据（A 股、港股为人民币，美股为下载到的列报币种）；比率类指标与币种无关。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable

import standard_item_repository as standard_items

BS = "资产负债表"
IS = "利润表"
CF = "现金流量表"

STATUS_OK = "ok"
STATUS_MISSING = "missing_inputs"
STATUS_ERROR = "calc_error"

PERIOD_RANK = {"1季报": 1, "2季报": 2, "3季报": 3, "4季报": 4, "年报": 5}
ANNUAL = "年报"
PERIOD_LABELS = {"1季报": "一季报", "2季报": "中报", "3季报": "三季报", "4季报": "四季报", "年报": "年报"}
DEFAULT_ANNUAL_PERIODS = 5

INPUT_LABELS: dict[str, str] = {
    "net_profit": "归母净利润",
    "equity": "归母净资产",
    "total_assets": "总资产",
    "pretax_profit": "税前利润总额",
    "revenue": "营业收入",
    "cogs": "营业成本",
    "gross_profit": "毛利润",
    "accounts_receivable": "应收账款",
    "bank_acceptance": "银行承兑汇票",
    "current_assets": "流动资产",
    "current_liab": "流动负债",
    "inventory": "存货",
    "ocf": "经营现金流净额",
    "icf": "投资现金流净额",
    "fcf": "融资现金流净额",
    "cash_net_change": "现金及现金等价物净增加额",
    "cash_balance": "期末现金及现金等价物余额",
    "interest_debt": "有息负债",
    "productive_assets": "生产资产",
    "three_fees": "三费",
}


@dataclass(frozen=True, slots=True)
class InputSpec:
    """一个计算输入的取数规则。

    parts 里每一组是同一含义的候选项目，取该期第一个有值的；各组之和为输入值。
    所有组都没有值时再看 fallback（同样取第一个有值的）。
    """

    category: str
    parts: tuple[tuple[str, ...], ...]
    fallback: tuple[str, ...] = ()


def _one(category: str, *names: str) -> InputSpec:
    return InputSpec(category, (tuple(names),))


def _sum(category: str, *parts: str | tuple[str, ...], fallback: tuple[str, ...] = ()) -> InputSpec:
    return InputSpec(category, tuple((part,) if isinstance(part, str) else tuple(part) for part in parts), fallback)


# 口径说明：
# - 原实现已定的：应收只取应收账款，再减银票；港股收入取营运收入；其余港股科目一一对应。
# - 银票：三个市场的标准报表项目里都没有单列的银行承兑汇票，暂时没有可扣减的项目。
# - 原实现留空、这里暂定的：
#   有息负债为短期和长期借款、应付债券、租赁负债及一年内到期部分；不含应付票据（A 股、港股的应付票据是经营性负债）。
#   生产资产为固定资产、在建工程、工程物资和无形资产 / 土地使用权。
#   三费为销售、管理、财务费用，加上 2018 年起从管理费用拆出的研发费用。
MARKET_INPUTS: dict[str, dict[str, InputSpec]] = {
    "A": {
        "net_profit": _one(IS, "归属于母公司股东的净利润", "净利润"),
        "equity": _one(BS, "归属于母公司股东权益合计", "股东权益合计"),
        "total_assets": _one(BS, "资产总计"),
        "pretax_profit": _one(IS, "利润总额"),
        "revenue": _one(IS, "营业收入", "营业总收入"),
        "cogs": _one(IS, "营业成本"),
        "accounts_receivable": _one(BS, "应收账款"),
        "bank_acceptance": _sum(BS),
        "current_assets": _one(BS, "流动资产合计"),
        "current_liab": _one(BS, "流动负债合计"),
        "inventory": _one(BS, "存货"),
        "ocf": _one(CF, "经营活动产生的现金流量净额"),
        "icf": _one(CF, "投资活动产生的现金流量净额"),
        "fcf": _one(CF, "筹资活动产生的现金流量净额"),
        "cash_net_change": _one(CF, "现金及现金等价物净增加额"),
        "cash_balance": _one(CF, "期末现金及现金等价物余额"),
        "interest_debt": _sum(
            BS, "短期借款", "短期应付债券", "一年内到期的非流动负债", "长期借款", "应付债券", "租赁负债",
        ),
        "productive_assets": _sum(BS, "固定资产", "在建工程", "工程物资", "无形资产"),
        "three_fees": _sum(IS, "销售费用", "管理费用", "研发费用", "财务费用"),
    },
    "H": {
        "net_profit": _one(IS, "股东应占溢利"),
        "equity": _one(BS, "股东权益", "归属于母公司股东权益"),
        "total_assets": _one(BS, "总资产"),
        "pretax_profit": _one(IS, "除税前溢利"),
        "revenue": _one(IS, "营运收入", "营业额", "经营收入总额"),
        "cogs": _one(IS, "销售成本"),
        "gross_profit": _one(IS, "毛利"),
        "accounts_receivable": _one(BS, "应收帐款"),
        "bank_acceptance": _sum(BS),
        "current_assets": _one(BS, "流动资产合计"),
        "current_liab": _one(BS, "流动负债合计"),
        "inventory": _one(BS, "存货"),
        "ocf": _one(CF, "经营业务现金净额"),
        "icf": _one(CF, "投资业务现金净额"),
        "fcf": _one(CF, "融资业务现金净额"),
        "cash_net_change": _one(CF, "现金净额"),
        "cash_balance": _one(CF, "期末现金"),
        "interest_debt": _sum(
            BS,
            ("短期贷款", "银行贷款及透支"),
            ("长期贷款", "长期银行贷款"),
            "应付债券",
            "可转换票据及债券",
            "融资租赁负债(流动)",
            "融资租赁负债(非流动)",
            "应付票据(非流动)",
        ),
        "productive_assets": _sum(BS, ("物业厂房及设备", "固定资产"), "在建工程", "土地使用权"),
        "three_fees": _sum(IS, "销售及分销费用", ("行政开支", "行政及一般费用"), "研发费用", ("融资成本", "财务费用")),
    },
    "US": {
        "net_profit": _one(IS, "归属于母公司股东净利润", "归属于普通股股东净利润"),
        "equity": _one(BS, "归属于母公司股东权益", "股东权益合计"),
        "total_assets": _one(BS, "总资产"),
        "pretax_profit": _one(IS, "持续经营税前利润"),
        "revenue": _one(IS, "营业收入", "收入总额"),
        "cogs": _one(IS, "营业成本"),
        "gross_profit": _one(IS, "毛利"),
        "accounts_receivable": _one(BS, "应收账款"),
        "bank_acceptance": _sum(BS),
        "current_assets": _one(BS, "流动资产合计"),
        "current_liab": _one(BS, "流动负债合计"),
        "inventory": _one(BS, "存货"),
        "ocf": _one(CF, "经营活动产生的现金流量净额"),
        "icf": _one(CF, "投资活动产生的现金流量净额"),
        "fcf": _one(CF, "筹资活动产生的现金流量净额"),
        "cash_net_change": _one(CF, "现金及现金等价物增加(减少)额"),
        "cash_balance": _one(CF, "现金及现金等价物期末余额"),
        # 美股的应付票据（notes payable）是带息借款，计入有息负债。
        "interest_debt": _sum(
            BS,
            "短期债务",
            "应付票据(流动)",
            "长期负债(本期部分)",
            "资本租赁债务(流动)",
            "长期负债",
            "应付票据(非流动)",
            "可转换票据及债券",
            "资本租赁债务(非流动)",
        ),
        "productive_assets": _sum(BS, ("物业、厂房及设备", "固定资产"), "在建工程", "土地使用权"),
        "three_fees": _sum(IS, "营销费用", "一般及行政费用", "研发费用", "利息支出"),
    },
}


@dataclass(frozen=True, slots=True)
class ResolvedInput:
    parts: tuple[tuple[tuple[str, str], ...], ...]  # 每组内是 (项目编号, 标准名称)
    fallback: tuple[tuple[str, str], ...]


def _resolve_names(market: str, category: str, names: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    found: list[tuple[str, str]] = []
    for name in names:
        item = standard_items.resolve_standard_item(market, category, name)
        if item is None or item[1] != name:
            raise LookupError(f"标准报表项目里没有 {market} {category}「{name}」")
        found.append(item)
    return tuple(found)


def _resolve_market(market: str) -> dict[str, ResolvedInput]:
    return {
        key: ResolvedInput(
            parts=tuple(_resolve_names(market, spec.category, part) for part in spec.parts),
            fallback=_resolve_names(market, spec.category, spec.fallback),
        )
        for key, spec in MARKET_INPUTS[market].items()
    }


# 加载时就把名称换成编号；声明的项目在标准表里不存在会直接报错，避免运行时静默缺数。
RESOLVED_INPUTS: dict[str, dict[str, ResolvedInput]] = {market: _resolve_market(market) for market in MARKET_INPUTS}


def market_class_for(market_code: str | None) -> str:
    klass = standard_items.market_class(market_code)
    if klass is None:
        raise ValueError(f"暂不支持 {market_code or '未知'} 市场的价投分析，仅支持 A 股、港股和美股。")
    return klass


# ---------------------------------------------------------------------------
# 指标公式（三个市场共用）
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class IndicatorDefinition:
    id: str
    name: str
    unit: str
    formula: str
    inputs: tuple[str, ...]
    calculator: Callable[[dict[str, float | None]], tuple[float | str | None, list[str]]]
    note: str = ""


def _clean(value: float | None) -> float | None:
    if value is None or math.isnan(value) or math.isinf(value):
        return None
    return round(value, 6)


def _ratio(numerator: float | None, denominator: float | None, *, as_percent: bool = False) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    result = numerator / denominator
    return _clean(result * 100.0 if as_percent else result)


def _require(values: dict[str, float | None], keys: list[str]) -> tuple[bool, list[str]]:
    missing = [key for key in keys if values.get(key) is None]
    return not missing, missing


def _calc_roe(v: dict[str, float | None]) -> tuple[float | None, list[str]]:
    ok, missing = _require(v, ["net_profit", "equity"])
    if not ok:
        return None, missing
    return _ratio(v["net_profit"], v["equity"], as_percent=True), []


def _calc_interest_debt_ratio(v: dict[str, float | None]) -> tuple[float | None, list[str]]:
    ok, missing = _require(v, ["interest_debt", "total_assets"])
    if not ok:
        return None, missing
    return _ratio(v["interest_debt"], v["total_assets"], as_percent=True), []


def _calc_asset_light(v: dict[str, float | None]) -> tuple[float | None, list[str]]:
    ok, missing = _require(v, ["pretax_profit", "productive_assets"])
    if not ok:
        return None, missing
    return _ratio(v["pretax_profit"], v["productive_assets"], as_percent=True), []


def _calc_receivables_ratio(v: dict[str, float | None]) -> tuple[float | None, list[str]]:
    ok, missing = _require(v, ["accounts_receivable", "total_assets"])
    if not ok:
        return None, missing
    # 报表里没有单列的银票时没有可扣减的金额；应收账款一项本身不含票据。
    receivables = v["accounts_receivable"] - (v.get("bank_acceptance") or 0.0)
    return _ratio(receivables, v["total_assets"], as_percent=True), []


def _calc_gross_margin(v: dict[str, float | None]) -> tuple[float | None, list[str]]:
    ok, missing = _require(v, ["gross_profit", "revenue"])
    if not ok:
        return None, missing
    return _ratio(v["gross_profit"], v["revenue"], as_percent=True), []


def _calc_fee_to_revenue(v: dict[str, float | None]) -> tuple[float | None, list[str]]:
    ok, missing = _require(v, ["three_fees", "revenue"])
    if not ok:
        return None, missing
    return _ratio(v["three_fees"], v["revenue"], as_percent=True), []


def _calc_fee_to_gross_profit(v: dict[str, float | None]) -> tuple[float | None, list[str]]:
    ok, missing = _require(v, ["three_fees", "gross_profit"])
    if not ok:
        return None, missing
    return _ratio(v["three_fees"], v["gross_profit"], as_percent=True), []


def _calc_ocf_to_profit(v: dict[str, float | None]) -> tuple[float | None, list[str]]:
    ok, missing = _require(v, ["ocf", "net_profit"])
    if not ok:
        return None, missing
    return _ratio(v["ocf"], v["net_profit"]), []


# 经营、投资、融资现金流净额的正负组合 → 企业类型（评价表「现金流画像」）。
CASH_FLOW_PROFILES: dict[tuple[bool, bool, bool], str] = {
    (True, True, True): "妖精型",
    (True, True, False): "老母鸡型",
    (True, False, True): "蛮牛型",
    (True, False, False): "奶牛型",
    (False, True, True): "骗吃骗喝型",
    (False, True, False): "混吃等死型",
    (False, False, True): "赌徒型",
    (False, False, False): "大出血型",
}


def _calc_cash_flow_profile(v: dict[str, float | None]) -> tuple[str | None, list[str]]:
    ok, missing = _require(v, ["ocf", "icf", "fcf"])
    if not ok:
        return None, missing
    return CASH_FLOW_PROFILES[(v["ocf"] >= 0, v["icf"] >= 0, v["fcf"] >= 0)], []


def _calc_current_ratio(v: dict[str, float | None]) -> tuple[float | None, list[str]]:
    ok, missing = _require(v, ["current_assets", "current_liab"])
    if not ok:
        return None, missing
    return _ratio(v["current_assets"], v["current_liab"]), []


def _calc_quick_ratio(v: dict[str, float | None]) -> tuple[float | None, list[str]]:
    ok, missing = _require(v, ["current_assets", "current_liab", "inventory"])
    if not ok:
        return None, missing
    return _ratio(v["current_assets"] - v["inventory"], v["current_liab"]), []


def _calc_cash_net_change(v: dict[str, float | None]) -> tuple[float | None, list[str]]:
    ok, missing = _require(v, ["cash_net_change"])
    if not ok:
        return None, missing
    return _clean(v["cash_net_change"]), []


def _calc_cash_balance(v: dict[str, float | None]) -> tuple[float | None, list[str]]:
    ok, missing = _require(v, ["cash_balance"])
    if not ok:
        return None, missing
    return _clean(v["cash_balance"]), []


INDICATOR_DEFINITIONS: tuple[IndicatorDefinition, ...] = (
    IndicatorDefinition(
        "roe", "ROE", "%", "归母净利润 / 归母净资产 × 100",
        ("net_profit", "equity"), _calc_roe,
        "净资产取期末值；季报、中报的净利润是年初至报告期末的累计数，未年化。",
    ),
    IndicatorDefinition(
        "interest_debt_ratio", "有息负债率", "%", "有息负债 / 总资产 × 100",
        ("interest_debt", "total_assets"), _calc_interest_debt_ratio,
        "有息负债为短期和长期借款、应付债券、租赁负债及一年内到期的部分。",
    ),
    IndicatorDefinition(
        "asset_light", "轻资产", "%", "税前利润总额 / 生产资产 × 100",
        ("pretax_profit", "productive_assets"), _calc_asset_light,
        "生产资产为固定资产、在建工程、工程物资和无形资产（港股、美股取土地使用权）。",
    ),
    IndicatorDefinition(
        "receivables_ratio", "应收(减银票)/总资产", "%", "(应收账款 - 银票) / 总资产 × 100",
        ("accounts_receivable", "bank_acceptance", "total_assets"), _calc_receivables_ratio,
        "应收只取应收账款，不含应收票据。报表项目里没有单列的银行承兑汇票，暂无可扣减的金额。",
    ),
    IndicatorDefinition(
        "gross_margin", "毛利率", "%", "毛利润 / 营业收入 × 100",
        ("gross_profit", "revenue"), _calc_gross_margin,
        "报表没有单列毛利时，按营业收入减营业成本计算。",
    ),
    IndicatorDefinition(
        "fee_to_revenue", "三费/营业收入", "%", "三费 / 营业收入 × 100",
        ("three_fees", "revenue"), _calc_fee_to_revenue,
        "三费为销售、管理、财务费用，并计入单列的研发费用。",
    ),
    IndicatorDefinition(
        "fee_to_gross_profit", "三费/毛利润", "%", "三费 / 毛利润 × 100",
        ("three_fees", "gross_profit"), _calc_fee_to_gross_profit,
        "三费口径同上。",
    ),
    IndicatorDefinition(
        "ocf_to_profit", "经营现金流净额/净利润", "x", "经营现金流净额 / 归母净利润",
        ("ocf", "net_profit"), _calc_ocf_to_profit,
    ),
    IndicatorDefinition(
        "cash_flow_profile", "现金流画像", "", "经营、投资、融资现金流净额的正负组合",
        ("ocf", "icf", "fcf"), _calc_cash_flow_profile,
        "三项依次为正正正妖精型、正正负老母鸡型、正负正蛮牛型、正负负奶牛型、"
        "负正正骗吃骗喝型、负正负混吃等死型、负负正赌徒型、负负负大出血型。",
    ),
    IndicatorDefinition(
        "current_ratio", "流动比", "x", "流动资产 / 流动负债",
        ("current_assets", "current_liab"), _calc_current_ratio,
    ),
    IndicatorDefinition(
        "quick_ratio", "速动比", "x", "(流动资产 - 存货) / 流动负债",
        ("current_assets", "inventory", "current_liab"), _calc_quick_ratio,
    ),
    IndicatorDefinition(
        "cash_net_change", "现金及现金等价物净增加额", "元", "现金流量表项目",
        ("cash_net_change",), _calc_cash_net_change,
    ),
    IndicatorDefinition(
        "cash_balance", "期末现金及现金等价物余额", "元", "现金流量表项目",
        ("cash_balance", "interest_debt"), _calc_cash_balance,
        "同时列出有息负债，用来看期末现金能否覆盖。",
    ),
)
INDICATOR_IDS = tuple(item.id for item in INDICATOR_DEFINITIONS)


# ---------------------------------------------------------------------------
# 取数与计算
# ---------------------------------------------------------------------------

def _number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) or math.isinf(number) else number


def index_rows_by_period(rows: list[dict[str, Any]]) -> dict[tuple[int, str], dict[str, float]]:
    """(财年, 报告期) → {项目编号: 金额}。同一期同一编号出现多次时保留第一条有值的。"""
    indexed: dict[tuple[int, str], dict[str, float]] = {}
    for row in rows:
        code = str(row.get("standard_item_code") or "").strip()
        if not code:
            continue
        value = _number(row.get("standard_value"))
        if value is None:
            value = _number(row.get("source_value"))
        if value is None:
            continue
        period = (int(row["fiscal_year"]), str(row["report_period"]))
        indexed.setdefault(period, {}).setdefault(code, value)
    return indexed


def select_periods(
    periods: list[tuple[int, str]],
    *,
    annual_count: int = DEFAULT_ANNUAL_PERIODS,
) -> list[tuple[int, str]]:
    """最近若干个年报；如果有比最新年报更新的季报或中报，把最新的一期放在最前面。"""
    ordered = sorted(set(periods), key=lambda item: (item[0], PERIOD_RANK.get(item[1], 0)), reverse=True)
    annual = [item for item in ordered if item[1] == ANNUAL][:annual_count]
    if not ordered:
        return []
    latest = ordered[0]
    if latest[1] != ANNUAL and (not annual or latest[0] > annual[0][0]):
        return [latest, *annual]
    return annual or [latest]


def resolve_input(values: dict[str, float], spec: ResolvedInput) -> tuple[float | None, list[dict[str, Any]]]:
    """返回 (输入值, 实际用到的报表项目)。"""
    used: list[dict[str, Any]] = []
    for part in spec.parts:
        for code, name in part:
            if code in values:
                used.append({"code": code, "name": name, "value": values[code]})
                break
    if not used:
        for code, name in spec.fallback:
            if code in values:
                used.append({"code": code, "name": name, "value": values[code]})
                break
    if not used:
        return None, []
    return sum(item["value"] for item in used), used


def resolve_inputs(market: str, values: dict[str, float]) -> tuple[dict[str, float | None], dict[str, list[dict[str, Any]]]]:
    resolved: dict[str, float | None] = {}
    sources: dict[str, list[dict[str, Any]]] = {}
    for key, spec in RESOLVED_INPUTS[market].items():
        resolved[key], sources[key] = resolve_input(values, spec)
    # 没有单列毛利的市场（A 股）以及个别未披露毛利的公司，用收入减成本。
    if resolved.get("gross_profit") is None:
        revenue, cogs = resolved.get("revenue"), resolved.get("cogs")
        if revenue is not None and cogs is not None:
            resolved["gross_profit"] = revenue - cogs
            sources["gross_profit"] = [*sources.get("revenue", []), *sources.get("cogs", [])]
        else:
            resolved.setdefault("gross_profit", None)
            sources.setdefault("gross_profit", [])
    return resolved, sources


def compute_period(market: str, values: dict[str, float]) -> list[dict[str, Any]]:
    """计算一个报告期的全部指标。"""
    inputs, sources = resolve_inputs(market, values)
    results: list[dict[str, Any]] = []
    for definition in INDICATOR_DEFINITIONS:
        value, missing = definition.calculator(inputs)
        status = STATUS_OK if value is not None else (STATUS_MISSING if missing else STATUS_ERROR)
        results.append({
            "id": definition.id,
            "value": value,
            "status": status,
            "missing": [INPUT_LABELS.get(key, key) for key in missing],
            "inputs": [
                {
                    "key": key,
                    "label": INPUT_LABELS.get(key, key),
                    "value": _clean(inputs.get(key)),
                    "items": sources.get(key) or [],
                }
                for key in definition.inputs
            ],
        })
    return results


def compute_indicators(
    market_code: str,
    rows: list[dict[str, Any]],
    *,
    annual_count: int = DEFAULT_ANNUAL_PERIODS,
) -> dict[str, Any]:
    """按证券市场分发到对应的项目表，返回各报告期的指标（新的在前）。"""
    market = market_class_for(market_code)
    indexed = index_rows_by_period(rows)
    periods = select_periods(list(indexed), annual_count=annual_count)
    per_period = [compute_period(market, indexed[period]) for period in periods]
    indicators: list[dict[str, Any]] = []
    for position, definition in enumerate(INDICATOR_DEFINITIONS):
        indicators.append({
            "id": definition.id,
            "name": definition.name,
            "unit": definition.unit,
            "formula": definition.formula,
            "note": definition.note,
            "values": [
                {key: value for key, value in results[position].items() if key != "id"}
                for results in per_period
            ],
        })
    return {
        "market_class": market,
        "market_label": standard_items.MARKET_CLASS_LABELS[market],
        "periods": [
            {"fiscal_year": year, "report_period": period, "label": f"{year}{PERIOD_LABELS.get(period, period)}"}
            for year, period in periods
        ],
        "indicators": indicators,
    }

from .base import common_parameters

SEGMENTS = [{"id": "moutai_liquor", "label": "茅台酒"}, {"id": "series_liquor", "label": "系列酒"}]
MODEL = {
    "id": "moutai-volume-price", "name": "茅台 · 量价结构", "version": "1.0.0",
    "type": "consumer", "tickers": ["600519.SH"], "segments": SEGMENTS,
    "note": "销量不是产量；均价为不含税公司实现均价，不是市场批价。产品与渠道不重复加总；其他业务收入单列。",
    "parameters": [field for segment in SEGMENTS for field in (
        {"id": segment["id"] + "_volume", "label": segment["label"] + "销量", "unit": "吨", "min": 0},
        {"id": segment["id"] + "_price", "label": segment["label"] + "不含税实现均价", "unit": "元/吨", "min": 0},
        {"id": segment["id"] + "_margin", "label": segment["label"] + "毛利率", "unit": "%", "min": -100, "max": 100},
    )] + [
        {"id": "other_revenue", "label": "其他业务收入", "unit": "元", "min": 0},
        {"id": "other_margin", "label": "其他业务毛利率", "unit": "%", "min": -100, "max": 100},
        {"id": "levies", "label": "税金及附加（含消费税，不含所得税）", "unit": "元", "min": 0},
    ] + common_parameters(),
}

from .base import common_parameters

SEGMENTS = [
    {"id": "domestic_games", "label": "国内游戏"},
    {"id": "international_games", "label": "海外游戏"},
    {"id": "social_networks", "label": "社交网络"},
    {"id": "marketing", "label": "营销服务"},
    {"id": "fintech_business", "label": "金融科技及企业服务"},
    {"id": "other_revenue", "label": "其他业务"},
]
MODEL = {
    "id": "tencent-segments", "name": "腾讯 · 分业务驱动", "version": "1.0.0",
    "type": "internet", "tickers": ["00700.HK"], "segments": SEGMENTS,
    "note": "IFRS 研究推演口径；分业务毛利率为研究假设，不冒充披露数据。流水不能代替收入。",
    "parameters": [field for segment in SEGMENTS for field in (
        {"id": segment["id"] + "_base", "label": segment["label"] + "上年同期收入", "unit": "元", "min": 0},
        {"id": segment["id"] + "_growth", "label": segment["label"] + "同比增长率", "unit": "%", "min": -100, "max": 1000},
        {"id": segment["id"] + "_margin", "label": segment["label"] + "毛利率", "unit": "%", "min": -100, "max": 100},
    )] + common_parameters(),
}

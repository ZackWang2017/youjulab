"""Versioned deterministic company models; never execute generated code."""
from .tencent import MODEL as TENCENT
from .moutai import MODEL as MOUTAI

MODELS = {model["id"]: model for model in (TENCENT, MOUTAI)}


def catalog(ticker):
    return [model for model in MODELS.values() if ticker in model["tickers"]]


def calculate(model_id, ticker, parameters):
    from .base import calculate_model
    model = MODELS.get(model_id)
    if model is None or ticker not in model["tickers"]:
        raise ValueError("模型不适用于当前股票。")
    return calculate_model(model, parameters)

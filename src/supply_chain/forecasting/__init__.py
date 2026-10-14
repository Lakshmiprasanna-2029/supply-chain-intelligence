"""Demand forecasting: typed interface, history extraction and baseline models."""

from supply_chain.forecasting.base import (
    FORECAST_COLUMNS,
    Forecaster,
    ForecastResult,
    HistoryMatrix,
    build_history,
    run_forecast,
)
from supply_chain.forecasting.baselines import MovingAverage, Naive, SeasonalNaive

__all__ = [
    "FORECAST_COLUMNS",
    "ForecastResult",
    "Forecaster",
    "HistoryMatrix",
    "MovingAverage",
    "Naive",
    "SeasonalNaive",
    "build_history",
    "run_forecast",
]

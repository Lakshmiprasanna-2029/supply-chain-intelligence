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
from supply_chain.forecasting.gbm import GradientBoostingForecaster, TreeParams

__all__ = [
    "FORECAST_COLUMNS",
    "ForecastResult",
    "Forecaster",
    "GradientBoostingForecaster",
    "HistoryMatrix",
    "MovingAverage",
    "Naive",
    "SeasonalNaive",
    "TreeParams",
    "build_history",
    "run_forecast",
]

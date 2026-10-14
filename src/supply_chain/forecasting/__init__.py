"""Demand forecasting: typed interface, history extraction and baseline models.

``GradientBoostingForecaster`` and ``TreeParams`` are loaded lazily on first access:
``supply_chain.forecasting.gbm`` depends on ``supply_chain.features``, which itself depends
on ``supply_chain.forecasting.base``; importing ``gbm`` eagerly here would create an import
cycle when ``supply_chain.features`` is imported first.
"""

from typing import Any

from supply_chain.forecasting.base import (
    FORECAST_COLUMNS,
    Forecaster,
    ForecastResult,
    HistoryMatrix,
    build_history,
    run_forecast,
)
from supply_chain.forecasting.baselines import MovingAverage, Naive, SeasonalNaive

_LAZY = {"GradientBoostingForecaster", "TreeParams"}


def __getattr__(name: str) -> Any:
    if name in _LAZY:
        from supply_chain.forecasting import gbm

        return getattr(gbm, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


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

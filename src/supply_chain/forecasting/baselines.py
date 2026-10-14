"""Transparent baseline forecasters.

All three use *trading days* only when looking back, so shop closures are not mistaken
for zero demand. A series with no observed trading day yet forecasts 0.

* :class:`Naive` — the last observed trading-day value, repeated.
* :class:`SeasonalNaive` — the value on the same weekday ``season`` days earlier (repeating
  the last observed season); justified by the weekday profile measured in Phase 04.
  Falls back to :class:`Naive` where that day is not observed.
* :class:`MovingAverage` — mean of the last ``window`` observed trading days.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

import numpy as np
import pandas as pd

from supply_chain.core.exceptions import ConfigurationError
from supply_chain.forecasting.base import FloatMatrix, Forecaster, HistoryMatrix


def _observed(history: HistoryMatrix) -> np.ndarray:
    """Boolean matrix of usable observations (trading day and not NaN)."""
    return ~np.isnan(history.values) & history.trading[:, None]


def last_observed(history: HistoryMatrix) -> FloatMatrix:
    """Per series, the most recent observed trading-day value (0 if none)."""
    observed = _observed(history)
    n_rows = observed.shape[0]
    # index of the last True per column; -1 if none
    reversed_first = np.argmax(observed[::-1], axis=0)
    has_any = observed.any(axis=0)
    idx = np.where(has_any, n_rows - 1 - reversed_first, 0)
    values = history.values[idx, np.arange(observed.shape[1])]
    return np.where(has_any, values, 0.0)


@dataclass(frozen=True, slots=True)
class Naive(Forecaster):
    name: ClassVar[str] = "naive"

    def params(self) -> dict[str, Any]:
        return {}

    def predict(self, history: HistoryMatrix, future_dates: pd.DatetimeIndex) -> FloatMatrix:
        last = last_observed(history)
        return np.tile(last, (len(future_dates), 1))


@dataclass(frozen=True, slots=True)
class SeasonalNaive(Forecaster):
    season: int = 7
    name: ClassVar[str] = "seasonal_naive"

    def __post_init__(self) -> None:
        if not 1 <= self.season <= 366:
            raise ConfigurationError("season must be within 1..366")

    def params(self) -> dict[str, Any]:
        return {"season": self.season}

    def predict(self, history: HistoryMatrix, future_dates: pd.DatetimeIndex) -> FloatMatrix:
        n_steps, n_series = len(future_dates), len(history.codes)
        fallback = last_observed(history)
        out = np.empty((n_steps, n_series), dtype=np.float64)
        position = {d: i for i, d in enumerate(history.dates)}
        for step, day in enumerate(future_dates):
            lag_days = self.season * int(np.ceil((day - history.cutoff).days / self.season))
            source = position.get(day - pd.Timedelta(days=lag_days))
            if source is None:
                out[step] = fallback
                continue
            row = history.values[source]
            if history.trading[source]:
                out[step] = np.where(np.isnan(row), fallback, row)
            else:
                out[step] = 0.0  # same weekday last season was a closed day
        return out


@dataclass(frozen=True, slots=True)
class MovingAverage(Forecaster):
    window: int = 28
    name: ClassVar[str] = "moving_average"

    def __post_init__(self) -> None:
        if not 1 <= self.window <= 3650:
            raise ConfigurationError("window must be within 1..3650")

    def params(self) -> dict[str, Any]:
        return {"window": self.window}

    def predict(self, history: HistoryMatrix, future_dates: pd.DatetimeIndex) -> FloatMatrix:
        observed = _observed(history)
        # rank observations from the end: 1 = most recent observed trading day
        recency = np.cumsum(observed[::-1], axis=0)[::-1]
        use = observed & (recency <= self.window)
        totals = np.where(use, history.values, 0.0).sum(axis=0)
        counts = use.sum(axis=0)
        mean = np.divide(totals, counts, out=np.zeros_like(totals), where=counts > 0)
        return np.tile(mean, (len(future_dates), 1))

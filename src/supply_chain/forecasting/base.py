"""Forecasting interface, leakage-safe history extraction and result contract.

Leakage rule: :func:`build_history` is the only function that reads the demand panel and
it keeps rows dated ``<= cutoff`` only. Models receive a :class:`HistoryMatrix` and the
list of future dates; they never see the panel itself.

Forecasts are point forecasts of daily units for calendar days ``cutoff + 1 ...
cutoff + horizon``.
"""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Any, ClassVar, Final

import numpy as np
import numpy.typing as npt
import pandas as pd

from supply_chain.core.exceptions import ConfigurationError, DataContractError
from supply_chain.core.logging import get_logger

_LOG = get_logger(__name__)

FORECAST_COLUMNS: Final = ("stock_code", "cutoff", "date", "step", "model", "forecast")
MAX_HORIZON: Final = 366
_REQUIRED = ("stock_code", "date", "units", "is_trading_day")

FloatMatrix = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]


@dataclass(frozen=True, slots=True)
class HistoryMatrix:
    """Wide history up to the cutoff.

    ``values[t, s]`` is units of series ``s`` on ``dates[t]``; NaN before the series
    starts or where an observation is missing. ``trading[t]`` is True when the shop traded
    on ``dates[t]``. ``prices[t, s]`` is the last observed unit price up to ``dates[t]``
    (NaN when unknown or when the panel carries no price column).
    """

    dates: pd.DatetimeIndex
    codes: tuple[str, ...]
    values: FloatMatrix = field(repr=False)
    trading: BoolArray = field(repr=False)
    cutoff: pd.Timestamp
    prices: FloatMatrix | None = field(default=None, repr=False)

    @property
    def n_obs(self) -> npt.NDArray[np.int64]:
        """Observed trading days per series."""
        return np.asarray(
            (~np.isnan(self.values) & self.trading[:, None]).sum(axis=0), dtype=np.int64
        )


def _check_demand(demand: pd.DataFrame) -> None:
    missing = [c for c in _REQUIRED if c not in demand.columns]
    if missing:
        raise DataContractError(f"Demand panel is missing columns {missing}")
    if demand.duplicated(["stock_code", "date"]).any():
        raise DataContractError("Demand panel has duplicate (stock_code, date) rows")


def build_history(demand: pd.DataFrame, cutoff: date | pd.Timestamp) -> HistoryMatrix:
    """Extract history dated ``<= cutoff`` as a dense date x series matrix.

    Series without any row on or before the cutoff are omitted (they have no history).
    """
    _check_demand(demand)
    cut = pd.Timestamp(cutoff).normalize()
    past = demand[demand["date"] <= cut]
    if past.empty:
        raise DataContractError(f"No demand history on or before cutoff {cut.date()}")
    dates = pd.date_range(past["date"].min(), cut, freq="D")
    wide = past.pivot(index="date", columns="stock_code", values="units").reindex(dates)
    wide = wide.reindex(sorted(wide.columns), axis=1)
    trading_by_day = past.groupby("date")["is_trading_day"].any().reindex(dates, fill_value=False)
    prices: FloatMatrix | None = None
    if "price_last_observed" in past.columns:
        price_wide = (
            past.pivot(index="date", columns="stock_code", values="price_last_observed")
            .reindex(dates)
            .reindex(wide.columns, axis=1)
            .ffill()
        )
        prices = price_wide.to_numpy(dtype=np.float64)
    return HistoryMatrix(
        dates=dates,
        codes=tuple(str(c) for c in wide.columns),
        values=wide.to_numpy(dtype=np.float64),
        trading=trading_by_day.to_numpy(dtype=bool),
        cutoff=cut,
        prices=prices,
    )


def closed_weekdays(
    history: HistoryMatrix, lookback_days: int = 364, threshold: float = 0.1
) -> set[int]:
    """Weekdays (Mon=0) that traded on fewer than ``threshold`` of their recent dates.

    Uses only the ``lookback_days`` up to the cutoff, so it is known at forecast time.
    """
    recent = history.dates[-lookback_days:]
    trading = history.trading[-lookback_days:]
    closed: set[int] = set()
    for weekday in range(7):
        mask = recent.dayofweek == weekday
        if mask.any() and trading[mask].mean() < threshold:
            closed.add(weekday)
    return closed


class Forecaster(ABC):
    """A model producing a (horizon x series) matrix of non-negative point forecasts."""

    name: ClassVar[str]

    @abstractmethod
    def params(self) -> dict[str, Any]:
        """JSON-serialisable configuration, recorded with every forecast."""

    def run_info(self) -> dict[str, Any]:
        """Facts about the most recent ``predict`` call (e.g. training rows); default none."""
        return {}

    @abstractmethod
    def predict(self, history: HistoryMatrix, future_dates: pd.DatetimeIndex) -> FloatMatrix:
        """Return forecasts with shape ``(len(future_dates), len(history.codes))``."""


@dataclass(frozen=True, slots=True)
class ForecastResult:
    """Long-format forecasts plus run metadata."""

    forecasts: pd.DataFrame = field(repr=False)
    metadata: dict[str, Any]


def _validate_horizon(horizon: int) -> None:
    if isinstance(horizon, bool) or not isinstance(horizon, int):
        raise ConfigurationError("horizon must be an integer")
    if not 1 <= horizon <= MAX_HORIZON:
        raise ConfigurationError(f"horizon must be within 1..{MAX_HORIZON}, got {horizon}")


def run_forecast(
    demand: pd.DataFrame,
    model: Forecaster,
    cutoff: date | pd.Timestamp,
    horizon: int,
    *,
    zero_closed_weekdays: bool = True,
) -> ForecastResult:
    """Forecast every series with history on or before ``cutoff`` for ``horizon`` days.

    With ``zero_closed_weekdays`` the forecast is set to 0 on weekdays the shop has
    (almost) never traded in the year before the cutoff — information available at the
    cutoff. Holiday closures are not known in advance and are not zeroed.
    """
    _validate_horizon(horizon)
    history = build_history(demand, cutoff)
    future = pd.date_range(history.cutoff + pd.Timedelta(days=1), periods=horizon, freq="D")
    matrix = np.asarray(model.predict(history, future), dtype=np.float64)
    expected = (horizon, len(history.codes))
    if matrix.shape != expected:
        raise DataContractError(f"{model.name} returned shape {matrix.shape}, expected {expected}")
    if not np.isfinite(matrix).all():
        raise DataContractError(f"{model.name} produced non-finite forecasts")
    matrix = np.clip(matrix, 0.0, None)
    closed = closed_weekdays(history) if zero_closed_weekdays else set()
    if closed:
        matrix[np.isin(future.dayofweek, sorted(closed))] = 0.0

    n_series, n_steps = len(history.codes), horizon
    frame = pd.DataFrame(
        {
            "stock_code": np.repeat(np.array(history.codes, dtype=object), n_steps),
            "cutoff": history.cutoff,
            "date": np.tile(future.to_numpy(), n_series),
            "step": np.tile(np.arange(1, n_steps + 1, dtype=np.int64), n_series),
            "model": model.name,
            "forecast": matrix.T.reshape(-1),
        }
    )
    frame["stock_code"] = frame["stock_code"].astype("string")
    params = model.params()
    obs = history.n_obs
    metadata: dict[str, Any] = {
        "model": model.name,
        "params": params,
        "params_hash": hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest(),
        "cutoff": history.cutoff.date().isoformat(),
        "horizon": horizon,
        "first_forecast_date": future[0].date().isoformat(),
        "last_forecast_date": future[-1].date().isoformat(),
        "training_window_start": history.dates[0].date().isoformat(),
        "training_window_end": history.cutoff.date().isoformat(),
        "series": n_series,
        "series_without_trading_history": int((obs == 0).sum()),
        "closed_weekdays_zeroed": sorted(closed),
        "run_info": model.run_info(),
    }
    _LOG.info(
        "%s: %d series x %d days from cutoff %s", model.name, n_series, horizon, metadata["cutoff"]
    )
    return ForecastResult(forecasts=frame[list(FORECAST_COLUMNS)], metadata=metadata)

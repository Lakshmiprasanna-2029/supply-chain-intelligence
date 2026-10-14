"""Origin-based (direct multi-horizon) features.

For a forecast origin ``o`` (a date index in a :class:`HistoryMatrix`) and a step
``h >= 1`` the target is units on ``o + h``. **Every feature is computed from rows with
index ``<= o``** plus the calendar attributes of the target date, which are known in
advance. Training examples use origins ``o`` with ``o + h <= cutoff``, so no target or
feature ever looks past the cutoff.

Window statistics count only observed trading days ("per trading day"), so shop closures
do not dilute averages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

import numpy as np
import numpy.typing as npt
import pandas as pd

from supply_chain.core.exceptions import ConfigurationError
from supply_chain.forecasting.base import FloatMatrix, HistoryMatrix

FEATURE_NAMES: Final = (
    "step",
    "target_day_of_week",
    "target_month",
    "target_day_of_month",
    "target_week_of_year",
    "target_weekday_trading_share",
    "mean_7",
    "mean_28",
    "mean_91",
    "std_28",
    "nonzero_share_28",
    "same_weekday_mean_4",
    "last_value",
    "days_since_last_sale",
    "age_days",
    "price_last",
    "price_ratio_91",
)

#: Feature columns treated as categorical by tree models.
CATEGORICAL_FEATURES: Final = ("target_day_of_week", "target_month")


@dataclass(frozen=True, slots=True)
class FeatureConfig:
    """Which historical origins become training examples."""

    origin_step_days: int = 7
    lookback_days: int = 364
    min_origin_history_days: int = 28

    def __post_init__(self) -> None:
        if self.origin_step_days < 1:
            raise ConfigurationError("origin_step_days must be >= 1")
        if self.lookback_days < 1:
            raise ConfigurationError("lookback_days must be >= 1")
        if self.min_origin_history_days < 1:
            raise ConfigurationError("min_origin_history_days must be >= 1")


def _cumsum0(matrix: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    out = np.zeros((matrix.shape[0] + 1, *matrix.shape[1:]), dtype=np.float64)
    np.cumsum(matrix, axis=0, out=out[1:])
    return out


def _ffill_index(mask: npt.NDArray[np.bool_]) -> npt.NDArray[np.float64]:
    """For each row, the index of the latest True at or before it (NaN if none)."""
    idx = np.where(mask, np.arange(mask.shape[0])[:, None], np.nan)
    return pd.DataFrame(idx).ffill().to_numpy(dtype=np.float64)


@dataclass(frozen=True, slots=True)
class HistoryStats:
    """Precomputed cumulative arrays for O(1) window statistics at any origin."""

    history: HistoryMatrix = field(repr=False)
    observed: npt.NDArray[np.bool_] = field(repr=False)
    cs_sum: FloatMatrix = field(repr=False)
    cs_sq: FloatMatrix = field(repr=False)
    cs_cnt: FloatMatrix = field(repr=False)
    cs_nz: FloatMatrix = field(repr=False)
    last_value: FloatMatrix = field(repr=False)
    last_sale_idx: FloatMatrix = field(repr=False)
    first_idx: npt.NDArray[np.float64] = field(repr=False)
    cs_price: FloatMatrix = field(repr=False)
    cs_price_cnt: FloatMatrix = field(repr=False)
    cs_trading_by_weekday: FloatMatrix = field(repr=False)

    @classmethod
    def from_history(cls, history: HistoryMatrix) -> HistoryStats:
        values = history.values
        observed = ~np.isnan(values) & history.trading[:, None]
        vz = np.where(observed, values, 0.0)
        prices = history.prices if history.prices is not None else np.full(values.shape, np.nan)
        has_price = ~np.isnan(prices)
        started = ~np.isnan(values)
        first = np.where(started.any(axis=0), np.argmax(started, axis=0), np.nan).astype(np.float64)
        last_value = pd.DataFrame(np.where(observed, values, np.nan)).ffill().to_numpy()
        weekday_onehot = np.zeros((len(history.dates), 7))
        weekday_onehot[np.arange(len(history.dates)), history.dates.dayofweek] = history.trading
        weekday_count = np.zeros((len(history.dates), 7))
        weekday_count[np.arange(len(history.dates)), history.dates.dayofweek] = 1.0
        return cls(
            history=history,
            observed=observed,
            cs_sum=_cumsum0(vz),
            cs_sq=_cumsum0(vz**2),
            cs_cnt=_cumsum0(observed.astype(np.float64)),
            cs_nz=_cumsum0((observed & (vz > 0)).astype(np.float64)),
            last_value=last_value,
            last_sale_idx=_ffill_index(observed & (vz > 0)),
            first_idx=first,
            cs_price=_cumsum0(np.where(has_price, prices, 0.0)),
            cs_price_cnt=_cumsum0(has_price.astype(np.float64)),
            cs_trading_by_weekday=np.stack(
                [_cumsum0(weekday_onehot), _cumsum0(weekday_count)], axis=0
            ),
        )

    def window(self, cs: FloatMatrix, origin: int, days: int) -> npt.NDArray[np.float64]:
        """Sum over rows ``(origin - days, origin]`` using a cumulative array."""
        lo = max(0, origin + 1 - days)
        return np.asarray(cs[origin + 1] - cs[lo], dtype=np.float64)


def _ratio(num: npt.NDArray[np.float64], den: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    return np.divide(num, den, out=np.full_like(num, np.nan), where=den > 0)


def origin_features(stats: HistoryStats, origin: int, steps: npt.NDArray[np.int64]) -> pd.DataFrame:
    """Feature rows for every (series, step) pair at origin index ``origin``.

    Rows are ordered step-major: all series for ``steps[0]``, then ``steps[1]`` ...; the
    returned frame has ``series_idx`` and ``step`` columns plus :data:`FEATURE_NAMES`.
    Only rows ``<= origin`` of the history are read.
    """
    h = stats.history
    n_series = len(h.codes)
    cnt7, cnt28, cnt91 = (stats.window(stats.cs_cnt, origin, d) for d in (7, 28, 91))
    sum7, sum28, sum91 = (stats.window(stats.cs_sum, origin, d) for d in (7, 28, 91))
    mean28 = _ratio(sum28, cnt28)
    var28 = _ratio(stats.window(stats.cs_sq, origin, 28), cnt28) - mean28**2
    price_last = (
        h.prices[origin] if h.prices is not None else np.full(n_series, np.nan, dtype=np.float64)
    )
    price_mean91 = _ratio(
        stats.window(stats.cs_price, origin, 91), stats.window(stats.cs_price_cnt, origin, 91)
    )
    origin_level = {
        "mean_7": _ratio(sum7, cnt7),
        "mean_28": mean28,
        "mean_91": _ratio(sum91, cnt91),
        "std_28": np.sqrt(np.clip(var28, 0.0, None)),
        "nonzero_share_28": _ratio(stats.window(stats.cs_nz, origin, 28), cnt28),
        "last_value": stats.last_value[origin],
        "days_since_last_sale": origin - stats.last_sale_idx[origin],
        "age_days": origin - stats.first_idx,
        "price_last": price_last,
        "price_ratio_91": _ratio(price_last, price_mean91),
    }
    trading_hits = stats.window(stats.cs_trading_by_weekday[0], origin, 364)
    weekday_days = stats.window(stats.cs_trading_by_weekday[1], origin, 364)
    weekday_share = _ratio(trading_hits, weekday_days)

    frames = []
    origin_date = h.dates[origin]
    for step in steps:
        target = origin_date + pd.Timedelta(days=int(step))
        lags = [7 * k for k in range(int(np.ceil(step / 7)), int(np.ceil(step / 7)) + 4)]
        refs = [origin + int(step) - lag for lag in lags]
        ref_vals = np.full((len(refs), n_series), np.nan)
        for i, ref in enumerate(refs):
            if 0 <= ref <= origin:
                ref_vals[i] = np.where(stats.observed[ref], h.values[ref], np.nan)
        finite = np.isfinite(ref_vals)
        same_weekday = _ratio(
            np.where(finite, ref_vals, 0.0).sum(axis=0), finite.sum(axis=0).astype(np.float64)
        )
        frame = pd.DataFrame(origin_level)
        frame.insert(0, "series_idx", np.arange(n_series))
        frame["step"] = int(step)
        frame["target_day_of_week"] = target.dayofweek
        frame["target_month"] = target.month
        frame["target_day_of_month"] = target.day
        frame["target_week_of_year"] = int(target.isocalendar().week)
        frame["target_weekday_trading_share"] = weekday_share[target.dayofweek]
        frame["same_weekday_mean_4"] = same_weekday
        frames.append(frame)
    out = pd.concat(frames, ignore_index=True)
    return out[["series_idx", *FEATURE_NAMES]]


def training_examples(
    stats: HistoryStats, horizon: int, config: FeatureConfig
) -> tuple[pd.DataFrame, npt.NDArray[np.float64], npt.NDArray[np.int64]]:
    """Training rows from historical origins whose targets are all ``<= cutoff``.

    Returns ``(features, target, origin_index)``. Rows are kept only when the series had
    started by the origin and the target day is an observed trading day.
    """
    last = len(stats.history.dates) - 1
    newest = last - horizon
    oldest = max(config.min_origin_history_days - 1, last - config.lookback_days)
    origins = list(range(newest, oldest - 1, -config.origin_step_days))[::-1]
    steps = np.arange(1, horizon + 1, dtype=np.int64)
    feats, targets, origin_ids = [], [], []
    for origin in origins:
        frame = origin_features(stats, origin, steps)
        target_idx = origin + frame["step"].to_numpy()
        series = frame["series_idx"].to_numpy()
        y = stats.history.values[target_idx, series]
        keep = (
            stats.observed[target_idx, series]
            & (stats.first_idx[series] <= origin)
            & np.isfinite(y)
        )
        feats.append(frame[keep])
        targets.append(y[keep])
        origin_ids.append(np.full(int(keep.sum()), origin, dtype=np.int64))
    if not feats:
        empty = pd.DataFrame(columns=["series_idx", *FEATURE_NAMES])
        return empty, np.empty(0), np.empty(0, dtype=np.int64)
    return (
        pd.concat(feats, ignore_index=True),
        np.concatenate(targets),
        np.concatenate(origin_ids),
    )

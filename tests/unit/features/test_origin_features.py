from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from supply_chain.core.exceptions import ConfigurationError
from supply_chain.features import (
    FEATURE_NAMES,
    FeatureConfig,
    HistoryStats,
    origin_features,
    training_examples,
)
from supply_chain.forecasting.base import HistoryMatrix

MON = pd.Timestamp("2011-01-03")


def history(
    values: list[list[float]],
    trading: list[bool] | None = None,
    prices: list[list[float]] | None = None,
) -> HistoryMatrix:
    """values[t][s]; dates start on a Monday."""
    arr = np.asarray(values, dtype=np.float64)
    dates = pd.date_range(MON, periods=arr.shape[0], freq="D")
    return HistoryMatrix(
        dates=dates,
        codes=tuple(f"S{i}" for i in range(arr.shape[1])),
        values=arr,
        trading=np.asarray(trading if trading is not None else [True] * arr.shape[0]),
        cutoff=dates[-1],
        prices=None if prices is None else np.asarray(prices, dtype=np.float64),
    )


def row(frame: pd.DataFrame, series: int, step: int) -> pd.Series:
    return frame[(frame["series_idx"] == series) & (frame["step"] == step)].iloc[0]


def test_window_statistics_hand_calculated() -> None:
    # 10 days, one series: 1..10, day index 8 closed (value ignored).
    values = [[float(v)] for v in range(1, 11)]
    trading = [True] * 10
    trading[8] = False
    stats = HistoryStats.from_history(history(values, trading))
    f = row(origin_features(stats, 9, np.array([1])), 0, 1)
    # last 7 calendar days = idx 3..9, minus closed idx 8 -> values 4,5,6,7,8,10
    assert f["mean_7"] == pytest.approx(np.mean([4, 5, 6, 7, 8, 10]))
    assert f["mean_28"] == pytest.approx(np.mean([1, 2, 3, 4, 5, 6, 7, 8, 10]))
    assert f["std_28"] == pytest.approx(np.std([1, 2, 3, 4, 5, 6, 7, 8, 10]))
    assert f["nonzero_share_28"] == 1.0
    assert f["last_value"] == 10
    assert f["days_since_last_sale"] == 0
    assert f["age_days"] == 9


def test_days_since_sale_age_and_missing_start() -> None:
    values = [[np.nan, 0], [np.nan, 5], [3, 0], [0, 0], [0, 0]]
    stats = HistoryStats.from_history(history(values))
    frame = origin_features(stats, 4, np.array([1]))
    s0, s1 = row(frame, 0, 1), row(frame, 1, 1)
    assert (s0["age_days"], s0["days_since_last_sale"], s0["last_value"]) == (2, 2, 0)
    assert (s1["age_days"], s1["days_since_last_sale"]) == (4, 3)
    assert s0["nonzero_share_28"] == pytest.approx(1 / 3)


def test_series_without_sales_has_nan_recency() -> None:
    stats = HistoryStats.from_history(history([[0.0], [0.0]]))
    f = row(origin_features(stats, 1, np.array([1])), 0, 1)
    assert math.isnan(f["days_since_last_sale"])
    assert f["mean_7"] == 0


def test_same_weekday_mean_and_calendar_features() -> None:
    # 21 days: value = week number (1, 2, 3). Origin = last day (Sunday, idx 20).
    values = [[float(i // 7 + 1)] for i in range(21)]
    values[14] = [30.0]  # Monday of week 3
    stats = HistoryStats.from_history(history(values))
    frame = origin_features(stats, 20, np.array([1, 8]))
    step1, step8 = row(frame, 0, 1), row(frame, 0, 8)
    # target Monday idx 21: same-weekday refs idx 14, 7, 0 (and -7 ignored)
    assert step1["same_weekday_mean_4"] == pytest.approx((30 + 2 + 1) / 3)
    # step 8 -> idx 28 (Monday): lags 14, 21, 28, 35 -> idx 14, 7, 0
    assert step8["same_weekday_mean_4"] == pytest.approx((30 + 2 + 1) / 3)
    assert step1["target_day_of_week"] == 0
    assert step1["target_month"] == 1
    assert step1["target_day_of_month"] == 24
    assert step1["target_week_of_year"] == 4
    assert step1["target_weekday_trading_share"] == 1.0
    assert list(frame.columns) == ["series_idx", *FEATURE_NAMES]


def test_price_features() -> None:
    values = [[1.0]] * 4
    prices = [[2.0], [2.0], [4.0], [4.0]]
    f = row(
        origin_features(
            HistoryStats.from_history(history(values, prices=prices)), 3, np.array([1])
        ),
        0,
        1,
    )
    assert f["price_last"] == 4.0
    assert f["price_ratio_91"] == pytest.approx(4.0 / 3.0)
    f2 = row(origin_features(HistoryStats.from_history(history(values)), 3, np.array([1])), 0, 1)
    assert math.isnan(f2["price_last"])


def test_features_ignore_rows_after_origin() -> None:
    base = [[float(i % 5)] for i in range(40)]
    changed = [list(r) for r in base]
    for i in range(25, 40):
        changed[i] = [999.0]
    a = origin_features(HistoryStats.from_history(history(base)), 24, np.arange(1, 8))
    b = origin_features(HistoryStats.from_history(history(changed)), 24, np.arange(1, 8))
    pd.testing.assert_frame_equal(a, b)


def test_training_examples_targets_never_exceed_cutoff() -> None:
    values = [[float(i % 7), float(i % 3)] for i in range(70)]
    stats = HistoryStats.from_history(history(values))
    cfg = FeatureConfig(origin_step_days=7, lookback_days=364, min_origin_history_days=14)
    x, y, origins = training_examples(stats, horizon=7, config=cfg)
    assert (origins + x["step"].to_numpy() <= 69).all()
    assert origins.min() >= 13
    assert origins.max() == 69 - 7
    assert len(np.unique(origins)) == len(range(62, 12, -7))
    # target values reproduce the source matrix
    expected = stats.history.values[origins + x["step"].to_numpy(), x["series_idx"].to_numpy()]
    np.testing.assert_array_equal(y, expected)


def test_training_examples_skip_closed_targets_and_unstarted_series() -> None:
    values = [[1.0, np.nan] for _ in range(40)]
    for i in range(35, 40):
        values[i][1] = 1.0
    trading = [i % 7 != 5 for i in range(40)]
    stats = HistoryStats.from_history(history(values, trading))
    x, _, origins = training_examples(
        stats, 3, FeatureConfig(origin_step_days=1, min_origin_history_days=7)
    )
    targets = origins + x["step"].to_numpy()
    assert all(trading[t] for t in targets)
    started = x["series_idx"] == 1
    assert (origins[started.to_numpy()] >= 35).all()


def test_training_examples_empty_when_history_too_short() -> None:
    stats = HistoryStats.from_history(history([[1.0]] * 5))
    x, y, origins = training_examples(stats, 7, FeatureConfig())
    assert x.empty
    assert len(y) == len(origins) == 0


@pytest.mark.parametrize(
    "kwargs", [{"origin_step_days": 0}, {"lookback_days": 0}, {"min_origin_history_days": 0}]
)
def test_invalid_feature_config(kwargs: dict[str, int]) -> None:
    with pytest.raises(ConfigurationError):
        FeatureConfig(**kwargs)

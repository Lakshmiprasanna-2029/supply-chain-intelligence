from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from supply_chain.core.exceptions import ConfigurationError
from supply_chain.features import FeatureConfig
from supply_chain.forecasting import (
    GradientBoostingForecaster,
    MovingAverage,
    TreeParams,
    run_forecast,
)

pytestmark = pytest.mark.integration

START = pd.Timestamp("2010-01-04")
FAST = TreeParams(learning_rate=0.1, max_iter=25, max_leaf_nodes=7, min_samples_leaf=20)


def synthetic_panel(n_series: int = 6, days: int = 210, seed: int = 7) -> pd.DataFrame:
    """Weekly-seasonal Poisson demand with Saturdays closed (deterministic)."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range(START, periods=days, freq="D")
    weekday_level = np.array([3, 4, 4, 5, 2, 0, 1], dtype=float)
    rows = []
    for s in range(n_series):
        scale = 0.5 + s
        units = rng.poisson(weekday_level[dates.dayofweek] * scale)
        units[dates.dayofweek == 5] = 0
        rows.append(
            pd.DataFrame(
                {
                    "stock_code": f"P{s:02d}",
                    "date": dates,
                    "units": units,
                    "price_last_observed": 2.0 + s,
                    "is_trading_day": dates.dayofweek != 5,
                }
            )
        )
    return pd.concat(rows, ignore_index=True)


def model(**kwargs: object) -> GradientBoostingForecaster:
    defaults: dict[str, object] = {"tree": FAST, "features": FeatureConfig(origin_step_days=7)}
    defaults.update(kwargs)
    return GradientBoostingForecaster(**defaults)  # type: ignore[arg-type]


def test_trains_and_forecasts() -> None:
    demand = synthetic_panel()
    result = run_forecast(demand, model(), START + pd.Timedelta(days=180), 14)
    info = result.metadata["run_info"]
    assert info["status"] == "trained"
    assert info["training_rows_used"] > 1000
    assert info["sparse_fallback_series"] == 0
    assert len(result.forecasts) == 6 * 14
    # learned the weekly profile: Thursday forecasts exceed Sunday forecasts on average
    by_dow = result.forecasts.groupby(result.forecasts["date"].dt.dayofweek)["forecast"].mean()
    assert by_dow[3] > by_dow[6]
    assert by_dow[5] == 0  # Saturday zeroed by the closed-weekday rule
    json.dumps(result.metadata)


def test_deterministic() -> None:
    demand = synthetic_panel()
    cutoff = START + pd.Timedelta(days=180)
    a = run_forecast(demand, model(), cutoff, 7)
    b = run_forecast(demand, model(), cutoff, 7)
    pd.testing.assert_frame_equal(a.forecasts, b.forecasts)
    assert a.metadata == b.metadata


def test_no_future_leakage() -> None:
    demand = synthetic_panel()
    cutoff = START + pd.Timedelta(days=180)
    perturbed = demand.copy()
    after = perturbed["date"] > cutoff
    perturbed.loc[after, "units"] = 10_000
    perturbed.loc[after, "price_last_observed"] = 999.0
    a = run_forecast(demand, model(), cutoff, 7).forecasts
    b = run_forecast(perturbed, model(), cutoff, 7).forecasts
    pd.testing.assert_frame_equal(a, b)


def test_sparse_series_use_fallback() -> None:
    demand = synthetic_panel()
    late_start = START + pd.Timedelta(days=170)
    newcomer = pd.DataFrame(
        {
            "stock_code": "NEW",
            "date": pd.date_range(late_start, START + pd.Timedelta(days=180), freq="D"),
            "units": 4,
            "price_last_observed": 1.0,
            "is_trading_day": True,
        }
    )
    newcomer["is_trading_day"] = newcomer["date"].dt.dayofweek != 5
    demand = pd.concat([demand, newcomer], ignore_index=True)
    cutoff = START + pd.Timedelta(days=180)
    result = run_forecast(
        demand, model(min_series_history=28), cutoff, 7, zero_closed_weekdays=False
    )
    assert result.metadata["run_info"]["sparse_fallback_series"] == 1
    ma = run_forecast(demand, MovingAverage(28), cutoff, 7, zero_closed_weekdays=False).forecasts
    got = result.forecasts[result.forecasts["stock_code"] == "NEW"]["forecast"].to_numpy()
    want = ma[ma["stock_code"] == "NEW"]["forecast"].to_numpy()
    np.testing.assert_allclose(got, want)


def test_fallback_only_with_short_history() -> None:
    demand = synthetic_panel(days=20)
    result = run_forecast(demand, model(), START + pd.Timedelta(days=19), 7)
    info = result.metadata["run_info"]
    assert info["status"] == "fallback_only"
    assert info["reason"] == "too few training rows"


def test_train_only_tuning_records_scores() -> None:
    grid = (FAST, TreeParams(learning_rate=0.2, max_iter=10, max_leaf_nodes=3, min_samples_leaf=20))
    result = run_forecast(
        synthetic_panel(), model(tune=True, tuning_grid=grid), START + pd.Timedelta(days=180), 7
    )
    info = result.metadata["run_info"]
    assert len(info["tuning_scores"]) == 2
    best = min(info["tuning_scores"], key=lambda s: s["validation_mae"])
    assert info["selected_tree"] == best["tree"]
    assert result.metadata["params"]["tune"] is True


def test_subsampling_is_seeded() -> None:
    demand = synthetic_panel()
    cutoff = START + pd.Timedelta(days=180)
    a = run_forecast(demand, model(max_train_rows=500), cutoff, 7)
    b = run_forecast(demand, model(max_train_rows=500), cutoff, 7)
    assert a.metadata["run_info"]["training_rows_used"] == 500
    pd.testing.assert_frame_equal(a.forecasts, b.forecasts)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"min_series_history": 0},
        {"max_train_rows": 10},
        {"validation_fraction": 1.0},
        {"tune": True, "tuning_grid": ()},
    ],
)
def test_invalid_configuration(kwargs: dict[str, object]) -> None:
    with pytest.raises(ConfigurationError):
        GradientBoostingForecaster(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "kwargs", [{"learning_rate": 0.0}, {"max_iter": 0}, {"l2_regularization": -1.0}]
)
def test_invalid_tree_params(kwargs: dict[str, float]) -> None:
    with pytest.raises(ConfigurationError):
        TreeParams(**kwargs)  # type: ignore[arg-type]

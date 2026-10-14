from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from supply_chain.core.exceptions import ConfigurationError, DataContractError
from supply_chain.forecasting import (
    FORECAST_COLUMNS,
    MovingAverage,
    Naive,
    SeasonalNaive,
    build_history,
    run_forecast,
)
from supply_chain.forecasting.base import closed_weekdays

START = pd.Timestamp("2011-01-03")  # Monday


def panel(
    series: dict[str, list[float]], closed: tuple[int, ...] = (), start: pd.Timestamp = START
) -> pd.DataFrame:
    rows = []
    for code, units in series.items():
        for i, u in enumerate(units):
            rows.append(
                {
                    "stock_code": code,
                    "date": start + pd.Timedelta(days=i),
                    "units": u,
                    "is_trading_day": i not in closed,
                }
            )
    return pd.DataFrame(rows)


def fc(frame: pd.DataFrame, code: str) -> list[float]:
    return frame[frame["stock_code"] == code].sort_values("step")["forecast"].tolist()


def test_naive_repeats_last_trading_value() -> None:
    demand = panel({"A": [1, 2, 3, 9]}, closed=(3,))  # day 3 closed -> last value is 3
    result = run_forecast(
        demand, Naive(), START + pd.Timedelta(days=3), 3, zero_closed_weekdays=False
    )
    assert fc(result.forecasts, "A") == [3, 3, 3]


def test_seasonal_naive_weekly() -> None:
    week1 = [1, 2, 3, 4, 5, 0, 7]
    week2 = [10, 20, 30, 40, 50, 0, 70]
    demand = panel({"A": week1 + week2})
    cutoff = START + pd.Timedelta(days=13)
    result = run_forecast(demand, SeasonalNaive(7), cutoff, 9, zero_closed_weekdays=False)
    assert fc(result.forecasts, "A") == [10, 20, 30, 40, 50, 0, 70, 10, 20]


def test_seasonal_naive_falls_back_and_respects_closed_days() -> None:
    # 3 days of history only: same-weekday-last-week is unavailable -> naive fallback.
    demand = panel({"A": [4, 0, 6]})
    result = run_forecast(
        demand, SeasonalNaive(7), START + pd.Timedelta(days=2), 2, zero_closed_weekdays=False
    )
    assert fc(result.forecasts, "A") == [6, 6]
    # If the reference day was a closed day the seasonal forecast is 0.
    demand = panel({"A": [5] * 7}, closed=(1,))
    result = run_forecast(
        demand, SeasonalNaive(7), START + pd.Timedelta(days=6), 2, zero_closed_weekdays=False
    )
    assert fc(result.forecasts, "A") == [5, 0]


def test_moving_average_over_trading_days() -> None:
    demand = panel({"A": [2, 4, 100, 6, 8]}, closed=(2,))
    cutoff = START + pd.Timedelta(days=4)
    result = run_forecast(demand, MovingAverage(3), cutoff, 2, zero_closed_weekdays=False)
    assert fc(result.forecasts, "A") == [6, 6]  # mean(4, 6, 8); closed day ignored


def test_short_history_uses_available_points() -> None:
    demand = panel({"A": [3, 5]})
    result = run_forecast(demand, MovingAverage(28), START + pd.Timedelta(days=1), 1)
    assert fc(result.forecasts, "A") == [4]


def test_all_zero_and_missing_values() -> None:
    demand = panel({"Z": [0, 0, 0], "M": [2, np.nan, 4]})
    cutoff = START + pd.Timedelta(days=2)
    for model in (Naive(), SeasonalNaive(), MovingAverage(7)):
        out = run_forecast(demand, model, cutoff, 2, zero_closed_weekdays=False).forecasts
        assert fc(out, "Z") == [0, 0]
    ma = run_forecast(demand, MovingAverage(7), cutoff, 1, zero_closed_weekdays=False).forecasts
    assert fc(ma, "M") == [3]


def test_series_starting_after_cutoff_is_omitted() -> None:
    early = panel({"A": [1, 1, 1, 1]})
    late = panel({"B": [5, 5]}, start=START + pd.Timedelta(days=2))
    demand = pd.concat([early, late], ignore_index=True)
    result = run_forecast(demand, Naive(), START + pd.Timedelta(days=1), 1)
    assert set(result.forecasts["stock_code"]) == {"A"}
    assert result.metadata["series"] == 1


def test_series_without_trading_history_forecasts_zero() -> None:
    demand = panel({"A": [7, 7]}, closed=(0, 1))
    result = run_forecast(
        demand, Naive(), START + pd.Timedelta(days=1), 1, zero_closed_weekdays=False
    )
    assert fc(result.forecasts, "A") == [0]
    assert result.metadata["series_without_trading_history"] == 1


def test_no_future_leakage() -> None:
    base = panel({"A": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], "B": [0, 0, 5, 0, 0, 5, 0, 0, 5, 0]})
    cutoff = START + pd.Timedelta(days=6)
    perturbed = base.copy()
    perturbed.loc[perturbed["date"] > cutoff, "units"] = 999
    perturbed.loc[perturbed["date"] > cutoff, "is_trading_day"] = False
    for model in (Naive(), SeasonalNaive(), MovingAverage(3)):
        a = run_forecast(base, model, cutoff, 5).forecasts
        b = run_forecast(perturbed, model, cutoff, 5).forecasts
        pd.testing.assert_frame_equal(a, b)


def test_closed_weekdays_zeroed_from_history_only() -> None:
    # Saturdays (offset 5, 12, ...) never trade in history.
    n = 28
    closed = tuple(i for i in range(n) if (START + pd.Timedelta(days=i)).dayofweek == 5)
    demand = panel({"A": [3] * n}, closed=closed)
    history = build_history(demand, START + pd.Timedelta(days=n - 1))
    assert closed_weekdays(history) == {5}
    result = run_forecast(demand, Naive(), START + pd.Timedelta(days=n - 1), 7)
    assert result.metadata["closed_weekdays_zeroed"] == [5]
    by_day = result.forecasts.set_index("date")["forecast"]
    assert by_day[by_day.index.dayofweek == 5].tolist() == [0.0]
    assert (by_day[by_day.index.dayofweek != 5] == 3).all()


def test_output_schema_and_metadata() -> None:
    demand = panel({"B": [1, 2], "A": [3, 4]})
    result = run_forecast(demand, MovingAverage(2), START + pd.Timedelta(days=1), 3)
    frame = result.forecasts
    assert tuple(frame.columns) == FORECAST_COLUMNS
    assert frame["stock_code"].tolist() == ["A"] * 3 + ["B"] * 3
    assert frame["step"].tolist() == [1, 2, 3] * 2
    assert (frame["date"] - frame["cutoff"]).dt.days.tolist() == [1, 2, 3] * 2
    assert (frame["forecast"] >= 0).all()
    meta = result.metadata
    assert meta["model"] == "moving_average"
    assert meta["params"] == {"window": 2}
    assert meta["horizon"] == 3
    assert meta["training_window_start"] == "2011-01-03"
    assert meta["training_window_end"] == meta["cutoff"] == "2011-01-04"
    assert meta["first_forecast_date"] == "2011-01-05"


def test_deterministic() -> None:
    demand = panel({"A": [1, 0, 3, 0, 5, 0, 7, 1, 1]})
    cutoff = START + pd.Timedelta(days=8)
    for model in (Naive(), SeasonalNaive(), MovingAverage(4)):
        a = run_forecast(demand, model, cutoff, 10)
        b = run_forecast(demand.sample(frac=1.0, random_state=0), model, cutoff, 10)
        pd.testing.assert_frame_equal(a.forecasts, b.forecasts)
        assert a.metadata == b.metadata


@pytest.mark.parametrize("horizon", [0, -1, 367, 2.5, True])
def test_invalid_horizon(horizon: object) -> None:
    with pytest.raises(ConfigurationError, match="horizon"):
        run_forecast(panel({"A": [1]}), Naive(), START, horizon)  # type: ignore[arg-type]


def test_cutoff_before_history() -> None:
    with pytest.raises(DataContractError, match="No demand history"):
        run_forecast(panel({"A": [1]}), Naive(), START - pd.Timedelta(days=1), 1)


def test_invalid_model_params() -> None:
    with pytest.raises(ConfigurationError):
        MovingAverage(0)
    with pytest.raises(ConfigurationError):
        SeasonalNaive(0)


def test_bad_panels() -> None:
    with pytest.raises(DataContractError, match="missing columns"):
        run_forecast(pd.DataFrame({"stock_code": ["A"]}), Naive(), START, 1)
    dup = pd.concat([panel({"A": [1]})] * 2)
    with pytest.raises(DataContractError, match="duplicate"):
        run_forecast(dup, Naive(), START, 1)


def test_model_returning_wrong_shape_rejected() -> None:
    class Broken(Naive):
        def predict(self, _history, _future_dates):  # type: ignore[no-untyped-def]
            return np.zeros((1, 1))

    with pytest.raises(DataContractError, match="shape"):
        run_forecast(panel({"A": [1], "B": [1]}), Broken(), START, 2)


def test_negative_model_output_clipped() -> None:
    class Negative(Naive):
        def predict(self, history, future_dates):  # type: ignore[no-untyped-def]
            return -np.ones((len(future_dates), len(history.codes)))

    out = run_forecast(panel({"A": [1]}), Negative(), START, 2).forecasts
    assert (out["forecast"] == 0).all()

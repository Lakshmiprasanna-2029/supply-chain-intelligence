from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from supply_chain.analysis import (
    DemandPattern,
    calendar_profile,
    classify_pattern,
    hierarchy_totals,
    pattern_counts,
    price_change_summary,
    series_summary,
    trend_summary,
)
from supply_chain.analysis.report import exploratory_summary, summary_markdown
from supply_chain.core.exceptions import DataContractError


def _panel(
    series: dict[str, list[int]], start: str = "2011-01-03", closed: tuple[int, ...] = ()
) -> pd.DataFrame:
    """Build a demand panel directly; ``closed`` holds day offsets with no trading."""
    rows = []
    for code, units in series.items():
        for i, u in enumerate(units):
            rows.append(
                {
                    "stock_code": code,
                    "date": pd.Timestamp(start) + pd.Timedelta(days=i),
                    "units": u,
                    "price_observed": 2.0 if u > 0 else np.nan,
                    "is_trading_day": i not in closed,
                }
            )
    return pd.DataFrame(rows)


@pytest.mark.parametrize(
    ("adi", "cv2", "expected"),
    [
        (1.0, 0.0, DemandPattern.SMOOTH),
        (1.31, 0.48, DemandPattern.SMOOTH),
        (1.31, 0.49, DemandPattern.ERRATIC),
        (1.32, 0.48, DemandPattern.INTERMITTENT),
        (1.32, 0.49, DemandPattern.LUMPY),
        (math.inf, math.nan, DemandPattern.NO_DEMAND),
        (2.0, math.nan, DemandPattern.NO_DEMAND),
    ],
)
def test_classify_pattern_boundaries(adi: float, cv2: float, expected: DemandPattern) -> None:
    assert classify_pattern(adi, cv2) is expected


def test_series_summary_hand_calculated() -> None:
    # A: units on 6 days, day 5 closed -> 5 trading days, sales on 2 of them.
    panel = _panel({"A": [0, 4, 0, 0, 0, 0], "B": [3, 3, 3, 3, 3, 3]}, closed=(5,))
    panel.loc[
        (panel["stock_code"] == "A") & (panel["date"] == pd.Timestamp("2011-01-05")), "units"
    ] = 2
    panel.loc[panel["units"] > 0, "price_observed"] = 2.0
    s = series_summary(panel).set_index("stock_code")
    a = s.loc["A"]
    assert (a["calendar_days"], a["trading_days"], a["sale_days"], a["total_units"]) == (6, 5, 2, 6)
    assert a["zero_share"] == pytest.approx(3 / 5)
    assert a["adi"] == pytest.approx(5 / 2)
    assert a["cv2"] == pytest.approx(1 / 9)  # sizes 4, 2: var=1, mean=3
    assert a["pattern"] == "intermittent"
    assert a["mean_units_per_trading_day"] == pytest.approx(6 / 5)
    assert a["first_sale_date"] == pd.Timestamp("2011-01-04")
    b = s.loc["B"]
    # B sells 3 units on the closed day too in this synthetic panel; still 5 trading days
    assert b["cv2"] == 0.0
    assert b["pattern"] == "smooth"


def test_all_zero_series() -> None:
    s = series_summary(_panel({"Z": [0, 0, 0]})).iloc[0]
    assert s["sale_days"] == 0
    assert math.isinf(s["adi"])
    assert math.isnan(s["cv2"])
    assert s["pattern"] == "no_demand"
    assert pd.isna(s["first_sale_date"])


def test_empty_panel_everywhere() -> None:
    empty = _panel({}).reindex(
        columns=["stock_code", "date", "units", "price_observed", "is_trading_day"]
    )
    assert series_summary(empty).empty
    assert pattern_counts(series_summary(empty)) == {p.value: 0 for p in DemandPattern}
    trend = trend_summary(empty)
    assert trend.complete_periods == 0
    assert trend.slope_units_per_period is None
    assert price_change_summary(empty).empty
    totals = hierarchy_totals(empty)
    assert totals.total_units == 0
    assert totals.reconciled


def test_trend_complete_weeks_and_slope() -> None:
    # 2011-01-03 is a Monday: three complete weeks with totals 7, 14, 21 then a partial week.
    units = [1] * 7 + [2] * 7 + [3] * 7 + [9]
    trend = trend_summary(_panel({"A": units}))
    assert trend.periods["units"].tolist() == [7, 14, 21, 9]
    assert trend.periods["is_complete"].tolist() == [True, True, True, False]
    assert trend.complete_periods == 3
    assert trend.slope_units_per_period == pytest.approx(7.0)
    assert trend.mean_units_per_period == pytest.approx(14.0)


def test_year_over_year_on_complete_months() -> None:
    days = pd.date_range("2010-01-01", "2011-01-31", freq="D")
    panel = pd.DataFrame(
        {
            "stock_code": "A",
            "date": days,
            "units": np.where(days.year == 2011, 2, 1),
            "price_observed": 1.0,
            "is_trading_day": True,
        }
    )
    yoy = trend_summary(panel).year_over_year
    assert yoy[["year", "month"]].values.tolist() == [[2011, 1]]
    assert yoy["growth"].item() == pytest.approx(1.0)


def test_calendar_profile_excludes_closed_days() -> None:
    panel = _panel({"A": [1, 2, 3, 4, 5, 6, 7]}, closed=(5,))  # Saturday closed
    profile = calendar_profile(panel)["day_of_week"].set_index("day_of_week")
    assert 5 not in profile.index
    assert profile.loc[6, "units"] == 7
    assert profile["share"].sum() == pytest.approx(1.0)
    assert profile.loc[0, "units_per_trading_day"] == 1


def test_price_change_summary() -> None:
    panel = _panel({"A": [1, 1, 0, 1, 1]})
    panel.loc[:, "price_observed"] = [2.0, 2.0, np.nan, 3.0, 1.5]
    row = price_change_summary(panel).iloc[0]
    assert (row["price_days"], row["price_changes"]) == (4, 2)
    assert row["change_share"] == pytest.approx(2 / 3)
    assert row["median_abs_change"] == pytest.approx(0.5)


def test_hierarchy_reconciles() -> None:
    panel = _panel({"A": [1, 2], "B": [5, 0]})
    totals = hierarchy_totals(panel)
    assert totals.total_units == 8
    assert totals.product_units.to_dict() == {"A": 3, "B": 5}
    assert totals.daily_units.tolist() == [6, 2]
    assert totals.reconciled


def test_missing_columns_rejected() -> None:
    with pytest.raises(DataContractError, match="missing columns"):
        series_summary(pd.DataFrame({"stock_code": ["A"]}))


def test_inputs_not_mutated() -> None:
    panel = _panel({"A": [0, 3, 1], "B": [2, 2, 2]})
    before = panel.copy(deep=True)
    exploratory_summary(panel)
    pd.testing.assert_frame_equal(panel, before)


def test_exploratory_summary_and_markdown() -> None:
    panel = _panel({"A": [1] * 14, "B": [0, 5] * 7})
    summary = exploratory_summary(panel)
    assert summary["series"] == 2
    assert summary["total_units"] == 49
    assert summary["hierarchy_reconciled"] is True
    assert summary["patterns"]["smooth"] == 1
    assert summary["weekly_trend"]["complete_weeks"] == 2
    text = summary_markdown(summary)
    assert text.startswith("# Exploratory demand summary")
    assert "not causal" in text


@pytest.mark.parametrize(("freq", "expected"), [("MS", [31, 56, 93]), ("ME", [31, 56, 93])])
def test_trend_accepts_start_and_end_anchored_months(freq: str, expected: list[int]) -> None:
    days = pd.date_range("2011-01-01", "2011-03-31", freq="D")
    panel = pd.DataFrame(
        {
            "stock_code": "A",
            "date": days,
            "units": days.month,
            "price_observed": 1.0,
            "is_trading_day": True,
        }
    )
    trend = trend_summary(panel, freq=freq)
    assert trend.periods["units"].tolist() == expected
    assert trend.periods["is_complete"].all()
    assert trend.periods["period_start"].iloc[1] == pd.Timestamp("2011-02-01")
    assert trend.periods["period_end"].iloc[1] == pd.Timestamp("2011-02-28")


def test_trend_rejects_fixed_multi_day_frequency() -> None:
    from supply_chain.core.exceptions import ConfigurationError

    panel = pd.DataFrame(
        {
            "stock_code": ["A"],
            "date": [pd.Timestamp("2011-01-03")],
            "units": [1],
            "price_observed": [1.0],
            "is_trading_day": [True],
        }
    )
    with pytest.raises(ConfigurationError, match="calendar frequency"):
        trend_summary(panel, freq="7D")
    assert trend_summary(panel, freq="D").complete_periods == 1

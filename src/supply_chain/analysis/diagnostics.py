"""Descriptive diagnostics over the daily demand panel.

All functions are pure: they take the panel produced by
``supply_chain.datasets.build_demand_dataset`` and return new frames/dataclasses. Results
describe the historical sample only; they are **not** causal findings (e.g. a weekday
effect may reflect customer mix, not the weekday itself).

Conventions: "trading days" are days on which the shop recorded any line; intermittency
statistics are computed over trading days so that shop closures are not counted as
zero demand.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

import numpy as np
import pandas as pd
from pandas.tseries.frequencies import to_offset
from pandas.tseries.offsets import Day, Tick

from supply_chain.core.exceptions import ConfigurationError, DataContractError

#: Syntetos-Boylan-Croston cut-offs (Syntetos, Boylan & Croston, 2005).
ADI_CUTOFF: Final = 1.32
CV2_CUTOFF: Final = 0.49

_REQUIRED = ("stock_code", "date", "units", "price_observed", "is_trading_day")


class DemandPattern(StrEnum):
    SMOOTH = "smooth"
    ERRATIC = "erratic"
    INTERMITTENT = "intermittent"
    LUMPY = "lumpy"
    NO_DEMAND = "no_demand"


def _require(demand: pd.DataFrame) -> None:
    missing = [c for c in _REQUIRED if c not in demand.columns]
    if missing:
        raise DataContractError(f"Demand panel is missing columns {missing}")


def classify_pattern(adi: float, cv2: float) -> DemandPattern:
    """Classify a series by average demand interval (ADI) and squared CV of sizes."""
    if not np.isfinite(adi) or not np.isfinite(cv2):
        return DemandPattern.NO_DEMAND
    if adi < ADI_CUTOFF:
        return DemandPattern.SMOOTH if cv2 < CV2_CUTOFF else DemandPattern.ERRATIC
    return DemandPattern.INTERMITTENT if cv2 < CV2_CUTOFF else DemandPattern.LUMPY


def series_summary(demand: pd.DataFrame) -> pd.DataFrame:
    """One row per series: volume, zero share, ADI, CV², pattern, sale dates, price.

    * ``zero_share`` — share of trading days with zero units.
    * ``adi`` — trading days / days with sales (``inf`` when there are no sales).
    * ``cv2`` — population variance / mean² of non-zero daily units (NaN without sales).
    """
    _require(demand)
    columns = [
        "stock_code",
        "calendar_days",
        "trading_days",
        "sale_days",
        "total_units",
        "mean_units_per_trading_day",
        "zero_share",
        "adi",
        "cv2",
        "pattern",
        "first_sale_date",
        "last_sale_date",
        "median_price",
    ]
    if demand.empty:
        return pd.DataFrame(columns=columns)
    trading = demand[demand["is_trading_day"]]
    sales = demand[demand["units"] > 0]
    by_code = demand.groupby("stock_code", observed=True)
    out = pd.DataFrame({"calendar_days": by_code.size()})
    out["trading_days"] = trading.groupby("stock_code", observed=True).size()
    sale_stats = sales.groupby("stock_code", observed=True)["units"].agg(
        sale_days="size", total_units="sum", mean_size="mean", var_size=lambda s: s.var(ddof=0)
    )
    out = out.join(sale_stats)
    out = out.fillna({"trading_days": 0, "sale_days": 0, "total_units": 0})
    out = out.astype({"trading_days": "int64", "sale_days": "int64", "total_units": "int64"})
    out["mean_units_per_trading_day"] = (out["total_units"] / out["trading_days"]).where(
        out["trading_days"] > 0
    )
    out["zero_share"] = (1 - out["sale_days"] / out["trading_days"]).where(out["trading_days"] > 0)
    out["adi"] = np.where(
        out["sale_days"] > 0, out["trading_days"] / out["sale_days"].clip(lower=1), np.inf
    )
    out["cv2"] = out["var_size"] / out["mean_size"] ** 2
    out["pattern"] = [
        classify_pattern(a, c).value for a, c in zip(out["adi"], out["cv2"], strict=True)
    ]
    dates = sales.groupby("stock_code", observed=True)["date"].agg(["min", "max"])
    out["first_sale_date"] = dates["min"]
    out["last_sale_date"] = dates["max"]
    out["median_price"] = sales.groupby("stock_code", observed=True)["price_observed"].median()
    return out.reset_index()[columns].sort_values("stock_code").reset_index(drop=True)


def pattern_counts(summary: pd.DataFrame) -> dict[str, int]:
    """Number of series per demand pattern (all patterns present, zero-filled)."""
    counts = summary["pattern"].value_counts() if not summary.empty else pd.Series(dtype=int)
    return {p.value: int(counts.get(p.value, 0)) for p in DemandPattern}


@dataclass(frozen=True, slots=True)
class TrendSummary:
    """Aggregate demand over time. ``slope`` is an OLS slope over complete periods."""

    freq: str
    periods: pd.DataFrame = field(repr=False)
    complete_periods: int
    slope_units_per_period: float | None
    mean_units_per_period: float | None
    year_over_year: pd.DataFrame = field(repr=False)


def trend_summary(demand: pd.DataFrame, freq: str = "W-SUN") -> TrendSummary:
    """Total units per period, completeness flags, linear slope and month-on-year growth.

    A period is complete when every calendar day in it lies within the panel's date range.
    Year-over-year growth compares complete calendar months with the same month one year
    earlier (``units / units_prev_year - 1``; NaN when the earlier month had zero units).
    """
    _require(demand)
    offset = to_offset(freq)
    if isinstance(offset, Tick | Day) and not (isinstance(offset, Day) and offset.n == 1):
        raise ConfigurationError(
            f"trend_summary needs a calendar frequency such as 'W-SUN' or 'MS', got {freq!r}"
        )
    empty_periods = pd.DataFrame(columns=["period_start", "period_end", "units", "is_complete"])
    empty_yoy = pd.DataFrame(columns=["year", "month", "units", "units_prev_year", "growth"])
    if demand.empty:
        return TrendSummary(freq, empty_periods, 0, None, None, empty_yoy)

    first, last = demand["date"].min(), demand["date"].max()
    daily = demand.groupby("date")["units"].sum()
    daily = daily.reindex(pd.date_range(first, last, freq="D"), fill_value=0)
    grouped = daily.resample(freq)
    periods = pd.DataFrame({"units": grouped.sum(), "days": grouped.size()})
    # Nominal period boundaries come from an extended calendar binned the same way, which
    # works for start- and end-anchored aliases alike ("W-SUN", "MS", "ME", "QS", ...).
    margin = pd.Timedelta(days=400)
    extended = pd.date_range(first - margin, last + margin, freq="D")
    bounds = pd.Series(extended, index=extended).resample(freq).agg(["min", "max"])
    bounds = bounds.reindex(periods.index)
    periods["period_start"] = bounds["min"]
    periods["period_end"] = bounds["max"]
    period_days = (periods["period_end"] - periods["period_start"]).dt.days + 1
    periods["is_complete"] = periods["days"] == period_days
    periods = periods.reset_index(drop=True)[["period_start", "period_end", "units", "is_complete"]]

    complete = periods[periods["is_complete"]]
    slope: float | None = None
    if len(complete) >= 2:
        slope = float(np.polyfit(np.arange(len(complete)), complete["units"].to_numpy(float), 1)[0])
    mean = float(complete["units"].mean()) if len(complete) else None

    monthly = daily.resample("MS").agg(["sum", "size"])
    month_index = pd.DatetimeIndex(monthly.index)
    complete_month = (monthly["size"] == month_index.days_in_month).to_numpy()
    yoy = pd.DataFrame(
        {
            "year": month_index.year[complete_month],
            "month": month_index.month[complete_month],
            "units": monthly["sum"].to_numpy()[complete_month],
        }
    )
    prev = yoy.assign(year=yoy["year"] + 1).rename(columns={"units": "units_prev_year"})
    yoy = yoy.merge(prev, on=["year", "month"], how="inner")
    yoy["growth"] = (yoy["units"] / yoy["units_prev_year"] - 1).where(yoy["units_prev_year"] > 0)
    return TrendSummary(freq, periods, len(complete), slope, mean, yoy.reset_index(drop=True))


def calendar_profile(demand: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Units by weekday and by month (all series pooled).

    ``units_per_trading_day`` divides by the number of distinct trading days in each
    bucket, so closed days do not dilute the average.
    """
    _require(demand)
    trading = demand[demand["is_trading_day"]].assign(
        day_of_week=lambda f: f["date"].dt.dayofweek, month=lambda f: f["date"].dt.month
    )
    result: dict[str, pd.DataFrame] = {}
    total = float(trading["units"].sum())
    for key in ("day_of_week", "month"):
        grouped = trading.groupby(key).agg(units=("units", "sum"), trading_days=("date", "nunique"))
        grouped["units_per_trading_day"] = grouped["units"] / grouped["trading_days"]
        grouped["share"] = grouped["units"] / total if total > 0 else np.nan
        result[key] = grouped.reset_index()
    return result


def price_change_summary(demand: pd.DataFrame, tolerance: float = 1e-9) -> pd.DataFrame:
    """Per series: observed-price days, number of changes between consecutive observations.

    A change is a relative move larger than ``tolerance`` between consecutive days with an
    observed price. ``median_abs_change`` is the median absolute relative change among
    changes (NaN when there are none).
    """
    _require(demand)
    columns = ["stock_code", "price_days", "price_changes", "change_share", "median_abs_change"]
    observed = demand.dropna(subset=["price_observed"])
    if observed.empty:
        return pd.DataFrame(columns=columns)
    observed = observed.sort_values(["stock_code", "date"])
    previous = observed.groupby("stock_code", observed=True)["price_observed"].shift()
    rel = (observed["price_observed"] / previous - 1).abs()
    observed = observed.assign(rel=rel, changed=rel > tolerance)
    grouped = observed.groupby("stock_code", observed=True)
    out = pd.DataFrame(
        {
            "price_days": grouped.size(),
            "price_changes": grouped["changed"].sum().astype("int64"),
            "median_abs_change": observed[observed["changed"]]
            .groupby("stock_code", observed=True)["rel"]
            .median(),
        }
    )
    comparisons = (out["price_days"] - 1).clip(lower=0)
    out["change_share"] = (out["price_changes"] / comparisons).where(comparisons > 0)
    return out.reset_index()[columns]


@dataclass(frozen=True, slots=True)
class HierarchyTotals:
    """Totals at each available level (total → product) and their reconciliation."""

    total_units: int
    product_units: pd.Series = field(repr=False)
    daily_units: pd.Series = field(repr=False)
    reconciled: bool


def hierarchy_totals(demand: pd.DataFrame) -> HierarchyTotals:
    """Aggregate units at total, product and daily level; check that levels reconcile."""
    _require(demand)
    total = int(demand["units"].sum())
    products = demand.groupby("stock_code", observed=True)["units"].sum().astype("int64")
    daily = demand.groupby("date")["units"].sum().astype("int64")
    reconciled = int(products.sum()) == total == int(daily.sum())
    return HierarchyTotals(total, products, daily, reconciled)

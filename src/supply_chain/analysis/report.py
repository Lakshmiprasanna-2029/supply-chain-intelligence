"""Assemble diagnostics into a JSON-serialisable summary and a Markdown digest."""

from __future__ import annotations

from typing import Any

import pandas as pd

from supply_chain.analysis.diagnostics import (
    calendar_profile,
    hierarchy_totals,
    pattern_counts,
    price_change_summary,
    series_summary,
    trend_summary,
)

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None or pd.isna(value) else round(float(value), digits)


def exploratory_summary(demand: pd.DataFrame) -> dict[str, Any]:
    """Headline descriptive statistics of a demand panel (counts and ratios only)."""
    summary = series_summary(demand)
    trend = trend_summary(demand)
    calendar = calendar_profile(demand)
    prices = price_change_summary(demand)
    hierarchy = hierarchy_totals(demand)
    weekday = calendar["day_of_week"]
    return {
        "series": len(summary),
        "rows": len(demand),
        "total_units": hierarchy.total_units,
        "hierarchy_reconciled": hierarchy.reconciled,
        "patterns": pattern_counts(summary),
        "zero_share_median": _round(summary["zero_share"].median()) if len(summary) else None,
        "adi_median": _round(summary["adi"].median()) if len(summary) else None,
        "top10_unit_share": _round(
            hierarchy.product_units.nlargest(10).sum() / hierarchy.total_units
        )
        if hierarchy.total_units
        else None,
        "weekly_trend": {
            "complete_weeks": trend.complete_periods,
            "slope_units_per_week": _round(trend.slope_units_per_period, 2),
            "mean_units_per_week": _round(trend.mean_units_per_period, 2),
        },
        "year_over_year": [
            {"year": int(y), "month": int(m), "growth": _round(float(g))}
            for y, m, g in zip(
                trend.year_over_year["year"],
                trend.year_over_year["month"],
                trend.year_over_year["growth"],
                strict=True,
            )
        ],
        "weekday_share": {
            _WEEKDAYS[int(d)]: _round(float(s))
            for d, s in zip(weekday["day_of_week"], weekday["share"], strict=True)
        },
        "price_changes": {
            "series_with_changes": int((prices["price_changes"] > 0).sum()),
            "median_change_share": _round(prices["change_share"].median()) if len(prices) else None,
        },
    }


def summary_markdown(summary: dict[str, Any]) -> str:
    lines = [
        "# Exploratory demand summary",
        "",
        "Descriptive statistics of the historical sample; not causal findings.",
        "",
        f"- Series: {summary['series']:,}; rows: {summary['rows']:,}; "
        f"units: {summary['total_units']:,}; "
        f"hierarchy reconciled: {summary['hierarchy_reconciled']}",
        f"- Demand patterns: {summary['patterns']}",
        f"- Median zero share (trading days): {summary['zero_share_median']}; "
        f"median ADI: {summary['adi_median']}",
        f"- Top-10 products' share of units: {summary['top10_unit_share']}",
        f"- Weekly trend: {summary['weekly_trend']}",
        f"- Weekday share of units: {summary['weekday_share']}",
        f"- Price changes: {summary['price_changes']}",
        "",
        "| Year | Month | YoY growth |",
        "|---|---|---|",
    ]
    lines += [f"| {r['year']} | {r['month']} | {r['growth']} |" for r in summary["year_over_year"]]
    return "\n".join(lines) + "\n"

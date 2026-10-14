"""Descriptive demand diagnostics (no causal interpretation, no plotting)."""

from supply_chain.analysis.diagnostics import (
    DemandPattern,
    calendar_profile,
    classify_pattern,
    hierarchy_totals,
    pattern_counts,
    price_change_summary,
    series_summary,
    trend_summary,
)

__all__ = [
    "DemandPattern",
    "calendar_profile",
    "classify_pattern",
    "hierarchy_totals",
    "pattern_counts",
    "price_change_summary",
    "series_summary",
    "trend_summary",
]

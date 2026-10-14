"""Reusable data quality rules for canonical Online Retail II transaction lines.

Each rule is a small function ``(frame, config) -> CheckResult``. Rules never modify the
input and report counts plus lineage references (``source_part:source_row``), not values.
Rule ids, severities and rationale are documented in ``docs/data_quality.md``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from supply_chain.core.exceptions import DataContractError
from supply_chain.data.contracts import (
    CANONICAL_COLUMNS,
    NON_NULL_COLUMNS,
    PRODUCT_STOCK_CODE_PATTERN,
    SOURCE_COLUMN_MAP,
    SOURCE_PERIOD_END_EXCLUSIVE,
    SOURCE_PERIOD_START,
)
from supply_chain.quality.report import CheckResult, Detail, QualityReport, Severity

_MAX_REFS = 5
_DEFAULT_START = pd.Timestamp(SOURCE_PERIOD_START)
_DEFAULT_END_EXCLUSIVE = pd.Timestamp(SOURCE_PERIOD_END_EXCLUSIVE)
_VALUE_COLUMNS = list(SOURCE_COLUMN_MAP.values())


@dataclass(frozen=True, slots=True)
class QualityConfig:
    """Thresholds for quality rules. Defaults reflect the documented source."""

    expected_start: pd.Timestamp | None = _DEFAULT_START
    expected_end_exclusive: pd.Timestamp | None = _DEFAULT_END_EXCLUSIVE
    max_abs_quantity: int = 10_000
    max_trading_gap_days: int = 7
    min_trading_day_coverage: float = 0.6
    max_price_ratio: float = 10.0

    def __post_init__(self) -> None:
        if self.max_abs_quantity <= 0:
            raise ValueError("max_abs_quantity must be positive")
        if self.max_trading_gap_days < 1:
            raise ValueError("max_trading_gap_days must be >= 1")
        if not 0.0 <= self.min_trading_day_coverage <= 1.0:
            raise ValueError("min_trading_day_coverage must be within [0, 1]")
        if self.max_price_ratio < 1.0:
            raise ValueError("max_price_ratio must be >= 1")
        if (
            self.expected_start is not None
            and self.expected_end_exclusive is not None
            and self.expected_start >= self.expected_end_exclusive
        ):
            raise ValueError("expected_start must be before expected_end_exclusive")


Rule = Callable[[pd.DataFrame, QualityConfig], CheckResult]


def _refs(frame: pd.DataFrame, mask: pd.Series[bool]) -> tuple[str, ...]:
    hits = frame.loc[mask, ["source_part", "source_row"]].head(_MAX_REFS)
    return tuple(f"{part}:{row}" for part, row in hits.itertuples(index=False))


def _row_result(
    rule_id: str,
    description: str,
    severity: Severity,
    frame: pd.DataFrame,
    mask: pd.Series[bool],
    details: dict[str, Detail] | None = None,
) -> CheckResult:
    affected = int(mask.sum())
    return CheckResult(
        rule_id=rule_id,
        description=description,
        severity=severity,
        passed=affected == 0,
        affected=affected,
        population=len(frame),
        details=details or {},
        row_refs=_refs(frame, mask) if affected else (),
    )


def _is_cancellation(frame: pd.DataFrame) -> pd.Series[bool]:
    return frame["invoice"].str.startswith("C").fillna(False).astype(bool)


# --------------------------------------------------------------------------- ERROR rules


def check_non_empty(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    return CheckResult(
        rule_id="schema.non_empty",
        description="dataset contains at least one row",
        severity=Severity.ERROR,
        passed=len(frame) > 0,
        affected=0 if len(frame) else 1,
        population=1,
        unit="datasets",
    )


def check_required_values(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    nulls = frame[list(NON_NULL_COLUMNS)].isna()
    details: dict[str, Detail] = {f"null_{c}": int(nulls[c].sum()) for c in NON_NULL_COLUMNS}
    return _row_result(
        "schema.required_values",
        "required columns have no missing values",
        Severity.ERROR,
        frame,
        nulls.any(axis=1),
        {k: v for k, v in details.items() if v},
    )


def check_unique_lineage_key(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    duplicated = frame.duplicated(["source_part", "source_row"], keep=False)
    return _row_result(
        "keys.unique_source_row",
        "each (source_part, source_row) appears once",
        Severity.ERROR,
        frame,
        duplicated,
    )


def check_finite_price(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    price = frame["unit_price"].astype("float64")
    return _row_result(
        "range.finite_price",
        "unit_price is a finite number",
        Severity.ERROR,
        frame,
        price.notna() & ~np.isfinite(price.fillna(0.0)),
    )


def check_expected_period(frame: pd.DataFrame, config: QualityConfig) -> CheckResult:
    ts = frame["invoice_ts"]
    mask = pd.Series(False, index=frame.index)
    details: dict[str, Detail] = {
        "expected_start": None if config.expected_start is None else str(config.expected_start),
        "expected_end_exclusive": None
        if config.expected_end_exclusive is None
        else str(config.expected_end_exclusive),
    }
    if config.expected_start is not None:
        mask |= ts < config.expected_start
    if config.expected_end_exclusive is not None:
        mask |= ts >= config.expected_end_exclusive
    return _row_result(
        "dates.expected_period",
        "timestamps fall inside the documented source period",
        Severity.ERROR,
        frame,
        mask.fillna(False).astype(bool),
        details,
    )


# --------------------------------------------------------------------------- WARNING rules


def check_exact_duplicates(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    return _row_result(
        "keys.exact_duplicate_lines",
        "no invoice line is an exact copy of an earlier line",
        Severity.WARNING,
        frame,
        frame[_VALUE_COLUMNS].duplicated(keep="first"),
    )


def check_zero_quantity(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    return _row_result(
        "range.zero_quantity",
        "quantity is non-zero",
        Severity.WARNING,
        frame,
        frame["quantity"] == 0,
    )


def check_extreme_quantity(frame: pd.DataFrame, config: QualityConfig) -> CheckResult:
    return _row_result(
        "range.extreme_quantity",
        f"|quantity| <= {config.max_abs_quantity}",
        Severity.WARNING,
        frame,
        frame["quantity"].abs() > config.max_abs_quantity,
        {"max_abs_quantity": config.max_abs_quantity},
    )


def check_negative_price(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    return _row_result(
        "range.negative_price",
        "unit_price is not negative",
        Severity.WARNING,
        frame,
        frame["unit_price"] < 0,
    )


def check_zero_price_sales(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    return _row_result(
        "range.zero_price_sale",
        "positive-quantity lines have a positive unit_price",
        Severity.WARNING,
        frame,
        (frame["quantity"] > 0) & (frame["unit_price"] == 0),
    )


def check_cancellation_sign(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    return _row_result(
        "consistency.cancellation_sign",
        "cancellation invoices ('C' prefix) have negative quantity",
        Severity.WARNING,
        frame,
        _is_cancellation(frame) & (frame["quantity"] > 0),
    )


def check_negative_outside_cancellation(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    return _row_result(
        "consistency.negative_quantity_outside_cancellation",
        "negative quantities only occur on cancellation invoices",
        Severity.WARNING,
        frame,
        ~_is_cancellation(frame) & (frame["quantity"] < 0),
    )


def check_invoice_single_timestamp(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    per_invoice = frame.groupby("invoice")["invoice_ts"].nunique()
    multi = per_invoice[per_invoice > 1].index
    return _row_result(
        "consistency.invoice_single_timestamp",
        "all lines of an invoice share one timestamp",
        Severity.WARNING,
        frame,
        frame["invoice"].isin(multi),
        {"invoices_affected": len(multi)},
    )


def check_stock_code_case(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    codes = pd.Series(frame["stock_code"].dropna().unique(), dtype="string")
    spellings = codes.groupby(codes.str.upper()).nunique()
    conflicted = set(spellings[spellings > 1].index)
    mask = frame["stock_code"].str.upper().isin(conflicted).fillna(False).astype(bool)
    return _row_result(
        "identifiers.stock_code_case_variants",
        "each stock code has a single letter-case spelling",
        Severity.WARNING,
        frame,
        mask,
        {"codes_affected": len(conflicted)},
    )


def check_returns_without_sale(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    sold = set(frame.loc[frame["quantity"] > 0, "stock_code"].dropna())
    returned = frame["quantity"] < 0
    orphan = returned & ~frame["stock_code"].isin(sold)
    return _row_result(
        "referential.returns_without_sale",
        "returned/cancelled stock codes also appear in a sale",
        Severity.WARNING,
        frame,
        orphan.fillna(False).astype(bool),
        {"codes_affected": int(frame.loc[orphan, "stock_code"].nunique())},
    )


def _trading_days(frame: pd.DataFrame) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(frame["invoice_ts"].dropna().dt.normalize().unique()).sort_values()


def check_trading_gaps(frame: pd.DataFrame, config: QualityConfig) -> CheckResult:
    days = _trading_days(frame)
    gaps = pd.Series(days[1:] - days[:-1], dtype="timedelta64[ns]").dt.days
    long_gaps = gaps[gaps > config.max_trading_gap_days]
    details: dict[str, Detail] = {
        "max_gap_days": int(gaps.max()) if len(gaps) else 0,
        "threshold_days": config.max_trading_gap_days,
    }
    if len(long_gaps):
        first = int(long_gaps.index[0])
        details["first_long_gap_start"] = days[first].date().isoformat()
    return CheckResult(
        rule_id="dates.trading_gaps",
        description=f"no gap between trading days exceeds {config.max_trading_gap_days} days",
        severity=Severity.WARNING,
        passed=long_gaps.empty,
        affected=len(long_gaps),
        population=max(len(days) - 1, 0),
        unit="day_gaps",
        details=details,
    )


def check_calendar_coverage(frame: pd.DataFrame, config: QualityConfig) -> CheckResult:
    days = _trading_days(frame)
    if len(days) == 0:
        span = 0
        coverage = 0.0
        quiet: list[str] = []
    else:
        calendar = pd.date_range(days[0], days[-1], freq="D")
        span = len(calendar)
        coverage = len(days) / span
        counts = pd.Series(days.day_name()).value_counts()
        quiet = [d for d in calendar.day_name().unique() if counts.get(d, 0) == 0]
    return CheckResult(
        rule_id="dates.calendar_coverage",
        description=f"trading days cover >= {config.min_trading_day_coverage:.0%} of the span",
        severity=Severity.WARNING,
        passed=span > 0 and coverage >= config.min_trading_day_coverage,
        affected=span - len(days),
        population=span,
        unit="calendar_days",
        details={
            "trading_days": len(days),
            "coverage": round(coverage, 4),
            "weekdays_never_traded": ",".join(sorted(quiet)) or None,
        },
    )


# --------------------------------------------------------------------------- INFO rules


def check_missing_customer(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    return _row_result(
        "completeness.customer_id",
        "customer_id is present",
        Severity.INFO,
        frame,
        frame["customer_id"].isna(),
    )


def check_missing_description(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    return _row_result(
        "completeness.description",
        "description is present",
        Severity.INFO,
        frame,
        frame["description"].isna(),
    )


def check_non_product_codes(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    is_product = frame["stock_code"].str.fullmatch(PRODUCT_STOCK_CODE_PATTERN.pattern)
    mask = ~is_product.fillna(False).astype(bool)
    return _row_result(
        "identifiers.non_product_codes",
        "stock codes are merchandise codes (5 digits + optional letters)",
        Severity.INFO,
        frame,
        mask,
        {"codes_affected": int(frame.loc[mask, "stock_code"].nunique())},
    )


def check_multiple_descriptions(frame: pd.DataFrame, _config: QualityConfig) -> CheckResult:
    per_code = frame.groupby("stock_code")["description"].nunique()
    codes = per_code[per_code > 1].index
    return _row_result(
        "identifiers.single_description",
        "each stock code has one description",
        Severity.INFO,
        frame,
        frame["stock_code"].isin(codes),
        {"codes_affected": len(codes)},
    )


def check_price_dispersion(frame: pd.DataFrame, config: QualityConfig) -> CheckResult:
    sales = frame[(frame["quantity"] > 0) & (frame["unit_price"] > 0)]
    stats = sales.groupby("stock_code")["unit_price"].agg(["min", "max"])
    wide = stats[stats["max"] > stats["min"] * config.max_price_ratio].index
    return _row_result(
        "prices.dispersion",
        f"positive sale prices per stock code vary by at most {config.max_price_ratio:g}x",
        Severity.INFO,
        frame,
        frame["stock_code"].isin(wide) & (frame["quantity"] > 0) & (frame["unit_price"] > 0),
        {"codes_affected": len(wide), "max_price_ratio": config.max_price_ratio},
    )


DEFAULT_RULES: tuple[Rule, ...] = (
    check_non_empty,
    check_required_values,
    check_unique_lineage_key,
    check_finite_price,
    check_expected_period,
    check_exact_duplicates,
    check_zero_quantity,
    check_extreme_quantity,
    check_negative_price,
    check_zero_price_sales,
    check_cancellation_sign,
    check_negative_outside_cancellation,
    check_invoice_single_timestamp,
    check_stock_code_case,
    check_returns_without_sale,
    check_trading_gaps,
    check_calendar_coverage,
    check_missing_customer,
    check_missing_description,
    check_non_product_codes,
    check_multiple_descriptions,
    check_price_dispersion,
)


def run_quality_checks(
    frame: pd.DataFrame,
    config: QualityConfig | None = None,
    dataset: str = "online_retail_ii",
    rules: tuple[Rule, ...] = DEFAULT_RULES,
) -> QualityReport:
    """Run ``rules`` against canonical transaction lines and return a report.

    Raises :class:`DataContractError` if canonical columns are missing (the frame did not
    come from ``supply_chain.data`` ingestion). The input frame is never modified.
    """
    missing = [c for c in CANONICAL_COLUMNS if c not in frame.columns]
    if missing:
        raise DataContractError(f"Quality checks need canonical columns; missing {missing}")
    cfg = config or QualityConfig()
    view = frame.copy(deep=False)
    return QualityReport(dataset=dataset, results=tuple(rule(view, cfg) for rule in rules))

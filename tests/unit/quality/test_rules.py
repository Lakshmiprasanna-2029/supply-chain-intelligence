from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
import pytest

from supply_chain.quality import QualityConfig, Severity, run_quality_checks
from supply_chain.quality import checks as c

LineFactory = Callable[..., dict[str, object]]
FrameFactory = Callable[[list[dict[str, object]]], pd.DataFrame]
CFG = QualityConfig()


def test_clean_frame_passes_everything(clean_frame: pd.DataFrame) -> None:
    report = run_quality_checks(clean_frame)
    assert not report.blocking
    assert report.failed == ()


# ---------------------------------------------------------------- ERROR rules


def test_non_empty(clean_frame: pd.DataFrame) -> None:
    assert c.check_non_empty(clean_frame, CFG).passed
    result = c.check_non_empty(clean_frame.iloc[0:0], CFG)
    assert not result.passed
    assert result.blocking


def test_required_values(clean_frame: pd.DataFrame) -> None:
    assert c.check_required_values(clean_frame, CFG).passed
    broken = clean_frame.copy()
    broken.loc[1, "country"] = None
    result = c.check_required_values(broken, CFG)
    assert (result.passed, result.affected, result.details) == (False, 1, {"null_country": 1})
    assert result.row_refs == ("p:2",)
    assert result.severity is Severity.ERROR


def test_unique_lineage_key(clean_frame: pd.DataFrame) -> None:
    assert c.check_unique_lineage_key(clean_frame, CFG).passed
    broken = clean_frame.copy()
    broken.loc[1, "source_row"] = 1
    assert c.check_unique_lineage_key(broken, CFG).affected == 2


def test_finite_price(clean_frame: pd.DataFrame) -> None:
    assert c.check_finite_price(clean_frame, CFG).passed
    broken = clean_frame.copy()
    broken.loc[0, "unit_price"] = np.inf
    assert c.check_finite_price(broken, CFG).affected == 1


def test_expected_period_bounds(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical(
        [
            line(InvoiceDate=pd.Timestamp("2009-11-30 23:59")),
            line(Invoice="2", InvoiceDate=pd.Timestamp("2009-12-01 00:00")),
            line(Invoice="3", InvoiceDate=pd.Timestamp("2011-12-09 23:59")),
            line(Invoice="4", InvoiceDate=pd.Timestamp("2011-12-10 00:00")),
        ]
    )
    result = c.check_expected_period(frame, CFG)
    assert result.affected == 2
    unbounded = QualityConfig(expected_start=None, expected_end_exclusive=None)
    assert c.check_expected_period(frame, unbounded).passed


# ---------------------------------------------------------------- WARNING rules


def test_exact_duplicates_count_extra_copies_only(
    canonical: FrameFactory, line: LineFactory
) -> None:
    frame = canonical([line(), line(), line(), line(Invoice="2")])
    result = c.check_exact_duplicates(frame, CFG)
    assert result.affected == 2
    assert result.severity is Severity.WARNING
    assert not result.blocking


def test_zero_quantity(canonical: FrameFactory, line: LineFactory) -> None:
    assert c.check_zero_quantity(canonical([line(Quantity=0)]), CFG).affected == 1


def test_extreme_quantity_boundary(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical([line(Quantity=10_000), line(Invoice="C9", Quantity=-10_001)])
    result = c.check_extreme_quantity(frame, CFG)
    assert result.affected == 1
    assert result.row_refs == ("p:2",)


def test_negative_price_and_zero_price_sale(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical(
        [line(Price=-1.0), line(Invoice="2", Price=0.0), line(Invoice="C3", Quantity=-1, Price=0)]
    )
    assert c.check_negative_price(frame, CFG).affected == 1
    assert c.check_zero_price_sales(frame, CFG).affected == 1


def test_cancellation_sign_rules(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical(
        [
            line(Invoice="C1", Quantity=-1),
            line(Invoice="C2", Quantity=3),
            line(Invoice="3", Quantity=-4),
        ]
    )
    assert c.check_cancellation_sign(frame, CFG).affected == 1
    assert c.check_negative_outside_cancellation(frame, CFG).affected == 1


def test_invoice_single_timestamp(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical(
        [
            line(InvoiceDate=pd.Timestamp("2010-06-01 10:00")),
            line(StockCode="10002", InvoiceDate=pd.Timestamp("2010-06-01 10:01")),
            line(Invoice="2"),
        ]
    )
    result = c.check_invoice_single_timestamp(frame, CFG)
    assert (result.affected, result.details["invoices_affected"]) == (2, 1)


def test_stock_code_case_variants(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical(
        [line(StockCode="10001a"), line(Invoice="2", StockCode="10001A"), line(Invoice="3")]
    )
    result = c.check_stock_code_case(frame, CFG)
    assert (result.affected, result.details["codes_affected"]) == (2, 1)


def test_returns_without_sale(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical(
        [
            line(),
            line(Invoice="C2", Quantity=-1),
            line(Invoice="C3", StockCode="99999", Quantity=-1),
        ]
    )
    result = c.check_returns_without_sale(frame, CFG)
    assert (result.affected, result.details["codes_affected"]) == (1, 1)


def test_trading_gaps(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical(
        [
            line(InvoiceDate=pd.Timestamp("2010-06-01")),
            line(Invoice="2", InvoiceDate=pd.Timestamp("2010-06-08")),
            line(Invoice="3", InvoiceDate=pd.Timestamp("2010-06-16")),
        ]
    )
    result = c.check_trading_gaps(frame, CFG)
    assert (result.affected, result.population) == (1, 2)
    assert result.details["max_gap_days"] == 8
    assert result.details["first_long_gap_start"] == "2010-06-08"
    assert result.unit == "day_gaps"


def test_calendar_coverage(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical(
        [
            line(InvoiceDate=pd.Timestamp("2010-06-01")),
            line(Invoice="2", InvoiceDate=pd.Timestamp("2010-06-04")),
        ]
    )
    result = c.check_calendar_coverage(frame, CFG)
    assert (result.passed, result.affected, result.population) == (False, 2, 4)
    assert result.details["coverage"] == 0.5
    assert c.check_calendar_coverage(frame, QualityConfig(min_trading_day_coverage=0.5)).passed


# ---------------------------------------------------------------- INFO rules


def test_info_rules(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical(
        [
            line(**{"Customer ID": None}, Invoice="9"),
            line(Description=None, Invoice="2"),
            line(StockCode="POST", Invoice="3"),
            line(Invoice="4", Description="MUG v2"),
            line(Invoice="5", Price=20.0),
        ]
    )
    assert c.check_missing_customer(frame, CFG).affected == 1
    assert c.check_missing_description(frame, CFG).affected == 1
    non_product = c.check_non_product_codes(frame, CFG)
    assert (non_product.affected, non_product.details["codes_affected"]) == (1, 1)
    multi = c.check_multiple_descriptions(frame, CFG)
    assert multi.details["codes_affected"] == 1
    dispersion = c.check_price_dispersion(frame, CFG)
    assert dispersion.details["codes_affected"] == 1
    assert all(
        r.severity is Severity.INFO and not r.blocking for r in (non_product, multi, dispersion)
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_abs_quantity": 0},
        {"max_trading_gap_days": 0},
        {"min_trading_day_coverage": 1.5},
        {"max_price_ratio": 0.5},
        {
            "expected_start": pd.Timestamp("2011-01-01"),
            "expected_end_exclusive": pd.Timestamp("2010-01-01"),
        },
    ],
)
def test_invalid_config(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="must"):
        QualityConfig(**kwargs)  # type: ignore[arg-type]

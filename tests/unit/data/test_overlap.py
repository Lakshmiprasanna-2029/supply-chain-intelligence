from __future__ import annotations

import pandas as pd
import pytest

from supply_chain.core.exceptions import DataContractError
from supply_chain.data import ingest_parts


def _row(invoice: str, ts: str, qty: int = 1) -> dict[str, object]:
    return {
        "Invoice": invoice,
        "StockCode": "10001",
        "Description": "MUG",
        "Quantity": qty,
        "InvoiceDate": pd.Timestamp(ts),
        "Price": 1.0,
        "Customer ID": 1.0,
        "Country": "UK",
    }


def test_identical_overlap_is_dropped_from_later_part() -> None:
    early = pd.DataFrame(
        [_row("1", "2010-01-01"), _row("2", "2010-01-05"), _row("3", "2010-01-06")]
    )
    late = pd.DataFrame([_row("3", "2010-01-06"), _row("2", "2010-01-05"), _row("4", "2010-01-09")])
    result = ingest_parts({"late": late, "early": early}, source_name="f")
    assert result.frame["invoice"].tolist() == ["1", "2", "3", "4"]
    assert result.summary.overlap_rows_dropped == 2
    assert [p.name for p in result.summary.parts] == ["early", "late"]
    assert [(p.rows_read, p.rows_kept) for p in result.summary.parts] == [(3, 3), (3, 1)]


def test_conflicting_overlap_raises() -> None:
    early = pd.DataFrame([_row("1", "2010-01-01"), _row("2", "2010-01-05")])
    late = pd.DataFrame([_row("2", "2010-01-05", qty=99), _row("4", "2010-01-09")])
    with pytest.raises(DataContractError, match="overlaps earlier part"):
        ingest_parts({"early": early, "late": late}, source_name="f")


def test_part_contained_in_earlier_part() -> None:
    outer = pd.DataFrame(
        [_row("1", "2010-01-01"), _row("2", "2010-01-02"), _row("3", "2010-01-09")]
    )
    inner = pd.DataFrame([_row("2", "2010-01-02")])
    result = ingest_parts({"outer": outer, "inner": inner}, source_name="f")
    assert result.summary.rows == 3
    assert result.summary.parts[1].rows_kept == 0


def test_overlap_checked_against_all_earlier_parts() -> None:
    a = pd.DataFrame([_row("1", "2010-01-01"), _row("5", "2010-01-20")])
    b = pd.DataFrame([_row("1", "2010-01-01")])
    c = pd.DataFrame([_row("6", "2010-01-10")])
    with pytest.raises(DataContractError, match="overlaps earlier part"):
        ingest_parts({"a": a, "b": b, "c": c}, source_name="f")


def test_adjacent_parts_without_overlap_keep_everything() -> None:
    early = pd.DataFrame([_row("1", "2010-01-01")])
    late = pd.DataFrame([_row("2", "2010-01-02")])
    result = ingest_parts({"a": early, "b": late}, source_name="f")
    assert result.summary.rows == 2
    assert result.summary.overlap_rows_dropped == 0

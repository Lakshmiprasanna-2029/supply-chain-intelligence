from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pandas as pd
import pytest

from supply_chain.data import ingest_parts

LineFactory = Callable[..., dict[str, object]]
FrameFactory = Callable[[list[dict[str, object]]], pd.DataFrame]


def _line(**overrides: Any) -> dict[str, object]:
    base: dict[str, object] = {
        "Invoice": "100001",
        "StockCode": "10001",
        "Description": "MUG",
        "Quantity": 2,
        "InvoiceDate": pd.Timestamp("2010-06-01 10:00"),
        "Price": 1.5,
        "Customer ID": 1.0,
        "Country": "United Kingdom",
    }
    base.update(overrides)
    return base


def _canonical(rows: list[dict[str, object]]) -> pd.DataFrame:
    return ingest_parts({"p": pd.DataFrame(rows)}, source_name="fixture").frame


@pytest.fixture
def line() -> LineFactory:
    return _line


@pytest.fixture
def canonical() -> FrameFactory:
    return _canonical


@pytest.fixture
def clean_frame() -> pd.DataFrame:
    """Two clean sales on consecutive days."""
    return _canonical(
        [
            _line(),
            _line(
                Invoice="100002",
                StockCode="10002",
                Description="CUP",
                InvoiceDate=pd.Timestamp("2010-06-02 11:00"),
            ),
        ]
    )

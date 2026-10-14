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
def worked_example() -> pd.DataFrame:
    """Hand-worked example used across tests (see test_build.py for expected values).

    Days: 06-01 Tue, 06-02 Wed, 06-03 Thu (no trading at all), 06-04 Fri.
    """
    ts = pd.Timestamp
    return _canonical(
        [
            _line(
                Invoice="1",
                StockCode="10001",
                Quantity=2,
                Price=1.5,
                InvoiceDate=ts("2010-06-01 09:00"),
            ),
            _line(
                Invoice="2",
                StockCode="10001",
                Quantity=4,
                Price=1.0,
                InvoiceDate=ts("2010-06-01 15:00"),
            ),
            _line(
                Invoice="2",
                StockCode="10002a",
                Quantity=1,
                Price=5.0,
                InvoiceDate=ts("2010-06-01 15:00"),
            ),
            _line(
                Invoice="3",
                StockCode="10002A",
                Quantity=3,
                Price=5.0,
                InvoiceDate=ts("2010-06-02 10:00"),
            ),
            _line(
                Invoice="3",
                StockCode="POST",
                Quantity=1,
                Price=18.0,
                InvoiceDate=ts("2010-06-02 10:00"),
            ),
            _line(
                Invoice="C4",
                StockCode="10001",
                Quantity=-1,
                Price=1.5,
                InvoiceDate=ts("2010-06-02 11:00"),
            ),
            _line(
                Invoice="5",
                StockCode="10001",
                Quantity=5,
                Price=2.0,
                InvoiceDate=ts("2010-06-04 09:00"),
            ),
            _line(
                Invoice="5",
                StockCode="10001",
                Quantity=5,
                Price=2.0,
                InvoiceDate=ts("2010-06-04 09:00"),
            ),
            _line(
                Invoice="6",
                StockCode="10003",
                Quantity=7,
                Price=0.0,
                InvoiceDate=ts("2010-06-04 12:00"),
            ),
        ]
    )

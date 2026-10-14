from __future__ import annotations

from collections.abc import Callable

import pandas as pd
import pytest

RawFactory = Callable[[], pd.DataFrame]


def _make_raw() -> pd.DataFrame:
    """A raw source part in the exact UCI column layout (handcrafted values)."""
    return pd.DataFrame(
        [
            {
                "Invoice": "100001",
                "StockCode": "10001",
                "Description": "MUG",
                "Quantity": 6,
                "InvoiceDate": pd.Timestamp("2010-01-04 09:15"),
                "Price": 2.5,
                "Customer ID": 90001.0,
                "Country": "United Kingdom",
            },
            {
                "Invoice": "C100002",
                "StockCode": "10002A",
                "Description": None,
                "Quantity": -1,
                "InvoiceDate": pd.Timestamp("2010-01-05 10:00"),
                "Price": 1.25,
                "Customer ID": None,
                "Country": "France",
            },
        ]
    )


@pytest.fixture
def raw_part() -> pd.DataFrame:
    return _make_raw()


@pytest.fixture
def make_raw_part() -> RawFactory:
    return _make_raw

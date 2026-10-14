"""Column contract for the UCI Online Retail II transaction table.

Source: https://archive.ics.uci.edu/dataset/502/online+retail+ii (CC BY 4.0). One row is
one invoice line of a UK-based online gift retailer, 2009-12-01 to 2011-12-09. The
workbook has two yearly sheets with identical columns.

See ``docs/data_contracts.md`` for the full contract and rationale.
"""

from __future__ import annotations

import re
from typing import Final

#: Bump when validation or canonical output changes; part of the cache key.
CONTRACT_VERSION: Final = 1

#: Source column name -> canonical column name.
SOURCE_COLUMN_MAP: Final[dict[str, str]] = {
    "Invoice": "invoice",
    "StockCode": "stock_code",
    "Description": "description",
    "Quantity": "quantity",
    "InvoiceDate": "invoice_ts",
    "Price": "unit_price",
    "Customer ID": "customer_id",
    "Country": "country",
}

#: Columns added by ingestion for lineage.
LINEAGE_COLUMNS: Final = ("source_part", "source_row")

#: Canonical output columns, in order.
CANONICAL_COLUMNS: Final = (*SOURCE_COLUMN_MAP.values(), *LINEAGE_COLUMNS)

#: Canonical columns that must never be null.
NON_NULL_COLUMNS: Final = (
    "invoice",
    "stock_code",
    "quantity",
    "invoice_ts",
    "unit_price",
    "country",
)

#: Invoice numbers: optional single-letter prefix ("C" = cancellation, "A" = bad-debt
#: adjustment in the source) followed by digits.
INVOICE_PATTERN: Final = re.compile(r"^[A-Z]?\d+$")

SUPPORTED_SUFFIXES: Final = (".xlsx", ".csv")

#: Merchandise stock codes are five digits plus an optional letter suffix (e.g. ``85123A``).
#: Everything else (``POST``, ``M``, ``BANK CHARGES``, ``AMAZONFEE``, ``DCGS0058``,
#: ``gift_0001_20``, ``TEST001`` ...) is a fee, adjustment, voucher or test line.
PRODUCT_STOCK_CODE_PATTERN: Final = re.compile(r"^\d{5}[A-Za-z]*$")

#: Period documented by the source (inclusive start, exclusive end).
SOURCE_PERIOD_START: Final = "2009-12-01"
SOURCE_PERIOD_END_EXCLUSIVE: Final = "2011-12-10"

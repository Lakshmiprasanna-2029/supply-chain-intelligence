from __future__ import annotations

from collections.abc import Callable

import pandas as pd
import pytest

from supply_chain.core.exceptions import DataContractError
from supply_chain.data import CANONICAL_COLUMNS, ingest_parts

RawFactory = Callable[[], pd.DataFrame]


def test_canonical_columns_and_types(raw_part: pd.DataFrame) -> None:
    frame = ingest_parts({"p1": raw_part}, source_name="fixture").frame
    assert tuple(frame.columns) == CANONICAL_COLUMNS
    assert frame["quantity"].dtype == "int64"
    assert frame["unit_price"].dtype == "float64"
    assert str(frame["customer_id"].dtype) == "Int64"
    assert pd.api.types.is_datetime64_dtype(frame["invoice_ts"])
    assert frame["customer_id"].isna().tolist() == [False, True]
    assert frame["source_row"].tolist() == [1, 2]
    assert set(frame["source_part"]) == {"p1"}


def test_summary_counts(raw_part: pd.DataFrame) -> None:
    s = ingest_parts({"p1": raw_part}, source_name="fixture", source_sha256="abc").summary
    assert s.rows == 2
    assert s.invoices == 2
    assert s.cancellation_lines == 1
    assert s.negative_quantity_lines == 1
    assert s.missing_customer_lines == 1
    assert s.missing_description_lines == 1
    assert s.customers == 1
    assert s.countries == 2
    assert s.first_timestamp == "2010-01-04T09:15:00"
    assert s.source_sha256 == "abc"


def test_input_not_mutated(raw_part: pd.DataFrame) -> None:
    before = raw_part.copy(deep=True)
    ingest_parts({"p1": raw_part}, source_name="fixture")
    pd.testing.assert_frame_equal(raw_part, before)


def test_text_is_stripped_and_blank_is_missing(make_raw_part: RawFactory) -> None:
    raw = make_raw_part()
    raw.loc[0, "StockCode"] = " 10001 "
    raw.loc[0, "Description"] = "   "
    frame = ingest_parts({"p": raw}, source_name="f").frame
    assert frame.loc[0, "stock_code"] == "10001"
    assert pd.isna(frame.loc[0, "description"])


def test_missing_columns_reported(raw_part: pd.DataFrame) -> None:
    with pytest.raises(DataContractError, match=r"missing required column\(s\) \['Price'\]"):
        ingest_parts({"p": raw_part.drop(columns="Price")}, source_name="f")


def test_column_names_are_whitespace_tolerant(raw_part: pd.DataFrame) -> None:
    renamed = raw_part.rename(columns={"Price": " Price "})
    assert ingest_parts({"p": renamed}, source_name="f").summary.rows == 2


def test_extra_columns_are_ignored_and_reported(raw_part: pd.DataFrame) -> None:
    result = ingest_parts({"p": raw_part.assign(Extra=1)}, source_name="f")
    assert "Extra" not in result.frame.columns
    assert result.summary.parts[0].ignored_columns == ("Extra",)


def test_empty_part_rejected(raw_part: pd.DataFrame) -> None:
    with pytest.raises(DataContractError, match="no data rows"):
        ingest_parts({"p": raw_part.iloc[0:0]}, source_name="f")


def test_no_parts_rejected() -> None:
    with pytest.raises(DataContractError, match="no source parts"):
        ingest_parts({}, source_name="f")


@pytest.mark.parametrize(
    ("column", "value", "message"),
    [
        ("Quantity", 1.5, "'Quantity' has 1 missing or non-integer"),
        ("Quantity", "abc", "'Quantity' has 1 missing or non-integer"),
        ("InvoiceDate", "not a date", "'InvoiceDate' has 1 missing or unparseable"),
        ("Price", "free", "'Price' has 1 missing or non-numeric"),
        ("Price", float("inf"), "'Price' has 1 missing or non-numeric"),
        ("Customer ID", 12.5, "'Customer ID' has 1 non-integer or non-positive"),
        ("Customer ID", -3, "'Customer ID' has 1 non-integer or non-positive"),
        ("Invoice", "12-34", "'Invoice' has 1 malformed invoice"),
        ("Invoice", None, "'invoice' has 1 missing"),
        ("StockCode", "", "'stock_code' has 1 missing"),
        ("Country", None, "'country' has 1 missing"),
    ],
)
def test_malformed_values(
    make_raw_part: RawFactory, column: str, value: object, message: str
) -> None:
    raw = make_raw_part().astype({column: object})
    raw.loc[1, column] = value
    with pytest.raises(DataContractError, match=message) as excinfo:
        ingest_parts({"p": raw}, source_name="f")
    assert "data rows 2" in str(excinfo.value)


def test_all_problems_reported_together_without_values(make_raw_part: RawFactory) -> None:
    raw = make_raw_part().astype({"Quantity": object, "Price": object})
    raw.loc[0, "Quantity"] = "secret-qty"
    raw.loc[1, "Price"] = "secret-price"
    with pytest.raises(DataContractError) as excinfo:
        ingest_parts({"p": raw}, source_name="f")
    text = str(excinfo.value)
    assert "Quantity" in text
    assert "Price" in text
    assert "secret" not in text


def test_invoice_header_conflicts_rejected(make_raw_part: RawFactory) -> None:
    raw = make_raw_part()
    raw.loc[1, "Invoice"] = "100001"
    with pytest.raises(DataContractError, match=r"more than one 'customer_id'"):
        ingest_parts({"p": raw}, source_name="f")
    raw.loc[1, "Customer ID"] = 90001.0
    with pytest.raises(DataContractError, match=r"more than one 'country'"):
        ingest_parts({"p": raw}, source_name="f")


def test_string_inputs_from_csv_are_coerced(make_raw_part: RawFactory) -> None:
    raw = make_raw_part().astype(str)
    raw.loc[1, "Customer ID"] = ""
    raw.loc[1, "Description"] = ""
    raw["InvoiceDate"] = ["2010-01-04 09:15:00", "2010-01-05 10:00:00"]
    frame = ingest_parts({"p": raw}, source_name="f").frame
    assert frame["quantity"].tolist() == [6, -1]
    assert frame["customer_id"].iloc[0] == 90001
    assert pd.isna(frame["customer_id"].iloc[1])


def test_output_is_sorted_chronologically(make_raw_part: RawFactory) -> None:
    raw = make_raw_part().iloc[::-1].reset_index(drop=True)
    frame = ingest_parts({"p": raw}, source_name="f").frame
    assert frame["invoice_ts"].is_monotonic_increasing
    assert frame["source_row"].tolist() == [2, 1]


def test_exact_duplicates_counted_not_dropped(raw_part: pd.DataFrame) -> None:
    doubled = pd.concat([raw_part, raw_part.iloc[[0]]], ignore_index=True)
    s = ingest_parts({"p": doubled}, source_name="f").summary
    assert s.rows == 3
    assert s.exact_duplicate_lines == 1


def test_summary_is_deterministic(raw_part: pd.DataFrame) -> None:
    a = ingest_parts({"p": raw_part}, source_name="f").summary.to_json()
    b = ingest_parts({"p": raw_part.copy()}, source_name="f").summary.to_json()
    assert a == b

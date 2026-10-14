from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd
import pytest

from supply_chain.core.exceptions import DataContractError, DataFileError
from supply_chain.data import file_sha256, load_transactions, read_source_parts
from supply_chain.data.cli import main

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[2] / "fixtures" / "online_retail_ii" / "sample.csv"
EXTRA_LINE = "100009,10001,TEST MUG RED,1,2010-01-09 09:00:00,2.50,90001,United Kingdom\n"


def test_csv_fixture_loads() -> None:
    result = load_transactions(FIXTURE)
    s = result.summary
    assert s.rows == 9
    assert s.invoices == 6
    assert s.cancellation_lines == 1
    assert s.adjustment_lines == 1
    assert s.exact_duplicate_lines == 1
    assert s.missing_customer_lines == 2
    assert s.missing_description_lines == 1
    assert s.source_sha256 == file_sha256(FIXTURE)
    assert result.frame.loc[0, "stock_code"] == "10001"


def test_xlsx_with_two_overlapping_sheets(tmp_path: Path) -> None:
    raw = pd.read_csv(FIXTURE, dtype=str)
    path = tmp_path / "two_sheets.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        raw.iloc[:6].to_excel(writer, sheet_name="Year A", index=False)
        raw.iloc[3:].to_excel(writer, sheet_name="Year B", index=False)
    result = load_transactions(path)
    assert result.summary.rows == 9
    assert result.summary.overlap_rows_dropped == 3
    assert list(read_source_parts(path)) == ["Year A", "Year B"]


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(DataFileError, match="not found"):
        load_transactions(tmp_path / "absent.xlsx")


def test_directory_instead_of_file(tmp_path: Path) -> None:
    with pytest.raises(DataFileError, match="directory"):
        load_transactions(tmp_path)


def test_unsupported_suffix(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(DataFileError, match="Unsupported file type"):
        load_transactions(path)


def test_corrupt_xlsx(tmp_path: Path) -> None:
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"not a zip archive")
    with pytest.raises(DataFileError, match=r"Could not read broken\.xlsx"):
        load_transactions(path)


def test_csv_with_missing_column(tmp_path: Path) -> None:
    path = tmp_path / "bad.csv"
    pd.read_csv(FIXTURE, dtype=str).drop(columns="Country").to_csv(path, index=False)
    with pytest.raises(DataContractError, match="Country"):
        load_transactions(path)


def test_cache_round_trip(tmp_path: Path) -> None:
    source = tmp_path / "sample.csv"
    shutil.copy(FIXTURE, source)
    cache = tmp_path / "cache"
    first = load_transactions(source, cache_dir=cache)
    assert len(list(cache.glob("*.parquet"))) == 1
    second = load_transactions(source, cache_dir=cache)
    pd.testing.assert_frame_equal(first.frame, second.frame)
    assert first.summary == second.summary


def test_cache_invalidated_when_file_changes(tmp_path: Path) -> None:
    source = tmp_path / "sample.csv"
    shutil.copy(FIXTURE, source)
    cache = tmp_path / "cache"
    load_transactions(source, cache_dir=cache)
    with source.open("a", encoding="utf-8") as handle:
        handle.write(EXTRA_LINE)
    assert load_transactions(source, cache_dir=cache).summary.rows == 10
    assert len(list(cache.glob("*.parquet"))) == 2


def test_cli_success_and_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(FIXTURE)]) == 0
    assert '"rows": 9' in capsys.readouterr().out
    assert main([str(tmp_path / "missing.csv")]) == 2
    assert "not found" in capsys.readouterr().err

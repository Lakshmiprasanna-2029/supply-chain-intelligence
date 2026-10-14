from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from supply_chain.core.exceptions import DataFileError
from supply_chain.data import load_transactions
from supply_chain.datasets import build_demand_dataset, load_demand_dataset, save_demand_dataset
from supply_chain.datasets.cli import main

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[2] / "fixtures" / "online_retail_ii" / "sample.csv"


def test_fixture_end_to_end_and_round_trip(tmp_path: Path) -> None:
    ingested = load_transactions(FIXTURE)
    ds = build_demand_dataset(
        ingested.frame, source_name="sample.csv", source_sha256=ingested.summary.source_sha256
    )
    # fixture: 10001 (6 + 3 on 01-04), 10002A (12 on 01-04, 12 on 01-07 + exact duplicate),
    # 10003 (24 on 01-05). POST, cancellation and adjustment lines are excluded.
    totals = ds.demand.groupby("stock_code")["units"].sum().to_dict()
    assert totals == {"10001": 9, "10002A": 24, "10003": 24}
    saved = save_demand_dataset(ds, tmp_path / "ds")
    loaded = load_demand_dataset(saved)
    pd.testing.assert_frame_equal(loaded.demand, ds.demand)
    pd.testing.assert_frame_equal(loaded.calendar, ds.calendar)
    assert loaded.metadata == ds.metadata


def test_load_rejects_incomplete_or_wrong_version(tmp_path: Path) -> None:
    ds = build_demand_dataset(load_transactions(FIXTURE).frame)
    saved = save_demand_dataset(ds, tmp_path / "ds")
    meta_path = saved / "metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["dataset_version"] = 999
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(DataFileError, match="version"):
        load_demand_dataset(saved)
    (saved / "calendar.parquet").unlink()
    with pytest.raises(DataFileError, match="missing"):
        load_demand_dataset(saved)


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "demand"
    assert main([str(FIXTURE), "--out-dir", str(out), "--top-n", "2"]) == 0
    assert json.loads(capsys.readouterr().out)["series"] == 2
    assert (out / "demand.parquet").is_file()
    assert main([str(FIXTURE), "--out-dir", str(out), "--selection-end", "2010-01-05"]) == 2
    assert "Invalid demand config" in capsys.readouterr().err

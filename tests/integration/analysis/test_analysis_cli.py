from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from supply_chain.analysis.cli import main
from supply_chain.data import load_transactions
from supply_chain.datasets import build_demand_dataset, save_demand_dataset

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[2] / "fixtures" / "online_retail_ii" / "sample.csv"


def test_cli_on_fixture_dataset(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ds = build_demand_dataset(load_transactions(FIXTURE).frame)
    saved = save_demand_dataset(ds, tmp_path / "ds")
    out = tmp_path / "analysis"
    assert main([str(saved), "--out-dir", str(out)]) == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["total_units"] == int(ds.demand["units"].sum()) == 57
    assert summary["hierarchy_reconciled"] is True
    assert summary["dataset_config_hash"] == ds.metadata.config_hash
    assert len(pd.read_csv(out / "series_summary.csv")) == 3
    assert "Exploratory demand summary" in capsys.readouterr().out


def test_cli_missing_dataset(tmp_path: Path) -> None:
    assert main([str(tmp_path / "nope"), "--out-dir", str(tmp_path / "o")]) == 2

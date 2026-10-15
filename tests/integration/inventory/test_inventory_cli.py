from __future__ import annotations

import json
from pathlib import Path

import pytest

from supply_chain.data import load_transactions
from supply_chain.datasets import build_demand_dataset, save_demand_dataset
from supply_chain.inventory.cli import main

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[2] / "fixtures" / "online_retail_ii" / "sample.csv"


def test_cli_synthetic_and_user_scenario(tmp_path: Path) -> None:
    saved = save_demand_dataset(
        build_demand_dataset(load_transactions(FIXTURE).frame), tmp_path / "ds"
    )
    out = tmp_path / "inv"
    assert main([str(saved), "--as-of", "2010-01-07", "--out-dir", str(out)]) == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["provenance"] == "synthetic"
    assert summary["value_type"] == "calculated_estimate"
    scenario = json.loads((out / "scenario.json").read_text(encoding="utf-8"))
    assert "SYNTHETIC" in scenario["description"]
    # Re-use the written scenario as a user-supplied file: provenance must be kept as written
    scenario["provenance"] = "user_supplied"
    user = tmp_path / "user.json"
    user.write_text(json.dumps(scenario), encoding="utf-8")
    assert (
        main([str(saved), "--as-of", "2010-01-07", "--scenario", str(user), "--out-dir", str(out)])
        == 0
    )
    assert (
        json.loads((out / "summary.json").read_text(encoding="utf-8"))["provenance"]
        == "user_supplied"
    )
    assert main([str(saved), "--as-of", "1999-01-01", "--out-dir", str(out)]) == 2

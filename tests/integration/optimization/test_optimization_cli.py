from __future__ import annotations

import json
from pathlib import Path

import pytest

from supply_chain.data import load_transactions
from supply_chain.datasets import build_demand_dataset, save_demand_dataset
from supply_chain.inventory.cli import main as inventory_main
from supply_chain.optimization.cli import main

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[2] / "fixtures" / "online_retail_ii" / "sample.csv"


def test_end_to_end_from_raw_file(tmp_path: Path) -> None:
    saved = save_demand_dataset(
        build_demand_dataset(load_transactions(FIXTURE).frame), tmp_path / "ds"
    )
    inv = tmp_path / "inv"
    assert inventory_main([str(saved), "--as-of", "2010-01-07", "--out-dir", str(inv)]) == 0
    out = tmp_path / "opt"
    args = [str(inv / "scenario.json"), str(inv / "recommendations.csv"), "--out-dir", str(out)]
    assert main(args) == 0
    comparison = json.loads((out / "comparison.json").read_text(encoding="utf-8"))
    assert comparison["optimized"]["recommendation_valid"] is True
    assert comparison["inputs_provenance"] == "synthetic"
    assert (out / "optimized_mip.json").is_file()
    # A zero budget with a full service floor cannot be met -> reported, exit 1, no lines
    assert main([*args, "--budget", "0", "--min-coverage", "1"]) == 1
    infeasible = json.loads((out / "optimized_mip.json").read_text(encoding="utf-8"))
    assert infeasible["status"] == "INFEASIBLE"
    assert infeasible["lines"] == []
    assert main([str(tmp_path / "missing.json"), str(inv / "recommendations.csv")]) == 2

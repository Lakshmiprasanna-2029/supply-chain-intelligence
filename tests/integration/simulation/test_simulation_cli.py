from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from supply_chain.data import load_transactions
from supply_chain.datasets import build_demand_dataset, save_demand_dataset
from supply_chain.inventory.cli import main as inventory_main
from supply_chain.simulation.cli import main

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[2] / "fixtures" / "online_retail_ii" / "sample.csv"


def test_cli_end_to_end(tmp_path: Path) -> None:
    saved = save_demand_dataset(
        build_demand_dataset(load_transactions(FIXTURE).frame), tmp_path / "ds"
    )
    inv = tmp_path / "inv"
    assert inventory_main([str(saved), "--as-of", "2010-01-07", "--out-dir", str(inv)]) == 0
    out = tmp_path / "sim"
    args = [
        str(saved),
        str(inv / "scenario.json"),
        "--as-of",
        "2010-01-07",
        "--replications",
        "20",
        "--horizon",
        "7",
        "--out-dir",
        str(out),
        "--sweep",
        "budget_multiplier",
        "0.5",
        "1",
    ]
    assert main(args) == 0
    stress = pd.read_csv(out / "stress.csv")
    assert len(stress) == 7 * 2
    assert set(stress["value_type"]) == {"simulated"}
    assert len(pd.read_csv(out / "sensitivity.csv")) == 2 * 2
    assert (
        json.loads((out / "metadata.json").read_text(encoding="utf-8"))["value_type"] == "simulated"
    )
    assert main([*args[:-4], "--sweep", "budget_multiplier"]) == 2

"""Command line: synthetic scenario + replenishment recommendations for a saved dataset.

Usage::

    python -m supply_chain.inventory.cli data/processed/demand_all --as-of 2011-11-11 \
        --top-n 50 --seed 42 --out-dir artifacts/inventory

Products are the top-N by units in the 91 days up to ``as_of`` (no later data is read).
All operational inputs are SYNTHETIC unless ``--scenario`` points to a user-supplied file.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from supply_chain.core.exceptions import SupplyChainError
from supply_chain.core.logging import configure_logging
from supply_chain.datasets import load_demand_dataset
from supply_chain.inventory.recommend import estimates_from_history, recommend_replenishment
from supply_chain.scenarios.models import load_scenario
from supply_chain.scenarios.synthetic import demand_profile, generate_synthetic_scenario


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset_dir", type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--top-n", type=int, default=50)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--scenario", type=Path, default=None, help="user-supplied scenario JSON")
    parser.add_argument("--out-dir", type=Path, default=Path("artifacts/inventory"))
    args = parser.parse_args(argv)
    configure_logging("INFO")
    try:
        demand = load_demand_dataset(args.dataset_dir).demand
        demand = demand[demand["date"] <= args.as_of.isoformat()]
        profile = demand_profile(demand, args.as_of)
        top = profile.sort_values(["mean_daily_units", "stock_code"], ascending=[False, True])
        profile = top.head(args.top_n)
        if args.scenario is not None:
            scenario = load_scenario(args.scenario)
        else:
            scenario = generate_synthetic_scenario(profile, args.as_of, seed=args.seed)
        estimates = estimates_from_history(demand, args.as_of)
        recommendations = recommend_replenishment(scenario, estimates)
    except SupplyChainError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "scenario.json").write_text(
        json.dumps(scenario.model_dump(mode="json"), indent=2, sort_keys=True), encoding="utf-8"
    )
    recommendations.to_csv(args.out_dir / "recommendations.csv", index=False)
    summary = {
        "scenario": scenario.name,
        "provenance": scenario.provenance.value,
        "items": len(recommendations),
        "items_to_order": int((recommendations["recommended_order_qty"] > 0).sum()),
        "order_value": round(float(recommendations["order_value"].sum()), 2),
        "budget": scenario.budget,
        "order_volume": round(float(recommendations["order_volume"].sum()), 2),
        "storage_capacity": scenario.storage_capacity,
        "below_reorder_point": int(recommendations["below_reorder_point"].sum()),
        "normal_approx_warnings": int(recommendations["normal_approx_warning"].sum()),
        "value_type": "calculated_estimate",
    }
    (args.out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

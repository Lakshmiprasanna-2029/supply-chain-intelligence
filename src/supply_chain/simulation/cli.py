"""Command line: run stress scenarios (and an optional sensitivity sweep).

Usage::

    python -m supply_chain.simulation.cli data/processed/demand_all \
        artifacts/inventory/scenario.json --as-of 2011-11-11 --out-dir artifacts/simulation \
        --sweep budget_multiplier 0.25 0.5 0.75 1 1.5

All outputs are SIMULATED under the documented assumptions.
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
from supply_chain.inventory.recommend import estimates_from_history
from supply_chain.scenarios.models import load_scenario
from supply_chain.simulation.engine import (
    DEFAULT_CASES,
    SimulationConfig,
    run_simulation,
    sensitivity_cases,
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset_dir", type=Path)
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--replications", type=int, default=200)
    parser.add_argument("--horizon", type=int, default=28)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--sweep", nargs="+", default=None, metavar=("PARAM", "VALUE"))
    parser.add_argument("--out-dir", type=Path, default=Path("artifacts/simulation"))
    args = parser.parse_args(argv)
    configure_logging("INFO")
    try:
        config = SimulationConfig(
            horizon_days=args.horizon, replications=args.replications, seed=args.seed
        )
        scenario = load_scenario(args.scenario)
        demand = load_demand_dataset(args.dataset_dir).demand
        codes = {i.stock_code for i in scenario.items}
        demand = demand[demand["stock_code"].isin(codes)]
        estimates = estimates_from_history(demand, args.as_of)
        results = {"stress": run_simulation(scenario, estimates, DEFAULT_CASES, config)}
        if args.sweep:
            if len(args.sweep) < 2:
                raise SupplyChainError("--sweep needs a parameter and at least one value")
            cases = sensitivity_cases(args.sweep[0], [float(v) for v in args.sweep[1:]])
            results["sensitivity"] = run_simulation(scenario, estimates, cases, config)
    except (SupplyChainError, ValueError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, frame in results.items():
        frame.to_csv(args.out_dir / f"{name}.csv", index=False)
    meta = {
        "value_type": "simulated",
        "inputs_provenance": scenario.provenance.value,
        "seed": config.seed,
        "replications": config.replications,
        "horizon_days": config.horizon_days,
        "as_of": args.as_of.isoformat(),
    }
    (args.out_dir / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    sys.stdout.write(results["stress"].to_string(index=False) + "\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

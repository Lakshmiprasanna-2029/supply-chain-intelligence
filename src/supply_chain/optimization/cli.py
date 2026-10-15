"""Command line: compare the baseline policy with the constrained optimizer.

Usage::

    python -m supply_chain.optimization.cli artifacts/inventory/scenario.json \
        artifacts/inventory/recommendations.csv --out-dir artifacts/optimization

Exit codes: 0 = optimizer produced a valid recommendation, 1 = no valid recommendation
(e.g. INFEASIBLE), 2 = bad inputs. Nothing is sent to any purchasing system.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

import pandas as pd

from supply_chain.core.exceptions import SupplyChainError
from supply_chain.core.logging import configure_logging
from supply_chain.optimization.build import compare_policies, request_from_recommendations
from supply_chain.optimization.solver import optimize, run_baseline
from supply_chain.scenarios.models import load_scenario


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scenario", type=Path)
    parser.add_argument("recommendations", type=Path)
    parser.add_argument("--min-coverage", type=float, default=0.0)
    parser.add_argument("--budget", type=float, default=None, help="override scenario budget")
    parser.add_argument("--time-limit", type=float, default=30.0)
    parser.add_argument("--out-dir", type=Path, default=Path("artifacts/optimization"))
    args = parser.parse_args(argv)
    configure_logging("INFO")
    try:
        scenario = load_scenario(args.scenario)
        recommendations = pd.read_csv(args.recommendations, dtype={"stock_code": str})
        request = request_from_recommendations(
            scenario,
            recommendations,
            min_coverage=args.min_coverage,
            budget=args.budget,
            time_limit_seconds=args.time_limit,
        )
    except (SupplyChainError, OSError, ValueError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    baseline, optimized = run_baseline(request), optimize(request)
    comparison = compare_policies(baseline, optimized)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "comparison.json").write_text(
        json.dumps(comparison, indent=2, default=str), encoding="utf-8"
    )
    for result in (baseline, optimized):
        (args.out_dir / f"{result.policy}.json").write_text(
            result.model_dump_json(indent=2), encoding="utf-8"
        )
    sys.stdout.write(json.dumps(comparison, indent=2, default=str) + "\n")
    return 0 if optimized.recommendation_valid else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

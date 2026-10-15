"""Reproducible end-to-end demo: every stage via its own tested CLI.

Usage::

    sci-demo data/raw/online_retail_ii/online_retail_II.xlsx --work-dir artifacts/demo
    python -m supply_chain.pipeline tests/fixtures/online_retail_ii/sample.csv --small

Stages: ingestion (+ parquet cache) -> data quality -> demand dataset -> diagnostics ->
rolling-origin evaluation -> synthetic-scenario inventory policy -> optimization ->
simulation. ``demo_summary.json`` lists each stage's exit code and output directory and
labels every output type (measured / calculated on synthetic inputs / simulated).
Deterministic: fixed seeds, no network access.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from supply_chain.analysis.cli import main as analysis_main
from supply_chain.core.logging import configure_logging, get_logger
from supply_chain.datasets import load_demand_dataset
from supply_chain.datasets.cli import main as dataset_main
from supply_chain.evaluation.cli import main as evaluation_main
from supply_chain.inventory.cli import main as inventory_main
from supply_chain.optimization.cli import main as optimization_main
from supply_chain.quality.cli import main as quality_main
from supply_chain.simulation.cli import main as simulation_main

_LOG = get_logger(__name__)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "source", type=Path, help="online_retail_II.xlsx or a CSV with the same columns"
    )
    parser.add_argument("--work-dir", type=Path, default=Path("artifacts/demo"))
    parser.add_argument("--small", action="store_true", help="tiny settings for fixtures / CI")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)
    configure_logging("INFO")
    work: Path = args.work_dir
    small: bool = args.small
    dataset_dir = work / "dataset"
    cache = ["--cache-dir", str(work / "interim")]

    stages: list[dict[str, object]] = []

    def run(
        name: str,
        fn: Callable[[Sequence[str]], int],
        stage_args: list[str],
        ok: tuple[int, ...] = (0,),
    ) -> bool:
        _LOG.info("Stage %s", name)
        code = fn(stage_args)
        stages.append({"stage": name, "exit_code": code, "ok": code in ok})
        return code in ok

    src = str(args.source)
    if not run("data_quality", quality_main, [src, *cache, "--out-dir", str(work / "quality")]):
        return _finish(work, stages, 1)
    if not run("demand_dataset", dataset_main, [src, *cache, "--out-dir", str(dataset_dir)]):
        return _finish(work, stages, 1)
    run("diagnostics", analysis_main, [str(dataset_dir), "--out-dir", str(work / "analysis")])
    evaluation = (
        [
            "--top-n",
            "3",
            "--horizon",
            "1",
            "--n-origins",
            "2",
            "--step-days",
            "1",
            "--models",
            "naive",
            "seasonal_naive",
            "moving_average",
        ]
        if small
        else ["--top-n", "200"]
    )
    run(
        "evaluation",
        evaluation_main,
        [src, *cache, "--out-dir", str(work / "evaluation"), *evaluation],
    )

    as_of = load_demand_dataset(dataset_dir).metadata.last_date
    if as_of is None:
        return _finish(work, stages, 1)
    inv = work / "inventory"
    if not run(
        "inventory",
        inventory_main,
        [
            str(dataset_dir),
            "--as-of",
            as_of,
            "--top-n",
            "50",
            "--seed",
            str(args.seed),
            "--out-dir",
            str(inv),
        ],
    ):
        return _finish(work, stages, 1)
    run(
        "optimization",
        optimization_main,
        [
            str(inv / "scenario.json"),
            str(inv / "recommendations.csv"),
            "--out-dir",
            str(work / "optimization"),
        ],
        ok=(0, 1),
    )
    sim = ["--replications", "20", "--horizon", "7"] if small else []
    run(
        "simulation",
        simulation_main,
        [
            str(dataset_dir),
            str(inv / "scenario.json"),
            "--as-of",
            as_of,
            "--seed",
            str(args.seed),
            "--out-dir",
            str(work / "simulation"),
            "--sweep",
            "budget_multiplier",
            "0.5",
            "1",
            "2",
            *sim,
        ],
    )
    failed = [s for s in stages if not s["ok"]]
    return _finish(work, stages, 1 if failed else 0)


def _finish(work: Path, stages: list[dict[str, object]], code: int) -> int:
    work.mkdir(parents=True, exist_ok=True)
    summary = {
        "exit_code": code,
        "stages": stages,
        "output_labels": {
            "quality": "measured counts",
            "evaluation": "measured rolling-origin backtest",
            "inventory": "calculated estimates on SYNTHETIC operational inputs",
            "optimization": "calculated plans on SYNTHETIC operational inputs",
            "simulation": "SIMULATED outcomes on SYNTHETIC operational inputs",
        },
    }
    (work / "demo_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

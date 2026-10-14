"""Command line: leakage-safe rolling-origin backtest on the real source file.

Usage::

    python -m supply_chain.evaluation.cli data/raw/online_retail_ii/online_retail_II.xlsx \
        --cache-dir data/interim --out-dir artifacts/evaluation --top-n 200

The product subset is ranked only on sales up to the *first* cutoff (``selection_end``), so
series selection does not use evaluation-period demand.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pandas as pd

from supply_chain.core.exceptions import SupplyChainError
from supply_chain.core.logging import configure_logging, get_logger
from supply_chain.data.ingestion import load_transactions
from supply_chain.datasets.demand import build_demand_dataset, make_demand_config
from supply_chain.evaluation.backtest import BacktestConfig, rolling_cutoffs, run_backtest
from supply_chain.evaluation.report import build_report, report_markdown, write_json
from supply_chain.forecasting.base import Forecaster
from supply_chain.forecasting.baselines import MovingAverage, Naive, SeasonalNaive
from supply_chain.forecasting.gbm import GradientBoostingForecaster

MODELS = {
    "naive": Naive,
    "seasonal_naive": SeasonalNaive,
    "moving_average": MovingAverage,
    "gradient_boosting": GradientBoostingForecaster,
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path)
    parser.add_argument("--cache-dir", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=Path("artifacts/evaluation"))
    parser.add_argument("--top-n", type=int, default=200)
    parser.add_argument("--horizon", type=int, default=28)
    parser.add_argument("--n-origins", type=int, default=6)
    parser.add_argument("--step-days", type=int, default=28)
    parser.add_argument("--last-cutoff", type=date.fromisoformat, default=None)
    parser.add_argument("--models", nargs="+", default=list(MODELS), choices=list(MODELS))
    parser.add_argument("--baseline", default="seasonal_naive", choices=list(MODELS))
    args = parser.parse_args(argv)
    configure_logging("INFO")
    log = get_logger("evaluation.cli")
    try:
        config = BacktestConfig(
            horizon=args.horizon,
            n_origins=args.n_origins,
            step_days=args.step_days,
            last_cutoff=args.last_cutoff,
        )
        if args.baseline not in args.models:
            raise SupplyChainError(f"baseline {args.baseline} must be one of --models")
        ingested = load_transactions(args.path, cache_dir=args.cache_dir)
        days = ingested.frame["invoice_ts"].dt.normalize()
        cutoffs = rolling_cutoffs(days.min(), days.max(), config)
        dataset = build_demand_dataset(
            ingested.frame,
            make_demand_config(top_n=args.top_n, selection_end=cutoffs[0].date()),
            source_name=ingested.summary.source_name,
            source_sha256=ingested.summary.source_sha256,
        )
        models: list[Forecaster] = [MODELS[name]() for name in args.models]
        result = run_backtest(dataset.demand, models, config, progress=log.info)
    except SupplyChainError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    report = build_report(result, dataset.demand, args.baseline, dataset.metadata.to_dict())
    args.out_dir.mkdir(parents=True, exist_ok=True)
    result.predictions.to_parquet(args.out_dir / "predictions.parquet", index=False)
    (args.out_dir / "metrics.json").write_text(write_json(report), encoding="utf-8")
    (args.out_dir / "report.md").write_text(report_markdown(report), encoding="utf-8")
    pd.DataFrame(report["by_step"]).to_csv(args.out_dir / "metrics_by_step.csv", index=False)
    sys.stdout.write(report_markdown(report))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

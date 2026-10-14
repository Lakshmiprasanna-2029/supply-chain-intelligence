"""Deterministic evaluation report (JSON + Markdown) from a backtest result."""

from __future__ import annotations

import json
import math
from typing import Any

import pandas as pd

from supply_chain.evaluation.backtest import (
    BacktestResult,
    compare_to_baseline,
    summarise,
    total_level,
)


def _clean(value: Any) -> Any:
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, pd.Timestamp):
        return value.date().isoformat()
    if hasattr(value, "item"):
        return _clean(value.item())
    return value


def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return [{str(k): _clean(v) for k, v in row.items()} for row in frame.to_dict(orient="records")]


def build_report(
    result: BacktestResult,
    demand: pd.DataFrame,
    baseline: str,
    dataset_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    preds = result.predictions
    overall = summarise(preds, ["model"])
    coverage = (
        preds[preds["model"] == preds["model"].iloc[0]]
        .groupby("cutoff")["stock_code"]
        .nunique()
        .rename("series")
        .reset_index()
    )
    return {
        "measured": True,
        "evaluation": "rolling-origin backtest; product level = stock_code x day",
        "config": result.config.to_dict(),
        "cutoffs": [c.date().isoformat() for c in result.cutoffs],
        "coverage": _records(coverage),
        "rows_per_model": int(len(preds) / preds["model"].nunique()),
        "baseline": baseline,
        "product_level": _records(overall),
        "total_level": _records(total_level(preds, demand, result.config)),
        "by_step": _records(summarise(preds, ["model", "step"])),
        "by_cutoff": _records(summarise(preds, ["model", "cutoff"])),
        "comparison": _records(compare_to_baseline(overall, baseline)),
        "runs": list(result.runs),
        "dataset": dataset_metadata or {},
    }


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def report_markdown(report: dict[str, Any]) -> str:
    cfg = report["config"]
    lines = [
        "# Forecast evaluation (measured rolling-origin backtest)",
        "",
        f"- Cutoffs: {', '.join(report['cutoffs'])}; horizon {cfg['horizon']} days; "
        f"step {cfg['step_days']} days",
        f"- Rows scored per model: {report['rows_per_model']:,}; baseline: `{report['baseline']}`",
        "- MAE/RMSE/bias in units per series-day; WAPE = sum|e|/sum(actual); "
        "MASE vs in-sample seasonal-naive (lag "
        f"{cfg['mase_season']}), averaged over defined (series, cutoff) pairs.",
        "",
        "## Product level (stock_code x day)",
        "",
        "| Model | MAE | RMSE | WAPE | Bias | MASE | MASE defined | MAE ratio vs baseline |",
        "|---|---|---|---|---|---|---|---|",
    ]
    ratios = {r["model"]: r["mae_ratio"] for r in report["comparison"]}
    for r in report["product_level"]:
        lines.append(
            f"| {r['model']} | {_fmt(r['mae'])} | {_fmt(r['rmse'])} | {_fmt(r['wape'])} | "
            f"{_fmt(r['bias'])} | {_fmt(r['mase_mean'])} | {_fmt(r['mase_defined_share'], 2)} | "
            f"{_fmt(ratios.get(r['model']))} |"
        )
    lines += [
        "",
        "## Total level (all series summed per day)",
        "",
        "| Model | MAE | RMSE | WAPE | Bias | MASE |",
        "|---|---|---|---|---|---|",
    ]
    for r in report["total_level"]:
        lines.append(
            f"| {r['model']} | {_fmt(r['mae'], 1)} | {_fmt(r['rmse'], 1)} | {_fmt(r['wape'])} | "
            f"{_fmt(r['bias'], 1)} | {_fmt(r['mase_mean'])} |"
        )
    lines += [
        "",
        "## Product-level WAPE by cutoff",
        "",
        "| Cutoff | " + " | ".join(r["model"] for r in report["product_level"]) + " |",
        "|---|" + "---|" * len(report["product_level"]),
    ]
    by_cut = pd.DataFrame(report["by_cutoff"])
    for cutoff, group in by_cut.groupby("cutoff", sort=True):
        values = dict(zip(group["model"], group["wape"], strict=True))
        lines.append(
            f"| {cutoff} | "
            + " | ".join(_fmt(values.get(r["model"])) for r in report["product_level"])
            + " |"
        )
    return "\n".join(lines) + "\n"


def write_json(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2, sort_keys=True, default=str)

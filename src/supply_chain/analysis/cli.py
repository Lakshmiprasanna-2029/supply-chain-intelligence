"""Command line: write exploratory diagnostics for a saved demand dataset.

Usage::

    python -m supply_chain.analysis.cli data/processed/demand_all --out-dir artifacts/analysis
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from supply_chain.analysis.diagnostics import series_summary
from supply_chain.analysis.report import exploratory_summary, summary_markdown
from supply_chain.core.exceptions import SupplyChainError
from supply_chain.core.logging import configure_logging
from supply_chain.datasets import load_demand_dataset


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset_dir", type=Path)
    parser.add_argument("--out-dir", type=Path, default=Path("artifacts/analysis"))
    args = parser.parse_args(argv)
    configure_logging("INFO")
    try:
        dataset = load_demand_dataset(args.dataset_dir)
    except SupplyChainError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    summary = exploratory_summary(dataset.demand)
    summary["dataset_config_hash"] = dataset.metadata.config_hash
    summary["source_sha256"] = dataset.metadata.source_sha256
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8"
    )
    (args.out_dir / "summary.md").write_text(summary_markdown(summary), encoding="utf-8")
    series_summary(dataset.demand).to_csv(args.out_dir / "series_summary.csv", index=False)
    sys.stdout.write(summary_markdown(summary))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

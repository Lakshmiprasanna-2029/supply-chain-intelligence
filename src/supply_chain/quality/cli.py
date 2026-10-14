"""Command line: run data quality checks and write JSON + Markdown reports.

Usage::

    python -m supply_chain.quality.cli data/raw/online_retail_ii/online_retail_II.xlsx \
        --cache-dir data/interim --out-dir artifacts/quality

Exit codes: 0 = no blocking errors, 1 = blocking errors found, 2 = data could not be read.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from supply_chain.core.exceptions import DataError
from supply_chain.core.logging import configure_logging
from supply_chain.data.ingestion import load_transactions
from supply_chain.quality.checks import run_quality_checks


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path)
    parser.add_argument("--cache-dir", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=Path("artifacts/quality"))
    args = parser.parse_args(argv)
    configure_logging("INFO")
    try:
        frame = load_transactions(args.path, cache_dir=args.cache_dir).frame
    except DataError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    report = run_quality_checks(frame, dataset=args.path.name)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "quality_report.json").write_text(report.to_json(), encoding="utf-8")
    (args.out_dir / "quality_report.md").write_text(report.to_markdown(), encoding="utf-8")
    sys.stdout.write(report.to_markdown())
    return 1 if report.blocking else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

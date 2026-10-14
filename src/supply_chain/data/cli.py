"""Command line: validate a local Online Retail II file and print its ingestion summary.

Usage::

    python -m supply_chain.data.cli data/raw/online_retail_ii/online_retail_II.xlsx \
        --cache-dir data/interim
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from supply_chain.core.exceptions import DataError
from supply_chain.core.logging import configure_logging
from supply_chain.data.ingestion import load_transactions


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path, help="online_retail_II.xlsx or a CSV export")
    parser.add_argument("--cache-dir", type=Path, default=None, help="parquet cache directory")
    args = parser.parse_args(argv)
    configure_logging("INFO")
    try:
        result = load_transactions(args.path, cache_dir=args.cache_dir)
    except DataError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    sys.stdout.write(result.summary.to_json() + "\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

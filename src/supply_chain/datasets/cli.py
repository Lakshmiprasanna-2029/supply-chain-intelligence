"""Command line: build and save the canonical daily demand dataset.

Usage::

    python -m supply_chain.datasets.cli data/raw/online_retail_ii/online_retail_II.xlsx \
        --cache-dir data/interim --out-dir data/processed/demand_top50 \
        --top-n 50 --selection-end 2011-06-30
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
from supply_chain.data.ingestion import load_transactions
from supply_chain.datasets.demand import (
    build_demand_dataset,
    make_demand_config,
    save_demand_dataset,
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path)
    parser.add_argument("--cache-dir", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--start-date", type=date.fromisoformat, default=None)
    parser.add_argument("--end-date", type=date.fromisoformat, default=None)
    parser.add_argument("--top-n", type=int, default=None)
    parser.add_argument("--selection-end", type=date.fromisoformat, default=None)
    parser.add_argument("--country", action="append", default=None, dest="countries")
    args = parser.parse_args(argv)
    configure_logging("INFO")
    try:
        config = make_demand_config(
            start_date=args.start_date,
            end_date=args.end_date,
            top_n=args.top_n,
            selection_end=args.selection_end,
            countries=tuple(args.countries) if args.countries else None,
        )
        ingested = load_transactions(args.path, cache_dir=args.cache_dir)
        dataset = build_demand_dataset(
            ingested.frame,
            config,
            source_name=ingested.summary.source_name,
            source_sha256=ingested.summary.source_sha256,
        )
    except SupplyChainError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    save_demand_dataset(dataset, args.out_dir)
    sys.stdout.write(json.dumps(dataset.metadata.to_dict(), indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

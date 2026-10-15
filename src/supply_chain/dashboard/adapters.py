"""Streamlit-free adapter layer for the dashboard.

Responsibilities: locate artifacts, load them into typed :class:`Loaded` results with an
explicit state (``ok`` / ``missing`` / ``error``), and reshape data for display. It performs
**no business calculations**: forecasts come from :class:`DecisionService`, metrics from the
Phase 07 artifacts, recommendations/plans/simulations from their CLIs' outputs.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Any

import pandas as pd

from supply_chain.core.exceptions import SupplyChainError
from supply_chain.datasets import DemandDataset, load_demand_dataset
from supply_chain.services.decision import DecisionService
from supply_chain.services.schemas import (
    MAX_HISTORY_DAYS,
    ForecastRequest,
    ModelName,
    SeriesHistory,
)


class LoadState(StrEnum):
    OK = "ok"
    MISSING = "missing"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class Loaded[T]:
    state: LoadState
    value: T | None = None
    message: str = ""
    source: str = ""

    @property
    def ok(self) -> bool:
        return self.state is LoadState.OK and self.value is not None


@dataclass(frozen=True, slots=True)
class DashboardPaths:
    dataset_dir: Path
    artifacts_dir: Path

    @classmethod
    def from_env(cls) -> DashboardPaths:
        data_dir = Path(os.environ.get("SCI_DATA_DIR", "data"))
        return cls(
            dataset_dir=Path(
                os.environ.get("SCI_DASHBOARD_DATASET", str(data_dir / "processed" / "demand_all"))
            ),
            artifacts_dir=Path(os.environ.get("SCI_ARTIFACTS_DIR", "artifacts")),
        )


def _missing(path: Path, how: str) -> Loaded[Any]:
    return Loaded(
        LoadState.MISSING, message=f"Not found: {path}. Generate it with: {how}", source=str(path)
    )


def _guard(path: Path, how: str, loader: Any) -> Loaded[Any]:
    if not path.exists():
        return _missing(path, how)
    try:
        return Loaded(LoadState.OK, loader(path), source=str(path))
    except (SupplyChainError, OSError, ValueError, KeyError) as exc:
        return Loaded(
            LoadState.ERROR, message=f"Could not load {path.name}: {exc}", source=str(path)
        )


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_dataset(paths: DashboardPaths) -> Loaded[DemandDataset]:
    return _guard(
        paths.dataset_dir,
        "python -m supply_chain.datasets.cli ... --out-dir <dir>",
        load_demand_dataset,
    )


def load_evaluation(paths: DashboardPaths) -> Loaded[dict[str, Any]]:
    return _guard(
        paths.artifacts_dir / "evaluation" / "metrics.json",
        "python -m supply_chain.evaluation.cli ...",
        _json,
    )


def load_inventory(paths: DashboardPaths) -> Loaded[dict[str, Any]]:
    base = paths.artifacts_dir / "inventory"

    def read(_: Path) -> dict[str, Any]:
        return {
            "scenario": _json(base / "scenario.json"),
            "summary": _json(base / "summary.json"),
            "recommendations": pd.read_csv(base / "recommendations.csv", dtype={"stock_code": str}),
        }

    return _guard(base / "recommendations.csv", "python -m supply_chain.inventory.cli ...", read)


def load_optimization(paths: DashboardPaths) -> Loaded[dict[str, Any]]:
    base = paths.artifacts_dir / "optimization"

    def read(_: Path) -> dict[str, Any]:
        return {
            "comparison": _json(base / "comparison.json"),
            "optimized": _json(base / "optimized_mip.json"),
            "baseline": _json(base / "baseline_order_up_to.json"),
        }

    return _guard(base / "comparison.json", "python -m supply_chain.optimization.cli ...", read)


def load_simulation(paths: DashboardPaths) -> Loaded[dict[str, Any]]:
    base = paths.artifacts_dir / "simulation"

    def read(_: Path) -> dict[str, Any]:
        out: dict[str, Any] = {
            "stress": pd.read_csv(base / "stress.csv"),
            "metadata": _json(base / "metadata.json"),
        }
        sweep = base / "sensitivity.csv"
        out["sensitivity"] = pd.read_csv(sweep) if sweep.exists() else None
        return out

    return _guard(base / "stress.csv", "python -m supply_chain.simulation.cli ...", read)


def top_products(dataset: DemandDataset, n: int = 50) -> list[str]:
    """Display helper: product codes ordered by total units (descending), then code."""
    products = dataset.products.sort_values(["total_units", "stock_code"], ascending=[False, True])
    return [str(c) for c in products["stock_code"].head(n)]


def series_history(dataset: DemandDataset, stock_code: str, cutoff: date) -> SeriesHistory:
    """Reshape one product's panel rows up to ``cutoff`` into a service request series."""
    rows = dataset.demand[
        (dataset.demand["stock_code"] == stock_code)
        & (dataset.demand["date"] <= pd.Timestamp(cutoff))
    ].sort_values("date")
    if rows.empty:
        raise SupplyChainError(f"No history for {stock_code} on or before {cutoff}")
    rows = rows.tail(MAX_HISTORY_DAYS)
    prices = rows["price_last_observed"].astype(float)
    return SeriesHistory(
        stock_code=stock_code,
        start_date=rows["date"].iloc[0].date(),
        units=[float(u) for u in rows["units"]],
        trading=[bool(t) for t in rows["is_trading_day"]],
        prices=[None if pd.isna(p) else float(p) for p in prices],
    )


def forecast_product(
    service: DecisionService,
    dataset: DemandDataset,
    stock_code: str,
    model: ModelName,
    cutoff: date,
    horizon: int,
) -> dict[str, Any]:
    """Run the tested forecast service for one product and attach actuals when available."""
    request = ForecastRequest(
        series=[series_history(dataset, stock_code, cutoff)],
        model=model,
        cutoff=cutoff,
        horizon=horizon,
    )
    response = service.forecast(request)
    forecasts = pd.DataFrame(response["result"]["forecasts"])
    forecasts["date"] = pd.to_datetime(forecasts["date"])
    actual = dataset.demand[dataset.demand["stock_code"] == stock_code][["date", "units"]]
    response["chart"] = forecasts[["date", "forecast"]].merge(actual, on="date", how="left")
    return response


def history_chart(
    dataset: DemandDataset, stock_code: str, cutoff: date, days: int = 120
) -> pd.DataFrame:
    rows = dataset.demand[dataset.demand["stock_code"] == stock_code]
    rows = rows[rows["date"] <= pd.Timestamp(cutoff)].tail(days)
    return rows[["date", "units"]].rename(columns={"units": "history"})

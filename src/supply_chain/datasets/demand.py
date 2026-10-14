"""Transform canonical transaction lines into a daily demand panel.

Grain: one row per ``(stock_code, date)`` from the product's first observed sale (within
the window) to the window end, with zero-filled demand on days without sales. Every
transformation is *causal*: the value for date ``d`` depends only on lines dated ``<= d``,
with one documented exception — ``top_n`` product selection, which ranks products by units
sold up to ``selection_end`` (set it to the first forecast origin for backtests).

See ``docs/demand_dataset.md`` for the demand definition and its rationale.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Final, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

import supply_chain
from supply_chain.core.exceptions import ConfigurationError, DataContractError, DataFileError
from supply_chain.core.logging import get_logger
from supply_chain.data.contracts import CANONICAL_COLUMNS, PRODUCT_STOCK_CODE_PATTERN

_LOG = get_logger(__name__)

#: Demand panel columns, in order.
DEMAND_COLUMNS: Final = (
    "stock_code",
    "date",
    "units",
    "revenue",
    "n_lines",
    "n_invoices",
    "price_observed",
    "price_last_observed",
    "is_trading_day",
)
CALENDAR_COLUMNS: Final = (
    "date",
    "is_trading_day",
    "day_of_week",
    "day_of_month",
    "week_of_year",
    "month",
    "year",
)
DATASET_VERSION: Final = 1


class DemandConfig(BaseModel):
    """Configurable demand definition. Serialised into dataset metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    start_date: date | None = Field(default=None, description="inclusive window start")
    end_date: date | None = Field(default=None, description="inclusive window end")
    stock_codes: tuple[str, ...] | None = Field(
        default=None, description="restrict to these codes (after case folding)"
    )
    countries: tuple[str, ...] | None = None
    top_n: int | None = Field(default=None, ge=1)
    selection_end: date | None = Field(
        default=None, description="last date used to rank products for top_n"
    )
    case_fold_stock_codes: bool = True
    exclude_non_products: bool = True
    drop_exact_duplicates: bool = True
    max_line_quantity: int | None = Field(default=10_000, ge=1)
    series_start: Literal["first_sale", "window_start"] = "first_sale"

    @model_validator(mode="after")
    def _check_dates(self) -> DemandConfig:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must not be after end_date")
        if self.selection_end is not None and self.top_n is None:
            raise ValueError("selection_end only applies when top_n is set")
        if self.stock_codes is not None and not self.stock_codes:
            raise ValueError("stock_codes must be non-empty when given")
        if self.countries is not None and not self.countries:
            raise ValueError("countries must be non-empty when given")
        return self

    def config_hash(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def make_demand_config(**kwargs: Any) -> DemandConfig:
    """Build a :class:`DemandConfig`, mapping validation errors to ConfigurationError."""
    try:
        return DemandConfig(**kwargs)
    except ValidationError as exc:
        raise ConfigurationError(f"Invalid demand config: {exc.error_count()} error(s)") from exc


@dataclass(frozen=True, slots=True)
class DemandMetadata:
    """Provenance and build accounting for a demand dataset."""

    dataset_version: int
    package_version: str
    source_name: str
    source_sha256: str | None
    config: dict[str, Any]
    config_hash: str
    lines_in: int
    lines_excluded: dict[str, int]
    lines_used: int
    series: int
    rows: int
    first_date: str | None
    last_date: str | None
    calendar_days: int
    trading_days: int
    zero_demand_share: float | None
    price_coverage: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset_version": self.dataset_version,
            "package_version": self.package_version,
            "source_name": self.source_name,
            "source_sha256": self.source_sha256,
            "config": self.config,
            "config_hash": self.config_hash,
            "lines_in": self.lines_in,
            "lines_excluded": dict(self.lines_excluded),
            "lines_used": self.lines_used,
            "series": self.series,
            "rows": self.rows,
            "first_date": self.first_date,
            "last_date": self.last_date,
            "calendar_days": self.calendar_days,
            "trading_days": self.trading_days,
            "zero_demand_share": self.zero_demand_share,
            "price_coverage": self.price_coverage,
        }


@dataclass(frozen=True, slots=True)
class DemandDataset:
    """Demand panel, trading calendar, product dimension and metadata."""

    demand: pd.DataFrame = field(repr=False)
    calendar: pd.DataFrame = field(repr=False)
    products: pd.DataFrame = field(repr=False)
    metadata: DemandMetadata


# --------------------------------------------------------------------------- helpers


def _window_bounds(lines: pd.DataFrame, config: DemandConfig) -> tuple[pd.Timestamp, pd.Timestamp]:
    days = lines["invoice_ts"].dt.normalize()
    start = pd.Timestamp(config.start_date) if config.start_date else days.min()
    end = pd.Timestamp(config.end_date) if config.end_date else days.max()
    return start, end


def build_calendar(
    trading_days: pd.DatetimeIndex, start: pd.Timestamp, end: pd.Timestamp
) -> pd.DataFrame:
    """Daily calendar over [start, end]; a trading day is any day with at least one line."""
    dates = pd.date_range(start, end, freq="D")
    iso = dates.isocalendar()
    return pd.DataFrame(
        {
            "date": dates,
            "is_trading_day": dates.isin(trading_days),
            "day_of_week": dates.dayofweek.astype("int8"),
            "day_of_month": dates.day.astype("int8"),
            "week_of_year": iso["week"].to_numpy().astype("int8"),
            "month": dates.month.astype("int8"),
            "year": dates.year.astype("int16"),
        }
    )


def _apply_line_filters(
    lines: pd.DataFrame, config: DemandConfig
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Keep gross merchandise sales lines; return kept lines and per-reason exclusions."""
    excluded: dict[str, int] = {}

    def drop(name: str, mask: pd.Series[bool]) -> None:
        nonlocal lines
        excluded[name] = int(mask.sum())
        lines = lines[~mask]

    drop("cancellation_or_adjustment_invoice", lines["invoice"].str.match(r"^[A-Z]").astype(bool))
    drop("non_positive_quantity", lines["quantity"] <= 0)
    drop("non_positive_price", lines["unit_price"] <= 0)
    if config.exclude_non_products:
        is_product = lines["stock_code"].str.fullmatch(PRODUCT_STOCK_CODE_PATTERN.pattern)
        drop("non_product_code", ~is_product.fillna(False).astype(bool))
    if config.max_line_quantity is not None:
        drop("line_quantity_above_max", lines["quantity"] > config.max_line_quantity)
    if config.countries is not None:
        drop("country_not_selected", ~lines["country"].isin(config.countries))
    if config.stock_codes is not None:
        drop("stock_code_not_selected", ~lines["stock_code"].isin(config.stock_codes))
    if config.drop_exact_duplicates:
        value_cols = [c for c in CANONICAL_COLUMNS if c not in ("source_part", "source_row")]
        drop("exact_duplicate_line", lines.duplicated(value_cols, keep="first"))
    return lines, excluded


def _select_top_n(daily: pd.DataFrame, config: DemandConfig) -> pd.DataFrame:
    if config.top_n is None:
        return daily
    ranked = daily
    if config.selection_end is not None:
        ranked = daily[daily["date"] <= pd.Timestamp(config.selection_end)]
    totals = ranked.groupby("stock_code", observed=True)["units"].sum().reset_index()
    totals = totals.sort_values(["units", "stock_code"], ascending=[False, True])
    keep = set(totals["stock_code"].head(config.top_n))
    return daily[daily["stock_code"].isin(keep)]


def _densify(
    daily: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, config: DemandConfig
) -> pd.DataFrame:
    if daily.empty:
        return pd.DataFrame(
            {
                "stock_code": pd.Series(dtype="string"),
                "date": daily["date"].astype("datetime64[us]"),
            }
        )
    if config.series_start == "first_sale":
        first = daily.groupby("stock_code", observed=True)["date"].min()
    else:
        codes = np.sort(daily["stock_code"].unique())
        first = pd.Series(start, index=pd.Index(codes, name="stock_code"))
    lengths = ((end - first).dt.days + 1).to_numpy()
    codes_rep = np.repeat(first.index.to_numpy(), lengths)
    offsets = np.concatenate([np.arange(n) for n in lengths])
    dates = np.repeat(first.to_numpy(), lengths) + pd.to_timedelta(offsets, unit="D").to_numpy()
    return pd.DataFrame({"stock_code": codes_rep, "date": dates}).astype(
        {"date": daily["date"].dtype}
    )


def _products(lines: pd.DataFrame, demand: pd.DataFrame) -> pd.DataFrame:
    codes = demand["stock_code"].unique()
    used = lines[lines["stock_code"].isin(codes)]
    desc = (
        used.dropna(subset=["description"])
        .groupby(["stock_code", "description"])
        .size()
        .reset_index(name="n")
        .sort_values(["stock_code", "n", "description"], ascending=[True, False, True])
        .drop_duplicates("stock_code")
        .set_index("stock_code")["description"]
    )
    summary = demand.groupby("stock_code", observed=True).agg(
        first_sale_date=("date", "min"), total_units=("units", "sum")
    )
    summary["description"] = desc.reindex(summary.index)
    return summary.reset_index()[["stock_code", "description", "first_sale_date", "total_units"]]


def _validate(demand: pd.DataFrame, calendar: pd.DataFrame) -> None:
    if demand.duplicated(["stock_code", "date"]).any():
        raise DataContractError("Demand panel has duplicate (stock_code, date) rows")
    if (demand["units"] < 0).any():
        raise DataContractError("Demand panel has negative units")
    if not demand.empty:
        codes = demand["stock_code"].to_numpy(dtype=object)
        dates = demand["date"].to_numpy()
        same = codes[1:] == codes[:-1]
        ordered = np.where(same, dates[1:] > dates[:-1], codes[1:] > codes[:-1])
        if not bool(np.all(ordered)):
            raise DataContractError("Demand panel is not sorted by (stock_code, date)")
        spans = demand.groupby("stock_code", observed=True)["date"].agg(["min", "max", "size"])
        if ((spans["max"] - spans["min"]).dt.days + 1 != spans["size"]).any():
            raise DataContractError("Demand panel series have date gaps")
        if not demand["date"].isin(calendar["date"]).all():
            raise DataContractError("Demand dates fall outside the calendar")
        closed_with_sales = (~demand["is_trading_day"]) & (demand["units"] > 0)
        if closed_with_sales.any():
            raise DataContractError("Units recorded on a non-trading day")


# --------------------------------------------------------------------------- public API


def build_demand_dataset(
    transactions: pd.DataFrame,
    config: DemandConfig | None = None,
    source_name: str = "unknown",
    source_sha256: str | None = None,
) -> DemandDataset:
    """Build the daily demand panel from canonical transaction lines.

    ``transactions`` must be the output of ``supply_chain.data`` ingestion. The input is not
    modified. Raises :class:`DataContractError` if canonical columns are missing or the
    resulting panel violates its grain/chronology invariants.
    """
    cfg = config or DemandConfig()
    missing = [c for c in CANONICAL_COLUMNS if c not in transactions.columns]
    if missing:
        raise DataContractError(f"Demand build needs canonical columns; missing {missing}")

    lines = transactions.copy()
    if cfg.case_fold_stock_codes:
        lines["stock_code"] = lines["stock_code"].str.upper()
    lines_in = len(lines)
    if lines.empty:
        raise DataContractError("No transaction lines to build demand from")

    start, end = _window_bounds(lines, cfg)
    day = lines["invoice_ts"].dt.normalize()
    in_window = (day >= start) & (day <= end)
    excluded = {"outside_window": int((~in_window).sum())}
    lines = lines[in_window]
    trading_days = pd.DatetimeIndex(lines["invoice_ts"].dt.normalize().unique())
    calendar = build_calendar(trading_days, start, end)

    kept, filter_excluded = _apply_line_filters(lines, cfg)
    excluded.update(filter_excluded)

    kept = kept.assign(
        date=kept["invoice_ts"].dt.normalize(), line_revenue=kept["quantity"] * kept["unit_price"]
    )
    daily = (
        kept.groupby(["stock_code", "date"], sort=True)
        .agg(
            units=("quantity", "sum"),
            revenue=("line_revenue", "sum"),
            n_lines=("quantity", "size"),
            n_invoices=("invoice", "nunique"),
        )
        .reset_index()
    )
    daily = _select_top_n(daily, cfg)

    grid = _densify(daily, start, end, cfg)
    demand = grid.merge(daily, on=["stock_code", "date"], how="left", validate="one_to_one")
    demand = demand.fillna({"units": 0, "revenue": 0.0, "n_lines": 0, "n_invoices": 0})
    demand = demand.astype(
        {"units": "int64", "revenue": "float64", "n_lines": "int64", "n_invoices": "int64"}
    )
    demand["price_observed"] = (demand["revenue"] / demand["units"]).where(demand["units"] > 0)
    demand = demand.sort_values(["stock_code", "date"], kind="mergesort").reset_index(drop=True)
    demand["price_last_observed"] = demand.groupby("stock_code")["price_observed"].ffill()
    demand = demand.merge(calendar[["date", "is_trading_day"]], on="date", how="left")
    demand["stock_code"] = demand["stock_code"].astype("string")
    demand = demand[list(DEMAND_COLUMNS)]
    _validate(demand, calendar)

    products = _products(kept, demand)
    sale_days = int((demand["units"] > 0).sum())
    metadata = DemandMetadata(
        dataset_version=DATASET_VERSION,
        package_version=supply_chain.__version__,
        source_name=source_name,
        source_sha256=source_sha256,
        config=cfg.model_dump(mode="json"),
        config_hash=cfg.config_hash(),
        lines_in=lines_in,
        lines_excluded=excluded,
        lines_used=len(kept[kept["stock_code"].isin(products["stock_code"])]),
        series=int(demand["stock_code"].nunique()),
        rows=len(demand),
        first_date=None if demand.empty else demand["date"].min().date().isoformat(),
        last_date=None if demand.empty else demand["date"].max().date().isoformat(),
        calendar_days=len(calendar),
        trading_days=int(calendar["is_trading_day"].sum()),
        zero_demand_share=None if demand.empty else round(1 - sale_days / len(demand), 6),
        price_coverage=None
        if demand.empty
        else round(float(demand["price_last_observed"].notna().mean()), 6),
    )
    _LOG.info(
        "Built demand panel: %d series, %d rows, %d of %d lines used",
        metadata.series,
        metadata.rows,
        metadata.lines_used,
        lines_in,
    )
    return DemandDataset(demand=demand, calendar=calendar, products=products, metadata=metadata)


# --------------------------------------------------------------------------- persistence

_FILES = {
    "demand": "demand.parquet",
    "calendar": "calendar.parquet",
    "products": "products.parquet",
}


def save_demand_dataset(dataset: DemandDataset, directory: Path) -> Path:
    """Write the dataset as parquet files plus ``metadata.json``; returns the directory."""
    directory.mkdir(parents=True, exist_ok=True)
    for attr, name in _FILES.items():
        frame: pd.DataFrame = getattr(dataset, attr)
        frame.to_parquet(directory / name, index=False)
    (directory / "metadata.json").write_text(
        json.dumps(dataset.metadata.to_dict(), indent=2, sort_keys=True), encoding="utf-8"
    )
    return directory


def load_demand_dataset(directory: Path) -> DemandDataset:
    """Load a dataset written by :func:`save_demand_dataset`."""
    paths = [directory / n for n in (*_FILES.values(), "metadata.json")]
    missing = [p.name for p in paths if not p.is_file()]
    if missing:
        raise DataFileError(f"Demand dataset at {directory} is missing {missing}")
    frames = {attr: pd.read_parquet(directory / name) for attr, name in _FILES.items()}
    meta = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
    if meta.get("dataset_version") != DATASET_VERSION:
        raise DataFileError(
            f"Demand dataset version {meta.get('dataset_version')} != expected {DATASET_VERSION}"
        )
    return DemandDataset(
        demand=frames["demand"],
        calendar=frames["calendar"],
        products=frames["products"],
        metadata=DemandMetadata(**meta),
    )

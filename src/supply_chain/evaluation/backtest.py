"""Rolling-origin backtesting.

For each cutoff ``c`` (oldest first) every model is run through
:func:`supply_chain.forecasting.run_forecast` — which only sees history ``<= c`` — and its
forecasts for ``(c, c + horizon]`` are joined to the actual units of the same series and
days. All models are scored on exactly the same (series, cutoff, date) rows; this is
checked, not assumed. There is no random splitting anywhere.

Scoring covers every calendar day of the horizon for every series that had history at the
cutoff (closed days included: their actual is 0 and forecasts are zeroed only where the
closure was predictable from history).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from supply_chain.core.exceptions import ConfigurationError, DataContractError
from supply_chain.core.logging import get_logger
from supply_chain.evaluation.metrics import bias, mae, mase, mase_scale, rmse, wape
from supply_chain.forecasting.base import Forecaster, build_history, run_forecast

_LOG = get_logger(__name__)

PREDICTION_COLUMNS = (
    "stock_code",
    "cutoff",
    "date",
    "step",
    "model",
    "forecast",
    "actual",
    "mase_scale",
)


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    """Rolling-origin design. Cutoffs are ``last_cutoff - k * step_days``, k < n_origins."""

    horizon: int = 28
    n_origins: int = 6
    step_days: int = 28
    last_cutoff: date | None = None
    mase_season: int = 7
    mase_lookback_days: int = 364

    def __post_init__(self) -> None:
        if not 1 <= self.horizon <= 366:
            raise ConfigurationError("horizon must be within 1..366")
        if self.n_origins < 1:
            raise ConfigurationError("n_origins must be >= 1")
        if self.step_days < 1:
            raise ConfigurationError("step_days must be >= 1")
        if self.mase_season < 1 or self.mase_lookback_days <= self.mase_season:
            raise ConfigurationError("mase_lookback_days must exceed mase_season >= 1")

    def to_dict(self) -> dict[str, Any]:
        return {
            "horizon": self.horizon,
            "n_origins": self.n_origins,
            "step_days": self.step_days,
            "last_cutoff": None if self.last_cutoff is None else self.last_cutoff.isoformat(),
            "mase_season": self.mase_season,
            "mase_lookback_days": self.mase_lookback_days,
        }


def rolling_cutoffs(
    first_date: pd.Timestamp, last_date: pd.Timestamp, config: BacktestConfig
) -> list[pd.Timestamp]:
    """Chronological cutoffs whose whole horizon lies inside ``[first_date, last_date]``."""
    latest_allowed = last_date - pd.Timedelta(days=config.horizon)
    last = pd.Timestamp(config.last_cutoff) if config.last_cutoff else latest_allowed
    if last > latest_allowed:
        raise ConfigurationError(
            f"last_cutoff {last.date()} + horizon {config.horizon} "
            f"exceeds data end {last_date.date()}"
        )
    cutoffs = [last - pd.Timedelta(days=k * config.step_days) for k in range(config.n_origins)]
    if cutoffs[-1] < first_date:
        raise ConfigurationError(
            f"earliest cutoff {cutoffs[-1].date()} precedes the first data date {first_date.date()}"
        )
    return sorted(cutoffs)


def _scales(demand: pd.DataFrame, cutoff: pd.Timestamp, config: BacktestConfig) -> pd.Series:
    history = build_history(demand, cutoff)
    window = history.values[-config.mase_lookback_days :]
    scales = [mase_scale(window[:, i], config.mase_season) for i in range(window.shape[1])]
    return pd.Series(
        [np.nan if s is None else s for s in scales],
        index=pd.Index(history.codes, name="stock_code"),
        dtype="float64",
    )


@dataclass(frozen=True, slots=True)
class BacktestResult:
    predictions: pd.DataFrame = field(repr=False)
    config: BacktestConfig
    cutoffs: tuple[pd.Timestamp, ...]
    runs: tuple[dict[str, Any], ...]


def run_backtest(
    demand: pd.DataFrame,
    models: Sequence[Forecaster],
    config: BacktestConfig,
    *,
    zero_closed_weekdays: bool = True,
    progress: Callable[[str], None] | None = None,
) -> BacktestResult:
    """Run every model at every rolling cutoff and return per-origin predictions."""
    if not models:
        raise ConfigurationError("at least one model is required")
    names = [m.name for m in models]
    if len(set(names)) != len(names):
        raise ConfigurationError(f"model names must be unique, got {names}")
    if demand.empty:
        raise DataContractError("Demand panel is empty")
    cutoffs = rolling_cutoffs(demand["date"].min(), demand["date"].max(), config)
    actual_cols = demand[["stock_code", "date", "units"]]
    frames: list[pd.DataFrame] = []
    runs: list[dict[str, Any]] = []
    for cutoff in cutoffs:
        scales = _scales(demand, cutoff, config)
        for model in models:
            if progress is not None:
                progress(f"{model.name} @ {cutoff.date()}")
            result = run_forecast(
                demand, model, cutoff, config.horizon, zero_closed_weekdays=zero_closed_weekdays
            )
            joined = result.forecasts.merge(
                actual_cols, on=["stock_code", "date"], how="left", validate="one_to_one"
            )
            if joined["units"].isna().any():
                missing = int(joined["units"].isna().sum())
                raise DataContractError(
                    f"{missing} forecast rows for cutoff {cutoff.date()} have no actual value"
                )
            joined = joined.rename(columns={"units": "actual"})
            joined["actual"] = joined["actual"].astype("float64")
            joined["mase_scale"] = joined["stock_code"].map(scales).astype("float64")
            frames.append(joined[list(PREDICTION_COLUMNS)])
            runs.append(
                {
                    "model": model.name,
                    "cutoff": cutoff.date().isoformat(),
                    "params_hash": result.metadata["params_hash"],
                    "series": result.metadata["series"],
                    "run_info": result.metadata["run_info"],
                }
            )
    predictions = pd.concat(frames, ignore_index=True)
    _check_comparable(predictions)
    _LOG.info(
        "Backtest: %d models x %d cutoffs, %d rows", len(models), len(cutoffs), len(predictions)
    )
    return BacktestResult(predictions, config, tuple(cutoffs), tuple(runs))


def _check_comparable(predictions: pd.DataFrame) -> None:
    keys = predictions[["stock_code", "cutoff", "date"]].astype(str).agg("|".join, axis=1)
    per_model = keys.groupby(predictions["model"]).apply(lambda s: frozenset(s))
    reference = per_model.iloc[0]
    for name, rows in per_model.items():
        if rows != reference:
            raise DataContractError(
                f"model {name} was scored on different rows than {per_model.index[0]}"
            )


# --------------------------------------------------------------------------- summaries


def _group_metrics(group: pd.DataFrame) -> dict[str, Any]:
    y, f = group["actual"].to_numpy(), group["forecast"].to_numpy()
    pair_mase = []
    for _, pair in group.groupby(["stock_code", "cutoff"], sort=False):
        value = mase(
            pair["actual"].to_numpy(), pair["forecast"].to_numpy(), pair["mase_scale"].iloc[0]
        )
        if value is not None:
            pair_mase.append(value)
    n_pairs = group.groupby(["stock_code", "cutoff"]).ngroups
    return {
        "rows": len(group),
        "mae": mae(y, f),
        "rmse": rmse(y, f),
        "wape": wape(y, f),
        "bias": bias(y, f),
        "mase_mean": float(np.mean(pair_mase)) if pair_mase else None,
        "mase_defined_share": len(pair_mase) / n_pairs if n_pairs else None,
        "actual_units": float(y.sum()),
        "forecast_units": float(f.sum()),
    }


def summarise(predictions: pd.DataFrame, by: Sequence[str]) -> pd.DataFrame:
    """Metrics per group (``by`` must include ``model``) at product level."""
    if "model" not in by:
        raise ConfigurationError("summaries must be grouped by model")
    rows = []
    for key, group in predictions.groupby(list(by), sort=True):
        values = key if isinstance(key, tuple) else (key,)
        rows.append({**dict(zip(by, values, strict=True)), **_group_metrics(group)})
    return pd.DataFrame(rows)


def total_level(
    predictions: pd.DataFrame, demand: pd.DataFrame, config: BacktestConfig
) -> pd.DataFrame:
    """Metrics after summing forecasts and actuals over all series per day (top of hierarchy)."""
    agg = (
        predictions.groupby(["model", "cutoff", "date"], sort=True)[["forecast", "actual"]]
        .sum()
        .reset_index()
    )
    total_daily = demand.groupby("date")["units"].sum()
    scales = {}
    for cutoff in agg["cutoff"].unique():
        hist = total_daily[total_daily.index <= cutoff].to_numpy(dtype=float)
        scales[cutoff] = mase_scale(hist[-config.mase_lookback_days :], config.mase_season)
    agg["stock_code"] = "__TOTAL__"
    agg["step"] = (agg["date"] - agg["cutoff"]).dt.days
    agg["mase_scale"] = agg["cutoff"].map(lambda c: np.nan if scales[c] is None else scales[c])
    return summarise(agg, ["model"])


def compare_to_baseline(overall: pd.DataFrame, baseline: str) -> pd.DataFrame:
    """Relative accuracy vs ``baseline`` on identical rows (``mae_ratio`` < 1 is better)."""
    if baseline not in set(overall["model"]):
        raise ConfigurationError(f"baseline {baseline!r} is not among the evaluated models")
    ref = overall.set_index("model").loc[baseline]
    out = overall[["model", "mae", "rmse", "wape"]].copy()

    def ratio(col: str) -> Callable[[float | None], float | None]:
        base = ref[col]
        return lambda v: None if v is None or base in (None, 0) or pd.isna(base) else v / base

    out["mae_ratio"] = out["mae"].map(ratio("mae"))
    out["rmse_ratio"] = out["rmse"].map(ratio("rmse"))
    out["wape_diff"] = out["wape"].map(
        lambda v: (
            None if v is None or ref["wape"] is None or pd.isna(ref["wape"]) else v - ref["wape"]
        )
    )
    out["baseline"] = baseline
    return out

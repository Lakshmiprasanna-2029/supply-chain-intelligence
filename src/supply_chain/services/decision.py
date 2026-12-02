
"""Decision services: tested domain functions wrapped with validation and lineage.

These functions contain no HTTP code; the FastAPI layer and the dashboard both call them.
Every response carries value type, input provenance and a lineage record.
Nothing here contacts external systems.
"""

from __future__ import annotations

import math
from dataclasses import asdict
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

from supply_chain.evaluation.backtest import BacktestConfig, run_backtest
from supply_chain.evaluation.report import build_report
from supply_chain.forecasting.base import Forecaster, run_forecast
from supply_chain.forecasting.baselines import MovingAverage, Naive, SeasonalNaive
from supply_chain.inventory.recommend import recommend_replenishment
from supply_chain.optimization.build import (
    compare_policies,
    request_from_recommendations,
)
from supply_chain.optimization.solver import optimize, run_baseline
from supply_chain.services.lineage import (
    LineageRecord,
    NullTracker,
    Tracker,
    fingerprint,
)
from supply_chain.services.schemas import (
    EvaluationRequest,
    ForecastRequest,
    HistoryPayload,
    InventoryRequest,
    ModelName,
    OptimizationServiceRequest,
    SimulationServiceRequest,
    SupplierIntelligenceRequest,
)
from supply_chain.simulation.engine import (
    DEFAULT_CASES,
    SimulationConfig,
    StressCase,
    run_simulation,
)
from supply_chain.suppliers.performance import calculate_supplier_performance
from supply_chain.suppliers.scoring import rank_suppliers


def _clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_clean(v) for v in value]
    if isinstance(value, pd.Timestamp | datetime):
        return (
            value.isoformat()
            if value.time() != datetime.min.time()
            else value.date().isoformat()
        )
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, np.generic):
        return _clean(value.item())
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value


def records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """Return JSON-safe row dictionaries."""
    return [_clean(row) for row in frame.to_dict(orient="records")]


def history_to_panel(payload: HistoryPayload) -> pd.DataFrame:
    """Convert request histories into the demand-panel columns used by forecasting."""
    frames = []
    for series in payload.series:
        n = len(series.units)
        frames.append(
            pd.DataFrame(
                {
                    "stock_code": series.stock_code,
                    "date": pd.date_range(series.start_date, periods=n, freq="D"),
                    "units": np.asarray(series.units, dtype=float),
                    "is_trading_day": (
                        series.trading
                        if series.trading is not None
                        else [True] * n
                    ),
                    "price_last_observed": (
                        [np.nan if price is None else price for price in series.prices]
                        if series.prices is not None
                        else [np.nan] * n
                    ),
                }
            )
        )
    return pd.concat(frames, ignore_index=True)


def make_model(
    name: ModelName,
    window: int = 28,
    season: int = 7,
) -> Forecaster:
    if name == "naive":
        return Naive()
    if name == "seasonal_naive":
        return SeasonalNaive(season)
    if name == "moving_average":
        return MovingAverage(window)

    from supply_chain.forecasting.gbm import GradientBoostingForecaster

    return GradientBoostingForecaster()


class DecisionService:
    """Facade used by the API and dashboard."""

    def __init__(self, tracker: Tracker | None = None) -> None:
        self.tracker: Tracker = tracker or NullTracker()

    def _finish(
        self,
        kind: str,
        request: Any,
        config: dict[str, Any],
        provenance: str,
        value_type: str,
        result: dict[str, Any],
        metrics: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        lineage = LineageRecord(
            kind=kind,
            input_fingerprint=fingerprint(request.model_dump(mode="json")),
            config=_clean(config),
            inputs_provenance=provenance,
            value_type=value_type,
        )
        self.tracker.log_run(lineage, _clean(metrics or {}))
        return {
            "value_type": value_type,
            "inputs_provenance": provenance,
            "result": _clean(result),
            "lineage": lineage.to_dict(),
        }

    def forecast(self, req: ForecastRequest) -> dict[str, Any]:
        model = make_model(req.model, req.window, req.season)
        out = run_forecast(
            history_to_panel(req),
            model,
            req.cutoff,
            req.horizon,
            zero_closed_weekdays=req.zero_closed_weekdays,
        )
        return self._finish(
            "forecast",
            req,
            {
                "model": model.name,
                "params": out.metadata["params"],
                "cutoff": req.cutoff,
                "horizon": req.horizon,
            },
            "observed_history",
            "forecast",
            {
                "forecasts": records(out.forecasts),
                "metadata": out.metadata,
            },
        )

    def evaluate(self, req: EvaluationRequest) -> dict[str, Any]:
        demand = history_to_panel(req)
        config = BacktestConfig(
            horizon=req.horizon,
            n_origins=req.n_origins,
            step_days=req.step_days,
        )
        models = [make_model(model) for model in req.models]
        backtest = run_backtest(demand, models, config)
        report = build_report(backtest, demand, req.baseline)

        summary = {
            key: report[key]
            for key in (
                "cutoffs",
                "coverage",
                "product_level",
                "total_level",
                "comparison",
                "by_step",
            )
        }

        return self._finish(
            "evaluation",
            req,
            {
                "backtest": config.to_dict(),
                "models": req.models,
                "baseline": req.baseline,
            },
            "observed_history",
            "measured_backtest",
            summary,
            {"product_level": report["product_level"]},
        )

    def _estimates(self, req: InventoryRequest) -> pd.DataFrame:
        return pd.DataFrame([estimate.model_dump() for estimate in req.estimates])

    def inventory(self, req: InventoryRequest) -> dict[str, Any]:
        recommendations = recommend_replenishment(
            req.scenario,
            self._estimates(req),
        )
        return self._finish(
            "inventory",
            req,
            {
                "policy": "periodic_review_order_up_to",
                "scenario": req.scenario.name,
            },
            req.scenario.provenance.value,
            "calculated_estimate",
            {
                "recommendations": records(recommendations),
                "assumptions": req.scenario.assumptions,
            },
        )

    def optimize(self, req: OptimizationServiceRequest) -> dict[str, Any]:
        recommendations = recommend_replenishment(
            req.scenario,
            self._estimates(req),
        )
        request = request_from_recommendations(
            req.scenario,
            recommendations,
            min_coverage=req.min_coverage,
            time_limit_seconds=req.time_limit_seconds,
        )
        baseline = run_baseline(request)
        optimized = optimize(request)

        return self._finish(
            "optimization",
            req,
            {
                "solver": optimized.solver,
                "min_coverage": req.min_coverage,
                "scenario": req.scenario.name,
            },
            req.scenario.provenance.value,
            "calculated_estimate",
            {
                "baseline": baseline.model_dump(mode="json"),
                "optimized": optimized.model_dump(mode="json"),
                "comparison": compare_policies(baseline, optimized),
            },
            {
                "status": optimized.status.value,
                "objective": optimized.objective_value,
            },
        )

    def simulate(self, req: SimulationServiceRequest) -> dict[str, Any]:
        cases = (
            DEFAULT_CASES
            if req.cases is None
            else tuple(
                StressCase(**case.model_dump())
                for case in req.cases
            )
        )
        config = SimulationConfig(
            req.horizon_days,
            req.replications,
            req.seed,
        )
        frame = run_simulation(
            req.scenario,
            self._estimates(req),
            cases,
            config,
        )
        return self._finish(
            "simulation",
            req,
            {
                "cases": [case.name for case in cases],
                "seed": req.seed,
                "replications": req.replications,
            },
            req.scenario.provenance.value,
            "simulated",
            {"rows": records(frame)},
        )

    def supplier_intelligence(
        self,
        req: SupplierIntelligenceRequest,
    ) -> dict[str, Any]:
        """Evaluate and rank suppliers using supplied purchase-order history."""

        performances = calculate_supplier_performance(
            req.orders,
            req.deliveries,
        )

        # The performance calculator returns records grouped by supplier.
        performance_records = (
            list(performances.values())
            if isinstance(performances, dict)
            else list(performances)
        )

        rankings = rank_suppliers(performance_records)

        return self._finish(
            "supplier_intelligence",
            req,
            {
                "scoring_weights": {
                    "on_time": 0.40,
                    "fulfilment": 0.35,
                    "delay": 0.25,
                },
                "supplier_count": len(performance_records),
            },
            "user_supplied",
            "calculated_estimate",
            {
                "performance": [
                    asdict(item) for item in performance_records
                ],
                "rankings": [
                    asdict(item) for item in rankings
                ],
            },
            {"supplier_count": len(performance_records)},
        )

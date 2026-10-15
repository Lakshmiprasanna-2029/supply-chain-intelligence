"""Build optimization requests from scenarios + recommendations and compare policies."""

from __future__ import annotations

from typing import Any

import pandas as pd

from supply_chain.core.exceptions import DataContractError
from supply_chain.optimization.contracts import (
    OptimizationItem,
    OptimizationRequest,
    PolicyResult,
    SupplierLimit,
)
from supply_chain.scenarios.models import OperationalScenario


def request_from_recommendations(
    scenario: OperationalScenario,
    recommendations: pd.DataFrame,
    *,
    min_coverage: float = 0.0,
    time_limit_seconds: float = 30.0,
    budget: float | None = None,
    storage_capacity: float | None = None,
) -> OptimizationRequest:
    """Map Phase 08 recommendations (target levels) and scenario facts to a request.

    Holding cost per unit per cycle = unit_cost * holding_cost_rate * review_period / 365.
    ``budget``/``storage_capacity`` default to the scenario's values.
    """
    needed = {"stock_code", "order_up_to_level", "inventory_position"}
    missing = sorted(needed - set(recommendations.columns))
    if missing:
        raise DataContractError(f"recommendations missing columns {missing}")
    rec = recommendations.set_index("stock_code")
    absent = sorted({i.stock_code for i in scenario.items} - set(rec.index))
    if absent:
        raise DataContractError(f"no recommendation for scenario items {absent[:5]}")
    targets = rec["order_up_to_level"].astype(float).to_dict()
    positions = rec["inventory_position"].astype(int).to_dict()
    items = tuple(
        OptimizationItem(
            stock_code=i.stock_code,
            supplier_id=i.supplier_id,
            inventory_position=int(positions[i.stock_code]),
            target_level=max(0.0, float(targets[i.stock_code])),
            unit_cost=i.unit_cost,
            unit_volume=i.unit_volume,
            order_cost=i.order_cost,
            holding_cost_per_unit=i.unit_cost * i.holding_cost_rate * i.review_period_days / 365,
            shortage_cost=i.shortage_cost,
            moq=i.moq,
            pack_size=i.pack_size,
        )
        for i in scenario.items
    )
    limits = tuple(
        SupplierLimit(supplier_id=s.supplier_id, max_units=s.max_units_per_order)
        for s in scenario.suppliers
        if s.max_units_per_order is not None
    )
    return OptimizationRequest(
        name=scenario.name,
        inputs_provenance=scenario.provenance.value,
        items=items,
        budget=scenario.budget if budget is None else budget,
        storage_capacity=scenario.storage_capacity
        if storage_capacity is None
        else storage_capacity,
        supplier_limits=limits,
        min_coverage=min_coverage,
        time_limit_seconds=time_limit_seconds,
    )


def compare_policies(baseline: PolicyResult, optimized: PolicyResult) -> dict[str, Any]:
    """Side-by-side summary on the same request. Differences only when both have costs."""

    def summary(result: PolicyResult) -> dict[str, Any]:
        return {
            "policy": result.policy,
            "status": result.status.value,
            "recommendation_valid": result.recommendation_valid,
            "objective_value": result.objective_value,
            "costs": None if result.costs is None else result.costs.model_dump(),
            "purchase_value": result.purchase_value,
            "total_shortfall_units": result.total_shortfall_units,
            "items_ordered": sum(1 for line in result.lines if line.quantity > 0),
            "violations": list(result.violations),
        }

    out: dict[str, Any] = {
        "baseline": summary(baseline),
        "optimized": summary(optimized),
        "inputs_provenance": optimized.inputs_provenance,
        "value_type": "calculated_estimate",
    }
    if baseline.objective_value is not None and optimized.objective_value is not None:
        out["objective_difference"] = optimized.objective_value - baseline.objective_value
    return out

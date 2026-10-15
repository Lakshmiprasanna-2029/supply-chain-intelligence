"""Evaluate any order plan against the request: costs, constraints and violations.

Used for the baseline and to independently re-check optimizer solutions (objective
reconciliation and constraint diagnostics are recomputed here, not taken from the solver).
"""

from __future__ import annotations

from collections.abc import Mapping

from supply_chain.inventory.policy import round_order
from supply_chain.optimization.contracts import (
    ConstraintCheck,
    CostBreakdown,
    OptimizationRequest,
    OrderLine,
)

_TOL = 1e-6


def _check(name: str, lhs: float, rhs: float, sense: str) -> ConstraintCheck:
    slack = rhs - lhs if sense == "<=" else lhs - rhs
    return ConstraintCheck(
        name=name,
        lhs=round(lhs, 6),
        rhs=round(rhs, 6),
        sense=sense,
        satisfied=slack >= -_TOL,
        slack=round(slack, 6),
    )


def evaluate_plan(
    request: OptimizationRequest, quantities: Mapping[str, int]
) -> tuple[tuple[OrderLine, ...], CostBreakdown, tuple[ConstraintCheck, ...], tuple[str, ...]]:
    """Return lines, cost breakdown, constraint checks and violation messages for a plan."""
    lines = []
    ordering = holding = shortage = 0.0
    checks: list[ConstraintCheck] = []
    supplier_units: dict[str, int] = {}
    for item in request.items:
        q = int(quantities.get(item.stock_code, 0))
        short = max(0.0, item.target_level - item.inventory_position - q)
        lines.append(
            OrderLine(
                stock_code=item.stock_code,
                supplier_id=item.supplier_id,
                quantity=q,
                packs=q // item.pack_size,
                purchase_value=q * item.unit_cost,
                volume=q * item.unit_volume,
                shortfall_units=short,
            )
        )
        ordering += item.order_cost if q > 0 else 0.0
        holding += item.holding_cost_per_unit * q
        shortage += item.shortage_cost * short
        supplier_units[item.supplier_id] = supplier_units.get(item.supplier_id, 0) + q
        checks.append(_check(f"non_negative[{item.stock_code}]", q, 0, ">="))
        checks.append(_check(f"pack_multiple[{item.stock_code}]", q % item.pack_size, 0, "<="))
        if q > 0:
            checks.append(_check(f"moq[{item.stock_code}]", q, item.moq, ">="))
        if item.max_order_units is not None:
            checks.append(_check(f"max_order[{item.stock_code}]", q, item.max_order_units, "<="))
        if request.min_coverage > 0:
            allowed = (1 - request.min_coverage) * item.gap
            checks.append(_check(f"min_coverage[{item.stock_code}]", short, allowed, "<="))
    purchase = sum(line.purchase_value for line in lines)
    if request.budget is not None:
        checks.append(_check("budget", purchase, request.budget, "<="))
    if request.storage_capacity is not None:
        used = sum(
            i.unit_volume * (i.inventory_position + int(quantities.get(i.stock_code, 0)))
            for i in request.items
        )
        checks.append(_check("storage_capacity", used, request.storage_capacity, "<="))
    for limit in request.supplier_limits:
        checks.append(
            _check(
                f"supplier[{limit.supplier_id}]",
                supplier_units.get(limit.supplier_id, 0),
                limit.max_units,
                "<=",
            )
        )
    violations = tuple(c.name for c in checks if not c.satisfied)
    costs = CostBreakdown(
        ordering=round(ordering, 6), holding=round(holding, 6), shortage=round(shortage, 6)
    )
    return tuple(lines), costs, tuple(checks), violations


def baseline_quantities(request: OptimizationRequest) -> dict[str, int]:
    """Transparent baseline: order each item's gap, rounded up to pack and MOQ.

    This is the Phase 08 (R, S) rule. It ignores budget, capacity and supplier limits, so
    its plan may violate them; violations are reported, never hidden.
    """
    out = {}
    for item in request.items:
        q = round_order(item.gap, item.moq, item.pack_size)
        if item.max_order_units is not None and q > item.max_order_units:
            q = (item.max_order_units // item.pack_size) * item.pack_size
            if q < item.moq:
                q = 0
        out[item.stock_code] = q
    return out

"""Constrained replenishment MIP solved with OR-Tools (SCIP backend).

Decision variables per item *i*: ``packs_i`` (integer >= 0, quantity q_i = pack_i*packs_i),
``y_i`` (binary: order placed) and ``short_i`` (continuous >= 0, units below target).

    minimise   sum order_cost_i*y_i + holding_i*q_i + shortage_cost_i*short_i
    subject to q_i >= moq_i*y_i,  q_i <= U_i*y_i              (MOQ, order indicator)
               short_i >= gap_i - q_i                        (shortfall vs order-up-to level)
               short_i <= (1 - min_coverage)*gap_i           (optional service floor)
               sum unit_cost_i*q_i <= budget
               sum unit_volume_i*(position_i + q_i) <= storage_capacity
               sum_{i in s} q_i <= max_units_s for each limited supplier s

``U_i`` is the baseline quantity (gap rounded up to pack/MOQ, capped by
``max_order_units``): ordering more can never lower shortage and only adds cost, so the
bound loses no optimal solution while keeping the model small.

Only OPTIMAL/FEASIBLE solves whose re-evaluated plan satisfies every constraint are
returned as valid recommendations. INFEASIBLE, time-outs and solver errors are reported as
such, with no order lines.
"""

from __future__ import annotations

import time
from typing import Final

from ortools.linear_solver import pywraplp

from supply_chain.core.logging import get_logger
from supply_chain.optimization.contracts import OptimizationRequest, PolicyResult, SolveStatus
from supply_chain.optimization.evaluate import baseline_quantities, evaluate_plan

_LOG = get_logger(__name__)
SOLVER_NAME: Final = "SCIP"
OBJECTIVE_TOLERANCE: Final = 1e-4

_STATUS = {
    pywraplp.Solver.OPTIMAL: SolveStatus.OPTIMAL,
    pywraplp.Solver.FEASIBLE: SolveStatus.FEASIBLE,
    pywraplp.Solver.INFEASIBLE: SolveStatus.INFEASIBLE,
    pywraplp.Solver.UNBOUNDED: SolveStatus.UNBOUNDED,
    pywraplp.Solver.NOT_SOLVED: SolveStatus.NOT_SOLVED,
}


def run_baseline(request: OptimizationRequest) -> PolicyResult:
    """Evaluate the transparent (R, S) baseline under the same cost model and constraints."""
    quantities = baseline_quantities(request)
    lines, costs, checks, violations = evaluate_plan(request, quantities)
    valid = not violations
    return PolicyResult(
        policy="baseline_order_up_to",
        status=SolveStatus.FEASIBLE if valid else SolveStatus.INFEASIBLE,
        recommendation_valid=valid,
        objective_value=costs.total,
        costs=costs,
        lines=lines,
        constraints=checks,
        violations=violations,
        purchase_value=sum(line.purchase_value for line in lines),
        total_shortfall_units=sum(line.shortfall_units for line in lines),
        inputs_provenance=request.inputs_provenance,
        message="baseline ignores budget/capacity/supplier limits; violations listed"
        if violations
        else "baseline satisfies all constraints",
    )


def optimize(request: OptimizationRequest) -> PolicyResult:
    """Solve the constrained replenishment MIP; never labels a failed solve as a plan."""
    solver = pywraplp.Solver.CreateSolver(SOLVER_NAME)
    if solver is None:  # pragma: no cover - depends on the OR-Tools build
        return PolicyResult(
            policy="optimized_mip",
            status=SolveStatus.ERROR,
            recommendation_valid=False,
            objective_value=None,
            costs=None,
            solver=SOLVER_NAME,
            inputs_provenance=request.inputs_provenance,
            message=f"OR-Tools backend {SOLVER_NAME} is unavailable",
        )
    solver.SetNumThreads(1)
    solver.SetTimeLimit(int(request.time_limit_seconds * 1000))
    upper = baseline_quantities(request)
    request_items = {i.stock_code: i for i in request.items}
    packs, orders, shorts = {}, {}, {}
    objective = solver.Objective()
    for item in request.items:
        code = item.stock_code
        max_packs = upper[code] // item.pack_size
        packs[code] = solver.IntVar(0, max_packs, f"packs[{code}]")
        orders[code] = solver.BoolVar(f"order[{code}]")
        shorts[code] = solver.NumVar(0, max(item.gap, 0.0), f"short[{code}]")
        q = item.pack_size * packs[code]
        solver.Add(q >= item.moq * orders[code], f"moq[{code}]")
        solver.Add(q <= upper[code] * orders[code], f"order_link[{code}]")
        solver.Add(shorts[code] >= item.gap - q, f"shortfall[{code}]")
        if request.min_coverage > 0:
            solver.Add(shorts[code] <= (1 - request.min_coverage) * item.gap, f"coverage[{code}]")
        objective.SetCoefficient(orders[code], item.order_cost)
        objective.SetCoefficient(packs[code], item.holding_cost_per_unit * item.pack_size)
        objective.SetCoefficient(shorts[code], item.shortage_cost)
    objective.SetMinimization()

    def quantity_expr(code: str) -> pywraplp.LinearExpr:
        return request_items[code].pack_size * packs[code]

    if request.budget is not None:
        solver.Add(
            sum(i.unit_cost * quantity_expr(i.stock_code) for i in request.items) <= request.budget,
            "budget",
        )
    if request.storage_capacity is not None:
        current = sum(i.unit_volume * i.inventory_position for i in request.items)
        solver.Add(
            sum(i.unit_volume * quantity_expr(i.stock_code) for i in request.items)
            <= request.storage_capacity - current,
            "storage_capacity",
        )
    for limit in request.supplier_limits:
        members = [i for i in request.items if i.supplier_id == limit.supplier_id]
        if members:
            solver.Add(
                sum(quantity_expr(i.stock_code) for i in members) <= limit.max_units,
                f"supplier[{limit.supplier_id}]",
            )

    started = time.perf_counter()
    raw_status = solver.Solve()
    elapsed = round(time.perf_counter() - started, 4)
    status = _STATUS.get(raw_status, SolveStatus.ERROR)
    if not status.has_solution:
        _LOG.info("Optimizer returned %s for %s", status.value, request.name)
        return PolicyResult(
            policy="optimized_mip",
            status=status,
            recommendation_valid=False,
            objective_value=None,
            costs=None,
            solver=SOLVER_NAME,
            wall_time_seconds=elapsed,
            inputs_provenance=request.inputs_provenance,
            message=f"no recommendation: solver status {status.value}",
        )

    quantities = {
        code: round(var.solution_value()) * request_items[code].pack_size
        for code, var in packs.items()
    }
    lines, costs, checks, violations = evaluate_plan(request, quantities)
    solver_objective = float(objective.Value())
    mismatch = abs(solver_objective - costs.total) > OBJECTIVE_TOLERANCE * max(
        1.0, abs(costs.total)
    )
    valid = not violations and not mismatch
    message = "solved"
    if violations:
        message = f"solver solution violates {list(violations)} on re-evaluation"
    elif mismatch:
        message = (
            f"objective reconciliation failed: solver {solver_objective:.6f} vs "
            f"recomputed {costs.total:.6f}"
        )
    return PolicyResult(
        policy="optimized_mip",
        status=status,
        recommendation_valid=valid,
        objective_value=costs.total,
        solver_objective=solver_objective,
        costs=costs,
        lines=lines,
        constraints=checks,
        violations=violations,
        purchase_value=sum(line.purchase_value for line in lines),
        total_shortfall_units=sum(line.shortfall_units for line in lines),
        solver=SOLVER_NAME,
        wall_time_seconds=elapsed,
        inputs_provenance=request.inputs_provenance,
        message=message,
    )

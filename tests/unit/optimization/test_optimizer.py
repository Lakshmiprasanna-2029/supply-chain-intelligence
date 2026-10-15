from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from supply_chain.core.exceptions import DataContractError
from supply_chain.optimization import (
    OptimizationItem,
    OptimizationRequest,
    SolveStatus,
    SupplierLimit,
    baseline_quantities,
    compare_policies,
    evaluate_plan,
    optimize,
    request_from_recommendations,
    run_baseline,
)
from supply_chain.scenarios import parse_scenario


def item(code: str, **kw: Any) -> OptimizationItem:
    base: dict[str, Any] = {
        "stock_code": code,
        "supplier_id": "S1",
        "inventory_position": 0,
        "target_level": 10.0,
        "unit_cost": 1.0,
        "unit_volume": 1.0,
        "order_cost": 1.0,
        "holding_cost_per_unit": 0.0,
        "shortage_cost": 5.0,
        "moq": 0,
        "pack_size": 1,
    }
    return OptimizationItem(**(base | kw))


def request(items: list[OptimizationItem], **kw: Any) -> OptimizationRequest:
    return OptimizationRequest(
        **({"inputs_provenance": "user_supplied", "items": tuple(items)} | kw)
    )


def quantities(result: Any) -> dict[str, int]:
    return {line.stock_code: line.quantity for line in result.lines}


def test_tiny_known_optimum() -> None:
    req = request(
        [item("A", pack_size=5, shortage_cost=10.0), item("B", shortage_cost=2.0)], budget=12.0
    )
    result = optimize(req)
    assert result.status is SolveStatus.OPTIMAL
    assert result.recommendation_valid
    assert quantities(result) == {"A": 10, "B": 2}
    assert result.objective_value == pytest.approx(1 + 1 + 8 * 2)
    assert result.solver_objective == pytest.approx(result.objective_value)
    assert result.costs is not None
    assert result.costs.shortage == pytest.approx(16.0)
    assert result.purchase_value == pytest.approx(12.0)


def test_unconstrained_optimizer_matches_baseline_when_shortage_is_expensive() -> None:
    req = request([item("A", target_level=7.3, pack_size=2), item("B", target_level=3.0)])
    assert quantities(optimize(req)) == baseline_quantities(req) == {"A": 8, "B": 3}


def test_moq_and_pack_respected() -> None:
    req = request([item("A", target_level=3.0, moq=8, pack_size=4, shortage_cost=100.0)])
    result = optimize(req)
    assert quantities(result) == {"A": 8}
    cheap_shortage = request(
        [item("A", target_level=3.0, moq=8, pack_size=4, shortage_cost=0.1, order_cost=5.0)]
    )
    assert quantities(optimize(cheap_shortage)) == {"A": 0}
    for res in (result, optimize(cheap_shortage)):
        q = quantities(res)["A"]
        assert q == 0 or (q >= 8 and q % 4 == 0)


def test_orders_are_non_negative_and_bounded_by_need() -> None:
    req = request([item("A", inventory_position=50), item("B", target_level=0.0)])
    result = optimize(req)
    assert quantities(result) == {"A": 0, "B": 0}
    assert result.objective_value == 0.0
    assert all(c.satisfied for c in result.constraints)


def test_supplier_limit() -> None:
    req = request(
        [item("A", supplier_id="X"), item("B", supplier_id="X", shortage_cost=6.0)],
        supplier_limits=(SupplierLimit(supplier_id="X", max_units=12),),
    )
    result = optimize(req)
    q = quantities(result)
    assert q["A"] + q["B"] == 12
    assert q["B"] == 10  # higher shortage cost served first
    check = next(c for c in result.constraints if c.name == "supplier[X]")
    assert check.satisfied
    assert check.slack == 0


def test_capacity_counts_existing_stock() -> None:
    req = request([item("A", inventory_position=5, unit_volume=2.0)], storage_capacity=16.0)
    result = optimize(req)
    assert quantities(result) == {"A": 3}  # 2*(5+3) = 16


def test_infeasible_capacity_reported_without_lines() -> None:
    req = request([item("A", inventory_position=20)], storage_capacity=10.0)
    result = optimize(req)
    assert result.status is SolveStatus.INFEASIBLE
    assert not result.recommendation_valid
    assert result.lines == ()
    assert result.objective_value is None
    assert "INFEASIBLE" in result.message


def test_infeasible_budget_with_service_floor() -> None:
    req = request([item("A")], budget=5.0, min_coverage=1.0)
    result = optimize(req)
    assert result.status is SolveStatus.INFEASIBLE
    assert not result.recommendation_valid
    relaxed = optimize(request([item("A")], budget=10.0, min_coverage=1.0))
    assert relaxed.status is SolveStatus.OPTIMAL
    assert quantities(relaxed) == {"A": 10}


def test_baseline_violations_are_reported() -> None:
    req = request([item("A"), item("B")], budget=12.0)
    base = run_baseline(req)
    assert base.violations == ("budget",)
    assert not base.recommendation_valid
    assert base.status is SolveStatus.INFEASIBLE
    opt = optimize(req)
    assert opt.recommendation_valid
    comparison = compare_policies(base, opt)
    assert comparison["baseline"]["violations"] == ["budget"]
    assert comparison["optimized"]["status"] == "OPTIMAL"
    assert comparison["objective_difference"] == pytest.approx(
        opt.objective_value - base.objective_value
    )
    assert comparison["value_type"] == "calculated_estimate"


def test_baseline_without_constraints_is_feasible_and_optimizer_not_worse() -> None:
    req = request([item("A", target_level=9.5, pack_size=3), item("B", target_level=4.0, moq=6)])
    base, opt = run_baseline(req), optimize(req)
    assert base.recommendation_valid
    assert opt.objective_value is not None
    assert base.objective_value is not None
    assert opt.objective_value <= base.objective_value + 1e-9


def test_evaluate_plan_detects_rule_breaks() -> None:
    req = request([item("A", moq=5, pack_size=2)], budget=1.0, storage_capacity=1.0)
    _, costs, _, violations = evaluate_plan(req, {"A": 3})
    assert set(violations) == {"pack_multiple[A]", "moq[A]", "budget", "storage_capacity"}
    assert costs.total == pytest.approx(1.0 + 7 * 5.0)


def test_request_validation() -> None:
    with pytest.raises(ValueError, match="unique"):
        request([item("A"), item("A")])
    with pytest.raises(ValueError, match="min_coverage"):
        request([item("A")], min_coverage=1.5)
    with pytest.raises(ValueError, match="pack_size"):
        item("A", pack_size=0)


def test_request_from_recommendations() -> None:
    scenario = parse_scenario(
        {
            "name": "s",
            "provenance": "synthetic",
            "as_of": "2011-01-01",
            "budget": 100.0,
            "items": [
                {
                    "stock_code": "A",
                    "supplier_id": "S1",
                    "on_hand": 2,
                    "on_order": 1,
                    "lead_time_days": 5,
                    "review_period_days": 7,
                    "service_level": 0.9,
                    "unit_cost": 3.65,
                    "holding_cost_rate": 0.5,
                    "order_cost": 4.0,
                    "shortage_cost": 2.0,
                    "moq": 0,
                    "pack_size": 1,
                    "unit_volume": 1.0,
                }
            ],
            "suppliers": [{"supplier_id": "S1", "max_units_per_order": 40}],
        }
    )
    rec = pd.DataFrame(
        {"stock_code": ["A"], "order_up_to_level": [20.5], "inventory_position": [3]}
    )
    req = request_from_recommendations(scenario, rec)
    it = req.items[0]
    assert it.target_level == 20.5
    assert it.holding_cost_per_unit == pytest.approx(3.65 * 0.5 * 7 / 365)
    assert req.inputs_provenance == "synthetic"
    assert req.budget == 100.0
    assert req.supplier_limits[0].max_units == 40
    with pytest.raises(DataContractError, match="no recommendation"):
        request_from_recommendations(scenario, rec.assign(stock_code="Z"))
    with pytest.raises(DataContractError, match="missing columns"):
        request_from_recommendations(scenario, rec.drop(columns="order_up_to_level"))

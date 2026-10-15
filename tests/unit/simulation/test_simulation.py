from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from supply_chain.core.exceptions import ConfigurationError
from supply_chain.scenarios import parse_scenario
from supply_chain.simulation import (
    DEFAULT_CASES,
    SimulationConfig,
    StressCase,
    apply_stress,
    run_simulation,
    sensitivity_cases,
    simulate_plan,
)

FAST = SimulationConfig(horizon_days=14, replications=50, seed=11)


def _item(code: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "stock_code": code,
        "supplier_id": "S1",
        "on_hand": 10,
        "on_order": 0,
        "lead_time_days": 3,
        "lead_time_std_days": 1.0,
        "review_period_days": 7,
        "service_level": 0.9,
        "unit_cost": 2.0,
        "holding_cost_rate": 0.25,
        "order_cost": 5.0,
        "shortage_cost": 1.0,
        "moq": 0,
        "pack_size": 1,
        "unit_volume": 1.0,
    }
    return base | kw


def _scenario(**kw: Any) -> Any:
    payload = {
        "name": "sim",
        "provenance": "synthetic",
        "as_of": "2011-06-30",
        "items": [_item("A"), _item("B", on_hand=2, on_order=5)],
        "suppliers": [{"supplier_id": "S1"}],
        "budget": 60.0,
        "storage_capacity": 200.0,
    }
    return parse_scenario(payload | kw)


def _estimates() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "stock_code": ["A", "B"],
            "mean_daily": [3.0, 1.5],
            "std_daily": [4.0, 1.0],
            "source": ["test", "test"],
        }
    )


def test_simulate_plan_hand_checked() -> None:
    demand = np.array([[[2.0], [5.0], [1.0], [4.0]]])  # 1 rep, 4 days, 1 item
    out = simulate_plan(
        plan_qty=np.array([10.0]),
        on_hand=np.array([4.0]),
        on_order=np.array([3.0]),
        demand=demand,
        lead=np.array([[2]]),
    )
    # day0: 4 -> serve 2 -> 2; day1 (pipeline day 1): +3 =5 -> serve 5 -> 0;
    # day2 (plan arrives): +10 -> serve 1 -> 9; day3: serve 4 -> 5
    assert out["served"][0, :, 0].tolist() == [2, 5, 1, 4]
    assert out["end_inventory"][0, :, 0].tolist() == [2, 0, 9, 5]


def test_lost_sales_and_late_arrival() -> None:
    out = simulate_plan(
        np.array([100.0]),
        np.array([1.0]),
        np.array([0.0]),
        np.array([[[3.0], [3.0]]]),
        np.array([[5]]),
    )
    assert out["served"][0, :, 0].tolist() == [1, 0]  # order arrives after the horizon


def test_seeded_reproducibility() -> None:
    a = run_simulation(_scenario(), _estimates(), DEFAULT_CASES[:3], FAST)
    b = run_simulation(_scenario(), _estimates(), DEFAULT_CASES[:3], FAST)
    pd.testing.assert_frame_equal(a, b)
    other = run_simulation(
        _scenario(), _estimates(), DEFAULT_CASES[:1], SimulationConfig(14, 50, 12)
    )
    assert not np.isclose(other["mean_units_demanded"].iloc[0], a["mean_units_demanded"].iloc[0])


def test_policies_share_the_same_demand_draws() -> None:
    out = run_simulation(_scenario(budget=1e6), _estimates(), DEFAULT_CASES[:1], FAST)
    assert out["mean_units_demanded"].nunique() == 1
    assert set(out["policy"]) == {"baseline_order_up_to", "optimized_mip"}


def test_labels_and_metadata() -> None:
    out = run_simulation(_scenario(), _estimates(), DEFAULT_CASES[:1], FAST)
    assert set(out["value_type"]) == {"simulated"}
    assert set(out["inputs_provenance"]) == {"synthetic"}
    assert set(out["seed"]) == {11}
    assert set(out["replications"]) == {50}


def test_empty_case_list() -> None:
    out = run_simulation(_scenario(), _estimates(), (), FAST)
    assert out.empty
    assert "value_type" in out.columns


def test_zero_demand_and_zero_budget_extremes() -> None:
    cases = (
        StressCase("no_demand", demand_multiplier=0.0),
        StressCase("no_budget", budget_multiplier=0.0),
    )
    out = run_simulation(_scenario(), _estimates(), cases, FAST).set_index(["case", "policy"])
    no_demand = out.loc[("no_demand", "optimized_mip")]
    assert no_demand["mean_units_demanded"] == 0
    assert no_demand["fill_rate_mean"] is None or np.isnan(no_demand["fill_rate_mean"])
    no_budget = out.loc[("no_budget", "optimized_mip")]
    assert no_budget["solve_status"] == "OPTIMAL"
    assert no_budget["purchase_value"] == 0
    assert out.loc[("no_budget", "baseline_order_up_to"), "constraint_violations"] == "budget"


def test_infeasible_case_is_reported_not_simulated() -> None:
    out = run_simulation(
        _scenario(storage_capacity=5.0), _estimates(), DEFAULT_CASES[:1], FAST
    ).set_index("policy")
    opt = out.loc["optimized_mip"]
    assert opt["solve_status"] == "INFEASIBLE"
    assert not opt["plan_valid"]
    assert not opt["simulated"]
    assert out.loc["baseline_order_up_to", "plan_valid"] == False  # noqa: E712


def test_apply_stress_does_not_mutate_inputs() -> None:
    scenario, est = _scenario(), _estimates()
    before_scenario, before_est = scenario.model_dump(), est.copy(deep=True)
    case = StressCase(
        "x",
        demand_multiplier=2,
        lead_time_multiplier=3,
        unit_cost_multiplier=1.5,
        budget_multiplier=0.5,
        capacity_multiplier=0.25,
    )
    s2, e2 = apply_stress(scenario, est, case)
    assert scenario.model_dump() == before_scenario
    pd.testing.assert_frame_equal(est, before_est)
    assert s2.items[0].lead_time_days == 9
    assert s2.items[0].unit_cost == pytest.approx(3.0)
    assert s2.budget == pytest.approx(30.0)
    assert s2.storage_capacity == pytest.approx(50.0)
    assert e2["mean_daily"].tolist() == [6.0, 3.0]
    run_simulation(scenario, est, DEFAULT_CASES[:2], FAST)
    pd.testing.assert_frame_equal(est, before_est)


def test_more_demand_means_lower_fill_rate_for_same_plan_type() -> None:
    cases = (StressCase("low", demand_multiplier=0.5), StressCase("high", demand_multiplier=3.0))
    out = run_simulation(_scenario(budget=0.0), _estimates(), cases, FAST).set_index(
        ["case", "policy"]
    )
    assert (
        out.loc[("high", "optimized_mip"), "fill_rate_mean"]
        < out.loc[("low", "optimized_mip"), "fill_rate_mean"]
    )


def test_sensitivity_cases_and_validation() -> None:
    cases = sensitivity_cases("budget_multiplier", [0.5, 1.0])
    assert [c.name for c in cases] == ["budget_multiplier=0.5", "budget_multiplier=1"]
    with pytest.raises(ConfigurationError, match="parameter"):
        sensitivity_cases("seed", [1])
    with pytest.raises(ConfigurationError):
        StressCase("bad", demand_multiplier=-1)
    with pytest.raises(ConfigurationError):
        StressCase("bad", unit_cost_multiplier=0)
    with pytest.raises(ConfigurationError):
        SimulationConfig(replications=0)
    with pytest.raises(ConfigurationError, match="unique"):
        run_simulation(_scenario(), _estimates(), (StressCase("a"), StressCase("a")), FAST)

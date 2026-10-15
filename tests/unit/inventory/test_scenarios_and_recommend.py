from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from supply_chain.core.exceptions import ConfigurationError, DataContractError, DataFileError
from supply_chain.inventory import (
    estimates_from_history,
    project_inventory,
    recommend_replenishment,
)
from supply_chain.scenarios import (
    OperationalScenario,
    Provenance,
    SyntheticAssumptions,
    generate_synthetic_scenario,
    load_scenario,
    parse_scenario,
)
from supply_chain.scenarios.synthetic import demand_profile

Z95 = 1.6448536269514722


def item(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "stock_code": "10001",
        "supplier_id": "S1",
        "on_hand": 50,
        "on_order": 0,
        "lead_time_days": 7,
        "lead_time_std_days": 0.0,
        "review_period_days": 7,
        "service_level": 0.95,
        "unit_cost": 2.0,
        "holding_cost_rate": 0.25,
        "order_cost": 10.0,
        "shortage_cost": 1.0,
        "moq": 0,
        "pack_size": 1,
        "unit_volume": 1.0,
    }
    return base | overrides


def scenario(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": "unit",
        "provenance": "user_supplied",
        "as_of": "2011-06-30",
        "items": [item()],
        "suppliers": [{"supplier_id": "S1"}],
    }
    return base | overrides


def estimates(mean: float = 10.0, std: float = 3.0, code: str = "10001") -> pd.DataFrame:
    return pd.DataFrame(
        [{"stock_code": code, "mean_daily": mean, "std_daily": std, "source": "test"}]
    )


def test_recommendation_hand_calculated() -> None:
    rec = recommend_replenishment(parse_scenario(scenario()), estimates()).iloc[0]
    sigma14 = math.sqrt(14 * 9)
    assert rec["order_up_to_level"] == pytest.approx(140 + Z95 * sigma14)
    assert rec["raw_order_qty"] == pytest.approx(140 + Z95 * sigma14 - 50)
    assert rec["recommended_order_qty"] == math.ceil(140 + Z95 * sigma14 - 50)
    assert rec["order_value"] == rec["recommended_order_qty"] * 2.0
    assert rec["reorder_point"] == pytest.approx(70 + Z95 * math.sqrt(7 * 9))
    assert rec["below_reorder_point"]
    assert rec["days_of_cover"] == 5.0
    assert rec["stockout_risk_before_arrival"]
    assert rec["inputs_provenance"] == "user_supplied"
    assert rec["value_type"] == "calculated_estimate"
    assert not rec["normal_approx_warning"]


def test_no_order_when_position_covers_target() -> None:
    sc = parse_scenario(scenario(items=[item(on_hand=500, on_order=100)]))
    rec = recommend_replenishment(sc, estimates()).iloc[0]
    assert rec["recommended_order_qty"] == 0
    assert rec["inventory_position"] == 600
    assert not rec["below_reorder_point"]


def test_moq_and_pack_applied() -> None:
    sc = parse_scenario(scenario(items=[item(on_hand=140, moq=50, pack_size=12)]))
    rec = recommend_replenishment(sc, estimates()).iloc[0]
    assert rec["recommended_order_qty"] == 60  # raw ~18.5 -> MOQ 50 -> pack multiple 60
    assert rec["recommended_order_qty"] % 12 == 0


def test_zero_demand_item() -> None:
    rec = recommend_replenishment(parse_scenario(scenario()), estimates(0.0, 0.0)).iloc[0]
    assert rec["recommended_order_qty"] == 0
    assert rec["days_of_cover"] is None
    assert rec["fill_rate_estimate"] is None
    assert rec["normal_approx_warning"]


def test_missing_estimate_is_not_invented() -> None:
    with pytest.raises(DataContractError, match="no demand estimate"):
        recommend_replenishment(parse_scenario(scenario()), estimates(code="99999"))
    with pytest.raises(DataContractError, match="missing columns"):
        recommend_replenishment(parse_scenario(scenario()), estimates().drop(columns="std_daily"))
    with pytest.raises(DataContractError, match="finite"):
        recommend_replenishment(parse_scenario(scenario()), estimates(mean=-1.0))


@pytest.mark.parametrize(
    "payload",
    [
        scenario(items=[{k: v for k, v in item().items() if k != "lead_time_days"}]),
        scenario(items=[item(service_level=1.0)]),
        scenario(items=[item(pack_size=0)]),
        scenario(items=[item(on_hand=-1)]),
        scenario(items=[item(unit_cost=0)]),
        scenario(items=[item(), item()]),
        scenario(items=[item(supplier_id="NOPE")]),
        scenario(provenance="observed"),
        scenario(items=[]),
        scenario(extra_field=1),
    ],
)
def test_invalid_scenarios(payload: dict[str, Any]) -> None:
    with pytest.raises(ConfigurationError, match="no values are filled in"):
        parse_scenario(payload)


def test_load_scenario_file(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    path.write_text(json.dumps(scenario()), encoding="utf-8")
    assert load_scenario(path).provenance is Provenance.USER_SUPPLIED
    with pytest.raises(DataFileError, match="not found"):
        load_scenario(tmp_path / "missing.json")
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(DataFileError, match="Could not read"):
        load_scenario(path)
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="JSON object"):
        load_scenario(path)


def _demand() -> pd.DataFrame:
    dates = pd.date_range("2011-01-01", periods=120, freq="D")
    rows = []
    for code, level in (("A", 4.0), ("B", 10.0), ("Z", 0.0)):
        for i, d in enumerate(dates):
            units = level + (i % 3)
            rows.append(
                {
                    "stock_code": code,
                    "date": d,
                    "units": 0.0 if code == "Z" else units,
                    "price_observed": None if code == "Z" else 3.0,
                }
            )
    return pd.DataFrame(rows)


def test_estimates_from_history_uses_only_past_window() -> None:
    demand = _demand()
    est = estimates_from_history(demand, date(2011, 3, 31), window_days=30).set_index("stock_code")
    assert est.loc["A", "mean_daily"] == pytest.approx(5.0)
    assert est.loc["A", "std_daily"] == pytest.approx(math.sqrt(2 / 3))
    future = demand.copy()
    future.loc[future["date"] > "2011-03-31", "units"] = 1000.0
    again = estimates_from_history(future, date(2011, 3, 31), window_days=30).set_index(
        "stock_code"
    )
    pd.testing.assert_frame_equal(est, again)
    with pytest.raises(DataContractError, match="No demand history"):
        estimates_from_history(demand, date(2000, 1, 1))


def test_synthetic_scenario_is_labelled_seeded_and_skips_unusable() -> None:
    profile = demand_profile(_demand(), date(2011, 3, 31))
    a = generate_synthetic_scenario(profile, date(2011, 3, 31), seed=7)
    b = generate_synthetic_scenario(profile, date(2011, 3, 31), seed=7)
    c = generate_synthetic_scenario(profile, date(2011, 3, 31), seed=8)
    assert a == b
    assert a != c
    assert a.is_synthetic
    assert a.provenance is Provenance.SYNTHETIC
    assert "SYNTHETIC" in a.description
    assert a.assumptions["seed"] == 7
    assert a.assumptions["skipped_products"] == ["Z"]
    assert {i.stock_code for i in a.items} == {"A", "B"}
    assert all(i.unit_cost == pytest.approx(3.0 * 0.6) for i in a.items)
    assert a.budget is not None
    assert a.budget > 0
    assert isinstance(OperationalScenario.model_validate(a.model_dump()), OperationalScenario)
    rec = recommend_replenishment(a, estimates_from_history(_demand(), date(2011, 3, 31)))
    assert set(rec["inputs_provenance"]) == {"synthetic"}


def test_synthetic_assumption_validation() -> None:
    with pytest.raises(ConfigurationError):
        SyntheticAssumptions(service_level=1.0)
    with pytest.raises(ConfigurationError):
        SyntheticAssumptions(lead_time_days=(5, 2))
    profile = pd.DataFrame({"stock_code": ["A"], "mean_daily_units": [0.0], "median_price": [1.0]})
    with pytest.raises(DataContractError, match="No product"):
        generate_synthetic_scenario(profile, date(2011, 1, 1), seed=1)


def test_project_inventory() -> None:
    proj = project_inventory(
        on_hand=10, on_order=20, lead_time_days=3, daily_forecast=[4, 4, 4, 4, 4]
    )
    assert proj["projected_on_hand"].tolist() == [6, 2, 18, 14, 10]
    assert proj["arrival"].tolist() == [0, 0, 20, 0, 0]
    zero_lead = project_inventory(0, 5, 0, [1, 1])
    assert zero_lead["projected_on_hand"].tolist() == [4, 3]
    with pytest.raises(DataContractError):
        project_inventory(-1, 0, 1, [1])
    with pytest.raises(DataContractError):
        project_inventory(1, 0, 1, [float("nan")])

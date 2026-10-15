from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from supply_chain.api import API_PREFIX, create_app
from supply_chain.core.exceptions import ConfigurationError
from supply_chain.services import (
    DecisionService,
    JsonlTracker,
    LineageRecord,
    NullTracker,
    fingerprint,
    make_tracker,
)
from supply_chain.services.schemas import ForecastRequest, InventoryRequest

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("no_network")]

sys.path.insert(0, str(Path(__file__).parent))
_spec = importlib.util.spec_from_file_location("api_helpers", Path(__file__).parent / "conftest.py")
assert _spec is not None
assert _spec.loader is not None
helpers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(helpers)


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(), raise_server_exceptions=False)


def forecast_body(**kw: Any) -> dict[str, Any]:
    return {
        "series": helpers.history(),
        "cutoff": "2011-04-30",
        "horizon": 7,
        "model": "moving_average",
    } | kw


def test_health(client: TestClient) -> None:
    body = client.get(f"{API_PREFIX}/health").json()
    assert body["status"] == "ok"
    assert body["tracking_enabled"] is False
    assert "optimizations" in body["capabilities"]


@pytest.mark.parametrize("model", ["naive", "seasonal_naive", "moving_average"])
def test_forecast_endpoint(client: TestClient, model: str) -> None:
    resp = client.post(f"{API_PREFIX}/forecasts", json=forecast_body(model=model))
    assert resp.status_code == 200
    body = resp.json()
    assert body["value_type"] == "forecast"
    assert len(body["result"]["forecasts"]) == 2 * 7
    assert body["result"]["forecasts"][0]["date"] == "2011-05-01"
    assert body["lineage"]["kind"] == "forecast"
    assert len(body["lineage"]["run_id"]) == 16


def test_evaluation_endpoint(client: TestClient) -> None:
    body = {
        "series": helpers.history(),
        "models": ["naive", "seasonal_naive"],
        "baseline": "seasonal_naive",
        "horizon": 7,
        "n_origins": 2,
        "step_days": 7,
    }
    resp = client.post(f"{API_PREFIX}/evaluations", json=body)
    assert resp.status_code == 200
    result = resp.json()["result"]
    assert resp.json()["value_type"] == "measured_backtest"
    assert len(result["cutoffs"]) == 2
    assert {r["model"] for r in result["product_level"]} == {"naive", "seasonal_naive"}


def test_inventory_optimization_and_simulation_endpoints(client: TestClient) -> None:
    payload = {"scenario": helpers.scenario_payload(), "estimates": helpers.estimates()}
    inv = client.post(f"{API_PREFIX}/inventory/recommendations", json=payload).json()
    assert inv["inputs_provenance"] == "synthetic"
    assert inv["value_type"] == "calculated_estimate"
    assert len(inv["result"]["recommendations"]) == 2
    opt = client.post(f"{API_PREFIX}/optimizations", json=payload).json()
    assert opt["result"]["optimized"]["status"] == "OPTIMAL"
    assert opt["result"]["optimized"]["recommendation_valid"] is True
    sim_body = payload | {
        "replications": 20,
        "horizon_days": 7,
        "cases": [{"name": "base"}, {"name": "up", "demand_multiplier": 1.5}],
    }
    sim = client.post(f"{API_PREFIX}/scenarios/simulations", json=sim_body).json()
    assert sim["value_type"] == "simulated"
    assert {r["case"] for r in sim["result"]["rows"]} == {"base", "up"}


def test_infeasible_optimization_is_reported_not_hidden(client: TestClient) -> None:
    scenario = helpers.scenario_payload() | {"storage_capacity": 1.0}
    body = client.post(
        f"{API_PREFIX}/optimizations", json={"scenario": scenario, "estimates": helpers.estimates()}
    ).json()
    assert body["result"]["optimized"]["status"] == "INFEASIBLE"
    assert body["result"]["optimized"]["recommendation_valid"] is False
    assert body["result"]["optimized"]["lines"] == []


@pytest.mark.parametrize(
    "body",
    [
        forecast_body(horizon=91),
        forecast_body(horizon=0),
        forecast_body(model="prophet"),
        forecast_body(series=[]),
        forecast_body(series=helpers.history(codes=tuple(f"C{i}" for i in range(201)), days=3)),
        forecast_body(series=[{"stock_code": "A", "start_date": "2011-01-01", "units": [-1.0]}]),
        forecast_body(extra=1),
    ],
)
def test_validation_error_contract(client: TestClient, body: dict[str, Any]) -> None:
    resp = client.post(f"{API_PREFIX}/forecasts", json=body)
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"]


def test_domain_error_contract(client: TestClient) -> None:
    resp = client.post(f"{API_PREFIX}/forecasts", json=forecast_body(cutoff="2010-01-01"))
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "data_contract_violation"
    bad = {"scenario": helpers.scenario_payload(), "estimates": helpers.estimates()[:1]}
    resp = client.post(f"{API_PREFIX}/inventory/recommendations", json=bad)
    assert resp.status_code == 400
    assert "no demand estimate" in resp.json()["error"]["message"]


def test_unexpected_errors_do_not_leak_internals() -> None:
    class Broken(DecisionService):
        def forecast(self, req: ForecastRequest) -> dict[str, Any]:
            del req
            raise RuntimeError("secret internal detail")

    client = TestClient(create_app(service=Broken()), raise_server_exceptions=False)
    resp = client.post(f"{API_PREFIX}/forecasts", json=forecast_body())
    assert resp.status_code == 500
    assert resp.json() == {
        "error": {"code": "internal_error", "message": "Unexpected server error", "details": []}
    }


def test_service_layer_works_without_web_layer() -> None:
    svc = DecisionService()
    out = svc.inventory(
        InventoryRequest.model_validate(
            {
                "scenario": helpers.scenario_payload("user_supplied"),
                "estimates": helpers.estimates(),
            }
        )
    )
    assert out["inputs_provenance"] == "user_supplied"
    json.dumps(out)


def test_lineage_is_deterministic_and_input_sensitive() -> None:
    svc = DecisionService()
    a = svc.forecast(ForecastRequest.model_validate(forecast_body()))
    b = svc.forecast(ForecastRequest.model_validate(forecast_body()))
    c = svc.forecast(ForecastRequest.model_validate(forecast_body(horizon=8)))
    assert a["lineage"]["run_id"] == b["lineage"]["run_id"] != c["lineage"]["run_id"]
    assert a["lineage"]["input_fingerprint"] == fingerprint(
        ForecastRequest.model_validate(forecast_body()).model_dump(mode="json")
    )
    assert a["lineage"]["package_version"]


def test_tracking_disabled_by_default_and_jsonl_when_enabled(tmp_path: Path) -> None:
    assert isinstance(make_tracker("none", tmp_path), NullTracker)
    DecisionService().forecast(ForecastRequest.model_validate(forecast_body()))
    assert list(tmp_path.iterdir()) == []
    tracker = make_tracker("jsonl", tmp_path)
    assert isinstance(tracker, JsonlTracker)
    client = TestClient(create_app(tracker=tracker))
    assert client.get(f"{API_PREFIX}/health").json()["tracking_enabled"] is True
    client.post(f"{API_PREFIX}/forecasts", json=forecast_body())
    lines = (tmp_path / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["lineage"]["kind"] == "forecast"
    with pytest.raises(ConfigurationError, match="MLflow"):
        make_tracker("mlflow", tmp_path)


def test_lineage_record_run_id_excludes_timestamp() -> None:
    a = LineageRecord("k", "f", {"x": 1}, "synthetic", "simulated", created_at="2020-01-01")
    b = LineageRecord("k", "f", {"x": 1}, "synthetic", "simulated", created_at="2030-01-01")
    assert a.run_id == b.run_id

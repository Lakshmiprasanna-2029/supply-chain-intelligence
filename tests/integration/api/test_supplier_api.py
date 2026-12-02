
from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from supply_chain.api import API_PREFIX, create_app

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("no_network")]


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(), raise_server_exceptions=True)


def supplier_payload() -> dict[str, Any]:
    return {
        "orders": [
            {
                "order_id": "PO-001",
                "supplier_id": "SUP-A",
                "order_date": "2026-01-01",
                "promised_date": "2026-01-05",
                "ordered_quantity": 100,
                "unit_cost": 10.0,
            },
            {
                "order_id": "PO-002",
                "supplier_id": "SUP-B",
                "order_date": "2026-01-01",
                "promised_date": "2026-01-05",
                "ordered_quantity": 100,
                "unit_cost": 12.0,
            },
        ],
        "deliveries": [
            {
                "order_id": "PO-001",
                "actual_delivery_date": "2026-01-04",
                "received_quantity": 100,
            },
            {
                "order_id": "PO-002",
                "actual_delivery_date": "2026-01-08",
                "received_quantity": 90,
            },
        ],
    }


def test_supplier_intelligence_endpoint(client: TestClient) -> None:
    response = client.post(
        f"{API_PREFIX}/suppliers/intelligence",
        json=supplier_payload(),
    )

    assert response.status_code == 200

    body = response.json()

    assert body["value_type"] == "calculated_estimate"
    assert body["inputs_provenance"] == "user_supplied"
    assert body["lineage"]["kind"] == "supplier_intelligence"

    result = body["result"]

    assert len(result["performance"]) == 2
    assert len(result["rankings"]) == 2

    assert result["rankings"][0]["supplier_id"] == "SUP-A"
    assert result["rankings"][0]["overall_score"] > (
        result["rankings"][1]["overall_score"]
    )


def test_supplier_intelligence_rejects_invalid_quantity(
    client: TestClient,
) -> None:
    payload = supplier_payload()
    payload["orders"][0]["ordered_quantity"] = -10

    response = client.post(
        f"{API_PREFIX}/suppliers/intelligence",
        json=payload,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_supplier_intelligence_capability_is_advertised(
    client: TestClient,
) -> None:
    response = client.get(f"{API_PREFIX}/health")

    assert response.status_code == 200
    assert "supplier_intelligence" in response.json()["capabilities"]

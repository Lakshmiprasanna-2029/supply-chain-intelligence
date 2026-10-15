from __future__ import annotations

import socket
from typing import Any

import pytest


def history(codes: tuple[str, ...] = ("A", "B"), days: int = 120) -> list[dict[str, Any]]:
    out = []
    for k, code in enumerate(codes):
        units = [float((i + k) % 5) for i in range(days)]
        out.append({"stock_code": code, "start_date": "2011-01-03", "units": units})
    return out


def scenario_payload(provenance: str = "synthetic") -> dict[str, Any]:
    def item(code: str) -> dict[str, Any]:
        return {
            "stock_code": code,
            "supplier_id": "S1",
            "on_hand": 5,
            "on_order": 0,
            "lead_time_days": 3,
            "lead_time_std_days": 0.5,
            "review_period_days": 7,
            "service_level": 0.9,
            "unit_cost": 2.0,
            "holding_cost_rate": 0.25,
            "order_cost": 5.0,
            "shortage_cost": 1.5,
            "moq": 0,
            "pack_size": 2,
            "unit_volume": 1.0,
        }

    return {
        "name": "api-test",
        "provenance": provenance,
        "as_of": "2011-04-30",
        "items": [item("A"), item("B")],
        "suppliers": [{"supplier_id": "S1"}],
        "budget": 40.0,
        "storage_capacity": 500.0,
    }


def estimates() -> list[dict[str, Any]]:
    return [
        {"stock_code": "A", "mean_daily": 3.0, "std_daily": 2.0, "source": "test"},
        {"stock_code": "B", "mean_daily": 1.0, "std_daily": 1.0, "source": "test"},
    ]


_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test if anything connects to a non-loopback address.

    Loopback is allowed because the Windows event loop uses a local socketpair internally.
    """
    real_connect = socket.socket.connect

    def guarded(self: socket.socket, address: Any) -> None:
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in _LOOPBACK:
            raise AssertionError(f"network access attempted to {host}")
        real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)

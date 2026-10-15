"""FastAPI application exposing the decision services under ``/api/v1``.

Routes are thin: they validate input with the shared pydantic schemas, call
:class:`DecisionService` and translate errors into one contract::

    {"error": {"code": "...", "message": "...", "details": [...]}}

* 422 ``validation_error`` — request does not match the schema (field paths in details);
* 400 ``invalid_input`` / ``data_contract_violation`` — domain validation failed;
* 500 ``internal_error`` — unexpected failure; internals are not exposed.

The API is read/compute-only: it never places orders or writes to external systems.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import supply_chain
from supply_chain.core.exceptions import ConfigurationError, DataError, SupplyChainError
from supply_chain.core.logging import get_logger
from supply_chain.services.decision import DecisionService
from supply_chain.services.lineage import Tracker
from supply_chain.services.schemas import (
    EvaluationRequest,
    ForecastRequest,
    InventoryRequest,
    OptimizationServiceRequest,
    SimulationServiceRequest,
)

_LOG = get_logger(__name__)
API_PREFIX = "/api/v1"


def _error(status: int, code: str, message: str, details: list[Any] | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "details": details or []}},
    )


def create_app(service: DecisionService | None = None, tracker: Tracker | None = None) -> FastAPI:
    """Build the app. Inject ``service`` (or a ``tracker``) for testing or configuration."""
    svc = service or DecisionService(tracker)
    app = FastAPI(
        title="Supply Chain Intelligence API",
        version=supply_chain.__version__,
        description="Forecasting, evaluation, inventory, optimization and simulation services. "
        "Operational inputs are labelled by provenance; no external side effects.",
    )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {
                "loc": [str(p) for p in err.get("loc", ())],
                "type": err.get("type"),
                "msg": err.get("msg"),
            }
            for err in exc.errors()
        ]
        return _error(422, "validation_error", "Request failed validation", details)

    @app.exception_handler(ConfigurationError)
    async def _configuration(_: Request, exc: ConfigurationError) -> JSONResponse:
        return _error(400, "invalid_input", str(exc))

    @app.exception_handler(DataError)
    async def _data(_: Request, exc: DataError) -> JSONResponse:
        return _error(400, "data_contract_violation", str(exc))

    @app.exception_handler(SupplyChainError)
    async def _domain(_: Request, exc: SupplyChainError) -> JSONResponse:
        return _error(400, "invalid_input", str(exc))

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        _LOG.error("Unhandled %s in API request", type(exc).__name__)
        return _error(500, "internal_error", "Unexpected server error")

    @app.get(f"{API_PREFIX}/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": supply_chain.__version__,
            "tracking_enabled": svc.tracker.enabled,
            "capabilities": [
                "forecasts",
                "evaluations",
                "inventory",
                "optimizations",
                "simulations",
            ],
        }

    @app.post(f"{API_PREFIX}/forecasts")
    def forecasts(req: ForecastRequest) -> dict[str, Any]:
        return svc.forecast(req)

    @app.post(f"{API_PREFIX}/evaluations")
    def evaluations(req: EvaluationRequest) -> dict[str, Any]:
        return svc.evaluate(req)

    @app.post(f"{API_PREFIX}/inventory/recommendations")
    def inventory(req: InventoryRequest) -> dict[str, Any]:
        return svc.inventory(req)

    @app.post(f"{API_PREFIX}/optimizations")
    def optimizations(req: OptimizationServiceRequest) -> dict[str, Any]:
        return svc.optimize(req)

    @app.post(f"{API_PREFIX}/scenarios/simulations")
    def simulations(req: SimulationServiceRequest) -> dict[str, Any]:
        return svc.simulate(req)

    return app

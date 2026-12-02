"""Bounded request models for the decision services (shared by API and dashboard)."""

from __future__ import annotations

from datetime import date
from typing import Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from supply_chain.scenarios.models import OperationalScenario
from supply_chain.suppliers.schemas import (
    PurchaseOrderRecord,
    SupplierDeliveryRecord,
)


MAX_SERIES: Final = 200
MAX_HISTORY_DAYS: Final = 1500
MAX_HORIZON: Final = 90
MAX_ITEMS: Final = 500
MAX_REPLICATIONS: Final = 1000
MAX_ORIGINS: Final = 12

ModelName = Literal["naive", "seasonal_naive", "moving_average", "gradient_boosting"]


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SeriesHistory(_Strict):
    """Consecutive daily history of one product starting at ``start_date``."""

    stock_code: str = Field(min_length=1, max_length=64)
    start_date: date
    units: list[float] = Field(min_length=1, max_length=MAX_HISTORY_DAYS)
    trading: list[bool] | None = Field(
        default=None, description="shop open per day; defaults to every day open"
    )
    prices: list[float | None] | None = Field(
        default=None, description="last observed unit price per day (GBP), optional"
    )

    @model_validator(mode="after")
    def _check(self) -> Self:
        if any(u < 0 or u != u for u in self.units):
            raise ValueError("units must be non-negative numbers")
        if self.trading is not None and len(self.trading) != len(self.units):
            raise ValueError("trading must have the same length as units")
        if self.prices is not None and len(self.prices) != len(self.units):
            raise ValueError("prices must have the same length as units")
        return self


class HistoryPayload(_Strict):
    series: list[SeriesHistory] = Field(min_length=1, max_length=MAX_SERIES)

    @model_validator(mode="after")
    def _unique(self) -> Self:
        codes = [s.stock_code for s in self.series]
        if len(codes) != len(set(codes)):
            raise ValueError("stock_code values must be unique")
        return self


class ForecastRequest(HistoryPayload):
    model: ModelName = "moving_average"
    cutoff: date
    horizon: int = Field(ge=1, le=MAX_HORIZON)
    window: int = Field(default=28, ge=1, le=365, description="moving_average window")
    season: int = Field(default=7, ge=1, le=366, description="seasonal_naive season")
    zero_closed_weekdays: bool = True


class EvaluationRequest(HistoryPayload):
    models: list[ModelName] = Field(min_length=1, max_length=4)
    baseline: ModelName = "seasonal_naive"
    horizon: int = Field(default=28, ge=1, le=MAX_HORIZON)
    n_origins: int = Field(default=3, ge=1, le=MAX_ORIGINS)
    step_days: int = Field(default=28, ge=1, le=365)

    @model_validator(mode="after")
    def _baseline_listed(self) -> Self:
        if len(set(self.models)) != len(self.models):
            raise ValueError("models must be unique")
        if self.baseline not in self.models:
            raise ValueError("baseline must be one of models")
        return self


class DemandEstimate(_Strict):
    stock_code: str = Field(min_length=1, max_length=64)
    mean_daily: float = Field(ge=0)
    std_daily: float = Field(ge=0)
    source: str = Field(min_length=1, max_length=200)


class InventoryRequest(_Strict):
    scenario: OperationalScenario
    estimates: list[DemandEstimate] = Field(min_length=1, max_length=MAX_ITEMS)

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if len(self.scenario.items) > MAX_ITEMS:
            raise ValueError(f"scenario may contain at most {MAX_ITEMS} items")
        return self


class OptimizationServiceRequest(InventoryRequest):
    min_coverage: float = Field(default=0.0, ge=0, le=1)
    time_limit_seconds: float = Field(default=10.0, gt=0, le=60)


class StressCaseSpec(_Strict):
    name: str = Field(min_length=1, max_length=64)
    demand_multiplier: float = Field(default=1.0, ge=0, le=100)
    lead_time_multiplier: float = Field(default=1.0, ge=0, le=100)
    unit_cost_multiplier: float = Field(default=1.0, gt=0, le=100)
    budget_multiplier: float = Field(default=1.0, ge=0, le=100)
    capacity_multiplier: float = Field(default=1.0, gt=0, le=100)


class SimulationServiceRequest(InventoryRequest):
    cases: list[StressCaseSpec] | None = Field(default=None, max_length=20)
    horizon_days: int = Field(default=28, ge=1, le=MAX_HORIZON)
    replications: int = Field(default=200, ge=1, le=MAX_REPLICATIONS)
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
class SupplierIntelligenceRequest(_Strict):
    """Validated supplier history for reliability analysis."""

    orders: list[PurchaseOrderRecord] = Field(min_length=1, max_length=10000)
    deliveries: list[SupplierDeliveryRecord] = Field(max_length=10000)

"""Solver-independent optimization contracts.

Cost model for one replenishment cycle (GBP), identical for baseline and optimizer:

* ordering cost: ``order_cost`` per item with a positive order,
* holding cost: ``holding_cost_per_unit`` * units ordered (cycle holding approximation),
* shortage penalty: ``shortage_cost`` * units by which ``inventory_position + order`` falls
  short of ``target_level`` (the (R, S) order-up-to level).

Purchase spend (``unit_cost`` * units) is *constrained* by the budget, not minimised: stock
bought is later sold, so spending is a resource limit rather than a loss.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SolveStatus(StrEnum):
    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNBOUNDED = "UNBOUNDED"
    NOT_SOLVED = "NOT_SOLVED"
    ERROR = "ERROR"

    @property
    def has_solution(self) -> bool:
        return self in (SolveStatus.OPTIMAL, SolveStatus.FEASIBLE)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class OptimizationItem(_Frozen):
    stock_code: str = Field(min_length=1)
    supplier_id: str = Field(min_length=1)
    inventory_position: int = Field(ge=0, description="on hand + on order, units")
    target_level: float = Field(ge=0, description="order-up-to level S, units")
    unit_cost: float = Field(gt=0, description="GBP per unit (budget)")
    unit_volume: float = Field(gt=0, description="storage units per unit")
    order_cost: float = Field(ge=0, description="GBP per item ordered")
    holding_cost_per_unit: float = Field(ge=0, description="GBP per unit per cycle")
    shortage_cost: float = Field(ge=0, description="GBP per unit below target")
    moq: int = Field(ge=0)
    pack_size: int = Field(ge=1)
    max_order_units: int | None = Field(default=None, ge=0)

    @property
    def gap(self) -> float:
        return max(0.0, self.target_level - self.inventory_position)


class SupplierLimit(_Frozen):
    supplier_id: str = Field(min_length=1)
    max_units: int = Field(ge=0)


class OptimizationRequest(_Frozen):
    name: str = "replenishment"
    inputs_provenance: str = Field(description="provenance of the operational inputs")
    items: tuple[OptimizationItem, ...] = Field(min_length=1)
    budget: float | None = Field(default=None, ge=0, description="GBP per cycle")
    storage_capacity: float | None = Field(default=None, ge=0, description="storage units")
    supplier_limits: tuple[SupplierLimit, ...] = ()
    min_coverage: float = Field(
        default=0.0, ge=0, le=1, description="share of each item's gap that must be covered"
    )
    time_limit_seconds: float = Field(default=30.0, gt=0, le=3600)

    @model_validator(mode="after")
    def _unique(self) -> Self:
        codes = [i.stock_code for i in self.items]
        if len(codes) != len(set(codes)):
            raise ValueError("stock_code values must be unique")
        sups = [s.supplier_id for s in self.supplier_limits]
        if len(sups) != len(set(sups)):
            raise ValueError("supplier limits must be unique per supplier")
        return self


class OrderLine(_Frozen):
    stock_code: str
    supplier_id: str
    quantity: int
    packs: int
    purchase_value: float
    volume: float
    shortfall_units: float


class ConstraintCheck(_Frozen):
    name: str
    lhs: float
    rhs: float
    sense: str
    satisfied: bool
    slack: float


class CostBreakdown(_Frozen):
    ordering: float
    holding: float
    shortage: float

    @property
    def total(self) -> float:
        return self.ordering + self.holding + self.shortage


class PolicyResult(_Frozen):
    """Evaluated plan from either the baseline policy or the optimizer."""

    policy: str
    status: SolveStatus
    recommendation_valid: bool = Field(
        description="True only for a solved, constraint-satisfying plan"
    )
    objective_value: float | None
    solver_objective: float | None = None
    costs: CostBreakdown | None
    lines: tuple[OrderLine, ...] = ()
    constraints: tuple[ConstraintCheck, ...] = ()
    violations: tuple[str, ...] = ()
    purchase_value: float | None = None
    total_shortfall_units: float | None = None
    solver: str | None = None
    wall_time_seconds: float | None = None
    inputs_provenance: str
    message: str = ""

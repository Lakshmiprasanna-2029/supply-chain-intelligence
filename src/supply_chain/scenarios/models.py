"""Typed contract for operational inputs. Units are stated on every field."""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from supply_chain.core.exceptions import ConfigurationError, DataFileError


class Provenance(StrEnum):
    SYNTHETIC = "synthetic"
    USER_SUPPLIED = "user_supplied"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Supplier(_Frozen):
    supplier_id: str = Field(min_length=1)
    max_units_per_order: int | None = Field(
        default=None, ge=1, description="total units per replenishment cycle across items"
    )


class ItemOperations(_Frozen):
    """Operational facts for one stock code. All fields are required unless defaulted."""

    stock_code: str = Field(min_length=1)
    supplier_id: str = Field(min_length=1)
    on_hand: int = Field(ge=0, description="units physically in stock at as_of")
    on_order: int = Field(ge=0, description="units ordered, arriving within the lead time")
    lead_time_days: int = Field(ge=0, le=365)
    lead_time_std_days: float = Field(default=0.0, ge=0, le=365)
    review_period_days: int = Field(ge=1, le=365)
    service_level: float = Field(gt=0, lt=1, description="target cycle service level")
    unit_cost: float = Field(gt=0, description="GBP per unit")
    holding_cost_rate: float = Field(ge=0, le=5, description="fraction of unit cost per year")
    order_cost: float = Field(ge=0, description="GBP per order placed for this item")
    shortage_cost: float = Field(ge=0, description="GBP per unit short (penalty proxy)")
    moq: int = Field(ge=0, description="minimum order quantity in units (0 = none)")
    pack_size: int = Field(ge=1, description="orders are multiples of this many units")
    unit_volume: float = Field(gt=0, description="storage units occupied per unit")


class OperationalScenario(_Frozen):
    """A named set of operational inputs with an explicit provenance label."""

    name: str = Field(min_length=1)
    provenance: Provenance
    as_of: str = Field(description="ISO date the stock positions refer to")
    description: str = ""
    assumptions: dict[str, Any] = Field(default_factory=dict)
    items: tuple[ItemOperations, ...] = Field(min_length=1)
    suppliers: tuple[Supplier, ...] = Field(min_length=1)
    budget: float | None = Field(default=None, ge=0, description="GBP per replenishment cycle")
    storage_capacity: float | None = Field(
        default=None, gt=0, description="storage units available for on-hand + arriving stock"
    )

    @model_validator(mode="after")
    def _check_references(self) -> Self:
        codes = [i.stock_code for i in self.items]
        if len(codes) != len(set(codes)):
            raise ValueError("stock_code values must be unique within a scenario")
        supplier_ids = [s.supplier_id for s in self.suppliers]
        if len(supplier_ids) != len(set(supplier_ids)):
            raise ValueError("supplier_id values must be unique")
        unknown = sorted({i.supplier_id for i in self.items} - set(supplier_ids))
        if unknown:
            raise ValueError(f"items reference unknown suppliers {unknown}")
        return self

    @property
    def is_synthetic(self) -> bool:
        return self.provenance is Provenance.SYNTHETIC

    def item(self, stock_code: str) -> ItemOperations:
        for item in self.items:
            if item.stock_code == stock_code:
                return item
        raise KeyError(stock_code)


def parse_scenario(payload: dict[str, Any]) -> OperationalScenario:
    """Validate a scenario payload; missing or invalid fields raise ConfigurationError."""
    try:
        return OperationalScenario.model_validate(payload)
    except ValidationError as exc:
        problems = sorted(
            {f"{'.'.join(str(p) for p in e['loc'])}: {e['type']}" for e in exc.errors()}
        )
        raise ConfigurationError(
            "Invalid operational scenario (no values are filled in automatically): "
            + "; ".join(problems[:20])
        ) from exc


def load_scenario(path: Path) -> OperationalScenario:
    """Load a scenario JSON file."""
    if not path.is_file():
        raise DataFileError(f"Scenario file not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataFileError(f"Could not read scenario {path.name}: {type(exc).__name__}") from exc
    if not isinstance(payload, dict):
        raise ConfigurationError("Scenario file must contain a JSON object")
    return parse_scenario(payload)

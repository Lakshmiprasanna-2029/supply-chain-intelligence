
"""Validated supplier purchase-order and delivery records."""

from __future__ import annotations

from datetime import date
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _StrictModel(BaseModel):
    """Immutable model that rejects unexpected fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class PurchaseOrderRecord(_StrictModel):
    """A purchase order placed with a supplier."""

    order_id: str = Field(min_length=1, max_length=64)
    supplier_id: str = Field(min_length=1, max_length=64)
    order_date: date
    promised_date: date
    ordered_quantity: float = Field(gt=0)
    unit_cost: float = Field(gt=0)

    @model_validator(mode="after")
    def validate_dates(self) -> Self:
        if self.promised_date < self.order_date:
            raise ValueError("promised_date cannot be before order_date")
        return self


class SupplierDeliveryRecord(_StrictModel):
    """Actual delivery information associated with a purchase order."""

    order_id: str = Field(min_length=1, max_length=64)
    actual_delivery_date: date
    received_quantity: float = Field(ge=0)

    @model_validator(mode="after")
    def validate_delivery_date(self) -> Self:
        if self.actual_delivery_date < date.min:
            raise ValueError("Invalid actual delivery date")
        return self



def validate_supplier_records(
    orders: list[PurchaseOrderRecord],
    deliveries: list[SupplierDeliveryRecord],
) -> None:
    """Validate uniqueness and referential integrity across supplier records."""

    order_ids = [order.order_id for order in orders]

    if len(order_ids) != len(set(order_ids)):
        raise ValueError("Purchase-order IDs must be unique")

    known_orders = set(order_ids)
    delivery_ids = [delivery.order_id for delivery in deliveries]

    unknown = set(delivery_ids) - known_orders
    if unknown:
        raise ValueError(
            f"Delivery records reference unknown purchase orders: {sorted(unknown)}"
        )

    if len(delivery_ids) != len(set(delivery_ids)):
        raise ValueError("Each purchase order may have only one delivery record")

    order_map = {order.order_id: order for order in orders}

    for delivery in deliveries:
        order = order_map[delivery.order_id]

        if delivery.actual_delivery_date < order.order_date:
            raise ValueError(
                f"Delivery date cannot precede order date for {delivery.order_id}"
            )

        if delivery.received_quantity > order.ordered_quantity:
            raise ValueError(
                f"Received quantity exceeds ordered quantity for {delivery.order_id}"
            )

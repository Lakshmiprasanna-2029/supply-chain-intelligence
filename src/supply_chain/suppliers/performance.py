
"""Supplier delivery and fulfilment performance calculations."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from supply_chain.suppliers.schemas import (
    PurchaseOrderRecord,
    SupplierDeliveryRecord,
    validate_supplier_records,
)


@dataclass(frozen=True)
class SupplierPerformance:
    """Performance metrics for one supplier."""

    supplier_id: str
    total_orders: int
    delivered_orders: int
    pending_orders: int
    on_time_orders: int
    late_orders: int
    on_time_delivery_rate: float | None
    average_delay_days: float | None
    fulfilment_rate: float | None
    total_ordered_quantity: float
    total_received_quantity: float
    quantity_shortfall: float


def calculate_supplier_performance(
    orders: list[PurchaseOrderRecord],
    deliveries: list[SupplierDeliveryRecord],
) -> dict[str, SupplierPerformance]:
    """Calculate delivery performance metrics for every supplier.

    Pending orders are excluded from delivery-performance denominators.
    A delivery record represents one consolidated delivery per purchase order.
    """

    validate_supplier_records(orders, deliveries)

    orders_by_supplier: dict[str, list[PurchaseOrderRecord]] = defaultdict(list)

    for order in orders:
        orders_by_supplier[order.supplier_id].append(order)

    delivery_by_order = {
        delivery.order_id: delivery
        for delivery in deliveries
    }

    results: dict[str, SupplierPerformance] = {}

    for supplier_id, supplier_orders in orders_by_supplier.items():
        delivered = [
            order
            for order in supplier_orders
            if order.order_id in delivery_by_order
        ]

        pending_count = len(supplier_orders) - len(delivered)

        on_time_count = 0
        late_count = 0
        total_delay_days = 0

        delivered_ordered_quantity = 0.0
        received_quantity = 0.0

        for order in delivered:
            delivery = delivery_by_order[order.order_id]

            delay_days = (
                delivery.actual_delivery_date - order.promised_date
            ).days

            if delay_days <= 0:
                on_time_count += 1
            else:
                late_count += 1
                total_delay_days += delay_days

            delivered_ordered_quantity += order.ordered_quantity
            received_quantity += delivery.received_quantity

        delivered_count = len(delivered)

        if delivered_count:
            on_time_rate = (
                on_time_count / delivered_count
            ) * 100

            average_delay = (
                total_delay_days / delivered_count
            )

            fulfilment_rate = (
                received_quantity / delivered_ordered_quantity
            ) * 100
        else:
            on_time_rate = None
            average_delay = None
            fulfilment_rate = None

        shortfall = max(
            0.0,
            delivered_ordered_quantity - received_quantity,
        )

        results[supplier_id] = SupplierPerformance(
            supplier_id=supplier_id,
            total_orders=len(supplier_orders),
            delivered_orders=delivered_count,
            pending_orders=pending_count,
            on_time_orders=on_time_count,
            late_orders=late_count,
            on_time_delivery_rate=on_time_rate,
            average_delay_days=average_delay,
            fulfilment_rate=fulfilment_rate,
            total_ordered_quantity=delivered_ordered_quantity,
            total_received_quantity=received_quantity,
            quantity_shortfall=shortfall,
        )

    return results

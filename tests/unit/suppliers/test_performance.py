
from datetime import date

import pytest

from supply_chain.suppliers.performance import (
    calculate_supplier_performance,
)
from supply_chain.suppliers.schemas import (
    PurchaseOrderRecord,
    SupplierDeliveryRecord,
)


def make_order(
    order_id: str,
    supplier_id: str,
    promised_date: date,
    quantity: float = 100,
) -> PurchaseOrderRecord:
    return PurchaseOrderRecord(
        order_id=order_id,
        supplier_id=supplier_id,
        order_date=date(2026, 1, 1),
        promised_date=promised_date,
        ordered_quantity=quantity,
        unit_cost=10,
    )


def make_delivery(
    order_id: str,
    actual_date: date,
    quantity: float = 100,
) -> SupplierDeliveryRecord:
    return SupplierDeliveryRecord(
        order_id=order_id,
        actual_delivery_date=actual_date,
        received_quantity=quantity,
    )


def test_on_time_delivery_rate():
    orders = [
        make_order("PO1", "SUP1", date(2026, 1, 10)),
        make_order("PO2", "SUP1", date(2026, 1, 15)),
    ]

    deliveries = [
        make_delivery("PO1", date(2026, 1, 10)),
        make_delivery("PO2", date(2026, 1, 17)),
    ]

    result = calculate_supplier_performance(orders, deliveries)["SUP1"]

    assert result.on_time_orders == 1
    assert result.late_orders == 1
    assert result.on_time_delivery_rate == 50
    assert result.average_delay_days == 1


def test_partial_quantity_fulfilment():
    orders = [
        make_order("PO1", "SUP1", date(2026, 1, 10), 100),
    ]

    deliveries = [
        make_delivery("PO1", date(2026, 1, 10), 80),
    ]

    result = calculate_supplier_performance(orders, deliveries)["SUP1"]

    assert result.fulfilment_rate == 80
    assert result.quantity_shortfall == 20


def test_pending_orders_are_not_counted_as_late():
    orders = [
        make_order("PO1", "SUP1", date(2026, 1, 10)),
        make_order("PO2", "SUP1", date(2026, 1, 15)),
    ]

    deliveries = [
        make_delivery("PO1", date(2026, 1, 10)),
    ]

    result = calculate_supplier_performance(orders, deliveries)["SUP1"]

    assert result.total_orders == 2
    assert result.delivered_orders == 1
    assert result.pending_orders == 1
    assert result.on_time_orders == 1
    assert result.late_orders == 0


def test_supplier_with_no_delivery_history():
    orders = [
        make_order("PO1", "SUP1", date(2026, 1, 10)),
    ]

    result = calculate_supplier_performance(orders, [])["SUP1"]

    assert result.delivered_orders == 0
    assert result.pending_orders == 1
    assert result.on_time_delivery_rate is None
    assert result.average_delay_days is None
    assert result.fulfilment_rate is None


def test_invalid_delivery_reference_is_rejected():
    orders = [
        make_order("PO1", "SUP1", date(2026, 1, 10)),
    ]

    deliveries = [
        make_delivery("UNKNOWN", date(2026, 1, 10)),
    ]

    with pytest.raises(ValueError, match="unknown purchase orders"):
        calculate_supplier_performance(orders, deliveries)

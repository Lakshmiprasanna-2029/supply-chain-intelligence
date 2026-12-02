
from datetime import date

import pandas as pd
import pytest

from supply_chain.core.exceptions import DataContractError
from supply_chain.suppliers.ingest import load_supplier_records


def test_load_supplier_records_successfully(tmp_path):
    orders = pd.DataFrame(
        [
            {
                "order_id": "PO001",
                "supplier_id": "SUP001",
                "order_date": "2026-01-01",
                "promised_date": "2026-01-05",
                "ordered_quantity": "100",
                "unit_cost": "25.50",
            }
        ]
    )

    deliveries = pd.DataFrame(
        [
            {
                "order_id": "PO001",
                "actual_delivery_date": "2026-01-05",
                "received_quantity": "100",
            }
        ]
    )

    orders_path = tmp_path / "orders.csv"
    deliveries_path = tmp_path / "deliveries.csv"

    orders.to_csv(orders_path, index=False)
    deliveries.to_csv(deliveries_path, index=False)

    result = load_supplier_records(orders_path, deliveries_path)

    assert len(result.orders) == 1
    assert len(result.deliveries) == 1
    assert result.orders[0].supplier_id == "SUP001"
    assert result.orders[0].order_date == date(2026, 1, 1)
    assert result.deliveries[0].received_quantity == 100


def test_missing_purchase_order_file_is_rejected(tmp_path):
    deliveries_path = tmp_path / "deliveries.csv"

    pd.DataFrame(
        [
            {
                "order_id": "PO001",
                "actual_delivery_date": "2026-01-05",
                "received_quantity": "100",
            }
        ]
    ).to_csv(deliveries_path, index=False)

    with pytest.raises(Exception, match="not found"):
        load_supplier_records(
            tmp_path / "missing.csv",
            deliveries_path,
        )


def test_missing_required_column_is_rejected(tmp_path):
    orders_path = tmp_path / "orders.csv"
    deliveries_path = tmp_path / "deliveries.csv"

    pd.DataFrame(
        [{"order_id": "PO001", "supplier_id": "SUP001"}]
    ).to_csv(orders_path, index=False)

    pd.DataFrame(
        [
            {
                "order_id": "PO001",
                "actual_delivery_date": "2026-01-05",
                "received_quantity": "100",
            }
        ]
    ).to_csv(deliveries_path, index=False)

    with pytest.raises(DataContractError, match="missing required columns"):
        load_supplier_records(orders_path, deliveries_path)


def test_invalid_delivery_reference_is_rejected(tmp_path):
    orders_path = tmp_path / "orders.csv"
    deliveries_path = tmp_path / "deliveries.csv"

    pd.DataFrame(
        [
            {
                "order_id": "PO001",
                "supplier_id": "SUP001",
                "order_date": "2026-01-01",
                "promised_date": "2026-01-05",
                "ordered_quantity": "100",
                "unit_cost": "25.50",
            }
        ]
    ).to_csv(orders_path, index=False)

    pd.DataFrame(
        [
            {
                "order_id": "PO999",
                "actual_delivery_date": "2026-01-05",
                "received_quantity": "100",
            }
        ]
    ).to_csv(deliveries_path, index=False)

    with pytest.raises(DataContractError, match="unknown purchase orders"):
        load_supplier_records(orders_path, deliveries_path)


def test_invalid_quantity_is_rejected(tmp_path):
    orders_path = tmp_path / "orders.csv"
    deliveries_path = tmp_path / "deliveries.csv"

    pd.DataFrame(
        [
            {
                "order_id": "PO001",
                "supplier_id": "SUP001",
                "order_date": "2026-01-01",
                "promised_date": "2026-01-05",
                "ordered_quantity": "-10",
                "unit_cost": "25.50",
            }
        ]
    ).to_csv(orders_path, index=False)

    pd.DataFrame(
        [
            {
                "order_id": "PO001",
                "actual_delivery_date": "2026-01-05",
                "received_quantity": "5",
            }
        ]
    ).to_csv(deliveries_path, index=False)

    with pytest.raises(DataContractError, match="invalid purchase order"):
        load_supplier_records(orders_path, deliveries_path)
    # An empty delivery file is also rejected by the ingestion contract.
    # This test checks that invalid purchase-order quantities are rejected.
    with pytest.raises(DataContractError):
        load_supplier_records(orders_path, deliveries_path)

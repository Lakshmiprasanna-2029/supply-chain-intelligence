
"""CSV ingestion and validation for supplier purchase-order history."""

from __future__ import annotations
from pydantic import ValidationError
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from supply_chain.core.exceptions import DataContractError, DataFileError
from supply_chain.suppliers.schemas import (
    PurchaseOrderRecord,
    SupplierDeliveryRecord,
    validate_supplier_records,
)


@dataclass(frozen=True)
class SupplierIngestionResult:
    """Validated supplier purchase orders and delivery records."""

    orders: list[PurchaseOrderRecord]
    deliveries: list[SupplierDeliveryRecord]

def _read_supplier_csv(
    path: Path,
    required_columns: tuple[str, ...],
) -> pd.DataFrame:
    """Read a supplier CSV and validate its required columns."""

    if not path.exists():
        raise DataFileError(f"Supplier data file not found: {path}")

    if not path.is_file():
        raise DataFileError(f"Expected a file but found a directory: {path}")

    if path.suffix.lower() != ".csv":
        raise DataFileError(f"Expected a CSV file: {path.name}")

    try:
        frame = pd.read_csv(
            path,
            dtype=str,
            keep_default_na=False,
            na_values=[""],
        )
    except (OSError, ValueError, UnicodeError, pd.errors.ParserError) as exc:
        raise DataFileError(
            f"Could not read {path.name}: {type(exc).__name__}"
        ) from exc

    frame.columns = [str(column).strip() for column in frame.columns]

    if frame.columns.duplicated().any():
        raise DataContractError(
            f"{path.name} contains duplicate column names"
        )

    missing = sorted(set(required_columns) - set(frame.columns))

    if missing:
        raise DataContractError(
            f"{path.name} is missing required columns: {missing}"
        )

    if frame.empty:
        raise DataContractError(
            f"{path.name} contains no data rows"
        )

    return frame.loc[:, list(required_columns)]

def load_supplier_records(
    orders_path: Path,
    deliveries_path: Path,
) -> SupplierIngestionResult:
    """Load and validate purchase orders and delivery records from CSV files."""

    order_columns = (
        "order_id",
        "supplier_id",
        "order_date",
        "promised_date",
        "ordered_quantity",
        "unit_cost",
    )

    delivery_columns = (
        "order_id",
        "actual_delivery_date",
        "received_quantity",
    )

    orders_frame = _read_supplier_csv(orders_path, order_columns)
    deliveries_frame = _read_supplier_csv(deliveries_path, delivery_columns)

    orders = []
    for row_number, (_, row) in enumerate(orders_frame.iterrows(), start=1):
        try:
            orders.append(PurchaseOrderRecord.model_validate(row.to_dict()))
        except ValidationError as exc:
            details = "; ".join(
                f"{'.'.join(map(str, error['loc']))}: {error['msg']}"
                for error in exc.errors()
            )
            raise DataContractError(
                f"{orders_path.name}: invalid purchase order at data row "
                f"{row_number}: {details}"
            ) from exc

    deliveries = []
    for row_number, (_, row) in enumerate(deliveries_frame.iterrows(), start=1):
        try:
            deliveries.append(
                SupplierDeliveryRecord.model_validate(row.to_dict())
            )
        except ValidationError as exc:
            details = "; ".join(
                f"{'.'.join(map(str, error['loc']))}: {error['msg']}"
                for error in exc.errors()
            )
            raise DataContractError(
                f"{deliveries_path.name}: invalid delivery at data row "
                f"{row_number}: {details}"
            ) from exc

    try:
        validate_supplier_records(orders, deliveries)
    except ValueError as exc:
        raise DataContractError(
            f"Supplier records violate the data contract: {exc}"
        ) from exc

    return SupplierIngestionResult(
        orders=orders,
        deliveries=deliveries,
    )

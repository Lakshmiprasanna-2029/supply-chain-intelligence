
"""Enrich replenishment recommendations with supplier intelligence."""

from __future__ import annotations

import pandas as pd

from supply_chain.core.exceptions import DataContractError
from supply_chain.suppliers.performance import (
    SupplierPerformance,
)
from supply_chain.suppliers.scoring import (
    calculate_reliability_score,
)


def enrich_recommendations(
    recommendations: pd.DataFrame,
    performances: list[SupplierPerformance],
) -> pd.DataFrame:
    """Attach supplier performance and reliability metrics to recommendations.

    Existing order quantities and optimization inputs are not modified.

    Recommendations whose suppliers have no performance history receive
    an INSUFFICIENT_DATA rating and a missing reliability score.
    """

    required = {"supplier_id"}
    missing = sorted(required - set(recommendations.columns))

    if missing:
        raise DataContractError(
            f"recommendations missing columns {missing}"
        )

    if recommendations["supplier_id"].isna().any():
        raise DataContractError(
            "recommendations contain missing supplier IDs"
        )

    performance_by_supplier = {}

    for performance in performances:
        supplier_id = performance.supplier_id

        if supplier_id in performance_by_supplier:
            raise DataContractError(
                f"duplicate supplier performance record: {supplier_id}"
            )

        performance_by_supplier[supplier_id] = performance

    rows = []

    for performance in performances:
        score = calculate_reliability_score(performance)

        rows.append(
            {
                "supplier_id": performance.supplier_id,
                "supplier_reliability_score": score.overall_score,
                "supplier_rating": score.rating,
                "supplier_on_time_rate": performance.on_time_delivery_rate,
                "supplier_fulfilment_rate": performance.fulfilment_rate,
                "supplier_average_delay_days": performance.average_delay_days,
                "supplier_delivered_orders": performance.delivered_orders,
                "supplier_pending_orders": performance.pending_orders,
            }
        )

    supplier_metrics = pd.DataFrame(rows)

    enriched = recommendations.copy()

    if supplier_metrics.empty:
        enriched["supplier_reliability_score"] = None
        enriched["supplier_rating"] = "INSUFFICIENT_DATA"
        enriched["supplier_on_time_rate"] = None
        enriched["supplier_fulfilment_rate"] = None
        enriched["supplier_average_delay_days"] = None
        enriched["supplier_delivered_orders"] = 0
        enriched["supplier_pending_orders"] = 0
    else:
        enriched = enriched.merge(
            supplier_metrics,
            on="supplier_id",
            how="left",
            validate="many_to_one",
        )

        enriched["supplier_rating"] = (
            enriched["supplier_rating"].fillna("INSUFFICIENT_DATA")
        )

        for column in (
            "supplier_delivered_orders",
            "supplier_pending_orders",
        ):
            enriched[column] = (
                enriched[column].fillna(0).astype(int)
            )

    enriched["supplier_intelligence_source"] = (
        "historical_purchase_order_delivery_records"
    )

    return enriched

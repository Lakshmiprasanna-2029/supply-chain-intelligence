
"""Reliability scoring for suppliers based on delivery performance."""

from __future__ import annotations

from dataclasses import dataclass

from supply_chain.suppliers.performance import SupplierPerformance


@dataclass(frozen=True)
class SupplierReliabilityScore:
    """Weighted reliability score and its component scores."""

    supplier_id: str
    overall_score: float | None
    on_time_score: float | None
    fulfilment_score: float | None
    delay_score: float | None
    rating: str


def calculate_reliability_score(
    performance: SupplierPerformance,
) -> SupplierReliabilityScore:
    """Calculate a supplier reliability score from 0 to 100.

    Weights:
        On-time delivery: 40%
        Quantity fulfilment: 35%
        Delivery delay: 25%

    A supplier without completed deliveries receives no score.
    """

    if performance.delivered_orders == 0:
        return SupplierReliabilityScore(
            supplier_id=performance.supplier_id,
            overall_score=None,
            on_time_score=None,
            fulfilment_score=None,
            delay_score=None,
            rating="INSUFFICIENT_DATA",
        )

    on_time_score = performance.on_time_delivery_rate or 0.0
    fulfilment_score = performance.fulfilment_rate or 0.0

    # A delay of 10 days or more receives zero delay points.
    average_delay = performance.average_delay_days or 0.0
    delay_score = max(0.0, 100.0 - (average_delay * 10.0))

    overall_score = (
        on_time_score * 0.40
        + fulfilment_score * 0.35
        + delay_score * 0.25
    )

    overall_score = round(
        max(0.0, min(100.0, overall_score)),
        2,
    )

    if overall_score >= 85:
        rating = "EXCELLENT"
    elif overall_score >= 70:
        rating = "GOOD"
    elif overall_score >= 50:
        rating = "AVERAGE"
    else:
        rating = "POOR"

    return SupplierReliabilityScore(
        supplier_id=performance.supplier_id,
        overall_score=overall_score,
        on_time_score=round(on_time_score, 2),
        fulfilment_score=round(fulfilment_score, 2),
        delay_score=round(delay_score, 2),
        rating=rating,
    )


def rank_suppliers(
    performances: list[SupplierPerformance],
) -> list[SupplierReliabilityScore]:
    """Calculate and rank suppliers by reliability.

    Suppliers without delivery history appear after scored suppliers.
    """

    scores = [
        calculate_reliability_score(performance)
        for performance in performances
    ]

    return sorted(
        scores,
        key=lambda score: (
            score.overall_score is None,
            -(score.overall_score or 0.0),
            score.supplier_id,
        ),
    )


from supply_chain.suppliers.performance import SupplierPerformance
from supply_chain.suppliers.scoring import (
    calculate_reliability_score,
    rank_suppliers,
)


def make_performance(
    supplier_id: str,
    on_time_rate: float | None,
    fulfilment_rate: float | None,
    average_delay: float | None,
    delivered_orders: int = 10,
) -> SupplierPerformance:
    return SupplierPerformance(
        supplier_id=supplier_id,
        total_orders=delivered_orders,
        delivered_orders=delivered_orders,
        pending_orders=0,
        on_time_orders=0,
        late_orders=0,
        on_time_delivery_rate=on_time_rate,
        average_delay_days=average_delay,
        fulfilment_rate=fulfilment_rate,
        total_ordered_quantity=1000,
        total_received_quantity=900,
        quantity_shortfall=100,
    )


def test_reliability_score_calculation():
    performance = make_performance(
        "SUP1", 90, 95, 2
    )

    result = calculate_reliability_score(performance)

    assert result.overall_score == 89.25
    assert result.rating == "EXCELLENT"
    assert result.delay_score == 80


def test_supplier_without_delivery_history_has_no_score():
    performance = make_performance(
        "SUP2", None, None, None, delivered_orders=0
    )

    result = calculate_reliability_score(performance)

    assert result.overall_score is None
    assert result.rating == "INSUFFICIENT_DATA"


def test_large_delivery_delay_reduces_score():
    performance = make_performance(
        "SUP3", 100, 100, 12
    )

    result = calculate_reliability_score(performance)

    assert result.delay_score == 0
    assert result.overall_score == 75


def test_rank_suppliers_highest_score_first():
    performances = [
        make_performance("SUP1", 70, 80, 5),
        make_performance("SUP2", 100, 100, 0),
        make_performance("SUP3", None, None, None, 0),
    ]

    results = rank_suppliers(performances)

    assert results[0].supplier_id == "SUP2"
    assert results[1].supplier_id == "SUP1"
    assert results[2].supplier_id == "SUP3"


def test_scores_are_bounded_between_zero_and_hundred():
    performance = make_performance(
        "SUP4", 100, 100, 20
    )

    result = calculate_reliability_score(performance)

    assert 0 <= result.overall_score <= 100

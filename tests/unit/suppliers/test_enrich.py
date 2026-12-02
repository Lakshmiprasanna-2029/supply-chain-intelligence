
import pandas as pd
import pytest

from supply_chain.core.exceptions import DataContractError
from supply_chain.suppliers.enrich import enrich_recommendations
from supply_chain.suppliers.performance import SupplierPerformance


def make_performance(supplier_id: str) -> SupplierPerformance:
    return SupplierPerformance(
        supplier_id=supplier_id,
        total_orders=10,
        delivered_orders=10,
        pending_orders=0,
        on_time_orders=9,
        late_orders=1,
        on_time_delivery_rate=90.0,
        average_delay_days=1.0,
        fulfilment_rate=95.0,
        total_ordered_quantity=1000,
        total_received_quantity=950,
        quantity_shortfall=50,
    )


def test_enriches_recommendations_with_supplier_metrics():
    recommendations = pd.DataFrame(
        {
            "stock_code": ["ITEM1", "ITEM2"],
            "supplier_id": ["SUP1", "SUP2"],
            "recommended_order_qty": [100, 200],
        }
    )

    performances = [
        make_performance("SUP1"),
        make_performance("SUP2"),
    ]

    result = enrich_recommendations(recommendations, performances)

    assert result["supplier_rating"].tolist() == [
        "EXCELLENT",
        "EXCELLENT",
    ]
    assert result["supplier_reliability_score"].notna().all()


def test_order_quantities_remain_unchanged():
    recommendations = pd.DataFrame(
        {
            "stock_code": ["ITEM1"],
            "supplier_id": ["SUP1"],
            "recommended_order_qty": [150],
        }
    )

    result = enrich_recommendations(
        recommendations,
        [make_performance("SUP1")],
    )

    assert result.loc[0, "recommended_order_qty"] == 150


def test_supplier_without_history_gets_insufficient_data():
    recommendations = pd.DataFrame(
        {
            "stock_code": ["ITEM1"],
            "supplier_id": ["UNKNOWN"],
            "recommended_order_qty": [100],
        }
    )

    result = enrich_recommendations(recommendations, [])

    assert result.loc[0, "supplier_rating"] == "INSUFFICIENT_DATA"
    assert pd.isna(result.loc[0, "supplier_reliability_score"])


def test_missing_supplier_id_is_rejected():
    recommendations = pd.DataFrame(
        {
            "stock_code": ["ITEM1"],
            "supplier_id": [None],
        }
    )

    with pytest.raises(DataContractError, match="missing supplier IDs"):
        enrich_recommendations(recommendations, [])


def test_duplicate_supplier_performance_is_rejected():
    recommendations = pd.DataFrame(
        {
            "stock_code": ["ITEM1"],
            "supplier_id": ["SUP1"],
        }
    )

    with pytest.raises(DataContractError, match="duplicate supplier"):
        enrich_recommendations(
            recommendations,
            [make_performance("SUP1"), make_performance("SUP1")],
        )

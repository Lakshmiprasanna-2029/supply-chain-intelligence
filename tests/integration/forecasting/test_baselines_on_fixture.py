from __future__ import annotations

from pathlib import Path

import pytest

from supply_chain.data import load_transactions
from supply_chain.datasets import build_demand_dataset
from supply_chain.forecasting import MovingAverage, Naive, SeasonalNaive, run_forecast

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[2] / "fixtures" / "online_retail_ii" / "sample.csv"


@pytest.mark.parametrize("model", [Naive(), SeasonalNaive(), MovingAverage(7)])
def test_pipeline_from_raw_file(model: Naive | SeasonalNaive | MovingAverage) -> None:
    demand = build_demand_dataset(load_transactions(FIXTURE).frame).demand
    result = run_forecast(demand, model, "2010-01-05", 7)
    # 10001, 10002A, 10003 all have history by 2010-01-05
    assert result.metadata["series"] == 3
    assert len(result.forecasts) == 21
    assert result.forecasts["forecast"].ge(0).all()

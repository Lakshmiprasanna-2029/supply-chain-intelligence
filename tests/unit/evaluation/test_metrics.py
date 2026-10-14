from __future__ import annotations

import math

import numpy as np
import pytest

from supply_chain.core.exceptions import DataContractError
from supply_chain.evaluation import bias, mae, mase, mase_scale, rmse, wape


def test_hand_calculated_metrics() -> None:
    y = [0, 2, 4, 6]
    f = [1, 2, 2, 9]
    # errors f-y: 1, 0, -2, 3
    assert mae(y, f) == pytest.approx(6 / 4)
    assert rmse(y, f) == pytest.approx(math.sqrt((1 + 0 + 4 + 9) / 4))
    assert bias(y, f) == pytest.approx(2 / 4)
    assert wape(y, f) == pytest.approx(6 / 12)


def test_wape_zero_actual_total() -> None:
    assert wape([0, 0], [0, 0]) == 0.0
    assert wape([0, 0], [1, 0]) is None


def test_all_zero_series_metrics() -> None:
    assert mae([0, 0, 0], [0, 0, 0]) == 0.0
    assert mase_scale([0, 0, 0, 0, 0, 0, 0, 0], season=7) is None
    assert mase([0, 0], [1, 1], None) is None


def test_mase() -> None:
    history = [1, 2, 3, 4, 5, 6, 7, 3, 2, 3, 4, 5, 6, 7]
    # lag-7 differences: |3-1|=2, |2-2|=0, then 0s -> mean 2/7
    scale = mase_scale(history, 7)
    assert scale == pytest.approx(2 / 7)
    assert mase([1, 1], [2, 2], scale) == pytest.approx(1 / (2 / 7))
    assert mase([1], [1], 0.0) is None
    assert mase([1], [1], float("nan")) is None


def test_mase_scale_skips_missing_and_short_history() -> None:
    assert mase_scale([np.nan, 1, 2], season=1) == pytest.approx(1.0)
    assert mase_scale([1, 2], season=7) is None
    assert mase_scale([np.nan] * 10, season=1) is None
    with pytest.raises(DataContractError):
        mase_scale([1, 2, 3], season=0)


def test_empty_inputs() -> None:
    for metric in (mae, rmse, bias, wape):
        assert metric([], []) is None


@pytest.mark.parametrize(
    ("y", "f", "match"),
    [
        ([1, 2], [1], "shape mismatch"),
        ([[1, 2]], [[1, 2]], "one-dimensional"),
        ([1, np.nan], [1, 1], "finite"),
        ([1, 1], [1, np.inf], "finite"),
        ([-1, 1], [1, 1], "non-negative"),
    ],
)
def test_invalid_inputs(y: object, f: object, match: str) -> None:
    with pytest.raises(DataContractError, match=match):
        mae(y, f)  # type: ignore[arg-type]

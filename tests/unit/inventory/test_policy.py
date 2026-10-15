from __future__ import annotations

import math

import pytest

from supply_chain.core.exceptions import ConfigurationError
from supply_chain.inventory import (
    demand_std_over,
    economic_order_quantity,
    expected_shortage_per_cycle,
    fill_rate_estimate,
    normal_loss,
    order_up_to_level,
    reorder_point,
    round_order,
    safety_stock,
    z_value,
)

Z95 = 1.6448536269514722


def test_z_value() -> None:
    assert z_value(0.95) == pytest.approx(Z95)
    assert z_value(0.5) == pytest.approx(0.0)


@pytest.mark.parametrize("level", [0.0, 1.0, -0.1, 1.5])
def test_invalid_service_level(level: float) -> None:
    with pytest.raises(ConfigurationError, match="service_level"):
        z_value(level)


def test_safety_stock_and_reorder_point_hand_calculated() -> None:
    # d=10/day, sigma_d=3, L=4 days -> sigma_L-demand = sqrt(4*9) = 6
    assert safety_stock(0.95, 4, 10, 3) == pytest.approx(Z95 * 6)
    assert reorder_point(0.95, 4, 10, 3) == pytest.approx(40 + Z95 * 6)


def test_lead_time_uncertainty() -> None:
    # sqrt(4*9 + 10^2 * 1^2) = sqrt(136)
    assert demand_std_over(4, 10, 3, 1) == pytest.approx(math.sqrt(136))
    assert safety_stock(0.95, 4, 10, 3, 1) == pytest.approx(Z95 * math.sqrt(136))


def test_lead_time_edges() -> None:
    assert safety_stock(0.95, 0, 10, 3) == 0.0
    assert reorder_point(0.95, 0, 10, 3) == 0.0
    assert safety_stock(0.95, 0, 10, 3, 2) == pytest.approx(Z95 * 20)
    assert safety_stock(0.95, 7, 0, 0) == 0.0


def test_order_up_to_level() -> None:
    # R=7, L=7 -> protection 14 days: 14*10 + z*sqrt(14*9)
    assert order_up_to_level(0.95, 7, 7, 10, 3) == pytest.approx(140 + Z95 * math.sqrt(126))
    with pytest.raises(ConfigurationError, match="review_period"):
        order_up_to_level(0.95, 0, 7, 10, 3)


def test_service_level_monotonic() -> None:
    levels = [safety_stock(s, 5, 10, 4) for s in (0.8, 0.9, 0.95, 0.99)]
    assert levels == sorted(levels)


@pytest.mark.parametrize("kwargs", [{"days": -1}, {"mean_daily": -1}, {"std_daily": math.nan}])
def test_negative_or_nan_inputs(kwargs: dict[str, float]) -> None:
    args = {"days": 1.0, "mean_daily": 1.0, "std_daily": 1.0} | kwargs
    with pytest.raises(ConfigurationError, match="non-negative"):
        demand_std_over(**args)


def test_normal_loss_and_shortage() -> None:
    assert normal_loss(0.0) == pytest.approx(1 / math.sqrt(2 * math.pi))
    assert normal_loss(Z95) == pytest.approx(0.0208930, abs=1e-6)
    assert expected_shortage_per_cycle(0.95, 10) == pytest.approx(0.208930, abs=1e-5)
    assert fill_rate_estimate(0.20893, 10, 7) == pytest.approx(1 - 0.20893 / 70)
    assert fill_rate_estimate(1.0, 0.0, 7) is None
    assert fill_rate_estimate(1000.0, 1.0, 1) == 0.0


@pytest.mark.parametrize(
    ("qty", "moq", "pack", "expected"),
    [
        (0, 10, 6, 0),
        (-5, 10, 6, 0),
        (1, 0, 1, 1),
        (0.2, 0, 1, 1),
        (7, 0, 6, 12),
        (12, 0, 6, 12),
        (5, 20, 6, 24),
        (30, 20, 6, 30),
        (31, 20, 6, 36),
    ],
)
def test_round_order(qty: float, moq: int, pack: int, expected: int) -> None:
    assert round_order(qty, moq, pack) == expected


def test_round_order_invalid() -> None:
    with pytest.raises(ConfigurationError):
        round_order(5, 0, 0)
    with pytest.raises(ConfigurationError):
        round_order(math.inf, 0, 1)


def test_eoq() -> None:
    assert economic_order_quantity(1000, 50, 4) == pytest.approx(math.sqrt(2 * 1000 * 50 / 4))
    assert economic_order_quantity(1000, 50, 0) is None

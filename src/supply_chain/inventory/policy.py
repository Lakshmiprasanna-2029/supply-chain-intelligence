"""Classic stochastic inventory formulas (normal demand approximation).

Notation (all per *calendar day*): ``d`` mean demand (units/day), ``sigma_d`` std of daily
demand, ``L`` lead time (days), ``sigma_L`` lead-time std (days), ``R`` review period
(days), ``z`` = Phi^-1(service level).

* Demand over a protection interval ``T`` with lead-time uncertainty:
  sigma_T = sqrt(T*sigma_d^2 + d^2*sigma_L^2)   (independent daily demand, Silver-Pyke-Peterson)
* Continuous review (s, Q): safety stock SS = z*sigma_T with T = L; reorder point ROP = d*L + SS.
* Periodic review (R, S): order-up-to S = d*(R+L) + z*sigma_{R+L}; order = S - inventory position.
* Expected units short per cycle: sigma_T*G(z), with the standard normal loss
  G(z) = phi(z) - z*(1 - Phi(z)). Fill-rate estimate = 1 - shortage / (d*R).

These are *calculated estimates* under the normal approximation, which is poor for lumpy,
intermittent demand; callers receive a warning flag in that case.
"""

from __future__ import annotations

import math
from statistics import NormalDist

from supply_chain.core.exceptions import ConfigurationError

_STD_NORMAL = NormalDist()


def _check_non_negative(**values: float) -> None:
    for name, value in values.items():
        if not math.isfinite(value) or value < 0:
            raise ConfigurationError(f"{name} must be a finite non-negative number, got {value}")


def z_value(service_level: float) -> float:
    """Standard normal quantile for a cycle service level strictly between 0 and 1."""
    if not 0 < service_level < 1:
        raise ConfigurationError(f"service_level must be within (0, 1), got {service_level}")
    return _STD_NORMAL.inv_cdf(service_level)


def demand_std_over(
    days: float, mean_daily: float, std_daily: float, lead_time_std: float = 0.0
) -> float:
    """sigma of total demand over ``days`` with optional lead-time uncertainty (units)."""
    _check_non_negative(
        days=days, mean_daily=mean_daily, std_daily=std_daily, lead_time_std=lead_time_std
    )
    return math.sqrt(days * std_daily**2 + mean_daily**2 * lead_time_std**2)


def safety_stock(
    service_level: float,
    lead_time: float,
    mean_daily: float,
    std_daily: float,
    lead_time_std: float = 0.0,
) -> float:
    """SS = z*sqrt(L*sigma_d^2 + d^2*sigma_L^2) in units (0 without demand variance)."""
    return z_value(service_level) * demand_std_over(lead_time, mean_daily, std_daily, lead_time_std)


def reorder_point(
    service_level: float,
    lead_time: float,
    mean_daily: float,
    std_daily: float,
    lead_time_std: float = 0.0,
) -> float:
    """ROP = d*L + SS (units)."""
    return mean_daily * lead_time + safety_stock(
        service_level, lead_time, mean_daily, std_daily, lead_time_std
    )


def order_up_to_level(
    service_level: float,
    review_period: float,
    lead_time: float,
    mean_daily: float,
    std_daily: float,
    lead_time_std: float = 0.0,
) -> float:
    """S = d*(R+L) + z*sqrt((R+L)*sigma_d^2 + d^2*sigma_L^2) (units)."""
    if review_period <= 0:
        raise ConfigurationError("review_period must be positive")
    protection = review_period + lead_time
    return mean_daily * protection + z_value(service_level) * demand_std_over(
        protection, mean_daily, std_daily, lead_time_std
    )


def normal_loss(z: float) -> float:
    """Standard normal loss function G(z) = phi(z) - z*(1 - Phi(z))."""
    return _STD_NORMAL.pdf(z) - z * (1 - _STD_NORMAL.cdf(z))


def expected_shortage_per_cycle(service_level: float, sigma_protection: float) -> float:
    """Expected units short per replenishment cycle, sigma_T*G(z)."""
    _check_non_negative(sigma_protection=sigma_protection)
    return sigma_protection * normal_loss(z_value(service_level))


def fill_rate_estimate(
    expected_shortage: float, mean_daily: float, review_period: float
) -> float | None:
    """1 - shortage / demand per cycle, clipped to [0, 1]; None without demand."""
    cycle_demand = mean_daily * review_period
    if cycle_demand <= 0:
        return None
    return min(1.0, max(0.0, 1 - expected_shortage / cycle_demand))


def round_order(quantity: float, moq: int, pack_size: int) -> int:
    """Round a raw order up to a multiple of ``pack_size`` and at least ``moq`` (0 stays 0).

    The MOQ itself is rounded up to the pack size so the result satisfies both rules.
    """
    if pack_size < 1 or moq < 0:
        raise ConfigurationError("pack_size must be >= 1 and moq >= 0")
    if not math.isfinite(quantity):
        raise ConfigurationError("quantity must be finite")
    if quantity <= 0:
        return 0
    qty = max(quantity, float(moq))
    return int(math.ceil(qty / pack_size - 1e-9) * pack_size)


def economic_order_quantity(
    annual_demand: float, order_cost: float, annual_holding_cost: float
) -> float | None:
    """EOQ = sqrt(2*D*K / h); None when holding cost is zero."""
    _check_non_negative(
        annual_demand=annual_demand, order_cost=order_cost, annual_holding_cost=annual_holding_cost
    )
    if annual_holding_cost == 0:
        return None
    return math.sqrt(2 * annual_demand * order_cost / annual_holding_cost)

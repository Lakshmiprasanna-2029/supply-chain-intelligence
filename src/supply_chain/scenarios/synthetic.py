"""Seeded generator of an explicitly *synthetic* operational scenario.

Used only because the source data has no inventory/supplier fields. Every generated value
is derived from the documented :class:`SyntheticAssumptions` (recorded in the scenario) and
a seeded RNG; the only real inputs are per-product mean daily demand and the median
observed sale price, both computed from history up to ``as_of``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date

import numpy as np
import pandas as pd

from supply_chain.core.exceptions import ConfigurationError, DataContractError
from supply_chain.scenarios.models import (
    ItemOperations,
    OperationalScenario,
    Provenance,
    Supplier,
)


@dataclass(frozen=True, slots=True)
class SyntheticAssumptions:
    """All knobs of the synthetic layer. Ranges are inclusive uniform draws."""

    n_suppliers: int = 3
    on_hand_days_cover: tuple[float, float] = (3.0, 25.0)
    on_order_probability: float = 0.3
    lead_time_days: tuple[int, int] = (5, 21)
    lead_time_cv: float = 0.2
    review_period_days: int = 7
    service_level: float = 0.95
    cost_to_price_ratio: float = 0.6
    holding_cost_rate: float = 0.25
    order_cost: float = 25.0
    shortage_cost_to_price_ratio: float = 0.5
    moq_days_of_demand: tuple[float, float] = (0.0, 7.0)
    pack_sizes: tuple[int, ...] = (1, 6, 12, 24)
    unit_volume: tuple[float, float] = (0.5, 3.0)
    budget_cycles_of_demand_value: float = 1.0
    capacity_days_of_demand_volume: float = 30.0

    def __post_init__(self) -> None:
        if self.n_suppliers < 1:
            raise ConfigurationError("n_suppliers must be >= 1")
        if not 0 <= self.on_order_probability <= 1:
            raise ConfigurationError("on_order_probability must be within [0, 1]")
        if not 0 < self.service_level < 1:
            raise ConfigurationError("service_level must be within (0, 1)")
        if self.lead_time_days[0] < 0 or self.lead_time_days[0] > self.lead_time_days[1]:
            raise ConfigurationError("lead_time_days must be a non-negative (low, high) range")
        if not self.pack_sizes or min(self.pack_sizes) < 1:
            raise ConfigurationError("pack_sizes must be positive")


def demand_profile(demand: pd.DataFrame, as_of: date, window_days: int = 91) -> pd.DataFrame:
    """Mean daily units and median observed price per series over the window ending at as_of."""
    end = pd.Timestamp(as_of)
    recent = demand[
        (demand["date"] > end - pd.Timedelta(days=window_days)) & (demand["date"] <= end)
    ]
    if recent.empty:
        raise DataContractError(f"No demand history in the {window_days} days up to {as_of}")
    grouped = recent.groupby("stock_code", observed=True)
    profile = pd.DataFrame(
        {
            "mean_daily_units": grouped["units"].mean(),
            "median_price": grouped["price_observed"].median(),
        }
    )
    return profile.reset_index()


def generate_synthetic_scenario(
    profile: pd.DataFrame,
    as_of: date,
    seed: int,
    assumptions: SyntheticAssumptions | None = None,
    name: str = "synthetic-baseline",
) -> OperationalScenario:
    """Generate a labelled synthetic scenario for the products in ``profile``.

    ``profile`` needs ``stock_code``, ``mean_daily_units`` (> 0 rows only are used) and
    ``median_price``. Products without a positive price or demand are skipped and listed in
    the scenario assumptions; nothing is imputed for them.
    """
    a = assumptions or SyntheticAssumptions()
    usable = profile[(profile["mean_daily_units"] > 0) & (profile["median_price"] > 0)]
    usable = usable.sort_values("stock_code").reset_index(drop=True)
    skipped = sorted(set(profile["stock_code"]) - set(usable["stock_code"]))
    if usable.empty:
        raise DataContractError("No product has positive demand and price; cannot build scenario")
    rng = np.random.default_rng(seed)
    suppliers = tuple(Supplier(supplier_id=f"SUP-{i + 1}") for i in range(a.n_suppliers))
    items = []
    codes = usable["stock_code"].astype(str).tolist()
    means = usable["mean_daily_units"].to_numpy(dtype=float)
    prices = usable["median_price"].to_numpy(dtype=float)
    for code, mean, price in zip(codes, means, prices, strict=True):
        lead = int(rng.integers(a.lead_time_days[0], a.lead_time_days[1] + 1))
        on_hand = round(float(mean) * float(rng.uniform(*a.on_hand_days_cover)))
        on_order = round(float(mean) * lead * 0.5) if rng.random() < a.on_order_probability else 0
        items.append(
            ItemOperations(
                stock_code=code,
                supplier_id=suppliers[int(rng.integers(0, a.n_suppliers))].supplier_id,
                on_hand=on_hand,
                on_order=on_order,
                lead_time_days=lead,
                lead_time_std_days=round(lead * a.lead_time_cv, 3),
                review_period_days=a.review_period_days,
                service_level=a.service_level,
                unit_cost=round(float(price) * a.cost_to_price_ratio, 4),
                holding_cost_rate=a.holding_cost_rate,
                order_cost=a.order_cost,
                shortage_cost=round(float(price) * a.shortage_cost_to_price_ratio, 4),
                moq=round(float(mean) * float(rng.uniform(*a.moq_days_of_demand))),
                pack_size=int(rng.choice(a.pack_sizes)),
                unit_volume=round(float(rng.uniform(*a.unit_volume)), 3),
            )
        )
    cycle_days = a.review_period_days
    demand_value = sum(
        i.unit_cost * float(m) for i, m in zip(items, usable["mean_daily_units"], strict=True)
    )
    demand_volume = sum(
        i.unit_volume * float(m) for i, m in zip(items, usable["mean_daily_units"], strict=True)
    )
    return OperationalScenario(
        name=name,
        provenance=Provenance.SYNTHETIC,
        as_of=pd.Timestamp(as_of).date().isoformat(),
        description=(
            "SYNTHETIC operational inputs generated for demonstration. Not observed data: "
            "stock, lead times, costs, MOQ, packs and capacities are invented under the "
            "recorded assumptions."
        ),
        assumptions={**asdict(a), "seed": seed, "skipped_products": skipped},
        items=tuple(items),
        suppliers=suppliers,
        budget=round(demand_value * cycle_days * a.budget_cycles_of_demand_value, 2),
        storage_capacity=round(demand_volume * a.capacity_days_of_demand_volume, 2),
    )

"""Per-item replenishment recommendations from a scenario and demand estimates.

Inputs:

* an :class:`OperationalScenario` (provenance-labelled operational facts), and
* a demand-estimate table with ``stock_code``, ``mean_daily``, ``std_daily`` (units per
  calendar day) and ``source`` (how they were obtained, e.g. ``"history_91d"`` or
  ``"forecast:moving_average+backtest_rmse"``).

Every item in the scenario must have an estimate, and vice versa only scenario items are
used; missing estimates raise instead of being filled. The output labels every row with the
scenario provenance and marks all quantities as *calculated* (not observed).
"""

from __future__ import annotations

from datetime import date
from typing import Final

import numpy as np
import pandas as pd

from supply_chain.core.exceptions import DataContractError
from supply_chain.inventory.policy import (
    demand_std_over,
    economic_order_quantity,
    expected_shortage_per_cycle,
    fill_rate_estimate,
    order_up_to_level,
    reorder_point,
    round_order,
    safety_stock,
)
from supply_chain.scenarios.models import OperationalScenario

ESTIMATE_COLUMNS: Final = ("stock_code", "mean_daily", "std_daily", "source")
#: CV of daily demand above which the normal approximation is flagged as unreliable.
HIGH_CV_THRESHOLD: Final = 1.0


def estimates_from_history(
    demand: pd.DataFrame, as_of: date, window_days: int = 91
) -> pd.DataFrame:
    """Mean and population std of daily units per series over the window ending at as_of.

    Calendar days (including closed days) are used because stock is consumed per calendar
    day. Only rows dated ``<= as_of`` are read.
    """
    end = pd.Timestamp(as_of)
    window = demand[
        (demand["date"] > end - pd.Timedelta(days=window_days)) & (demand["date"] <= end)
    ]
    if window.empty:
        raise DataContractError(f"No demand history in the {window_days} days up to {as_of}")
    grouped = window.groupby("stock_code", observed=True)["units"]
    out = pd.DataFrame({"mean_daily": grouped.mean(), "std_daily": grouped.std(ddof=0)})
    out["source"] = f"history_{window_days}d_to_{end.date().isoformat()}"
    return out.reset_index()[list(ESTIMATE_COLUMNS)]


def _validate_estimates(estimates: pd.DataFrame, scenario: OperationalScenario) -> pd.DataFrame:
    missing_cols = [c for c in ESTIMATE_COLUMNS if c not in estimates.columns]
    if missing_cols:
        raise DataContractError(f"demand estimates missing columns {missing_cols}")
    if estimates["stock_code"].duplicated().any():
        raise DataContractError("demand estimates contain duplicate stock codes")
    est = estimates.set_index("stock_code")
    codes = [i.stock_code for i in scenario.items]
    absent = sorted(set(codes) - set(est.index))
    if absent:
        raise DataContractError(
            f"{len(absent)} scenario item(s) have no demand estimate (e.g. {absent[:5]}); "
            "estimates are never invented"
        )
    values = est.loc[codes, ["mean_daily", "std_daily"]].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values < 0).any():
        raise DataContractError("demand estimates must be finite and non-negative")
    return est


def recommend_replenishment(scenario: OperationalScenario, estimates: pd.DataFrame) -> pd.DataFrame:
    """Periodic-review (R, S) recommendations with ROP, risk flags and cost estimates."""
    est = _validate_estimates(estimates, scenario)
    means = est["mean_daily"].astype(float).to_dict()
    stds = est["std_daily"].astype(float).to_dict()
    sources = est["source"].astype(str).to_dict()
    rows = []
    for item in scenario.items:
        d = float(means[item.stock_code])
        sd = float(stds[item.stock_code])
        lead, lead_sd, review = (
            item.lead_time_days,
            item.lead_time_std_days,
            item.review_period_days,
        )
        ss = safety_stock(item.service_level, lead, d, sd, lead_sd)
        rop = reorder_point(item.service_level, lead, d, sd, lead_sd)
        level = order_up_to_level(item.service_level, review, lead, d, sd, lead_sd)
        position = item.on_hand + item.on_order
        raw = max(0.0, level - position)
        order = round_order(raw, item.moq, item.pack_size)
        sigma_rl = demand_std_over(review + lead, d, sd, lead_sd)
        shortage = expected_shortage_per_cycle(item.service_level, sigma_rl)
        annual_holding_per_unit = item.unit_cost * item.holding_cost_rate
        cover = item.on_hand / d if d > 0 else None
        rows.append(
            {
                "stock_code": item.stock_code,
                "supplier_id": item.supplier_id,
                "mean_daily_demand": d,
                "std_daily_demand": sd,
                "demand_estimate_source": sources[item.stock_code],
                "on_hand": item.on_hand,
                "on_order": item.on_order,
                "inventory_position": position,
                "lead_time_days": lead,
                "review_period_days": review,
                "service_level_target": item.service_level,
                "safety_stock": ss,
                "reorder_point": rop,
                "order_up_to_level": level,
                "raw_order_qty": raw,
                "recommended_order_qty": order,
                "order_value": order * item.unit_cost,
                "order_volume": order * item.unit_volume,
                "days_of_cover": cover,
                "below_reorder_point": position < rop,
                "stockout_risk_before_arrival": cover is not None and cover < lead,
                "expected_shortage_per_cycle": shortage,
                "fill_rate_estimate": fill_rate_estimate(shortage, d, review),
                "eoq": economic_order_quantity(d * 365, item.order_cost, annual_holding_per_unit),
                "holding_cost_per_day_estimate": (ss + order / 2) * annual_holding_per_unit / 365,
                "normal_approx_warning": d == 0 or sd / d > HIGH_CV_THRESHOLD,
                "inputs_provenance": scenario.provenance.value,
                "value_type": "calculated_estimate",
            }
        )
    return pd.DataFrame(rows)


def project_inventory(
    on_hand: int, on_order: int, lead_time_days: int, daily_forecast: list[float]
) -> pd.DataFrame:
    """Day-by-day projected on-hand (no new orders): on_order arrives on day ``lead_time``.

    Day 0 is ``as_of``; projected on-hand may go negative (= expected backlog/shortage).
    """
    if on_hand < 0 or on_order < 0 or lead_time_days < 0:
        raise DataContractError("on_hand, on_order and lead_time_days must be non-negative")
    if any((not np.isfinite(v)) or v < 0 for v in daily_forecast):
        raise DataContractError("daily forecast must be finite and non-negative")
    level = float(on_hand)
    rows = []
    for day, demand in enumerate(daily_forecast, start=1):
        arrival = float(on_order) if day == max(lead_time_days, 1) else 0.0
        level = level + arrival - demand
        rows.append({"day": day, "arrival": arrival, "demand": demand, "projected_on_hand": level})
    return pd.DataFrame(rows)

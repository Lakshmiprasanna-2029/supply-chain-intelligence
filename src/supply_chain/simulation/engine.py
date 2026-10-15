"""Seeded Monte-Carlo simulation of replenishment plans under stress cases.

For each :class:`StressCase` the operational scenario and demand estimates are transformed
(new objects; inputs are never mutated), Phase 08 recommendations and the Phase 09 baseline
and optimized plans are recomputed, and both plans are simulated over the same random demand
and lead-time draws (common random numbers), so policy differences are not sampling noise.

Simulation assumptions (all outcomes are SIMULATED, not historical):

* daily demand per item ~ negative binomial with the estimate's mean and variance (Poisson
  when variance <= mean; zero when mean is 0);
* lead time per item and replication ~ round(Normal(L, sigma_L)), clipped to >= 0;
* existing on-order stock arrives on day floor(lead/2), the plan's order on day lead
  (both at the start of the day); orders arriving after the horizon are not received;
* unmet demand is lost (no backorders); no further orders are placed within the horizon.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from supply_chain.core.exceptions import ConfigurationError
from supply_chain.inventory.recommend import recommend_replenishment
from supply_chain.optimization.build import request_from_recommendations
from supply_chain.optimization.contracts import PolicyResult
from supply_chain.optimization.solver import optimize, run_baseline
from supply_chain.scenarios.models import OperationalScenario

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class StressCase:
    name: str
    demand_multiplier: float = 1.0
    lead_time_multiplier: float = 1.0
    unit_cost_multiplier: float = 1.0
    budget_multiplier: float = 1.0
    capacity_multiplier: float = 1.0
    description: str = ""

    def __post_init__(self) -> None:
        if not self.name:
            raise ConfigurationError("stress case needs a name")
        for attr in ("demand_multiplier", "lead_time_multiplier", "budget_multiplier"):
            value = getattr(self, attr)
            if not np.isfinite(value) or value < 0 or value > 100:
                raise ConfigurationError(f"{attr} must be within [0, 100]")
        for attr in ("unit_cost_multiplier", "capacity_multiplier"):
            value = getattr(self, attr)
            if not np.isfinite(value) or value <= 0 or value > 100:
                raise ConfigurationError(f"{attr} must be within (0, 100]")


DEFAULT_CASES: tuple[StressCase, ...] = (
    StressCase("base", description="scenario as given"),
    StressCase("demand_up_20", demand_multiplier=1.2, description="+20 % demand"),
    StressCase("demand_down_20", demand_multiplier=0.8, description="-20 % demand"),
    StressCase("lead_time_x2", lead_time_multiplier=2.0, description="supplier disruption"),
    StressCase("unit_cost_up_15", unit_cost_multiplier=1.15, description="purchase price +15 %"),
    StressCase("budget_cut_30", budget_multiplier=0.7, description="-30 % budget"),
    StressCase("capacity_cut_30", capacity_multiplier=0.7, description="-30 % storage"),
)


@dataclass(frozen=True, slots=True)
class SimulationConfig:
    horizon_days: int = 28
    replications: int = 200
    seed: int = 42
    min_coverage: float = 0.0
    solver_time_limit_seconds: float = 30.0

    def __post_init__(self) -> None:
        if not 1 <= self.horizon_days <= 366:
            raise ConfigurationError("horizon_days must be within 1..366")
        if not 1 <= self.replications <= 10_000:
            raise ConfigurationError("replications must be within 1..10000")
        if self.seed < 0:
            raise ConfigurationError("seed must be >= 0")


def apply_stress(
    scenario: OperationalScenario, estimates: pd.DataFrame, case: StressCase
) -> tuple[OperationalScenario, pd.DataFrame]:
    """Return stressed copies; the inputs are left untouched."""
    items = tuple(
        item.model_copy(
            update={
                "lead_time_days": min(365, round(item.lead_time_days * case.lead_time_multiplier)),
                "lead_time_std_days": min(
                    365.0, item.lead_time_std_days * case.lead_time_multiplier
                ),
                "unit_cost": item.unit_cost * case.unit_cost_multiplier,
            }
        )
        for item in scenario.items
    )
    stressed = scenario.model_copy(
        update={
            "name": f"{scenario.name}:{case.name}",
            "items": items,
            "budget": None if scenario.budget is None else scenario.budget * case.budget_multiplier,
            "storage_capacity": None
            if scenario.storage_capacity is None
            else scenario.storage_capacity * case.capacity_multiplier,
        }
    )
    est = estimates.copy()
    est["mean_daily"] = est["mean_daily"] * case.demand_multiplier
    est["std_daily"] = est["std_daily"] * case.demand_multiplier
    est["source"] = est["source"].astype(str) + f"|x{case.demand_multiplier:g}"
    return stressed, est


def _draw_demand(
    rng: np.random.Generator, mean: FloatArray, std: FloatArray, reps: int, days: int
) -> FloatArray:
    out = np.zeros((reps, days, len(mean)))
    for i, (m, s) in enumerate(zip(mean, std, strict=True)):
        if m <= 0:
            continue
        var = s * s
        if var > m:
            n = m * m / (var - m)
            out[:, :, i] = rng.negative_binomial(n, n / (n + m), size=(reps, days))
        else:
            out[:, :, i] = rng.poisson(m, size=(reps, days))
    return out


def simulate_plan(
    plan_qty: FloatArray,
    on_hand: FloatArray,
    on_order: FloatArray,
    demand: FloatArray,
    lead: npt.NDArray[np.int64],
) -> dict[str, FloatArray]:
    """Lost-sales daily simulation. Arrays: demand (R, H, I), lead (R, I), others (I,)."""
    reps, days, _ = demand.shape
    inv = np.tile(on_hand.astype(float), (reps, 1))
    served = np.zeros((reps, days, len(on_hand)))
    end_inv = np.zeros_like(served)
    pipeline_day = lead // 2
    for t in range(days):
        inv += np.where(pipeline_day == t, on_order, 0.0)
        inv += np.where(lead == t, plan_qty, 0.0)
        sold = np.minimum(inv, demand[:, t, :])
        inv -= sold
        served[:, t, :] = sold
        end_inv[:, t, :] = inv
    return {"served": served, "end_inventory": end_inv}


@dataclass(frozen=True, slots=True)
class CaseResult:
    case: StressCase
    baseline: PolicyResult
    optimized: PolicyResult
    metrics: pd.DataFrame = field(repr=False)


def _policy_metrics(
    policy: PolicyResult,
    sim: dict[str, FloatArray] | None,
    demand: FloatArray,
    scenario: OperationalScenario,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "policy": policy.policy,
        "solve_status": policy.status.value,
        "plan_valid": policy.recommendation_valid,
        "constraint_violations": ",".join(policy.violations),
        "units_ordered": None,
        "purchase_value": policy.purchase_value,
    }
    if sim is None:
        return base | {"simulated": False}
    unit_cost = np.array([i.unit_cost for i in scenario.items])
    hold_rate = np.array([i.holding_cost_rate for i in scenario.items])
    short_cost = np.array([i.shortage_cost for i in scenario.items])
    demanded = demand.sum(axis=(1, 2))
    served = sim["served"].sum(axis=(1, 2))
    lost = demand - sim["served"]
    avg_inv_units = sim["end_inventory"].mean(axis=1)  # (R, I)
    holding = (sim["end_inventory"] * (unit_cost * hold_rate / 365)).sum(axis=(1, 2))
    shortage = (lost * short_cost).sum(axis=(1, 2))
    ordering = policy.costs.ordering if policy.costs is not None else 0.0
    with np.errstate(invalid="ignore", divide="ignore"):
        fill = np.where(demanded > 0, served / demanded, np.nan)
    stockout_share = ((sim["end_inventory"] <= 0) & (demand > 0)).mean()
    return base | {
        "simulated": True,
        "units_ordered": float(sum(line.quantity for line in policy.lines)),
        "mean_units_demanded": float(demanded.mean()),
        "mean_units_lost": float((demanded - served).mean()),
        "fill_rate_mean": float(np.nanmean(fill)) if np.isfinite(fill).any() else None,
        "fill_rate_p05": float(np.nanpercentile(fill, 5)) if np.isfinite(fill).any() else None,
        "avg_inventory_units": float(avg_inv_units.sum(axis=1).mean()),
        "avg_inventory_value": float((avg_inv_units * unit_cost).sum(axis=1).mean()),
        "holding_cost": float(holding.mean()),
        "ordering_cost": ordering,
        "shortage_penalty": float(shortage.mean()),
        "total_cost": float(holding.mean() + ordering + shortage.mean()),
        "stockout_item_day_share": float(stockout_share),
    }


def run_case(
    scenario: OperationalScenario,
    estimates: pd.DataFrame,
    case: StressCase,
    config: SimulationConfig,
) -> CaseResult:
    s_scenario, s_est = apply_stress(scenario, estimates, case)
    recs = recommend_replenishment(s_scenario, s_est)
    request = request_from_recommendations(
        s_scenario,
        recs,
        min_coverage=config.min_coverage,
        time_limit_seconds=config.solver_time_limit_seconds,
    )
    baseline, optimized = run_baseline(request), optimize(request)

    est = s_est.set_index("stock_code")
    codes = [i.stock_code for i in s_scenario.items]
    mean = est.loc[codes, "mean_daily"].to_numpy(dtype=float)
    std = est.loc[codes, "std_daily"].to_numpy(dtype=float)
    rng = np.random.default_rng(config.seed)
    demand = _draw_demand(rng, mean, std, config.replications, config.horizon_days)
    lead_mu = np.array([i.lead_time_days for i in s_scenario.items], dtype=float)
    lead_sd = np.array([i.lead_time_std_days for i in s_scenario.items], dtype=float)
    lead = np.clip(
        np.rint(rng.normal(lead_mu, lead_sd, size=(config.replications, len(codes)))), 0, None
    ).astype(np.int64)
    on_hand = np.array([i.on_hand for i in s_scenario.items], dtype=float)
    on_order = np.array([i.on_order for i in s_scenario.items], dtype=float)

    rows = []
    for policy in (baseline, optimized):
        sim = None
        if policy.lines:
            qty = {line.stock_code: line.quantity for line in policy.lines}
            plan = np.array([qty.get(c, 0) for c in codes], dtype=float)
            sim = simulate_plan(plan, on_hand, on_order, demand, lead)
        rows.append({"case": case.name, **_policy_metrics(policy, sim, demand, s_scenario)})
    metrics = pd.DataFrame(rows)
    metrics["inputs_provenance"] = scenario.provenance.value
    metrics["value_type"] = "simulated"
    return CaseResult(case, baseline, optimized, metrics)


def run_simulation(
    scenario: OperationalScenario,
    estimates: pd.DataFrame,
    cases: Sequence[StressCase] = DEFAULT_CASES,
    config: SimulationConfig | None = None,
) -> pd.DataFrame:
    """Simulate every case; returns one row per (case, policy). Empty cases -> empty frame."""
    cfg = config or SimulationConfig()
    names = [c.name for c in cases]
    if len(names) != len(set(names)):
        raise ConfigurationError("stress case names must be unique")
    frames = [run_case(scenario, estimates, case, cfg).metrics for case in cases]
    if not frames:
        return pd.DataFrame(columns=["case", "policy", "value_type"])
    out = pd.concat(frames, ignore_index=True)
    out["seed"] = cfg.seed
    out["replications"] = cfg.replications
    out["horizon_days"] = cfg.horizon_days
    return out


def sensitivity_cases(parameter: str, values: Sequence[float]) -> tuple[StressCase, ...]:
    """One stress case per value of a single multiplier (e.g. ``budget_multiplier``)."""
    allowed = {f for f in asdict(StressCase("x")) if f.endswith("_multiplier")}
    if parameter not in allowed:
        raise ConfigurationError(f"parameter must be one of {sorted(allowed)}")
    cases = []
    for v in values:
        m = dict.fromkeys(allowed, 1.0) | {parameter: float(v)}
        cases.append(
            StressCase(
                name=f"{parameter}={v:g}",
                demand_multiplier=m["demand_multiplier"],
                lead_time_multiplier=m["lead_time_multiplier"],
                unit_cost_multiplier=m["unit_cost_multiplier"],
                budget_multiplier=m["budget_multiplier"],
                capacity_multiplier=m["capacity_multiplier"],
            )
        )
    return tuple(cases)

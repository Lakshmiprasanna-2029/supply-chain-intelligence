# Scenario Simulation & Sensitivity Analysis

> **Every number produced here is SIMULATED** under the assumptions below, on operational
> inputs that are synthetic unless a user-supplied scenario is given. Results are not
> historical outcomes, not causal findings and not guaranteed savings. Output rows carry
> `value_type = "simulated"` and `inputs_provenance`.

```bash
python -m supply_chain.simulation.cli data/processed/demand_all artifacts/inventory/scenario.json \
    --as-of 2011-11-11 --out-dir artifacts/simulation --sweep budget_multiplier 0.25 0.5 1 1.5 2 3
```

## Stress cases (`StressCase`)

Multipliers on demand mean and std, lead time (and its std), unit cost ("price change" —
it tightens the budget), budget and storage capacity. Default catalogue: `base`,
`demand_up_20`, `demand_down_20`, `lead_time_x2` (supplier disruption), `unit_cost_up_15`,
`budget_cut_30`, `capacity_cut_30`. `sensitivity_cases(param, values)` builds a one-factor
sweep. `apply_stress` returns new objects; inputs are never modified (tested).

## Per case

1. Stress the scenario and demand estimates.
2. Recompute Phase 08 (R, S) targets and the Phase 09 baseline and optimized plans.
3. Simulate both plans on the **same** seeded demand and lead-time draws (common random
   numbers) — `numpy.random.default_rng(seed)`.

## Simulation assumptions

| Aspect | Assumption |
|---|---|
| Daily demand | negative binomial with the estimate's mean and variance (Poisson if variance ≤ mean; 0 if mean 0) |
| Lead time | round(Normal(L, σ<sub>L</sub>)) per item and replication, ≥ 0 |
| Arrivals | existing on-order on day ⌊lead/2⌋, the plan's order on day lead (start of day); after the horizon → not received |
| Unmet demand | lost (no backorders) |
| Further orders | none inside the horizon (one-cycle plan evaluation) |
| Defaults | 28 days, 200 replications, seed 42 |

## Metrics (means over replications unless stated)

`fill_rate_mean` and its 5th percentile (`fill_rate_p05`) = served / demanded (service
estimate), `mean_units_lost` (shortage proxy), `avg_inventory_units/value`, `holding_cost`,
`ordering_cost` (from the plan), `shortage_penalty` (lost units × synthetic shortage cost),
`total_cost`, `stockout_item_day_share`, `units_ordered`, `purchase_value`, plus
`solve_status`, `plan_valid` and `constraint_violations`. A plan without order lines (e.g.
optimizer `INFEASIBLE`) is **not simulated** (`simulated = False`); the infeasibility itself
is the reported outcome. The baseline is simulated even when it breaks constraints, but it
is flagged `plan_valid = False` with its violations, because it could not be executed as is.

## Example output (2026-10-15; SIMULATED on the synthetic seed-42 scenario, 50 products)

| Case | Baseline fill (valid?) | Optimized fill | Optimized spend (GBP) |
|---|---|---|---|
| base | 0.831 (no: budget, storage) | 0.637 | 23,927 |
| demand_up_20 | 0.802 (no) | 0.526 | 23,928 |
| demand_down_20 | 0.863 (no) | 0.755 | 23,928 |
| lead_time_x2 | 0.700 (no) | 0.546 | 23,928 |
| unit_cost_up_15 | 0.831 (no) | 0.601 | 23,928 |
| budget_cut_30 | 0.831 (no) | 0.590 | 16,749 |
| capacity_cut_30 | 0.831 (no) | 0.626 | 23,928 |

Budget sweep (optimized plan, simulated fill rate): ×0.25 → 0.566, ×0.5 → 0.588, ×1 → 0.637,
×1.5 → 0.666, ×2 → 0.756, ×3 → 0.783. Even at 3× budget the baseline remains invalid because
it also exceeds storage capacity, which then binds the optimizer.

Reading: within these synthetic assumptions the budget is the main lever on service, a
lead-time disruption hurts both policies, and the baseline's higher fill rate is only
achievable by ignoring the constraints.

## Limitations

- One replenishment cycle; no re-ordering during the horizon.
- Independent daily demand; no seasonality or cross-item correlation in the draws.
- Results scale with every synthetic cost/stock assumption (see `inventory_policy.md`).

# Constrained Replenishment Optimization

`supply_chain.optimization` turns Phase 08 order-up-to targets into a single-cycle order
plan under budget, storage, supplier, MOQ and pack constraints, and compares it with the
transparent baseline. **No purchase order is created and nothing is written to any external
system**; outputs are calculated plans on scenario inputs (synthetic unless user-supplied).

```bash
python -m supply_chain.optimization.cli artifacts/inventory/scenario.json \
    artifacts/inventory/recommendations.csv --out-dir artifacts/optimization
```

Exit code 0 = valid optimized recommendation, 1 = none (e.g. INFEASIBLE), 2 = bad input.

## Contracts (`optimization.contracts`, solver-independent pydantic models)

- `OptimizationItem`: position (on hand + on order), target level S, unit cost (GBP), unit
  volume, order cost (GBP/order), holding cost per unit per cycle (GBP), shortage cost
  (GBP/unit below target), MOQ, pack size, optional max order units.
- `OptimizationRequest`: items, optional budget (GBP/cycle), storage capacity (storage
  units), supplier unit limits, `min_coverage` (share of each item's gap that must be
  covered, default 0), time limit, and `inputs_provenance`.
- `PolicyResult`: `status` (`OPTIMAL`, `FEASIBLE`, `INFEASIBLE`, `UNBOUNDED`, `NOT_SOLVED`,
  `ERROR`), `recommendation_valid`, objective (recomputed) and `solver_objective`, cost
  breakdown, order lines, every constraint check (lhs, rhs, slack, satisfied) and the list of
  violations, purchase value, total shortfall, solver, wall time, message.

## Cost model (same for baseline and optimizer)

Per cycle: Σ order_cost·[q>0] + holding_cost_per_unit·q + shortage_cost·max(0, S − position − q).
Holding per unit per cycle = unit_cost × annual rate × review period / 365. Purchase spend is a
**budget constraint**, not an objective term (bought stock is later sold).

## MIP (`optimization.solver.optimize`, OR-Tools SCIP, 1 thread)

Variables: integer packs (q = pack·packs), binary order indicator, continuous shortfall.
Constraints: MOQ via indicator, q ≤ U·indicator, shortfall ≥ gap − q, optional shortfall ≤
(1 − min_coverage)·gap, budget, storage (volume of position + q ≤ capacity — on-order stock
is counted, conservatively), supplier limits. `U` = baseline quantity (gap rounded up to pack
and MOQ): ordering more can only add cost, so the bound removes no optimal solution.

**Integrity rules.** Any status other than OPTIMAL/FEASIBLE returns no order lines and
`recommendation_valid = False`. For solved models the plan is re-evaluated independently
(`evaluate_plan`): if any constraint is violated or the recomputed objective differs from
the solver objective by more than 1e-4 (relative), the result is marked invalid with the
reason.

## Baseline (`run_baseline`)

The Phase 08 (R, S) rule: order each gap rounded up to pack and MOQ, ignoring budget,
capacity and supplier limits. It is evaluated under the same cost model and constraint
checks; its violations are listed and it is never presented as valid when it breaks a
constraint.

## Tests

Tiny known optimum (hand-solved), MOQ/pack combinations, non-negative and need-bounded
orders, supplier limit, capacity including existing stock, infeasible capacity and
infeasible budget with a service floor (no lines returned), objective reconciliation,
baseline violation reporting, optimizer never worse than a feasible baseline, end-to-end CLI
from the raw fixture.

## Example (calculated on the SYNTHETIC scenario from `docs/inventory_policy.md`)

50 products, seed 42, as of 2011-11-11 (2026-10-15 run):

| Policy | Status | Valid | Purchase (GBP) | Items | Ordering | Holding | Shortage penalty | Violations |
|---|---|---|---|---|---|---|---|---|
| Baseline (R, S) | INFEASIBLE | no | 55,636 | 48 | 1,200 | 267 | 0 | budget, storage capacity |
| Optimized MIP | OPTIMAL | yes | 23,927 (budget 23,928) | 9 | 225 | 115 | 25,998 | none |

The baseline looks cheaper only because it ignores the budget and storage limits; the
optimizer is the best plan that respects them, concentrating spend where the shortage
penalty per £ is highest. Shortage penalties are synthetic proxies, not forecast losses.

## Limitations

- Single cycle, single location; no multi-period dynamics (Phase 10 simulates over time).
- Linear shortage penalty on the gap to S, not on stochastic expected shortage.
- Results inherit every synthetic assumption of the scenario.

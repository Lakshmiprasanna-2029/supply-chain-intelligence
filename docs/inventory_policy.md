# Inventory Intelligence & Replenishment Policies

> **Data provenance.** UCI Online Retail II has **no** on-hand stock, supplier, lead-time,
> MOQ, pack, cost or capacity data (nor does M5). All such inputs come from an
> `OperationalScenario` whose `provenance` is either `synthetic` (generated here under
> recorded assumptions) or `user_supplied`. Every recommendation row carries
> `inputs_provenance` and `value_type = "calculated_estimate"`. Nothing in this phase is an
> observed outcome.

## Operational scenario contract (`supply_chain.scenarios`)

`OperationalScenario`: `name`, `provenance` (`synthetic` | `user_supplied`), `as_of`,
`description`, `assumptions`, `items`, `suppliers`, optional `budget` (GBP per cycle) and
`storage_capacity` (storage units). Validation rejects unknown/extra fields, duplicate
codes, items referencing unknown suppliers and any missing required field —
**missing values are never filled** (`ConfigurationError`).

| `ItemOperations` field | Unit / rule |
|---|---|
| `on_hand`, `on_order` | units ≥ 0 (on-order arrives within the lead time) |
| `lead_time_days` (0–365), `lead_time_std_days` (≥ 0) | days |
| `review_period_days` | days ≥ 1 |
| `service_level` | target cycle service level in (0, 1) |
| `unit_cost`, `order_cost`, `shortage_cost` | GBP per unit / per order / per unit short |
| `holding_cost_rate` | fraction of unit cost per year (0–5) |
| `moq` (≥ 0), `pack_size` (≥ 1) | units |
| `unit_volume` | storage units per unit (> 0) |
| `Supplier.max_units_per_order` | optional cap on total units per cycle |

`load_scenario(path)` reads a JSON file; `parse_scenario(dict)` validates a payload.

### Synthetic generator

`generate_synthetic_scenario(profile, as_of, seed, SyntheticAssumptions())` — seeded,
deterministic. Real inputs: mean daily units and median observed price per product over
the 91 days up to `as_of`. Everything else is drawn from documented assumptions (recorded in
`scenario.assumptions` with the seed):

| Assumption | Default |
|---|---|
| suppliers | 3 (`SUP-1..3`), items assigned uniformly |
| on-hand | U(3, 25) days of mean demand |
| on-order | 30 % chance of half the lead-time demand |
| lead time | U{5…21} days, std = 20 % of lead time |
| review period / service level | 7 days / 0.95 |
| unit cost / shortage cost | 60 % / 50 % of median observed price |
| holding rate / order cost | 25 % per year / £25 per order |
| MOQ / pack size | U(0, 7) days of demand / one of {1, 6, 12, 24} |
| unit volume | U(0.5, 3) storage units |
| budget per cycle | 1 × expected 7-day demand value at cost |
| storage capacity | 30 days of demand volume |

Products without positive demand or price are skipped and listed
(`assumptions.skipped_products`), not imputed.

## Formulas (`supply_chain.inventory.policy`)

Per calendar day: *d* mean demand, σ<sub>d</sub> std of daily demand, *L* lead time,
σ<sub>L</sub> lead-time std, *R* review period, *z* = Φ⁻¹(service level).

| Quantity | Formula |
|---|---|
| Demand std over *T* days | σ<sub>T</sub> = √(T·σ<sub>d</sub>² + d²·σ<sub>L</sub>²) (independent days) |
| Safety stock (continuous review) | SS = z·σ<sub>L-period</sub> |
| Reorder point | ROP = d·L + SS |
| Order-up-to level (R, S) | S = d·(R+L) + z·σ<sub>R+L</sub> |
| Recommended order | max(0, S − (on_hand + on_order)), rounded **up** to a multiple of `pack_size` and at least the MOQ (MOQ itself rounded up to the pack) |
| Expected shortage per cycle | σ<sub>R+L</sub>·G(z), G(z) = φ(z) − z(1 − Φ(z)) |
| Fill-rate estimate | 1 − shortage / (d·R), clipped to [0, 1]; none when d = 0 |
| EOQ (reference) | √(2·D·K/h), D annual demand, K order cost, h annual holding cost per unit |
| Days of cover | on_hand / d |
| Holding cost per day (estimate) | (SS + order/2) · unit_cost · rate / 365 |

Flags: `below_reorder_point`, `stockout_risk_before_arrival` (cover < lead time),
`normal_approx_warning` (CV of daily demand > 1 or no demand) — the normal approximation
is unreliable for lumpy demand, which is most of this catalogue (Phase 04).

`project_inventory(on_hand, on_order, lead_time, forecast)` gives a day-by-day projection
with no new orders (on-order arrives on day *L*, day ≥ 1); negative values = expected
shortage.

## Demand estimates

`estimates_from_history(demand, as_of, window_days=91)`: mean and population std of
*calendar-day* units (closed days count as 0 consumption) over the window ending at
`as_of`; only rows ≤ `as_of` are read. Any other source (e.g. forecast mean plus backtest
RMSE from Phase 07) can be supplied with the same columns; every scenario item must have an
estimate or `DataContractError` is raised.

## Example run (calculated, synthetic inputs)

```bash
python -m supply_chain.inventory.cli data/processed/demand_all --as-of 2011-11-11 \
    --top-n 50 --seed 42 --out-dir artifacts/inventory
```

Output on 2026-10-15 (synthetic scenario, seed 42, top-50 products by 91-day volume): 48 of
50 items need an order; total order value £55,636 vs a synthetic cycle budget of £23,928;
order volume 117,988 vs capacity 196,773 storage units; 39 items below their reorder point;
45 of 50 items carry the normal-approximation warning. These are **calculated estimates on
synthetic inputs** — they illustrate the budget conflict that the Phase 09 optimizer
resolves, not a real business situation.

## Limitations

- Normal demand approximation; lumpy demand makes SS and fill-rate estimates rough.
- Lead-time demand assumes independent days; no correlation or seasonality in σ.
- Single-echelon, single-location, no capacity on supplier side beyond the optional cap.

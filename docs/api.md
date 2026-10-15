# Decision API, Experiment Tracking & Lineage

## Layers

```
FastAPI routes (supply_chain.api)  ->  DecisionService (supply_chain.services)  ->  tested domain modules
```

Routes only validate and delegate; all logic lives in `DecisionService`, which the
dashboard (Phase 12) calls directly as well. Nothing in the API places orders, calls an ERP
or writes outside the optional local tracking file. Tests patch sockets to fail on any
non-loopback connection.

## Run locally

```bash
uvicorn supply_chain.api.main:app --host 127.0.0.1 --port 8000
```

OpenAPI docs: `http://127.0.0.1:8000/docs`. Bind to localhost; the app has no
authentication and is not intended for public exposure.

## Endpoints (`/api/v1`)

| Method & path | Request model | `value_type` | Result |
|---|---|---|---|
| `GET /health` | — | — | status, version, tracking flag, capabilities |
| `POST /forecasts` | `ForecastRequest` (series histories, model, cutoff, horizon ≤ 90) | `forecast` | forecasts + run metadata |
| `POST /evaluations` | `EvaluationRequest` (histories, ≤ 4 models, baseline, horizon, ≤ 12 origins) | `measured_backtest` | cutoffs, coverage, product/total metrics, comparison, by-step |
| `POST /inventory/recommendations` | `InventoryRequest` (scenario + demand estimates) | `calculated_estimate` | Phase 08 recommendations + scenario assumptions |
| `POST /optimizations` | `OptimizationServiceRequest` (+ `min_coverage`, time limit ≤ 60 s) | `calculated_estimate` | baseline, optimized result (status, constraints, lines) and comparison |
| `POST /scenarios/simulations` | `SimulationServiceRequest` (+ stress cases ≤ 20, replications ≤ 1000, seed) | `simulated` | one row per case × policy |

Histories are compact: `{"stock_code", "start_date", "units": [...], "trading": [...]?,
"prices": [...]?}`, ≤ 200 series × 1,500 days. Scenarios use the Phase 08 contract
(≤ 500 items) and keep their `provenance`, echoed as `inputs_provenance`. An infeasible
optimization is returned with `status = "INFEASIBLE"`, `recommendation_valid = false` and no
lines — never as a recommendation.

## Error contract

```json
{"error": {"code": "validation_error", "message": "Request failed validation", "details": [{"loc": ["body", "horizon"], "type": "less_than_equal", "msg": "..."}]}}
```

| HTTP | `code` | When |
|---|---|---|
| 422 | `validation_error` | schema/bounds violation, unknown fields |
| 400 | `data_contract_violation` | data contract failure (e.g. cutoff before any history, missing estimate) |
| 400 | `invalid_input` | configuration/domain error |
| 500 | `internal_error` | unexpected failure — generic message, no internals |

## Lineage

Every response has a `lineage` object: `kind`, `input_fingerprint` (SHA-256 of the
canonical request JSON), `config` (model/params, backtest design, solver, seed, ...),
`inputs_provenance`, `value_type`, `package_version`, `created_at` and `run_id` (hash of all
of the above except the timestamp — identical requests get identical ids).

## Experiment tracking (optional)

`SCI_TRACKING_BACKEND=none` (default) disables tracking. `jsonl` appends one line per run
(lineage + headline metrics) to `artifacts/tracking/runs.jsonl`. MLflow is **not** included
(not an approved dependency); requesting another backend raises a configuration error.

## Verified

- 20 API/service tests (valid and invalid requests for every endpoint, error contract, 500
  masking, bounds, lineage determinism, tracking on/off, no network).
- Manual smoke run (2026-10-15): uvicorn on 127.0.0.1 → `GET /api/v1/health` 200;
  OpenAPI lists the six paths above.

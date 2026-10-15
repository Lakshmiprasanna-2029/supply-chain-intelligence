# Decision-Support Dashboard

Streamlit app (`src/supply_chain/dashboard/app.py`), local use only:

```bash
streamlit run src/supply_chain/dashboard/app.py --server.address 127.0.0.1
```

Paths (environment variables, optional): `SCI_DASHBOARD_DATASET` (default
`data/processed/demand_all`) and `SCI_ARTIFACTS_DIR` (default `artifacts`). Generate the
inputs with the CLIs listed in the README "Reproducible demo" section; any missing input is
shown as an explicit empty state with the command that produces it.

## Design

- **Presentation only.** `dashboard/app.py` renders; `dashboard/adapters.py` loads artifacts
  into `Loaded` results (`ok` / `missing` / `error`) and reshapes data. Forecasts are
  computed by `DecisionService.forecast` (tested in Phase 11); evaluation, recommendations,
  plans and simulations are read from the outputs of the tested CLIs. A test asserts the app
  source contains no policy/optimizer/backtest calls.
- Charts use Streamlit's built-in charts (no additional plotting dependency).

## Tabs and labels

| Tab | Shows | Labels |
|---|---|---|
| Overview | dataset size, trading days, zero-demand share, excluded-line accounting | source, licence, period, source SHA-256, dataset config hash, package version |
| Forecasts | product/model/cutoff/horizon selection; history, forecast and post-cutoff actuals | model + params, cutoff, horizon, units per day, run id; note that actuals are not used by the model |
| Evaluation | product- and total-level metrics, WAPE by step | "MEASURED rolling-origin backtest", cutoffs, horizon, rows, baseline |
| Inventory | recommendations, order value vs budget, warnings | SYNTHETIC inputs banner, scenario name/provenance/seed/as-of, units and GBP |
| Optimization | baseline vs optimized, constraint checks, order lines | SYNTHETIC banner; solver status; explicit error if no valid recommendation; baseline violations |
| Scenarios | stress-case table, fill-rate chart, sensitivity sweep | SIMULATED and SYNTHETIC banners, seed, replications, horizon, provenance |

## Verification

- Tests (`tests/integration/dashboard/`): loaders' missing/error/ok states; adapter reshaping
  and forecast service call; Streamlit `AppTest` with no artifacts (empty states, no
  exceptions, banners present) and with artifacts produced end-to-end from the fixture
  (all tabs render, labels present, model switch re-runs without error); no business logic
  in the app module.
- Manual check (2026-10-15) in a browser against the real-data artifacts: all six tabs render
  without exceptions or console errors; Overview shows 4,706 series / 2,918,787 series-days;
  Forecasts chart shows history, forecast and actuals; Optimization shows OPTIMAL with the
  baseline's budget/storage violations; Scenarios shows the SIMULATED/SYNTHETIC banners.

## Limitations

- Not a production deployment: no authentication, single user, local files.
- The forecast tab retrains `gradient_boosting` on demand for one product (fallback to the
  moving average when history is short), which can take a few seconds.

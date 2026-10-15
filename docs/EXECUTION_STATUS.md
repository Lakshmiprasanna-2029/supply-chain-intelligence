# Execution Status

Source of truth for phase progress. Each implementation branch records its own phase; the
result of the independent test-only phase `NN` is recorded on implementation branch
`NN+1` (test-only branches may only change tests). See [DECISIONS.md](DECISIONS.md) for the
branching model.

Environment used for all recorded results: Windows 11, Python 3.13.0, project-local
`.venv`, Git 2.55.

| Phase | Title | Impl status | Test-only status | Impl branch | Test branch |
|---|---|---|---|---|---|
| 00 | Project Foundation & Engineering Standards | PASS | PASS | `phase/00-foundation` | `phase/test-00-foundation` |
| 01 | Data Ingestion & Dataset Contracts | PASS | PASS | `phase/01-data-ingestion` | `phase/test-01-data-ingestion` |
| 02 | Data Quality & Validation Reports | PASS | PASS | `phase/02-data-quality` | `phase/test-02-data-quality` |
| 03 | Demand Dataset Assembly & Time-Series Contracts | PASS | PASS | `phase/03-demand-dataset` | `phase/test-03-demand-dataset` |
| 04 | Demand Exploratory Analysis & Diagnostics | PASS | PASS | `phase/04-exploratory-analysis` | `phase/test-04-exploratory-analysis` |
| 05 | Forecasting Baselines | PASS | PASS | `phase/05-forecasting-baselines` | `phase/test-05-forecasting-baselines` |
| 06 | Advanced Forecasting Models & Features | PASS | PASS | `phase/06-advanced-forecasting` | `phase/test-06-advanced-forecasting` |
| 07 | Forecast Backtesting & Evaluation | PASS | PASS | `phase/07-forecast-evaluation` | `phase/test-07-forecast-evaluation` |
| 08 | Inventory Intelligence & Replenishment Policies | PASS | PASS | `phase/08-inventory-intelligence` | `phase/test-08-inventory-intelligence` |
| 09 | Constrained Replenishment Optimization | PASS | PASS | `phase/09-optimization-engine` | `phase/test-09-optimization-engine` |
| 10 | Scenario Simulation & Sensitivity Analysis | PASS | PASS | `phase/10-scenario-simulation` | `phase/test-10-scenario-simulation` |
| 11 | Decision API, Experiment Tracking & Artifact Lineage | PASS | PASS | `phase/11-api-mlops` | `phase/test-11-api-mlops` |
| 12 | Decision-Support Dashboard | PASS | PASS | `phase/12-dashboard` | `phase/test-12-dashboard` |
| 13 | Production Hardening, CI & Portfolio Release | PASS | PASS | `phase/13-production-hardening` | `phase/test-13-production-hardening` |

## Phase 00 — Project Foundation & Engineering Standards

- **Status:** PASS (implementation)
- **Base:** `main` @ `18dbbe7` (empty baseline commit). Working tree clean at start (new repo).
- **Delivered:** `pyproject.toml` (setuptools, pytest, Ruff, strict mypy + pydantic plugin),
  `src/supply_chain/{__init__,py.typed}`, `config/settings.py`, `core/exceptions.py`,
  `core/logging.py`, unit tests (settings, exceptions, logging, importability),
  `README.md`, `docs/architecture.md`, `docs/DECISIONS.md`, `.gitignore`,
  `.gitattributes`, `.env.example`.
- **Quality gates (observed):**
  - `python -m pytest -q` → exit 0, 29 passed
  - `ruff check .` → exit 0
  - `ruff format --check .` → exit 0 (14 files)
  - `mypy src` (strict) → exit 0, 6 source files
  - `git diff --check` → exit 0
- **Skipped:** CI workflow (deferred to Phase 13 by design); package build (Phase 13).
- **Defect found by independent test phase (fixed):** QA test
  `TestSettingsContract::test_non_string_log_level_rejected` showed
  `load_settings(log_level=10)` raised a raw `TypeError` instead of `ConfigurationError`
  (expected: `ConfigurationError` naming `log_level`; actual: `TypeError: log_level must be
  a string`, because pydantic only wraps `ValueError`/`AssertionError` raised in validators).
  Fixed on `phase/00-foundation` in commit `fix: report non-string log level as configuration
  error`; regression case added to `tests/unit/test_settings.py`. After the fix:
  `python -m pytest -q` → exit 0, 30 passed; ruff check/format, `mypy src`, `git diff --check`
  → exit 0.
- **Independent test phase:** PASS on `phase/test-00-foundation`, commit `1738fab`
  (`test: verify phase 00 foundation`), created from `phase/00-foundation` @ `bd77ea9`
  (the test branch had no commits before the fix and was fast-forwarded to it).
  `tests/qa/test_phase00_foundation.py`: 19 tests. Full suite 49 passed; ruff check/format,
  `mypy src`, `git diff --check` exit 0. Diff vs implementation: `tests/qa/` only.

## Phase 01 — Data Ingestion & Dataset Contracts

- **Status:** PASS (implementation)
- **Base:** `phase/00-foundation` @ `bd77ea9`. Clean tree at start.
- **Dataset:** UCI Online Retail II (D-003); real file verified by SHA-256
  `bcbe73b3…2df2e980` and ingested end-to-end (1,044,848 rows; 22,523 overlap rows dropped).
- **Delivered:** `src/supply_chain/data/{contracts,ingestion,cli}.py`, data exceptions in
  `core/exceptions.py`, runtime deps (pandas, numpy, openpyxl, pyarrow) and `pandas-stubs`
  in `pyproject.toml`, handcrafted fixture `tests/fixtures/online_retail_ii/sample.csv`,
  `tests/unit/data/`, `tests/integration/data/`, `docs/data_contracts.md`, `data/README.md`,
  README data setup, autouse logger-restoring fixture in `tests/conftest.py`.
- **Quality gates (observed):** `python -m pytest -q` → exit 0, 69 passed (98% line
  coverage of `supply_chain`); `ruff check .` → 0; `ruff format --check .` → 0;
  `mypy src` → 0 (10 files); `git diff --check` → 0.
- **Known issues:** none blocking. Excel parsing takes ~40 s; the parquet cache mitigates.
- **Defect found by independent test phase (fixed):** QA test
  `TestOverlapPolicy::test_later_part_fully_inside_earlier_part` showed that a part lying
  entirely inside an earlier part's time range was rejected. Expected: rows compared over
  the intersection of the two ranges and the inner copy dropped. Actual:
  `DataContractError ... contain different rows (2 vs 1)` because the window used the
  earlier part's end instead of the intersection end (and only the immediately preceding
  part was checked). Fixed in commit `fix: compare overlapping parts over their time
  intersection`; unit regressions added in `tests/unit/data/test_overlap.py`. After the
  fix: 71 passed; ruff/format/mypy/diff-check exit 0; real file re-ingested without cache
  with identical results (1,044,848 rows, 22,523 overlap rows dropped).
- **Independent test phase:** PASS on `phase/test-01-data-ingestion`, commit `59c604f`,
  based on `phase/01-data-ingestion` @ `e775cd3` (fast-forwarded after the fix; no test
  commits existed before). `tests/qa/test_phase01_data_ingestion.py`: 22 tests. Full suite
  93 passed; ruff check/format, `mypy src`, `git diff --check` exit 0. Diff vs
  implementation: `tests/qa/` only.

## Phase 02 — Data Quality & Validation Reports

- **Status:** PASS (implementation)
- **Base:** `phase/01-data-ingestion` @ `e775cd3`. Clean tree at start.
- **Delivered:** `src/supply_chain/quality/{report,checks,cli}.py` (22 rules: 5 error,
  12 warning, 5 info; `QualityReport` JSON/Markdown), `PRODUCT_STOCK_CODE_PATTERN` and
  source-period constants in `data/contracts.py`, `tests/unit/quality/`,
  `tests/integration/quality/`, `docs/data_quality.md`.
- **Real-data run (measured):** no blocking errors; 10 warning and 5 info rules fail —
  figures in `docs/data_quality.md`.
- **Quality gates (observed):** `python -m pytest -q` → exit 0, 105 passed;
  `ruff check .` → 0; `ruff format --check .` → 0; `mypy src` → 0 (14 files);
  `git diff --check` → 0.
- **Known issues:** none.
- **Defect found by independent test phase (fixed):** QA test
  `TestReportContract::test_markdown_table_rows_have_consistent_columns` showed the
  Markdown report broke its table for `range.extreme_quantity`, whose description
  contains `|quantity|` (expected 5 cells per row, actual 7). Fixed in commit
  `fix: escape pipes in markdown quality report cells` (cells escape `|` and newlines);
  unit regression added. After the fix: 106 passed; ruff/format/mypy/diff-check exit 0.
- **Independent test phase:** PASS on `phase/test-02-data-quality`, commit `abbae2c`,
  based on `phase/02-data-quality` @ `ea066db` (fast-forwarded after the fix).
  `tests/qa/test_phase02_data_quality.py`: 16 tests. Full suite 122 passed; ruff
  check/format, `mypy src`, `git diff --check` exit 0. Diff vs implementation: `tests/qa/` only.

## Phase 03 — Demand Dataset Assembly & Time-Series Contracts

- **Status:** PASS (implementation)
- **Base:** `phase/02-data-quality` @ `ea066db`. Clean tree at start.
- **Delivered:** `src/supply_chain/datasets/{demand,cli}.py` (`DemandConfig`,
  `build_demand_dataset`, calendar, product dimension, invariants, metadata, parquet
  persistence), `tests/unit/datasets/` (hand-worked example, truncation leakage test,
  reproducibility, invariants), `tests/integration/datasets/`, `docs/demand_dataset.md`.
- **Real-data build (measured):** 4,706 series, 2,918,787 rows, 1,003,207 of 1,044,848
  lines used, 81.85 % zero-demand series-days (see `docs/demand_dataset.md`).
- **Quality gates (observed):** `python -m pytest -q` → exit 0, 140 passed;
  `ruff check .` → 0; `ruff format --check .` → 0; `mypy src` → 0 (17 files);
  `git diff --check` → 0.
- **Known issues:** none. Synthetic operational inputs intentionally absent (Phase 08).
- **Independent test phase:** PASS on `phase/test-03-demand-dataset`, commit `f1d4e22`,
  based on `phase/03-demand-dataset` @ `020b9a0`. `tests/qa/test_phase03_demand_dataset.py`:
  17 tests (one expectation in the QA file was corrected before commit: it miscounted
  sale-days; the implementation was right). Full suite 157 passed; ruff check/format,
  `mypy src`, `git diff --check` exit 0. Diff vs implementation: `tests/qa/` only.

## Phase 04 — Demand Exploratory Analysis & Diagnostics

- **Status:** PASS (implementation)
- **Base:** `phase/03-demand-dataset` @ `020b9a0`. Clean tree at start.
- **Delivered:** `src/supply_chain/analysis/{diagnostics,report,cli}.py`,
  `tests/unit/analysis/`, `tests/integration/analysis/`, `docs/exploratory_analysis.md`;
  decision-log ordering fix.
- **Real-data run (measured):** 4,706 series; lumpy 3,736 / intermittent 655 / erratic 312 /
  smooth 3; median ADI 6.32; hierarchy reconciled (see `docs/exploratory_analysis.md`).
- **Plotting:** not implemented — no plotting dependency added (optional per phase spec).
- **Quality gates (observed):** `python -m pytest -q` → exit 0, 160 passed;
  `ruff check .` → 0; `ruff format --check .` → 0; `mypy src` → 0 (21 files);
  `git diff --check` → 0.
- **Known issues:** none.
- **Defect found by independent test phase (fixed):** QA test
  `TestTrend::test_monthly_frequency` showed `trend_summary(freq="MS")` raised
  `ValueError: for Period, please use 'M' instead of 'MS'` (period start was derived via
  `to_period(freq)`). Expected: monthly totals [31, 56, 93]. Fixed in commit
  `fix: support start-anchored frequencies in trend summary` — nominal period bounds now
  come from an extended calendar binned identically; fixed multi-day spans (`7D`) are
  rejected with `ConfigurationError` because their bins depend on the origin. Unit
  regressions added. After the fix: 163 passed; ruff/format/mypy/diff-check exit 0;
  real-data `summary.md` byte-identical (md5 `c08c0c3e…`).
- **Independent test phase:** PASS on `phase/test-04-exploratory-analysis`, commit
  `5ebffb5`, based on `phase/04-exploratory-analysis` @ `972965d` (fast-forwarded after the
  fix). `tests/qa/test_phase04_exploratory_analysis.py`: 12 tests. Full suite 175 passed;
  ruff check/format, `mypy src`, `git diff --check` exit 0. Diff vs implementation:
  `tests/qa/` only.

## Phase 05 — Forecasting Baselines

- **Status:** PASS (implementation)
- **Base:** `phase/04-exploratory-analysis` @ `972965d`. Clean tree at start.
- **Delivered:** `src/supply_chain/forecasting/{base,baselines}.py` (`HistoryMatrix`,
  `build_history`, `Forecaster` ABC, `run_forecast`, closed-weekday rule; `Naive`,
  `SeasonalNaive`, `MovingAverage`), `tests/unit/forecasting/`,
  `tests/integration/forecasting/`, `docs/forecasting_baselines.md`.
- **Accuracy:** intentionally not reported (temporal evaluation is Phase 07).
- **Quality gates (observed):** `python -m pytest -q` → exit 0, 188 passed;
  `ruff check .` → 0; `ruff format --check .` → 0; `mypy src` → 0 (24 files);
  `git diff --check` → 0.
- **Known issues:** none.
- **Gate miss found during the independent test phase (fixed):** `ruff format --check .`
  failed on `docs/forecasting_baselines.md` (Ruff 0.17 also formats Python code blocks in
  Markdown) because the doc was edited after the last gate run of commit `29706d5`. No
  production behaviour was affected. Fixed in commit `docs: apply ruff format to
  forecasting example`; the gate script now aborts the commit when any gate fails.
- **Independent test phase:** PASS. `phase/test-05-forecasting-baselines` commit `587c7c3`
  (`tests/qa/test_phase05_forecasting_baselines.py`, 14 tests) was created from `29706d5`;
  at that commit `ruff format --check .` failed on the inherited doc (see above), which I
  noticed only after committing. Because the test branch already had its own commit it
  was not rebased; instead the committed QA file was re-run on top of the fixed
  implementation `ef04a7c`: 202 passed, ruff check/format, `mypy src`, `git diff --check`
  exit 0 (QA file removed again afterwards, nothing committed on the implementation branch).

## Phase 06 — Advanced Forecasting Models & Features

- **Status:** PASS (implementation)
- **Base:** `phase/05-forecasting-baselines` @ `ef04a7c` (the empty `phase/06` branch was
  fast-forwarded from `29706d5`). Clean tree at start.
- **Delivered:** `src/supply_chain/features/origin.py` (17 origin features, cumulative-sum
  window stats, `training_examples`), `src/supply_chain/forecasting/gbm.py`
  (`GradientBoostingForecaster`, `TreeParams`, train-only temporal tuning, sparse fallback,
  seeded subsampling), `HistoryMatrix.prices` and `Forecaster.run_info()` hook in
  `forecasting/base.py`, scikit-learn runtime dependency and a mypy override limited to
  `sklearn.*` imports, `tests/unit/features/`, `tests/integration/forecasting/test_gradient_boosting.py`,
  `docs/advanced_forecasting.md`.
- **Accuracy:** not claimed here (Phase 07).
- **Quality gates (observed):** `python -m pytest -q` → exit 0, 214 passed;
  `ruff check .` → 0; `ruff format --check .` → 0; `mypy src` → 0; `git diff --check` → 0.
- **Known issues:** none.
- **Defect found by independent test phase (fixed):** importing `supply_chain.features`
  before `supply_chain.forecasting` raised `ImportError: cannot import name
  'CATEGORICAL_FEATURES' from partially initialized module` (cycle features.origin →
  forecasting/__init__ → gbm → features.origin). Expected: any import order works.
  Implementation tests masked it by importing `forecasting` first. Fixed in commit
  `fix: break features/forecasting import cycle` (gbm symbols loaded lazily via module
  `__getattr__`); regression `tests/unit/test_import_order.py` checks four import orders in
  fresh interpreters. After the fix: 218 passed; ruff/format/mypy/diff-check exit 0.
- **Independent test phase:** PASS on `phase/test-06-advanced-forecasting`, based on
  `93dc638` (fast-forwarded after the fix). Commit `ab38dea` added
  `tests/qa/test_phase06_advanced_forecasting.py` but was made while 1 QA test failed (a
  masked exit code in my gate pipeline): `test_horizon_one` expected training with only
  ~40 rows, below the documented 100-row minimum — a test-design error, not a production
  defect. Corrected in test-only commit `1bfcb67` (daily origins; plus a test of the
  documented fallback). Final: 233 passed; ruff check/format, `mypy src`,
  `git diff --check` exit 0. Commits are now made through a helper that aborts when any
  gate fails.

## Phase 07 — Forecast Backtesting & Evaluation

- **Status:** PASS (implementation)
- **Base:** `phase/06-advanced-forecasting` @ `93dc638`. Clean tree at start.
- **Delivered:** `src/supply_chain/evaluation/{metrics,backtest,report,cli}.py`,
  `tests/unit/evaluation/`, `tests/integration/evaluation/`, `docs/forecast_evaluation.md`.
- **Measured real-data backtest:** 200 series × 6 origins × 28 days per model. Product level:
  moving average best (WAPE 0.998, MAE ratio 0.830 vs seasonal-naive), gradient boosting
  0.844; total level: gradient boosting best (WAPE 0.336). Byte-identical on re-run.
- **Quality gates (observed):** `python -m pytest -q` → exit 0, 243 passed;
  `ruff check .` → 0; `ruff format --check .` → 0; `mypy src` → 0; `git diff --check` → 0.
- **Known issues:** none.
- **Independent test phase:** PASS on `phase/test-07-forecast-evaluation`, commit `57d0451`,
  based on `64d8947`. `tests/qa/test_phase07_forecast_evaluation.py`: 13 tests. Full suite
  256 passed; all gates exit 0 (gated commit). Diff vs implementation: `tests/qa/` only.

## Phase 08 — Inventory Intelligence & Replenishment Policies

- **Status:** PASS (implementation)
- **Base:** `phase/07-forecast-evaluation` @ `64d8947`. Clean tree at start.
- **Delivered:** `src/supply_chain/scenarios/{models,synthetic}.py` (provenance-labelled
  operational contract, JSON loader, seeded synthetic generator with recorded assumptions),
  `src/supply_chain/inventory/{policy,recommend,cli}.py` (z, SS, ROP, order-up-to, normal
  loss, fill-rate estimate, pack/MOQ rounding, EOQ, projections, history estimates,
  recommendations), `tests/unit/inventory/`, `tests/integration/inventory/`,
  `docs/inventory_policy.md`.
- **Example run (calculated on synthetic inputs):** 48/50 items to order, £55,636 vs £23,928
  synthetic budget (documented as illustration only).
- **Quality gates (observed):** `python -m pytest -q` → exit 0, 289 passed; ruff check/format,
  `mypy src`, `git diff --check` → 0.
- **Known issues:** none. Normal approximation flagged for 45/50 example items.
- **Independent test phase:** PASS on `phase/test-08-inventory-intelligence`, commit
  `297bbb2`, based on `08a2be4`. `tests/qa/test_phase08_inventory_intelligence.py`: 93 tests
  (incl. 80 parametrised rounding invariants). Full suite 382 passed; all gates exit 0.

## Phase 09 — Constrained Replenishment Optimization

- **Status:** PASS (implementation)
- **Base:** `phase/08-inventory-intelligence` @ `08a2be4`. Clean tree at start.
- **Delivered:** `src/supply_chain/optimization/{contracts,evaluate,solver,build,cli}.py`
  (pydantic contracts, independent plan evaluation, baseline, OR-Tools SCIP MIP with status
  handling and objective reconciliation, request builder, comparison, CLI), OR-Tools runtime
  dependency, mypy import exemption extended to `ortools.*`, a pytest warning filter limited
  to OR-Tools' three SWIG `DeprecationWarning`s (escalating them crashes the interpreter on
  import — observed access violation), `tests/unit/optimization/`,
  `tests/integration/optimization/`, `docs/optimization_model.md`.
- **Example (synthetic scenario):** baseline INFEASIBLE (budget, storage); optimizer OPTIMAL
  within all constraints.
- **Quality gates (observed):** `python -m pytest -q` → exit 0, 303 passed; ruff check/format,
  `mypy src`, `git diff --check` → 0.
- **Known issues:** none.
- **Independent test phase:** PASS on `phase/test-09-optimization-engine`, commit `ea5b8d0`,
  based on `2c329a8`. `tests/qa/test_phase09_optimization_engine.py`: 28 tests, including a
  brute-force enumeration check that the MIP objective equals the true optimum on 12 seeded
  random instances. Full suite 331 passed; all gates exit 0.

## Phase 10 — Scenario Simulation & Sensitivity Analysis

- **Status:** PASS (implementation)
- **Base:** `phase/09-optimization-engine` @ `2c329a8`. Clean tree at start.
- **Delivered:** `src/supply_chain/simulation/{engine,cli}.py` (stress cases, `apply_stress`,
  negative-binomial/Poisson demand and normal lead-time draws with common random numbers,
  lost-sales simulator, per-policy metrics, sensitivity sweeps, CLI),
  `tests/unit/simulation/`, `tests/integration/simulation/`, `docs/scenario_simulation.md`.
- **Example (SIMULATED, synthetic inputs):** budget sweep ×0.25…×3 raises optimized fill rate
  0.566 → 0.783; baseline invalid in every case.
- **Quality gates (observed):** `python -m pytest -q` → exit 0, 315 passed; ruff check/format,
  `mypy src`, `git diff --check` → 0.
- **Known issues:** none.
- **Independent test phase:** PASS on `phase/test-10-scenario-simulation`, commit `73b912a`,
  based on `55f5885`. `tests/qa/test_phase10_scenario_simulation.py`: 8 tests (unit
  conservation, zero lead time, distribution means, monotonicity, case-order independence).
  Full suite 323 passed; all gates exit 0.

## Phase 11 — Decision API, Experiment Tracking & Artifact Lineage

- **Status:** PASS (implementation)
- **Base:** `phase/10-scenario-simulation` @ `55f5885`. Clean tree at start.
- **Delivered:** `src/supply_chain/services/{schemas,lineage,decision}.py` (bounded request
  models, lineage records, `NullTracker`/`JsonlTracker`, `DecisionService`),
  `src/supply_chain/api/{app,main}.py` (FastAPI `/api/v1`, error contract), `tracking_backend`
  setting, runtime deps fastapi + uvicorn, dev dep httpx, a pytest filter for Starlette's
  "httpx is deprecated in TestClient" message, `tests/integration/api/`, `docs/api.md`.
- **Smoke run:** uvicorn on 127.0.0.1 → health 200, six OpenAPI paths.
- **Quality gates (observed):** `python -m pytest -q` → exit 0, 335 passed; ruff check/format,
  `mypy src` (55 files), `git diff --check` → 0.
- **Known issues:** MLflow not integrated (documented; optional per spec).
- **Independent test phase:** PASS on `phase/test-11-api-mlops`, commit `793c15c`, based on
  `b7062a8`. `tests/qa/test_phase11_api_mlops.py`: 17 tests (boundary validation per
  endpoint, malformed JSON, fallback reporting, infeasible-as-result, strict JSON, lineage,
  tracking accumulation, invalid requests not tracked). Full suite 352 passed; gates exit 0.

## Phase 12 — Decision-Support Dashboard

- **Status:** PASS (implementation)
- **Base:** `phase/11-api-mlops` @ `b7062a8`. Clean tree at start.
- **Delivered:** `src/supply_chain/dashboard/{adapters,app}.py` (Streamlit, six tabs, explicit
  ok/missing/error states, provenance/units/cutoff/model/synthetic/simulated labels),
  `tests/integration/dashboard/` (adapters + Streamlit `AppTest`), `docs/dashboard.md`.
  A dashboard test exposed a hard-coded default forecast cutoff outside the fixture's date
  range; fixed before commit (bounds now come from dataset metadata).
- **Manual browser check:** all tabs render on real artifacts, no exceptions/console errors.
  For this a `sci-dashboard` entry was added to the workspace-level
  `X:/ai projects/.claude/launch.json` (outside the repository; local tooling only).
- **Quality gates (observed):** `python -m pytest -q` → exit 0, 341 passed; ruff check/format,
  `mypy src` (58 files), `git diff --check` → 0.
- **Known issues:** none.
- **Independent test phase:** PASS on `phase/test-12-dashboard`, commit `1d6da20`, based on
  `41719cd`. `tests/qa/test_phase12_dashboard.py`: 5 tests (load-state semantics, adapter
  ordering/caps, gradient boosting through the adapter, infeasible optimization and corrupt
  evaluation states in the app, interactive controls). Full suite 346 passed; gates exit 0.

## Phase 13 — Production Hardening, CI & Portfolio Release

- **Status:** PASS (implementation)
- **Base:** `phase/12-dashboard` @ `41719cd`. Clean tree at start.
- **Delivered:** `src/supply_chain/pipeline.py` (`sci-demo` end-to-end demo through every
  stage CLI, `demo_summary.json` with labels), `.github/workflows/ci.yml` (read-only
  permissions; install with constraints, ruff, format, strict mypy, pytest, fixture demo,
  build, whitespace), `requirements/constraints.txt` (exact verified versions),
  `dashboard` extra (Streamlit was imported but undeclared), removal of the unapproved MIT
  licence claim from `pyproject.toml`, `tests/release/` (fixture demo, declared-vs-imported
  dependencies, CI parity, tracked data/large-file and secret audit, .gitignore), portfolio
  README with measured results only.
- **Real-data demo (measured):** `sci-demo` on the verified xlsx → all 7 stages exit 0
  (~2 min); evaluation report byte-identical to the Phase 07 run.
- **Build:** `python -m build` → sdist (90 files) and wheel (65 files, includes `py.typed`,
  no data/artifacts).
- **Skipped checks:** dependency vulnerability audit (`pip-audit` not installed and needs
  network access to an advisory database); security linting is covered by Ruff's `S`
  (flake8-bandit) rules, which pass. GitHub Actions was not executed (nothing pushed); its
  commands are the local gates, checked by `tests/release`.
- **Independent test phase:** PASS on `phase/test-13-production-hardening`, commits
  `971141f` and `42f3cf0` (helper clean-up), based on `4dd8075`.
  `tests/qa/test_phase13_production_hardening.py`: 13 tests — wheel built into a temp dir
  (metadata, entry point, `py.typed`, no data/tests, no licence claim), fixture demo executed
  from the unpacked wheel rather than the source tree, `--help` for all eight stage CLIs,
  demo determinism, constraints pin every declared dependency, README figures match the
  evaluation doc. Full suite 361 passed; all gates exit 0.

## Overall

All 14 implementation phases and 14 independent test phases: PASS. Five production defects
were found by the independent test phases and fixed on the implementation branches
(phases 00, 01, 02, 04, 06) plus one formatting gate miss (phase 05); each is recorded above.
Independent QA suites remain on their `phase/test-*` branches (D-002); nothing has been
merged, pushed or published.

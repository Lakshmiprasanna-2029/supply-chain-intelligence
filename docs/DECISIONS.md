# Decision Log

| # | Date | Decision | Rationale / implications |
|---|---|---|---|
| D-001 | 2026-10-14 | New repository at `X:\ai projects\supply-chain-intelligence`, `main` holds only an empty baseline commit. | No existing repository for this project; chosen by the project owner. |
| D-002 | 2026-10-14 | Implementation branches are chained: `phase/NN` is created from `phase/(NN-1)` (the implementation branch, never a test branch). Each `phase/test-NN` is created from `phase/NN`. | Merging into `main`/`dev` is not authorised. Independent test-only commits therefore stay on their test branches until the owner approves integration. Chosen by the project owner. |
| D-003 | 2026-10-14 | Primary dataset is **UCI Online Retail II** instead of M5. | M5 requires a Kaggle account and acceptance of competition rules; no M5 files or credentials exist on this machine. The owner supplied `online_retail_II.xlsx` and chose UCI. Implications: phases 01–03 ingest one transaction table (two yearly sheets) instead of M5 `sales/calendar/sell_prices`; the calendar is derived from observed trading days; prices are observed transaction unit prices (not a published price list); hierarchy is total → product (and country); demand is aggregated from invoice lines. Like M5, it has **no** on-hand, lead-time, MOQ, cost or capacity data — those remain a separate, labelled synthetic scenario layer. |
| D-004 | 2026-10-14 | Tooling: setuptools build, pytest, Ruff (lint + format), mypy `--strict` with the pydantic plugin, project-local `.venv`. | No pre-existing tooling. `uv` is not installed; plain `pip` + venv used. |
| D-005 | 2026-10-14 | No `Co-Authored-By` trailers on commits. | The owner's instructions forbid co-author trailers without explicit permission. |

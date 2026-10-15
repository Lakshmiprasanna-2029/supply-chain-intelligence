"""Streamlit decision-support dashboard.

Run: ``streamlit run src/supply_chain/dashboard/app.py`` (local only).

Presentation only: every number shown comes from the tested services or from artifacts
written by the CLIs. Each tab states provenance, units and whether values are measured,
calculated on synthetic inputs, or simulated; missing artifacts and errors are shown as
explicit empty/failure states instead of placeholder charts.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from supply_chain.core.exceptions import SupplyChainError
from supply_chain.dashboard.adapters import (
    DashboardPaths,
    Loaded,
    forecast_product,
    history_chart,
    load_dataset,
    load_evaluation,
    load_inventory,
    load_optimization,
    load_simulation,
    top_products,
)
from supply_chain.services.decision import DecisionService

SYNTHETIC_BANNER = (
    "SYNTHETIC OPERATIONAL INPUTS: on-hand stock, lead times, costs, MOQ, packs, budget and "
    "capacity are generated assumptions, not observed data. Values below are calculated "
    "estimates."
)
SIMULATED_BANNER = "SIMULATED OUTCOMES under documented assumptions; not historical results."


def _available[T](loaded: Loaded[T], what: str) -> T | None:
    """Return the loaded value, or render the empty/failure state and return None."""
    if loaded.ok and loaded.value is not None:
        return loaded.value
    if loaded.state.value == "missing":
        st.info(f"No {what} available yet. {loaded.message}")
    else:
        st.error(f"{what.capitalize()} could not be loaded. {loaded.message}")
    return None


def overview(paths: DashboardPaths) -> None:
    st.header("Overview")
    st.markdown(
        "Source data: **UCI Online Retail II** (CC BY 4.0), a UK online gift retailer, "
        "2009-12-01 to 2011-12-09. Demand = gross merchandise units ordered per product-day. "
        "The source contains **no** inventory or supplier data."
    )
    dataset = _available(load_dataset(paths), "demand dataset")
    if dataset is None:
        return
    meta = dataset.metadata
    cols = st.columns(4)
    cols[0].metric("Products (series)", f"{meta.series:,}")
    cols[1].metric("Series-days", f"{meta.rows:,}")
    cols[2].metric("Trading days", f"{meta.trading_days:,}")
    cols[3].metric(
        "Zero-demand share",
        "n/a" if meta.zero_demand_share is None else f"{meta.zero_demand_share:.1%}",
    )
    st.caption(
        f"Period {meta.first_date} to {meta.last_date}; "
        f"source SHA-256 {str(meta.source_sha256)[:12]}...; "
        f"dataset config hash {meta.config_hash[:12]}...; package {meta.package_version}."
    )
    st.subheader("Lines excluded by the demand definition")
    st.dataframe(pd.Series(meta.lines_excluded, name="lines").to_frame(), width="stretch")


def forecasts(paths: DashboardPaths, service: DecisionService) -> None:
    st.header("Forecasts")
    dataset = _available(load_dataset(paths), "demand dataset")
    if dataset is None:
        return
    products = top_products(dataset)
    if not products:
        st.info("The demand dataset contains no products.")
        return
    code = st.selectbox("Product (top 50 by volume)", products)
    model = st.selectbox(
        "Model", ["moving_average", "seasonal_naive", "naive", "gradient_boosting"]
    )
    if dataset.metadata.first_date is None or dataset.metadata.last_date is None:
        st.info("The demand dataset has no dates.")
        return
    first = pd.Timestamp(dataset.metadata.first_date).date()
    last = pd.Timestamp(dataset.metadata.last_date).date()
    default = max(first, (pd.Timestamp(last) - pd.Timedelta(days=28)).date())
    cutoff = st.date_input(
        "Forecast cutoff (history up to and including)",
        value=default,
        min_value=first,
        max_value=last,
    )
    horizon = int(st.slider("Horizon (days)", 1, 90, 28))
    try:
        response = forecast_product(service, dataset, code, model, cutoff, horizon)  # type: ignore[arg-type]
    except SupplyChainError as exc:
        st.error(f"Forecast failed: {exc}")
        return
    meta = response["result"]["metadata"]
    st.caption(
        f"Model `{meta['model']}` params "
        f"{meta['params'] if model != 'gradient_boosting' else '(see run info)'}; "
        f"cutoff {meta['cutoff']}; horizon {meta['horizon']} days; units per day; "
        f"run id {response['lineage']['run_id']}; package {response['lineage']['package_version']}."
    )
    chart = pd.concat(
        [
            history_chart(dataset, code, cutoff).set_index("date"),
            response["chart"].set_index("date"),
        ],
        axis=1,
    )
    st.line_chart(chart)
    st.caption(
        "`units` after the cutoff are actuals shown for comparison only; "
        "they are not used by the model."
    )
    if meta.get("run_info"):
        st.json(meta["run_info"], expanded=False)


def evaluation(paths: DashboardPaths) -> None:
    st.header("Forecast evaluation")
    report = _available(load_evaluation(paths), "evaluation report")
    if report is None:
        return
    cfg = report["config"]
    st.success(
        f"MEASURED rolling-origin backtest: cutoffs {', '.join(report['cutoffs'])}; horizon "
        f"{cfg['horizon']} days; {report['rows_per_model']:,} series-days per model; baseline "
        f"`{report['baseline']}`."
    )
    st.subheader("Product level (units per series-day)")
    st.dataframe(pd.DataFrame(report["product_level"]), width="stretch")
    st.subheader("Total level (all series summed per day)")
    st.dataframe(pd.DataFrame(report["total_level"]), width="stretch")
    st.subheader("WAPE by horizon step")
    by_step = pd.DataFrame(report["by_step"]).pivot(index="step", columns="model", values="wape")
    st.line_chart(by_step)


def inventory(paths: DashboardPaths) -> None:
    st.header("Inventory & replenishment")
    st.warning(SYNTHETIC_BANNER)
    data = _available(load_inventory(paths), "inventory recommendations")
    if data is None:
        return
    summary = data["summary"]
    st.caption(
        f"Scenario `{summary['scenario']}` (provenance: {summary['provenance']}); "
        f"as of {data['scenario']['as_of']}; seed {data['scenario']['assumptions'].get('seed')}. "
        "Quantities in units, money in GBP."
    )
    cols = st.columns(4)
    cols[0].metric("Items to order", f"{summary['items_to_order']} / {summary['items']}")
    cols[1].metric("Order value (GBP)", f"{summary['order_value']:,.0f}")
    cols[2].metric(
        "Budget (GBP)", "n/a" if summary["budget"] is None else f"{summary['budget']:,.0f}"
    )
    cols[3].metric("Normal-approx. warnings", summary["normal_approx_warnings"])
    st.dataframe(data["recommendations"], width="stretch")


def optimization(paths: DashboardPaths) -> None:
    st.header("Optimization")
    st.warning(SYNTHETIC_BANNER)
    data = _available(load_optimization(paths), "optimization result")
    if data is None:
        return
    optimized = data["optimized"]
    if not optimized["recommendation_valid"]:
        st.error(
            f"No valid optimized recommendation: status {optimized['status']}. "
            f"{optimized['message']}"
        )
    else:
        st.success(
            f"Solver status {optimized['status']} ({optimized['solver']}); "
            "all constraints satisfied."
        )
    comp = data["comparison"]
    table = pd.DataFrame([comp["baseline"], comp["optimized"]]).set_index("policy")
    st.dataframe(table.drop(columns=["costs"]), width="stretch")
    if data["baseline"]["violations"]:
        st.info(
            f"Baseline violates: {', '.join(data['baseline']['violations'])} "
            "(shown for comparison only)."
        )
    st.subheader("Constraint checks (optimized)")
    st.dataframe(pd.DataFrame(optimized["constraints"]), width="stretch")
    st.subheader("Order lines (optimized)")
    st.dataframe(pd.DataFrame(optimized["lines"]), width="stretch")


def scenarios(paths: DashboardPaths) -> None:
    st.header("Scenario simulation")
    st.warning(SIMULATED_BANNER)
    st.warning(SYNTHETIC_BANNER)
    data = _available(load_simulation(paths), "simulation results")
    if data is None:
        return
    meta = data["metadata"]
    st.caption(
        f"Seed {meta['seed']}; {meta['replications']} replications; "
        f"horizon {meta['horizon_days']} days; "
        f"as of {meta['as_of']}; inputs provenance: {meta['inputs_provenance']}."
    )
    stress = data["stress"]
    st.dataframe(stress, width="stretch")
    st.subheader("Simulated fill rate by case and policy")
    st.bar_chart(stress.pivot(index="case", columns="policy", values="fill_rate_mean"))
    sweep = data["sensitivity"]
    if sweep is not None and not sweep.empty:
        st.subheader("Sensitivity sweep")
        st.line_chart(sweep[sweep["policy"] == "optimized_mip"].set_index("case")["fill_rate_mean"])


def main() -> None:
    st.set_page_config(page_title="Supply Chain Intelligence", layout="wide")
    st.title("Supply Chain Intelligence & Optimization")
    paths = DashboardPaths.from_env()
    service = DecisionService()
    tabs = st.tabs(
        ["Overview", "Forecasts", "Evaluation", "Inventory", "Optimization", "Scenarios"]
    )
    with tabs[0]:
        overview(paths)
    with tabs[1]:
        forecasts(paths, service)
    with tabs[2]:
        evaluation(paths)
    with tabs[3]:
        inventory(paths)
    with tabs[4]:
        optimization(paths)
    with tabs[5]:
        scenarios(paths)


main()

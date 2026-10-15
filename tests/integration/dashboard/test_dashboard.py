from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import supply_chain.dashboard.app as app_module
from supply_chain.core.exceptions import SupplyChainError
from supply_chain.dashboard.adapters import (
    DashboardPaths,
    LoadState,
    forecast_product,
    load_dataset,
    load_evaluation,
    load_inventory,
    load_optimization,
    load_simulation,
    series_history,
    top_products,
)
from supply_chain.data import load_transactions
from supply_chain.datasets import build_demand_dataset, save_demand_dataset
from supply_chain.evaluation.cli import main as evaluation_main
from supply_chain.inventory.cli import main as inventory_main
from supply_chain.optimization.cli import main as optimization_main
from supply_chain.services.decision import DecisionService
from supply_chain.simulation.cli import main as simulation_main

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[2] / "fixtures" / "online_retail_ii" / "sample.csv"
APP = Path(app_module.__file__)


@pytest.fixture(scope="module")
def populated(tmp_path_factory: pytest.TempPathFactory) -> DashboardPaths:
    root = tmp_path_factory.mktemp("dash")
    dataset_dir = save_demand_dataset(
        build_demand_dataset(load_transactions(FIXTURE).frame), root / "ds"
    )
    art = root / "artifacts"
    assert (
        evaluation_main(
            [
                str(FIXTURE),
                "--out-dir",
                str(art / "evaluation"),
                "--top-n",
                "3",
                "--horizon",
                "1",
                "--n-origins",
                "2",
                "--step-days",
                "1",
                "--models",
                "naive",
                "seasonal_naive",
            ]
        )
        == 0
    )
    assert (
        inventory_main(
            [str(dataset_dir), "--as-of", "2010-01-07", "--out-dir", str(art / "inventory")]
        )
        == 0
    )
    assert (
        optimization_main(
            [
                str(art / "inventory" / "scenario.json"),
                str(art / "inventory" / "recommendations.csv"),
                "--out-dir",
                str(art / "optimization"),
            ]
        )
        == 0
    )
    assert (
        simulation_main(
            [
                str(dataset_dir),
                str(art / "inventory" / "scenario.json"),
                "--as-of",
                "2010-01-07",
                "--replications",
                "10",
                "--horizon",
                "5",
                "--out-dir",
                str(art / "simulation"),
                "--sweep",
                "budget_multiplier",
                "0.5",
                "1",
            ]
        )
        == 0
    )
    return DashboardPaths(dataset_dir=dataset_dir, artifacts_dir=art)


def test_loaders_report_missing_state(tmp_path: Path) -> None:
    paths = DashboardPaths(tmp_path / "nope", tmp_path / "artifacts")
    for loader in (
        load_dataset,
        load_evaluation,
        load_inventory,
        load_optimization,
        load_simulation,
    ):
        loaded = loader(paths)
        assert loaded.state is LoadState.MISSING
        assert not loaded.ok
        assert "Generate it with" in loaded.message


def test_loaders_report_error_state(tmp_path: Path) -> None:
    (tmp_path / "evaluation").mkdir()
    (tmp_path / "evaluation" / "metrics.json").write_text("{broken", encoding="utf-8")
    (tmp_path / "ds").mkdir()
    loaded = load_evaluation(DashboardPaths(tmp_path / "ds", tmp_path))
    assert loaded.state is LoadState.ERROR
    assert load_dataset(DashboardPaths(tmp_path / "ds", tmp_path)).state is LoadState.ERROR


def test_loaders_ok_and_adapters(populated: DashboardPaths) -> None:
    for loader in (
        load_dataset,
        load_evaluation,
        load_inventory,
        load_optimization,
        load_simulation,
    ):
        assert loader(populated).ok
    dataset = load_dataset(populated).value
    assert dataset is not None
    assert top_products(dataset)[0] in {"10002A", "10003"}
    hist = series_history(dataset, "10001", date(2010, 1, 6))
    assert hist.units == [9.0, 0.0, 0.0]
    with pytest.raises(SupplyChainError, match="No history"):
        series_history(dataset, "10001", date(2009, 1, 1))
    response = forecast_product(DecisionService(), dataset, "10001", "naive", date(2010, 1, 6), 2)
    chart = response["chart"]
    assert list(chart.columns) == ["date", "forecast", "units"]
    assert len(chart) == 2
    assert response["value_type"] == "forecast"


def _all_text(at: AppTest) -> str:
    parts = [m.value for m in at.markdown] + [m.value for m in at.caption]
    parts += (
        [e.value for e in at.info] + [e.value for e in at.warning] + [e.value for e in at.error]
    )
    parts += [e.value for e in at.success]
    return "\n".join(str(p) for p in parts)


def test_app_renders_empty_states(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCI_DASHBOARD_DATASET", str(tmp_path / "missing"))
    monkeypatch.setenv("SCI_ARTIFACTS_DIR", str(tmp_path / "artifacts"))
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception
    text = _all_text(at)
    assert "No demand dataset available yet" in text
    assert "No evaluation report available yet" in text
    assert "SYNTHETIC OPERATIONAL INPUTS" in text
    assert "SIMULATED OUTCOMES" in text


def test_app_renders_populated_pages(
    populated: DashboardPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCI_DASHBOARD_DATASET", str(populated.dataset_dir))
    monkeypatch.setenv("SCI_ARTIFACTS_DIR", str(populated.artifacts_dir))
    at = AppTest.from_file(str(APP), default_timeout=120)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    text = _all_text(at)
    assert "MEASURED rolling-origin backtest" in text
    assert "provenance: synthetic" in text
    assert "SIMULATED OUTCOMES" in text
    assert "Solver status OPTIMAL" in text
    assert "UCI Online Retail II" in text
    assert "cutoff 20" in text  # forecast caption shows the cutoff
    assert len(at.dataframe) >= 6
    # interact: switch model and re-run without errors
    at.selectbox[1].set_value("seasonal_naive").run()
    assert not at.exception


def test_dashboard_has_no_business_calculations() -> None:
    source = APP.read_text(encoding="utf-8")
    for forbidden in (
        "safety_stock",
        "order_up_to_level(",
        "optimize(",
        "run_backtest",
        "z_value",
        ".mean()",
    ):
        assert forbidden not in source
    assert isinstance(pd.DataFrame(), pd.DataFrame)

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from supply_chain.core.exceptions import ConfigurationError, DataContractError
from supply_chain.evaluation import (
    PREDICTION_COLUMNS,
    BacktestConfig,
    compare_to_baseline,
    rolling_cutoffs,
    run_backtest,
    summarise,
    total_level,
)
from supply_chain.evaluation.backtest import _check_comparable
from supply_chain.evaluation.cli import main
from supply_chain.evaluation.report import build_report, report_markdown, write_json
from supply_chain.forecasting import MovingAverage, Naive, SeasonalNaive

pytestmark = pytest.mark.integration

START = pd.Timestamp("2011-01-03")
FIXTURE = Path(__file__).parents[2] / "fixtures" / "online_retail_ii" / "sample.csv"


def panel(series: dict[str, list[float]]) -> pd.DataFrame:
    rows = []
    for code, units in series.items():
        for i, u in enumerate(units):
            rows.append(
                {
                    "stock_code": code,
                    "date": START + pd.Timedelta(days=i),
                    "units": u,
                    "is_trading_day": True,
                }
            )
    return pd.DataFrame(rows)


def test_rolling_cutoffs_are_chronological_and_bounded() -> None:
    cfg = BacktestConfig(horizon=7, n_origins=3, step_days=7)
    cutoffs = rolling_cutoffs(START, START + pd.Timedelta(days=40), cfg)
    assert cutoffs == [START + pd.Timedelta(days=d) for d in (19, 26, 33)]
    with pytest.raises(ConfigurationError, match="exceeds data end"):
        rolling_cutoffs(
            START,
            START + pd.Timedelta(days=40),
            BacktestConfig(horizon=7, last_cutoff=date(2011, 2, 10)),
        )
    with pytest.raises(ConfigurationError, match="precedes"):
        rolling_cutoffs(
            START,
            START + pd.Timedelta(days=10),
            BacktestConfig(horizon=7, n_origins=5, step_days=7),
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"horizon": 0},
        {"n_origins": 0},
        {"step_days": 0},
        {"mase_season": 0},
        {"mase_lookback_days": 7},
    ],
)
def test_invalid_config(kwargs: dict[str, int]) -> None:
    with pytest.raises(ConfigurationError):
        BacktestConfig(**kwargs)  # type: ignore[arg-type]


def test_constant_series_scored_perfectly_by_naive() -> None:
    demand = panel({"A": [5.0] * 40, "B": [2.0] * 40})
    cfg = BacktestConfig(horizon=7, n_origins=3, step_days=7)
    result = run_backtest(demand, [Naive(), MovingAverage(7)], cfg)
    preds = result.predictions
    assert tuple(preds.columns) == PREDICTION_COLUMNS
    assert len(preds) == 2 * 3 * 2 * 7
    overall = summarise(preds, ["model"]).set_index("model")
    assert overall.loc["naive", "mae"] == 0.0
    assert overall.loc["naive", "wape"] == 0.0
    # constant history -> MASE scale 0 -> undefined, reported as None with share 0
    assert overall.loc["naive", "mase_mean"] is None
    assert overall.loc["naive", "mase_defined_share"] == 0.0


def test_hand_checked_errors_and_chronology() -> None:
    units = [float(i) for i in range(30)]  # trending series; naive lags behind
    demand = panel({"A": units})
    cfg = BacktestConfig(horizon=2, n_origins=2, step_days=5)
    result = run_backtest(demand, [Naive()], cfg)
    preds = result.predictions
    assert list(result.cutoffs) == [START + pd.Timedelta(days=22), START + pd.Timedelta(days=27)]
    first = preds[preds["cutoff"] == result.cutoffs[0]]
    assert first["forecast"].tolist() == [22.0, 22.0]
    assert first["actual"].tolist() == [23.0, 24.0]
    assert (preds["date"] > preds["cutoff"]).all()
    by_step = summarise(preds, ["model", "step"]).set_index("step")
    assert by_step.loc[1, "mae"] == 1.0
    assert by_step.loc[2, "mae"] == 2.0
    # MASE: lag-7 differences of a unit-slope series are all 7 -> scale 7
    assert preds["mase_scale"].unique().tolist() == [7.0]


def test_zero_demand_window_gives_undefined_wape() -> None:
    demand = panel({"A": [3.0] * 25 + [0.0] * 5})  # cutoff day 24 sees 3, future all 0
    cfg = BacktestConfig(horizon=5, n_origins=1, step_days=5)
    result = run_backtest(demand, [Naive(), MovingAverage(3)], cfg)
    overall = summarise(result.predictions, ["model"]).set_index("model")
    assert overall.loc["naive", "wape"] is None  # actual sum 0, forecast > 0
    assert overall.loc["naive", "actual_units"] == 0.0


def test_total_level_and_comparison() -> None:
    rng = np.random.default_rng(1)
    demand = panel({c: rng.poisson(4, 60).astype(float).tolist() for c in "ABC"})
    cfg = BacktestConfig(horizon=7, n_origins=3, step_days=7)
    result = run_backtest(demand, [SeasonalNaive(), MovingAverage(14)], cfg)
    overall = summarise(result.predictions, ["model"])
    total = total_level(result.predictions, demand, cfg).set_index("model")
    preds = result.predictions
    agg = preds.groupby(["model", "cutoff", "date"])[["forecast", "actual"]].sum().reset_index()
    sn = agg[agg["model"] == "seasonal_naive"]
    assert total.loc["seasonal_naive", "mae"] == pytest.approx(
        np.mean(np.abs(sn["forecast"] - sn["actual"]))
    )
    comparison = compare_to_baseline(overall, "seasonal_naive").set_index("model")
    assert comparison.loc["seasonal_naive", "mae_ratio"] == 1.0
    expected = (
        overall.set_index("model").loc["moving_average", "mae"]
        / overall.set_index("model").loc["seasonal_naive", "mae"]
    )
    assert comparison.loc["moving_average", "mae_ratio"] == pytest.approx(expected)
    with pytest.raises(ConfigurationError, match="baseline"):
        compare_to_baseline(overall, "naive")


def test_comparability_check_detects_mismatched_rows() -> None:
    demand = panel({"A": [1.0] * 30, "B": [2.0] * 30})
    result = run_backtest(
        demand, [Naive(), MovingAverage(3)], BacktestConfig(horizon=3, n_origins=1, step_days=3)
    )
    broken = result.predictions.drop(index=result.predictions.index[-1])
    with pytest.raises(DataContractError, match="different rows"):
        _check_comparable(broken)


def test_model_name_and_input_validation() -> None:
    demand = panel({"A": [1.0] * 30})
    cfg = BacktestConfig(horizon=3, n_origins=1)
    with pytest.raises(ConfigurationError, match="unique"):
        run_backtest(demand, [Naive(), Naive()], cfg)
    with pytest.raises(ConfigurationError, match="at least one"):
        run_backtest(demand, [], cfg)
    with pytest.raises(DataContractError, match="empty"):
        run_backtest(demand.iloc[0:0], [Naive()], cfg)


def test_report_is_deterministic_and_serialisable() -> None:
    rng = np.random.default_rng(2)
    demand = panel({c: rng.poisson(3, 50).astype(float).tolist() for c in "AB"})
    cfg = BacktestConfig(horizon=7, n_origins=2, step_days=7)
    models = [SeasonalNaive(), MovingAverage(7)]
    a = build_report(run_backtest(demand, models, cfg), demand, "seasonal_naive")
    b = build_report(run_backtest(demand, models, cfg), demand, "seasonal_naive")
    assert write_json(a) == write_json(b)
    payload = json.loads(write_json(a))
    assert payload["measured"] is True
    assert payload["rows_per_model"] == 2 * 2 * 7
    assert "Product level" in report_markdown(a)


def test_cli_on_fixture(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "eval"
    code = main(
        [
            str(FIXTURE),
            "--out-dir",
            str(out),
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
    assert code == 0
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["cutoffs"] == ["2010-01-06", "2010-01-07"]
    assert metrics["dataset"]["config"]["selection_end"] == "2010-01-06"
    assert (out / "predictions.parquet").is_file()
    assert "Forecast evaluation" in capsys.readouterr().out
    assert (
        main(
            [
                str(FIXTURE),
                "--out-dir",
                str(out),
                "--models",
                "naive",
                "--baseline",
                "seasonal_naive",
            ]
        )
        == 2
    )

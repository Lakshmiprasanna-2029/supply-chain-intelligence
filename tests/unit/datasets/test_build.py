from __future__ import annotations

from collections.abc import Callable
from datetime import date

import numpy as np
import pandas as pd
import pytest

from supply_chain.core.exceptions import ConfigurationError, DataContractError
from supply_chain.datasets import DEMAND_COLUMNS, DemandConfig, build_demand_dataset
from supply_chain.datasets.demand import _validate, make_demand_config

LineFactory = Callable[..., dict[str, object]]
FrameFactory = Callable[[list[dict[str, object]]], pd.DataFrame]


def _series(ds_demand: pd.DataFrame, code: str) -> pd.DataFrame:
    return ds_demand[ds_demand["stock_code"] == code].reset_index(drop=True)


def test_hand_worked_panel(worked_example: pd.DataFrame) -> None:
    ds = build_demand_dataset(worked_example)
    demand = ds.demand
    assert tuple(demand.columns) == DEMAND_COLUMNS
    # 10001: sales 06-01 (2 @1.5 + 4 @1.0), cancellation ignored, 06-04 duplicate dropped.
    s1 = _series(demand, "10001")
    assert s1["date"].dt.strftime("%m-%d").tolist() == ["06-01", "06-02", "06-03", "06-04"]
    assert s1["units"].tolist() == [6, 0, 0, 5]
    assert s1["revenue"].tolist() == [7.0, 0.0, 0.0, 10.0]
    assert s1["n_lines"].tolist() == [2, 0, 0, 1]
    assert s1["n_invoices"].tolist() == [2, 0, 0, 1]
    np.testing.assert_allclose(s1["price_observed"], [7 / 6, np.nan, np.nan, 2.0])
    np.testing.assert_allclose(s1["price_last_observed"], [7 / 6, 7 / 6, 7 / 6, 2.0])
    assert s1["is_trading_day"].tolist() == [True, True, False, True]
    # 10002a and 10002A fold into one series starting at its first sale.
    s2 = _series(demand, "10002A")
    assert s2["units"].tolist() == [1, 3, 0, 0]
    # POST (non-product) and 10003 (zero price) are excluded entirely.
    assert set(demand["stock_code"]) == {"10001", "10002A"}


def test_exclusion_accounting(worked_example: pd.DataFrame) -> None:
    meta = build_demand_dataset(worked_example).metadata
    assert meta.lines_in == 9
    assert meta.lines_excluded == {
        "outside_window": 0,
        "cancellation_or_adjustment_invoice": 1,
        "non_positive_quantity": 0,
        "non_positive_price": 1,
        "non_product_code": 1,
        "line_quantity_above_max": 0,
        "exact_duplicate_line": 1,
    }
    assert meta.lines_used == 5
    assert meta.lines_in == meta.lines_used + sum(meta.lines_excluded.values())
    assert (meta.series, meta.rows, meta.calendar_days, meta.trading_days) == (2, 8, 4, 3)
    assert meta.zero_demand_share == pytest.approx(4 / 8)


def test_calendar(worked_example: pd.DataFrame) -> None:
    cal = build_demand_dataset(worked_example).calendar
    assert cal["date"].dt.strftime("%m-%d").tolist() == ["06-01", "06-02", "06-03", "06-04"]
    assert cal["is_trading_day"].tolist() == [True, True, False, True]
    assert cal["day_of_week"].tolist() == [1, 2, 3, 4]
    assert cal["week_of_year"].tolist() == [22, 22, 22, 22]


def test_products_dimension(worked_example: pd.DataFrame) -> None:
    products = build_demand_dataset(worked_example).products.set_index("stock_code")
    assert products.loc["10001", "total_units"] == 11
    assert products.loc["10002A", "first_sale_date"] == pd.Timestamp("2010-06-01")
    assert products.loc["10001", "description"] == "MUG"


def test_options_change_definition(worked_example: pd.DataFrame) -> None:
    cfg = DemandConfig(
        case_fold_stock_codes=False, drop_exact_duplicates=False, exclude_non_products=False
    )
    demand = build_demand_dataset(worked_example, cfg).demand
    assert set(demand["stock_code"]) == {"10001", "10002a", "10002A", "POST"}
    assert _series(demand, "10001")["units"].iloc[-1] == 10


def test_date_window_and_subset(worked_example: pd.DataFrame) -> None:
    cfg = DemandConfig(
        start_date=date(2010, 6, 1), end_date=date(2010, 6, 2), stock_codes=("10001",)
    )
    ds = build_demand_dataset(worked_example, cfg)
    assert ds.demand["date"].dt.strftime("%m-%d").tolist() == ["06-01", "06-02"]
    assert ds.demand["units"].tolist() == [6, 0]
    assert ds.metadata.lines_excluded["outside_window"] == 3
    assert ds.metadata.lines_excluded["stock_code_not_selected"] == 2
    assert len(ds.calendar) == 2


def test_series_start_window_start(worked_example: pd.DataFrame) -> None:
    cfg = DemandConfig(start_date=date(2010, 5, 31), series_start="window_start")
    s2 = _series(build_demand_dataset(worked_example, cfg).demand, "10002A")
    assert s2["date"].iloc[0] == pd.Timestamp("2010-05-31")
    assert s2["units"].iloc[0] == 0
    assert np.isnan(s2["price_last_observed"].iloc[0])


def test_max_line_quantity(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical([line(Quantity=20_000), line(Invoice="2", Quantity=3)])
    ds = build_demand_dataset(frame, DemandConfig(max_line_quantity=10_000))
    assert ds.demand["units"].tolist() == [3]
    assert ds.metadata.lines_excluded["line_quantity_above_max"] == 1


def test_country_filter(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical([line(), line(Invoice="2", Country="France", Quantity=9)])
    ds = build_demand_dataset(frame, DemandConfig(countries=("France",)))
    assert ds.demand["units"].tolist() == [9]


def test_top_n_with_selection_end(canonical: FrameFactory, line: LineFactory) -> None:
    ts = pd.Timestamp
    frame = canonical(
        [
            line(Invoice="1", StockCode="10001", Quantity=5, InvoiceDate=ts("2010-06-01")),
            line(Invoice="2", StockCode="10002", Quantity=3, InvoiceDate=ts("2010-06-01")),
            line(Invoice="3", StockCode="10002", Quantity=100, InvoiceDate=ts("2010-06-05")),
        ]
    )
    early = build_demand_dataset(frame, DemandConfig(top_n=1, selection_end=date(2010, 6, 2)))
    assert set(early.demand["stock_code"]) == {"10001"}
    full = build_demand_dataset(frame, DemandConfig(top_n=1))
    assert set(full.demand["stock_code"]) == {"10002"}


def test_top_n_ties_broken_by_code(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical([line(StockCode="10009"), line(Invoice="2", StockCode="10003")])
    assert set(build_demand_dataset(frame, DemandConfig(top_n=1)).demand["stock_code"]) == {"10003"}


def test_no_future_leakage_by_truncation(worked_example: pd.DataFrame) -> None:
    """Rows up to day T must not change when later transactions are added."""
    cutoff = date(2010, 6, 2)
    truncated = worked_example[worked_example["invoice_ts"] < pd.Timestamp("2010-06-03")]
    short = build_demand_dataset(truncated, DemandConfig(end_date=cutoff)).demand
    full = build_demand_dataset(worked_example, DemandConfig(end_date=cutoff)).demand
    pd.testing.assert_frame_equal(short, full)
    longer = build_demand_dataset(worked_example).demand
    pd.testing.assert_frame_equal(
        longer[longer["date"] <= pd.Timestamp(cutoff)].reset_index(drop=True), short
    )


def test_reproducible_and_order_independent(worked_example: pd.DataFrame) -> None:
    a = build_demand_dataset(worked_example)
    shuffled = worked_example.sample(frac=1.0, random_state=3)
    b = build_demand_dataset(shuffled)
    pd.testing.assert_frame_equal(a.demand, b.demand)
    assert a.metadata == b.metadata


def test_input_not_mutated(worked_example: pd.DataFrame) -> None:
    before = worked_example.copy(deep=True)
    build_demand_dataset(worked_example)
    pd.testing.assert_frame_equal(worked_example, before)


def test_metadata_records_config_and_source(worked_example: pd.DataFrame) -> None:
    cfg = DemandConfig(top_n=5)
    meta = build_demand_dataset(
        worked_example, cfg, source_name="s.xlsx", source_sha256="ff"
    ).metadata
    assert meta.config["top_n"] == 5
    assert meta.config_hash == cfg.config_hash() != DemandConfig().config_hash()
    assert (meta.source_name, meta.source_sha256) == ("s.xlsx", "ff")


def test_all_lines_excluded_gives_empty_panel(canonical: FrameFactory, line: LineFactory) -> None:
    frame = canonical([line(Invoice="C1", Quantity=-1)])
    ds = build_demand_dataset(frame)
    assert ds.demand.empty
    assert ds.metadata.series == 0
    assert ds.metadata.zero_demand_share is None


def test_empty_and_non_canonical_input(worked_example: pd.DataFrame) -> None:
    with pytest.raises(DataContractError, match="No transaction lines"):
        build_demand_dataset(worked_example.iloc[0:0])
    with pytest.raises(DataContractError, match="canonical columns"):
        build_demand_dataset(pd.DataFrame({"x": [1]}))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"start_date": date(2011, 1, 2), "end_date": date(2011, 1, 1)},
        {"selection_end": date(2011, 1, 1)},
        {"top_n": 0},
        {"stock_codes": ()},
        {"countries": ()},
        {"max_line_quantity": 0},
        {"series_start": "sometime"},
        {"unknown": 1},
    ],
)
def test_invalid_config(kwargs: dict[str, object]) -> None:
    with pytest.raises(ConfigurationError, match="Invalid demand config"):
        make_demand_config(**kwargs)


class TestPanelInvariants:
    @staticmethod
    def _good(worked_example: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        ds = build_demand_dataset(worked_example)
        return ds.demand.copy(), ds.calendar

    def test_duplicate_grain(self, worked_example: pd.DataFrame) -> None:
        demand, cal = self._good(worked_example)
        with pytest.raises(DataContractError, match="duplicate"):
            _validate(
                pd.concat([demand, demand.iloc[[0]]]).sort_values(["stock_code", "date"]), cal
            )

    def test_unsorted(self, worked_example: pd.DataFrame) -> None:
        demand, cal = self._good(worked_example)
        with pytest.raises(DataContractError, match="not sorted"):
            _validate(demand.iloc[::-1].reset_index(drop=True), cal)

    def test_gap(self, worked_example: pd.DataFrame) -> None:
        demand, cal = self._good(worked_example)
        with pytest.raises(DataContractError, match="gaps"):
            _validate(demand.drop(index=1).reset_index(drop=True), cal)

    def test_negative_units(self, worked_example: pd.DataFrame) -> None:
        demand, cal = self._good(worked_example)
        demand.loc[0, "units"] = -1
        with pytest.raises(DataContractError, match="negative"):
            _validate(demand, cal)

    def test_sales_on_closed_day(self, worked_example: pd.DataFrame) -> None:
        demand, cal = self._good(worked_example)
        demand.loc[2, "units"] = 1
        with pytest.raises(DataContractError, match="non-trading"):
            _validate(demand, cal)

    def test_outside_calendar(self, worked_example: pd.DataFrame) -> None:
        demand, cal = self._good(worked_example)
        with pytest.raises(DataContractError, match="outside the calendar"):
            _validate(demand, cal.iloc[1:])

from __future__ import annotations

import json

import pandas as pd
import pytest

from supply_chain.core.exceptions import DataContractError
from supply_chain.quality import CheckResult, QualityReport, Severity, run_quality_checks
from supply_chain.quality.checks import DEFAULT_RULES


def _result(rule_id: str, severity: Severity, passed: bool) -> CheckResult:
    return CheckResult(rule_id, "d", severity, passed, 0 if passed else 1, 1)


def test_ordering_is_severity_then_rule_id() -> None:
    report = QualityReport(
        "x",
        (
            _result("b", Severity.INFO, True),
            _result("z", Severity.ERROR, True),
            _result("a", Severity.WARNING, False),
            _result("a", Severity.ERROR, True),
        ),
    )
    assert [(r.severity.value, r.rule_id) for r in report.results] == [
        ("error", "a"),
        ("error", "z"),
        ("warning", "a"),
        ("info", "b"),
    ]


def test_blocking_only_for_failed_errors() -> None:
    assert not QualityReport("x", (_result("w", Severity.WARNING, False),)).blocking
    assert not QualityReport("x", (_result("e", Severity.ERROR, True),)).blocking
    assert QualityReport("x", (_result("e", Severity.ERROR, False),)).blocking


def test_counts_and_lookup() -> None:
    report = QualityReport(
        "x",
        (
            _result("e", Severity.ERROR, False),
            _result("w", Severity.WARNING, False),
            _result("i", Severity.INFO, True),
        ),
    )
    assert report.counts() == {
        "rules": 3,
        "passed": 1,
        "failed_error": 1,
        "failed_warning": 1,
        "failed_info": 0,
    }
    assert report.get("w").severity is Severity.WARNING
    with pytest.raises(KeyError):
        report.get("missing")


def test_json_and_markdown_serialisation(clean_frame: pd.DataFrame) -> None:
    report = run_quality_checks(clean_frame, dataset="fixture")
    payload = json.loads(report.to_json())
    assert payload["dataset"] == "fixture"
    assert payload["blocking"] is False
    assert len(payload["results"]) == len(DEFAULT_RULES)
    assert {"rule_id", "severity", "passed", "blocking", "affected", "population"} <= set(
        payload["results"][0]
    )
    markdown = report.to_markdown()
    assert markdown.startswith("# Data quality report - fixture")
    assert markdown.count("\n| ") == len(DEFAULT_RULES) + 1
    assert markdown.isascii()


def test_reports_are_deterministic(clean_frame: pd.DataFrame) -> None:
    first = run_quality_checks(clean_frame).to_json()
    second = run_quality_checks(clean_frame.sample(frac=1.0, random_state=1)).to_json()
    assert first == second


def test_input_not_mutated(clean_frame: pd.DataFrame) -> None:
    before = clean_frame.copy(deep=True)
    run_quality_checks(clean_frame)
    pd.testing.assert_frame_equal(clean_frame, before)


def test_empty_frame_reports_blocking_without_crashing(clean_frame: pd.DataFrame) -> None:
    report = run_quality_checks(clean_frame.iloc[0:0])
    assert report.blocking
    assert [r.rule_id for r in report.failed if r.blocking] == ["schema.non_empty"]
    assert report.get("dates.trading_gaps").population == 0


def test_non_canonical_input_rejected() -> None:
    with pytest.raises(DataContractError, match="canonical columns"):
        run_quality_checks(pd.DataFrame({"a": [1]}))


def test_row_refs_never_contain_values(clean_frame: pd.DataFrame) -> None:
    broken = clean_frame.copy()
    broken["country"] = None
    result = run_quality_checks(broken).get("schema.required_values")
    assert result.row_refs == ("p:1", "p:2")
    assert "United Kingdom" not in json.dumps(result.to_dict())


def test_markdown_escapes_pipes_in_cells() -> None:
    report = QualityReport("x", (CheckResult("a.b", "|qty| <= 1", Severity.INFO, True, 0, 1),))
    row = report.to_markdown().splitlines()[-1]
    assert r"\|qty\| <= 1" in row
    assert row.count(" | ") == 4

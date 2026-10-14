from __future__ import annotations

import json
from pathlib import Path

import pytest

from supply_chain.data import load_transactions
from supply_chain.quality import run_quality_checks
from supply_chain.quality.cli import main

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[2] / "fixtures" / "online_retail_ii" / "sample.csv"


def test_fixture_report_matches_known_issues() -> None:
    report = run_quality_checks(load_transactions(FIXTURE).frame, dataset="sample.csv")
    assert not report.blocking
    failed = {r.rule_id: r.affected for r in report.failed}
    assert failed == {
        "keys.exact_duplicate_lines": 1,
        "range.negative_price": 1,
        "completeness.customer_id": 2,
        "completeness.description": 1,
        "identifiers.non_product_codes": 2,
    }


def test_cli_writes_reports(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "reports"
    assert main([str(FIXTURE), "--out-dir", str(out)]) == 0
    payload = json.loads((out / "quality_report.json").read_text(encoding="utf-8"))
    assert payload["blocking"] is False
    assert (out / "quality_report.md").read_text(encoding="utf-8").startswith("# Data quality")
    assert "Status:" in capsys.readouterr().out


def test_cli_exit_codes_for_blocking_and_unreadable(tmp_path: Path) -> None:
    late = tmp_path / "late.csv"
    late.write_text(
        FIXTURE.read_text(encoding="utf-8").replace("2010-01-04", "2015-01-04"), encoding="utf-8"
    )
    assert main([str(late), "--out-dir", str(tmp_path / "r")]) == 1
    assert main([str(tmp_path / "absent.csv"), "--out-dir", str(tmp_path / "r")]) == 2

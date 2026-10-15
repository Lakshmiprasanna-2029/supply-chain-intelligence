"""Release checks: demo pipeline, declared dependencies, CI parity, repository hygiene."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from supply_chain.pipeline import main as demo_main

ROOT = Path(__file__).parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "online_retail_ii" / "sample.csv"

#: import name -> distribution name, for third-party imports used under src/
IMPORT_TO_DIST = {
    "numpy": "numpy",
    "pandas": "pandas",
    "pydantic": "pydantic",
    "pydantic_settings": "pydantic-settings",
    "sklearn": "scikit-learn",
    "ortools": "ortools",
    "fastapi": "fastapi",
    "streamlit": "streamlit",
}


def _declared() -> set[str]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    specs = [*project["dependencies"], *project["optional-dependencies"]["dashboard"]]
    return {re.split(r"[<>=!~\[ ]", s, maxsplit=1)[0].lower() for s in specs}


def _third_party_imports() -> set[str]:
    found: set[str] = set()
    stdlib = set(sys.stdlib_module_names)
    for path in (ROOT / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            for name in names:
                top = name.split(".")[0]
                if top not in stdlib and top not in {"supply_chain", "__future__"}:
                    found.add(top)
    return found


@pytest.mark.integration
def test_fixture_demo_runs_end_to_end(tmp_path: Path) -> None:
    assert demo_main([str(FIXTURE), "--work-dir", str(tmp_path), "--small"]) == 0
    summary = json.loads((tmp_path / "demo_summary.json").read_text(encoding="utf-8"))
    assert [s["stage"] for s in summary["stages"]] == [
        "data_quality",
        "demand_dataset",
        "diagnostics",
        "evaluation",
        "inventory",
        "optimization",
        "simulation",
    ]
    assert all(s["ok"] for s in summary["stages"])
    assert "SYNTHETIC" in summary["output_labels"]["inventory"]
    assert "SIMULATED" in summary["output_labels"]["simulation"]
    for sub in (
        "quality",
        "dataset",
        "analysis",
        "evaluation",
        "inventory",
        "optimization",
        "simulation",
    ):
        assert (tmp_path / sub).is_dir()


def test_demo_reports_failure_for_missing_source(tmp_path: Path) -> None:
    assert demo_main([str(tmp_path / "missing.csv"), "--work-dir", str(tmp_path), "--small"]) == 1
    summary = json.loads((tmp_path / "demo_summary.json").read_text(encoding="utf-8"))
    assert summary["stages"][0] == {"stage": "data_quality", "exit_code": 2, "ok": False}


def test_every_third_party_import_is_declared() -> None:
    imports = _third_party_imports()
    unknown = imports - set(IMPORT_TO_DIST) - {"openpyxl", "pyarrow", "uvicorn"}
    assert not unknown, f"map these imports to distributions: {unknown}"
    declared = _declared()
    missing = {IMPORT_TO_DIST[i] for i in imports if i in IMPORT_TO_DIST} - declared
    assert not missing, f"imported but not declared: {missing}"


def test_ci_runs_the_local_quality_gates() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for command in (
        "ruff check .",
        "ruff format --check .",
        "mypy src",
        "python -m pytest -q",
        "python -m build",
        "git diff --check",
        "supply_chain.pipeline",
        "requirements/constraints.txt",
    ):
        assert command in ci, command
    assert "permissions:\n  contents: read" in ci


def _tracked_files() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "ls-files"],  # noqa: S607 - git resolved from PATH in dev/CI
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return out.stdout.splitlines()


def test_no_data_or_large_files_tracked() -> None:
    files = _tracked_files()
    forbidden = re.compile(
        r"\.(xlsx|parquet|zip|pkl|joblib|db|sqlite)$|^data/(?!README\.md$)|^artifacts/"
    )
    assert not [f for f in files if forbidden.search(f)]
    large = [f for f in files if (ROOT / f).stat().st_size > 500_000]
    assert not large


def test_no_secrets_in_tracked_text_files() -> None:
    patterns = [
        re.compile(r"AKIA[0-9A-Z]{16}"),
        re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        re.compile(r"ghp_[A-Za-z0-9]{36}"),
        re.compile(r"sk-[A-Za-z0-9]{32,}"),
        re.compile(r"(?i)(password|secret|api[_-]?key|token)\s*=\s*['\"][^'\"]{8,}['\"]"),
    ]
    hits = []
    for name in _tracked_files():
        path = ROOT / name
        if path.suffix in {
            ".py",
            ".md",
            ".toml",
            ".yml",
            ".yaml",
            ".json",
            ".txt",
            ".csv",
            ".example",
        } or path.name.startswith("."):
            text = path.read_text(encoding="utf-8", errors="ignore")
            hits += [f"{name}: {p.pattern}" for p in patterns if p.search(text)]
    assert not hits


def test_gitignore_protects_data_and_secrets() -> None:
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for entry in (".env", "data/*", "artifacts/", "*.parquet", "*.xlsx", ".venv/"):
        assert entry in ignore

from __future__ import annotations

import subprocess
import sys

import pytest

MODULES = [
    "supply_chain.features",
    "supply_chain.forecasting",
    "supply_chain.forecasting.gbm",
    "supply_chain.features.origin",
]


@pytest.mark.parametrize("first", MODULES)
def test_each_package_imports_first_in_a_fresh_interpreter(first: str) -> None:
    code = f"import {first}; from supply_chain.forecasting import GradientBoostingForecaster"
    proc = subprocess.run(  # noqa: S603 - fixed interpreter and arguments
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr

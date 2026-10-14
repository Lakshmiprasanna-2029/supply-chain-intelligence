from __future__ import annotations

import importlib

import pytest

import supply_chain


@pytest.mark.parametrize(
    "module",
    [
        "supply_chain",
        "supply_chain.config",
        "supply_chain.core.exceptions",
        "supply_chain.core.logging",
    ],
)
def test_modules_import(module: str) -> None:
    assert importlib.import_module(module) is not None


def test_version_is_exposed() -> None:
    assert isinstance(supply_chain.__version__, str)
    assert supply_chain.__version__

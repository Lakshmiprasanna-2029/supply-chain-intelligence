from __future__ import annotations

import pytest

from supply_chain.core.exceptions import ConfigurationError, SupplyChainError


def test_base_error_is_an_exception() -> None:
    assert issubclass(SupplyChainError, Exception)


def test_configuration_error_is_domain_error() -> None:
    assert issubclass(ConfigurationError, SupplyChainError)


def test_domain_errors_can_be_caught_by_base_class() -> None:
    with pytest.raises(SupplyChainError, match="bad config"):
        raise ConfigurationError("bad config")

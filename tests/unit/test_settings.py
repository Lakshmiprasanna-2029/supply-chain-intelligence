from __future__ import annotations

from pathlib import Path

import pytest

from supply_chain.config import Environment, LogFormat, Settings, load_settings
from supply_chain.core.exceptions import ConfigurationError


def test_defaults(isolated_env: Path) -> None:
    settings = load_settings()
    assert settings.environment is Environment.LOCAL
    assert settings.log_level == "INFO"
    assert settings.log_format is LogFormat.TEXT
    assert settings.data_dir == Path("data")
    assert settings.artifacts_dir == Path("artifacts")
    assert settings.random_seed == 42


def test_environment_variables_override_defaults(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCI_LOG_LEVEL", "debug")
    monkeypatch.setenv("SCI_ENVIRONMENT", "ci")
    monkeypatch.setenv("SCI_RANDOM_SEED", "7")
    settings = load_settings()
    assert settings.log_level == "DEBUG"
    assert settings.environment is Environment.CI
    assert settings.random_seed == 7


def test_explicit_overrides_win_over_environment(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCI_LOG_LEVEL", "ERROR")
    assert load_settings(log_level="warning").log_level == "WARNING"


def test_dotenv_file_is_read(isolated_env: Path) -> None:
    (isolated_env / ".env").write_text("SCI_DATA_DIR=custom_data\n", encoding="utf-8")
    assert load_settings().data_dir == Path("custom_data")


@pytest.mark.parametrize(
    "overrides",
    [
        {"log_level": "verbose"},
        {"log_level": 10},
        {"log_format": "xml"},
        {"environment": "production"},
        {"random_seed": -1},
        {"random_seed": 2**32},
        {"data_dir": ""},
        {"artifacts_dir": "."},
        {"unknown_field": 1},
    ],
)
def test_invalid_settings_raise_configuration_error(
    isolated_env: Path, overrides: dict[str, object]
) -> None:
    with pytest.raises(ConfigurationError, match="Invalid settings for"):
        load_settings(**overrides)


def test_configuration_error_does_not_echo_values(isolated_env: Path) -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        load_settings(log_level="super-secret-value")
    assert "super-secret-value" not in str(excinfo.value)
    assert "log_level" in str(excinfo.value)


def test_settings_are_immutable(isolated_env: Path) -> None:
    settings = load_settings()
    with pytest.raises(Exception, match="frozen"):
        settings.random_seed = 1  # type: ignore[misc]


def test_random_seed_boundaries(isolated_env: Path) -> None:
    assert load_settings(random_seed=0).random_seed == 0
    assert load_settings(random_seed=2**32 - 1).random_seed == 2**32 - 1
    assert isinstance(load_settings(), Settings)

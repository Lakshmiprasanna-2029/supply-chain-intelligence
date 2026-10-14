from __future__ import annotations

import io
import json
import logging
from collections.abc import Iterator

import pytest

from supply_chain.config import LogFormat
from supply_chain.core.exceptions import ConfigurationError
from supply_chain.core.logging import PACKAGE_LOGGER_NAME, configure_logging, get_logger


@pytest.fixture(autouse=True)
def _reset_package_logger() -> Iterator[None]:
    logger = logging.getLogger(PACKAGE_LOGGER_NAME)
    saved = (list(logger.handlers), logger.level, logger.propagate)
    yield
    logger.handlers[:] = saved[0]
    logger.setLevel(saved[1])
    logger.propagate = saved[2]


def test_repeated_configuration_does_not_duplicate_handlers() -> None:
    stream = io.StringIO()
    for _ in range(3):
        configure_logging("INFO", stream=stream)
    logger = logging.getLogger(PACKAGE_LOGGER_NAME)
    ours = [h for h in logger.handlers if getattr(h, "_supply_chain_handler", False)]
    assert len(ours) == 1
    get_logger("tests").info("hello")
    assert stream.getvalue().count("hello") == 1


def test_foreign_handlers_are_preserved() -> None:
    logger = logging.getLogger(PACKAGE_LOGGER_NAME)
    foreign = logging.NullHandler()
    logger.addHandler(foreign)
    configure_logging("INFO", stream=io.StringIO())
    assert foreign in logger.handlers


def test_level_filtering() -> None:
    stream = io.StringIO()
    configure_logging("WARNING", stream=stream)
    log = get_logger("filter")
    log.info("hidden")
    log.warning("shown")
    assert "hidden" not in stream.getvalue()
    assert "shown" in stream.getvalue()


def test_json_format_emits_one_object_per_line() -> None:
    stream = io.StringIO()
    configure_logging("INFO", LogFormat.JSON, stream=stream)
    get_logger("json").info("structured %s", "message")
    record = json.loads(stream.getvalue().strip())
    assert record["message"] == "structured message"
    assert record["level"] == "INFO"
    assert record["logger"] == "supply_chain.json"


def test_invalid_level_raises() -> None:
    with pytest.raises(ConfigurationError):
        configure_logging("LOUD")


def test_get_logger_namespacing() -> None:
    assert get_logger("data").name == "supply_chain.data"
    assert get_logger("supply_chain.data").name == "supply_chain.data"
    assert get_logger("").name == "supply_chain"

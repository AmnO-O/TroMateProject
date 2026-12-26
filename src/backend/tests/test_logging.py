"""Unit tests of the logging utilities."""

from __future__ import annotations

import logging

import pytest

from app.core.logging import configure_logging, redact


@pytest.mark.parametrize(
    ("secret", "shown"),
    [("", ""), ("abc", "***"), ("12345678", "********"), ("123456789", "1234...6789")],
)
def test_secrets_are_redacted(secret, shown) -> None:
    assert redact(secret) == shown


@pytest.mark.parametrize(
    ("level", "expected"), [("debug", logging.DEBUG), ("unknown", logging.INFO)]
)
def test_logging_level_and_quiet_http_clients(level, expected) -> None:
    root = logging.getLogger()
    before, handlers = root.level, root.handlers[:]
    root.handlers = []  # configure_logging closes the handlers it replaces, pytest's included
    try:
        configure_logging(level)
        assert root.level == expected
        assert logging.getLogger("httpx").level == logging.WARNING
    finally:
        root.handlers = handlers
        root.setLevel(before)

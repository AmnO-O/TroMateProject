"""Verify destructive DB fixture gates without opening a database connection."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from tests.db import conftest as db


@pytest.mark.parametrize(
    "a,b",
    [
        ("ep-x-pooler.region.aws.neon.tech/db", "ep-x.region.aws.neon.tech:5432/db"),
        ("LOCALHOST/db", "127.0.0.1:5432/db"),
        ("localhost./db", "[::1]/db"),
        ("127.0.0.2/db", "localhost/db"),
    ],
)
def test_database_guard_recognizes_aliases(a, b):
    assert db._same_database("postgresql://u:p@" + a, "postgresql://other:p@" + b)


@pytest.mark.parametrize(
    "other",
    [
        "ep-y.region.aws.neon.tech/db",
        "ep-x.region.aws.neon.tech/other",
        "ep-x.region.aws.neon.tech:5433/db",
        "ep-x-pooler.example.com/db",
    ],
)
def test_database_guard_allows_distinct_targets(other):
    assert not db._same_database(
        "postgresql://u:p@ep-x.region.aws.neon.tech/db", "postgresql://u:p@" + other
    )


@pytest.mark.parametrize("opt_in,same_target", [(False, False), (False, True), (True, True)])
def test_fixture_never_resets_without_opt_in_or_with_application_alias(
    monkeypatch, opt_in, same_target
):
    monkeypatch.setattr(db, "TEST_DATABASE_URL", "postgresql://u:p@ep-x.region.neon.tech/db")
    app_url = "postgresql://u:p@ep-x-pooler.region.neon.tech/db" if same_target else ""
    settings = Mock(return_value=SimpleNamespace(database_url=app_url))
    monkeypatch.setattr(db, "get_database_settings", settings)
    reset = AsyncMock()
    upgrade = Mock()
    monkeypatch.setattr(db, "_reset_schema", reset)
    monkeypatch.setattr(db.command, "upgrade", upgrade)
    request = SimpleNamespace(config=SimpleNamespace(getoption=lambda name: opt_in))
    expected = pytest.exit.Exception if opt_in else pytest.skip.Exception
    with pytest.raises(expected):
        db.migrated_database.__wrapped__(request)
    reset.assert_not_called()
    upgrade.assert_not_called()
    if not opt_in:
        settings.assert_not_called()


def test_explicit_opt_in_runs_reset_and_migrations_for_separate_database(monkeypatch):
    monkeypatch.setattr(db, "TEST_DATABASE_URL", "postgresql://u:p@ep-test.region.neon.tech/db")
    monkeypatch.setattr(
        db,
        "get_database_settings",
        lambda: SimpleNamespace(database_url="postgresql://u:p@ep-app.region.neon.tech/db"),
    )
    reset = AsyncMock()
    upgrade = Mock()
    monkeypatch.setattr(db, "_reset_schema", reset)
    monkeypatch.setattr(db.command, "upgrade", upgrade)
    request = SimpleNamespace(config=SimpleNamespace(getoption=lambda name: True))
    assert db.migrated_database.__wrapped__(request) == db.TEST_DATABASE_URL
    reset.assert_awaited_once()
    upgrade.assert_called_once()

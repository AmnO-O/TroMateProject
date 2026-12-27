"""Unit tests of the transaction boundary and the database engine lifecycle."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.config import DatabaseSettings
from app.db import session as db_session
from app.db.unit_of_work import UnitOfWork
from app.repositories import ExpenseRepository, LedgerRepository, RoomRepository

URL = "postgresql://user:secret@db.invalid/app"


# --- UnitOfWork -------------------------------------------------------------


async def test_unit_of_work_shares_one_session_and_closes_it() -> None:
    session = AsyncMock()
    uow = UnitOfWork(lambda: session)
    async with uow:
        for repository, kind in (
            (uow.rooms, RoomRepository),
            (uow.expenses, ExpenseRepository),
            (uow.ledger, LedgerRepository),
        ):
            assert isinstance(repository, kind) and repository._session is session
        await uow.flush()
        await uow.commit()
    session.flush.assert_awaited_once()
    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()
    session.close.assert_awaited_once()


async def test_error_rolls_back_and_reaches_the_caller() -> None:
    session = AsyncMock()
    with pytest.raises(RuntimeError, match="boom"):
        async with UnitOfWork(lambda: session):
            raise RuntimeError("boom")
    session.rollback.assert_awaited_once()
    session.commit.assert_not_awaited()
    session.close.assert_awaited_once()


async def test_session_is_closed_even_if_the_rollback_fails() -> None:
    session = AsyncMock()
    session.rollback.side_effect = ConnectionError
    with pytest.raises(ConnectionError):
        async with UnitOfWork(lambda: session):
            raise RuntimeError("boom")
    session.close.assert_awaited_once()


async def test_explicit_rollback() -> None:
    session = AsyncMock()
    async with UnitOfWork(lambda: session) as uow:
        await uow.rollback()
    session.rollback.assert_awaited_once()


async def test_unit_of_work_cannot_be_nested_or_used_outside_its_block() -> None:
    uow = UnitOfWork(lambda: AsyncMock())
    with pytest.raises(RuntimeError, match="outside"):
        await uow.commit()
    async with uow:
        with pytest.raises(RuntimeError, match="already active"):
            await uow.__aenter__()


# --- engine lifecycle -------------------------------------------------------


@pytest.fixture
def database_url(monkeypatch) -> None:
    monkeypatch.setattr(
        db_session, "get_database_settings", lambda: DatabaseSettings(database_url=URL)
    )


async def test_engine_and_factory_are_created_once_and_disposed(database_url) -> None:
    engine, factory = db_session.get_engine(), db_session.get_session_factory()
    assert db_session.get_engine() is engine
    assert db_session.get_session_factory() is factory
    assert engine.url.drivername == "postgresql+asyncpg"
    await db_session.dispose_engine()
    assert db_session.get_engine() is not engine
    await db_session.dispose_engine()
    await db_session.dispose_engine()  # closing twice is safe


async def test_warmup_is_skipped_without_a_database(monkeypatch) -> None:
    get_engine = MagicMock()
    monkeypatch.setattr(db_session, "get_engine", get_engine)
    await db_session.warmup_engine()
    get_engine.assert_not_called()


async def test_warmup_pings_the_database_and_gives_up_after_the_timeout(
    database_url, monkeypatch
) -> None:
    connection = AsyncMock()
    engine = MagicMock()
    engine.connect.return_value.__aenter__.return_value = connection
    monkeypatch.setattr(db_session, "get_engine", lambda: engine)
    await db_session.warmup_engine()
    assert str(connection.execute.await_args.args[0]) == "SELECT 1"

    async def never_answers(_statement: object) -> None:
        await asyncio.sleep(60)

    connection.execute.side_effect = never_answers
    with pytest.raises(TimeoutError):
        await db_session.warmup_engine(timeout_s=0.01)

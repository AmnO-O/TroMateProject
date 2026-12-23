from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app

pytest.importorskip("aiogram")

from app.bots.aiogram_bot import AiogramEngine  # noqa: E402


def _message_payload(update_id: int, chat_id: int, chat_type: str, text: str = "/start") -> dict:
    chat: dict[str, object] = {"id": chat_id, "type": chat_type}
    if chat_type in {"group", "supergroup"}:
        chat["title"] = "Room 101"
    return {
        "update_id": update_id,
        "message": {
            "message_id": 10,
            "date": 1700000000,
            "chat": chat,
            "from": {"id": 42, "is_bot": False, "first_name": "Nam", "username": "nam"},
            "text": text,
        },
    }


def _callback_payload(
    update_id: int,
    *,
    chat_id: int | None = None,
    chat_type: str | None = None,
) -> dict:
    callback_query: dict[str, object] = {
        "id": "cb-1",
        "from": {"id": 42, "is_bot": False, "first_name": "Nam", "username": "nam"},
        "chat_instance": "inst-1",
        "data": "balance:refresh",
    }
    if chat_id is not None and chat_type is not None:
        chat: dict[str, object] = {"id": chat_id, "type": chat_type}
        if chat_type in {"group", "supergroup"}:
            chat["title"] = "Room 101"
        callback_query["message"] = {
            "message_id": 20,
            "date": 1700000000,
            "chat": chat,
            "text": "Balances",
        }
    return {"update_id": update_id, "callback_query": callback_query}


@pytest.fixture
async def aiogram_engine(settings: Settings):
    engine = AiogramEngine(settings)
    engine.username = "tromate_bot"
    engine.resolve_room = AsyncMock()
    engine.dp.feed_update = AsyncMock()
    try:
        yield engine
    finally:
        await engine._tasks.shutdown()
        await engine._http_client.aclose()
        await engine.bot.session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("chat_type", ["group", "supergroup"])
async def test_group_message_resolves_room_and_dispatches(
    aiogram_engine: AiogramEngine,
    chat_type: str,
) -> None:
    calls: list[tuple[str, int]] = []

    async def fake_resolve_room(chat_id: int) -> None:
        calls.append(("resolve_room", chat_id))

    async def fake_feed_update(bot, update) -> None:
        assert bot is aiogram_engine.bot
        calls.append(("feed_update", update.update_id))

    aiogram_engine.resolve_room = AsyncMock(side_effect=fake_resolve_room)
    aiogram_engine.dp.feed_update = AsyncMock(side_effect=fake_feed_update)

    await aiogram_engine.handle_update(_message_payload(101, -100123, chat_type))
    await aiogram_engine._tasks.shutdown()

    assert calls == [("resolve_room", -100123), ("feed_update", 101)]


@pytest.mark.asyncio
async def test_private_message_dispatches_without_room_resolution(
    aiogram_engine: AiogramEngine,
) -> None:
    await aiogram_engine.handle_update(_message_payload(102, 42, "private"))
    await aiogram_engine._tasks.shutdown()

    aiogram_engine.resolve_room.assert_not_awaited()
    aiogram_engine.dp.feed_update.assert_awaited_once()
    bot_arg, update_arg = aiogram_engine.dp.feed_update.await_args.args
    assert bot_arg is aiogram_engine.bot
    assert update_arg.update_id == 102
    assert update_arg.message.chat.id == 42


@pytest.mark.asyncio
@pytest.mark.parametrize("chat_type", ["group", "supergroup"])
async def test_group_callback_query_resolves_callback_message_chat_and_dispatches(
    aiogram_engine: AiogramEngine,
    chat_type: str,
) -> None:
    calls: list[tuple[str, int]] = []

    async def fake_resolve_room(chat_id: int) -> None:
        calls.append(("resolve_room", chat_id))

    async def fake_feed_update(bot, update) -> None:
        assert bot is aiogram_engine.bot
        assert update.callback_query.message.chat.id == -100456
        calls.append(("feed_update", update.update_id))

    aiogram_engine.resolve_room = AsyncMock(side_effect=fake_resolve_room)
    aiogram_engine.dp.feed_update = AsyncMock(side_effect=fake_feed_update)

    await aiogram_engine.handle_update(
        _callback_payload(201, chat_id=-100456, chat_type=chat_type)
    )
    await aiogram_engine._tasks.shutdown()

    assert calls == [("resolve_room", -100456), ("feed_update", 201)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("update_id", "chat_id", "chat_type"),
    [
        (202, 42, "private"),
        (203, None, None),
    ],
)
async def test_non_group_or_messageless_callback_query_dispatches_without_room_resolution(
    aiogram_engine: AiogramEngine,
    update_id: int,
    chat_id: int | None,
    chat_type: str | None,
) -> None:
    await aiogram_engine.handle_update(
        _callback_payload(update_id, chat_id=chat_id, chat_type=chat_type)
    )
    await aiogram_engine._tasks.shutdown()

    aiogram_engine.resolve_room.assert_not_awaited()
    aiogram_engine.dp.feed_update.assert_awaited_once()
    bot_arg, update_arg = aiogram_engine.dp.feed_update.await_args.args
    assert bot_arg is aiogram_engine.bot
    assert update_arg.update_id == update_id


@pytest.mark.asyncio
async def test_webhook_handoff_to_aiogram_engine_group_message(
    settings: Settings,
    aiogram_engine: AiogramEngine,
    webhook_headers: dict[str, str],
) -> None:
    app = create_app(settings=settings, engine=aiogram_engine)
    aiogram_engine.startup = AsyncMock()
    aiogram_engine.shutdown = AsyncMock()

    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.post(
                "/webhook/telegram",
                json=_message_payload(301, -100789, "supergroup"),
                headers=webhook_headers,
            )

    await aiogram_engine._tasks.shutdown()

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    aiogram_engine.resolve_room.assert_awaited_once_with(-100789)
    aiogram_engine.dp.feed_update.assert_awaited_once()
    _, update_arg = aiogram_engine.dp.feed_update.await_args.args
    assert update_arg.update_id == 301

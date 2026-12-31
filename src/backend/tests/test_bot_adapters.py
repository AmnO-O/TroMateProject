"""Unit tests of the bot engines with a mocked Telegram Bot API."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

pytest.importorskip("aiogram")
pytest.importorskip("telebot")
telegram = pytest.importorskip("telegram")

from aiogram.exceptions import (  # noqa: E402
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
)
from aiogram.methods import SendMessage  # noqa: E402

from app.bots.aiogram_bot import AiogramEngine  # noqa: E402
from app.bots.base import TaskTracker  # noqa: E402
from app.bots.common import BALANCE_PRIVATE_CHAT_TEXT, help_text  # noqa: E402
from app.bots.factory import create_engine  # noqa: E402
from app.bots.ptb_bot import PTBEngine  # noqa: E402
from app.bots.telebot_bot import TelebotEngine  # noqa: E402
from app.db.enums import ExpenseStatus, SplitType  # noqa: E402
from app.services.balance_service import RoomBalances  # noqa: E402
from app.services.expense_service import ExpenseReview, ReviewedSplit  # noqa: E402

GROUP, PRIVATE = -1001, 42


@pytest.fixture
def balances() -> AsyncMock:
    service = AsyncMock()
    service.get_room_balances.return_value = RoomBalances(
        room_id=uuid.uuid4(),
        room_name="P302",
        telegram_chat_id=GROUP,
        balances=(),
        transfers=(),
        viewer_member_id=None,
        generated_at=datetime(2026, 12, 20, tzinfo=UTC),
    )
    return service


# --- factory and background tasks -------------------------------------------


@pytest.mark.parametrize(
    ("library", "engine"),
    [("ptb", PTBEngine), ("aiogram", AiogramEngine), ("telebot", TelebotEngine)],
)
async def test_factory_creates_the_configured_engine(settings, library, engine) -> None:
    created = create_engine(settings.model_copy(update={"bot_library": library}))
    assert type(created) is engine and created.name == library


def test_factory_refuses_an_unknown_library(settings) -> None:
    with pytest.raises(ValueError, match="Unsupported BOT_LIBRARY: other"):
        create_engine(settings.model_copy(update={"bot_library": "other"}))


async def test_background_tasks_are_logged_and_drained(caplog) -> None:
    tracker = TaskTracker("tests.tracker")
    await tracker.shutdown()  # nothing was started

    async def fail() -> None:
        raise RuntimeError("boom")

    with caplog.at_level(logging.ERROR, logger="tests.tracker"):
        tracker.spawn(fail())
        await tracker.shutdown()
    assert "Background bot task failed: boom" in caplog.text

    stuck = tracker.spawn(asyncio.sleep(60))
    await tracker.shutdown(grace_seconds=0)
    assert stuck.cancelled()


# --- startup, shared by the engines -----------------------------------------


def ptb_api(engine: PTBEngine) -> MagicMock:
    bot = AsyncMock(username="tromate_bot")
    engine.application = MagicMock(
        bot=bot,
        initialize=AsyncMock(),
        start=AsyncMock(),
        stop=AsyncMock(),
        shutdown=AsyncMock(),
        update_queue=AsyncMock(),
    )
    return bot


def client_api(engine: TelebotEngine | AiogramEngine) -> AsyncMock:
    engine.bot = AsyncMock()
    engine.bot.get_me.return_value = SimpleNamespace(username="tromate_bot")
    return engine.bot


ENGINES = [(PTBEngine, ptb_api), (TelebotEngine, client_api), (AiogramEngine, client_api)]


def make_engine(kind, settings, balances):
    services = {"expense_service": AsyncMock()} if kind is AiogramEngine else {}
    engine = kind(settings, balance_service=balances, **services)
    if kind is AiogramEngine:
        engine.expense_service.deliver_next.return_value = False
    return engine


@pytest.mark.parametrize(("kind", "mock_api"), ENGINES, ids=["ptb", "telebot", "aiogram"])
@pytest.mark.parametrize("auto_set_webhook", [True, False])
async def test_startup_registers_commands_and_optionally_the_webhook(
    settings, balances, kind, mock_api, auto_set_webhook
) -> None:
    settings = settings.model_copy(update={"auto_set_webhook": auto_set_webhook})
    engine = make_engine(kind, settings, balances)
    bot = mock_api(engine)
    await engine.startup()
    assert engine.username == "tromate_bot"
    assert bot.set_my_commands.await_count >= 1
    bot.set_chat_menu_button.assert_awaited_once()
    if auto_set_webhook:
        sent = bot.set_webhook.await_args.kwargs
        assert sent["url"] == settings.webhook_url
        assert sent["secret_token"] == settings.telegram_webhook_secret
    else:
        bot.set_webhook.assert_not_awaited()
    await engine.shutdown()


@pytest.mark.parametrize(("kind", "mock_api"), ENGINES, ids=["ptb", "telebot", "aiogram"])
async def test_startup_continues_when_telegram_refuses_the_setup(
    settings, balances, kind, mock_api, caplog
) -> None:
    engine = make_engine(kind, settings.model_copy(update={"auto_set_webhook": True}), balances)
    bot = mock_api(engine)
    for method in (bot.set_my_commands, bot.set_chat_menu_button, bot.set_webhook):
        method.side_effect = RuntimeError("refused")
    await engine.startup()
    assert engine.username == "tromate_bot"
    for step in ("set commands", "set the menu button", "configure the webhook"):
        assert f"failed to {step}" in caplog.text
    await engine.shutdown()


# --- python-telegram-bot ----------------------------------------------------


def ptb_update(chat_type: str) -> SimpleNamespace:
    chat = SimpleNamespace(id=PRIVATE if chat_type == "private" else GROUP, type=chat_type)
    message = SimpleNamespace(chat=chat, reply_text=AsyncMock())
    return SimpleNamespace(effective_message=message, effective_chat=chat, callback_query=None)


async def test_ptb_commands_reply_by_chat_type(settings, balances) -> None:
    engine = PTBEngine(settings, balance_service=balances)
    engine.username = "tromate_bot"
    group, private = ptb_update("supergroup"), ptb_update("private")
    await engine._on_balance(group, None)
    assert "P302" in group.effective_message.reply_text.await_args.args[0]
    await engine._on_balance(private, None)
    assert private.effective_message.reply_text.await_args.args[0] == BALANCE_PRIVATE_CHAT_TEXT
    await engine._on_app(group, None)
    call = group.effective_message.reply_text.await_args
    assert call.kwargs["reply_markup"].inline_keyboard[0][0].url.startswith("https://t.me/")
    await engine._on_app(private, None)
    call = private.effective_message.reply_text.await_args
    assert call.kwargs["reply_markup"].inline_keyboard[0][0].web_app.url == settings.miniapp_url
    await engine._on_help(private, None)
    assert private.effective_message.reply_text.await_args.args[0] == help_text("ptb")
    with patch("app.bots.ptb_bot.asyncio.sleep", AsyncMock()):
        await engine._on_slow(private, None)
    assert "Slow handler" in private.effective_message.reply_text.await_args.args[0]


async def test_ptb_ignores_updates_without_a_message(settings, balances) -> None:
    engine = PTBEngine(settings, balance_service=balances)
    empty = SimpleNamespace(effective_message=None, effective_chat=None, callback_query=None)
    for handler in (engine._on_start, engine._on_balance, engine._on_app, engine._on_help):
        await handler(empty, None)
    await engine._on_callback(empty, None)
    balances.get_room_balances.assert_not_awaited()


async def test_ptb_refresh_button_updates_the_message(settings, balances) -> None:
    engine = PTBEngine(settings, balance_service=balances)
    query = AsyncMock(message=ptb_update("group").effective_message)
    await engine._on_callback(SimpleNamespace(callback_query=query), None)
    assert "P302" in query.edit_message_text.await_args.args[0]
    query.answer.assert_awaited_once()
    query = AsyncMock(message=None)  # the message is too old to edit
    await engine._on_callback(SimpleNamespace(callback_query=query), None)
    query.edit_message_text.assert_not_awaited()
    query.answer.assert_awaited_once()


async def test_ptb_queues_updates_and_logs_handler_errors(settings, balances, caplog) -> None:
    engine = PTBEngine(settings, balance_service=balances)
    ptb_api(engine)
    await engine.handle_update({"update_id": 5})
    assert engine.application.update_queue.put.await_args.args[0].update_id == 5
    with patch.object(telegram.Update, "de_json", return_value=None):
        await engine.handle_update({})
    assert engine.application.update_queue.put.await_count == 1
    await engine._on_error(None, SimpleNamespace(error=RuntimeError("boom")))
    assert "PTB handler error: boom" in caplog.text


# --- pyTelegramBotAPI -------------------------------------------------------


def telebot_message(text: str, chat_type: str) -> dict:
    chat_id = PRIVATE if chat_type == "private" else GROUP
    return {
        "message_id": 10,
        "date": 1700000000,
        "chat": {"id": chat_id, "type": chat_type, "title": "P302"},
        "from": {"id": PRIVATE, "is_bot": False, "first_name": "Hao"},
        "text": text,
        "entities": [{"type": "bot_command", "offset": 0, "length": len(text)}],
    }


@pytest.mark.parametrize(
    ("command", "chat_type", "expected"),
    [
        ("/start", "supergroup", "TroMate đã sẵn sàng"),
        ("/balance", "supergroup", "P302"),
        ("/balance", "private", BALANCE_PRIVATE_CHAT_TEXT),
        ("/app", "supergroup", "https://t.me/tromate_bot"),
        ("/app", "private", "Open the TroMate Mini App"),
        ("/help", "private", "Danh sách lệnh"),
        ("/slow", "private", "Slow handler"),
    ],
)
async def test_telebot_commands(settings, balances, command, chat_type, expected) -> None:
    engine = TelebotEngine(settings, balance_service=balances)
    engine.username = "tromate_bot"
    reply = AsyncMock()
    with (
        patch.object(engine.bot, "reply_to", reply),
        patch("app.bots.telebot_bot.asyncio.sleep", AsyncMock()),
    ):
        await engine.handle_update({"update_id": 1, "message": telebot_message(command, chat_type)})
        await engine._tasks.shutdown()
    assert expected in reply.await_args.args[1]


async def test_telebot_refresh_button_updates_the_message(settings, balances) -> None:
    engine = TelebotEngine(settings, balance_service=balances)
    edit, answer = AsyncMock(), AsyncMock()
    call = {
        "id": "7",
        "from": {"id": PRIVATE, "is_bot": False, "first_name": "Hao"},
        "chat_instance": "1",
        "data": "balance:refresh",
        "message": telebot_message("old", "supergroup"),
    }
    with (
        patch.object(engine.bot, "edit_message_text", edit),
        patch.object(engine.bot, "answer_callback_query", answer),
    ):
        await engine.handle_update({"update_id": 2, "callback_query": call})
        await engine._tasks.shutdown()
        assert "P302" in edit.await_args.args[0]
        assert edit.await_args.kwargs["message_id"] == 10
        await engine._on_callback(SimpleNamespace(id="8", message=None))
    assert (edit.await_count, answer.await_count) == (1, 2)


async def test_telebot_survives_bad_updates_and_a_closed_session(settings, balances) -> None:
    engine = TelebotEngine(settings, balance_service=balances)
    with patch("app.bots.telebot_bot.types.Update.de_json", return_value=None):
        await engine.handle_update({})
    with patch.object(engine.bot, "close_session", AsyncMock(side_effect=RuntimeError)):
        await engine.shutdown()


# --- aiogram: delivery of queued cards and notices --------------------------


def bad_request(text: str) -> TelegramBadRequest:
    return TelegramBadRequest(method=SendMessage(chat_id=1, text="x"), message=text)


def make_review(**values) -> ExpenseReview:
    payer, other, category = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    defaults = dict(
        content_revision=1,
        expense_id=uuid.uuid4(),
        version=1,
        description="Đi <chợ>",
        total_amount=100_000,
        payer_name="Hao",
        category_name="Groceries",
        status=ExpenseStatus.PENDING,
        splits=(ReviewedSplit("Hao", 50_000, None, 1), ReviewedSplit("Lan", 50_000, None, 2)),
        review_deadline=None,
        agreed_count=1,
        voter_count=2,
        category_id=category,
        payer_id=payer,
        shares={payer: 50_000, other: 50_000},
        ratios={},
        mentions=((1, "Hao"), (2, "Lan")),
        members={payer: "Hao", other: "Lan"},
        categories={category: "Groceries"},
        can_edit=True,
        can_cancel=True,
        last_change="",
        can_add_reason=False,
        can_vote=False,
        split_type=SplitType.EQUAL,
        balances=(),
        rejection=None,
        payer_decision=None,
    )
    return ExpenseReview(**defaults | values)


@pytest.fixture
def engine(settings, balances) -> AiogramEngine:
    engine = make_engine(AiogramEngine, settings, balances)
    client_api(engine).send_message.return_value = SimpleNamespace(message_id=88)
    engine.username = "tromate_bot"
    return engine


def job(kind: str, recipient: int | None = None, body: str = "") -> SimpleNamespace:
    return SimpleNamespace(kind=kind, recipient=recipient, body=body)


async def test_first_card_is_sent_and_remembered(engine) -> None:
    expense = SimpleNamespace(card_message_id=None, card_revision=1)
    assert await engine._deliver(job("card"), expense, make_review(), GROUP, 1) is None
    chat_id, text = engine.bot.send_message.await_args.args
    assert chat_id == GROUP and "Đi &lt;chợ&gt;" in text
    assert (expense.card_message_id, expense.card_revision) == (88, 1)


async def test_same_revision_edits_the_card_in_place(engine) -> None:
    expense = SimpleNamespace(card_message_id=5, card_revision=1)
    review = make_review(status=ExpenseStatus.CONFIRMED)
    assert await engine._deliver(job("card"), expense, review, GROUP, 1) is None
    assert engine.bot.edit_message_text.await_args.kwargs["message_id"] == 5
    assert engine.bot.edit_message_text.await_args.kwargs["reply_markup"] is None
    engine.bot.edit_message_text.side_effect = bad_request("message is not modified")
    await engine._deliver(job("card"), expense, review, GROUP, 1)
    engine.bot.send_message.assert_not_awaited()


async def test_deleted_card_is_sent_again_and_other_errors_are_retried(engine) -> None:
    expense = SimpleNamespace(card_message_id=5, card_revision=1)
    engine.bot.edit_message_text.side_effect = bad_request("chat is closed")
    with pytest.raises(TelegramBadRequest):
        await engine._deliver(job("card"), expense, make_review(), GROUP, 1)
    engine.bot.edit_message_text.side_effect = bad_request("message to edit not found")
    assert await engine._deliver(job("card"), expense, make_review(), GROUP, 1) is None
    assert expense.card_message_id == 88


async def test_new_revision_replaces_the_card_and_tags_everyone(engine) -> None:
    expense = SimpleNamespace(card_message_id=5, card_revision=1)
    review = make_review(
        content_revision=2,
        last_change="Phiên bản 2: tổng tiền",
        status=ExpenseStatus.DISPUTED,
        rejection="x" * 1201,
    )
    assert await engine._deliver(job("card"), expense, review, GROUP, 1) == 5
    text = engine.bot.send_message.await_args.args[1]
    assert 'href="tg://user?id=2">Lan</a>' in text
    assert "<b>Phiên bản 2: tổng tiền</b>" in text
    assert "x" * 1200 + "…" in text
    assert expense.card_revision == 2


async def test_old_card_is_marked_as_retired(engine) -> None:
    review = make_review(last_change="Phiên bản 2")
    await engine._deliver(job("retire", 5), None, review, GROUP, 1)
    assert "Phiên bản cũ" in engine.bot.edit_message_text.await_args.args[0]
    engine.bot.edit_message_text.side_effect = bad_request("message to edit not found")
    await engine._deliver(job("retire", 5), None, review, GROUP, 1)
    engine.bot.edit_message_text.side_effect = bad_request("chat is closed")
    with pytest.raises(TelegramBadRequest):
        await engine._deliver(job("retire", 5), None, review, GROUP, 1)


async def test_private_notice_falls_back_to_the_group(engine) -> None:
    review = make_review()
    await engine._deliver(job("notice", 2, "a < b"), None, review, GROUP, 1)
    engine.bot.send_message.assert_awaited_once_with(2, "a &lt; b")
    await engine._deliver(job("reminder"), None, review, GROUP, 1)
    assert engine.bot.send_message.await_args.args[0] == 1  # reminders go to the creator

    blocked = TelegramForbiddenError(method=SendMessage(chat_id=1, text="x"), message="blocked")
    for error in (blocked, bad_request("chat not found")):
        engine.bot.send_message.side_effect = [error, None]
        await engine._deliver(job("notice", 2, "hi"), None, review, GROUP, 1)
        chat_id, text = engine.bot.send_message.await_args.args
        assert chat_id == GROUP and "tg://user?id=2" in text
    engine.bot.send_message.side_effect = bad_request("message is too long")
    with pytest.raises(TelegramBadRequest):
        await engine._deliver(job("notice", 2, "hi"), None, review, GROUP, 1)


async def test_delivery_worker_survives_errors_and_wakes_up(engine, caplog) -> None:
    calls = asyncio.Queue()
    outcomes = [TelegramNetworkError(method=None, message="down"), True, False]

    async def deliver_next(_deliver):
        calls.put_nowait(None)
        outcome = outcomes.pop(0) if outcomes else False
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    engine.expense_service.deliver_next = deliver_next
    worker = asyncio.create_task(engine._delivery_loop())
    await asyncio.wait_for(calls.get(), 1)
    engine.expense_service.resolve_room.return_value = [("expense", 1)]
    await asyncio.sleep(0)
    await engine.resolve_room(GROUP)  # a confirmed expense wakes the worker
    for _ in range(2):
        await asyncio.wait_for(calls.get(), 1)
    worker.cancel()
    assert "Expense delivery worker will retry" in caplog.text


async def test_initial_members_are_counted_without_the_bot(engine) -> None:
    def person(user_id, name, is_bot=False):
        return SimpleNamespace(id=user_id, full_name=name, is_bot=is_bot)

    event = SimpleNamespace(chat=SimpleNamespace(id=GROUP), from_user=person(1, "Hao"))
    engine._room_settings_service = SimpleNamespace()
    engine.bot.get_chat_administrators.return_value = [
        SimpleNamespace(user=person(1, "Hao")),
        SimpleNamespace(user=person(2, "Lan")),
        SimpleNamespace(user=person(9, "TroMate", is_bot=True)),
    ]
    engine.bot.get_chat_member_count.return_value = 5
    assert await engine._collect_initial_member_summary(event) == (4, {1: "Hao", 2: "Lan"})
    engine.bot.get_chat_member_count.side_effect = RuntimeError("refused")
    engine.bot.get_chat_administrators.side_effect = RuntimeError("refused")
    assert await engine._collect_initial_member_summary(event) == (1, {1: "Hao"})

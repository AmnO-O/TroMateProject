from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage
from aiogram.types import Message, Update

from app.bots.aiogram_bot import AiogramEngine
from app.bots.interface import CALLBACK_PREFIX_ROOM_JOIN
from app.bots.telegram_notifier import TelegramSchedulerNotifier
from app.core.config import Settings
from app.db.enums import (
    MemberRole,
    MemberStatus,
    PlanType,
    WindowVoteStatus,
)
from app.main import create_app
from app.services.balance_service import SuggestedTransfer
from app.services.errors import ServiceError
from app.services.room_settings_service import (
    LeaveRoomResult,
    RoomSettingsOverview,
    WindowVoteSummary,
)
from app.services.settlement_service import (
    PendingPaymentSummary,
    SettlementPlan,
    SettlementSuggestedTransfer,
)


def _test_settings() -> Settings:
    return Settings(
        app_env="test",
        public_base_url="http://testserver",
        auto_set_webhook=False,
        bot_library="aiogram",
        telegram_bot_token="123456:TEST_TOKEN",
        telegram_webhook_secret="test-secret-0123456789abcdef",
    )


def test_create_app_mounts_all_wave2_routes_and_state() -> None:
    app = create_app(settings=_test_settings())
    paths = set(app.openapi()["paths"].keys())
    for route in app.routes:
        if getattr(route, "path", None):
            paths.add(route.path)
        orig = getattr(route, "original_router", None)
        if orig is not None:
            for sub in getattr(orig, "routes", ()):
                if getattr(sub, "path", None):
                    paths.add(sub.path)

    for expected in (
        "/health",
        "/webhook/telegram",
        "/api/miniapp/banks",
        "/api/miniapp/settlement-plan",
        "/api/miniapp/rooms",
        "/api/miniapp/ledger",
        "/api/operator/login",
    ):
        assert expected in paths, f"Missing route: {expected}"

    for attr in (
        "image_store",
        "image_ocr",
        "vietqr_adapter",
        "settlement_service",
        "room_settings_service",
        "bill_and_draft_service",
        "operator_service",
        "scheduler_service",
    ):
        assert getattr(app.state, attr, None) is not None, f"Missing app.state.{attr}"


@pytest.mark.asyncio
async def test_onboarding_welcome_card_room_join_and_member_leave() -> None:
    settings = _test_settings()
    room_service = SimpleNamespace(register_member=AsyncMock())
    room_settings_service = SimpleNamespace(
        handle_telegram_member_left=AsyncMock(
            return_value=LeaveRoomResult(
                room_id=uuid.uuid4(),
                member_id=uuid.uuid4(),
                status=MemberStatus.LEFT_PENDING_SETTLEMENT,
                left_at=datetime.now(UTC),
                new_rep_member_id=uuid.uuid4(),
            )
        )
    )
    engine = AiogramEngine(
        settings,
        room_service=room_service,
        room_settings_service=room_settings_service,
    )
    engine.username = "tromate_bot"
    sent_messages: list[tuple[int, str, object]] = []

    async def fake_send_message(chat_id, text, **kwargs):
        sent_messages.append((chat_id, text, kwargs.get("reply_markup")))
        return SimpleNamespace(message_id=99)

    # 1. my_chat_member: bot added to group
    my_chat_update = Update.model_validate(
        {
            "update_id": 100,
            "my_chat_member": {
                "chat": {"id": -100777, "type": "supergroup", "title": "Phòng 301"},
                "from": {"id": 1001, "is_bot": False, "first_name": "Minh", "username": "minh"},
                "date": 1700000000,
                "old_chat_member": {
                    "user": {"id": 999, "is_bot": True, "first_name": "TroMate"},
                    "status": "left",
                },
                "new_chat_member": {
                    "user": {"id": 999, "is_bot": True, "first_name": "TroMate"},
                    "status": "member",
                },
            },
        },
        context={"bot": engine.bot},
    )

    with patch.object(engine.bot, "send_message", side_effect=fake_send_message):
        await engine.dp.feed_update(engine.bot, my_chat_update)

        assert room_service.register_member.await_count == 1
        assert len(sent_messages) == 1
        chat_id, text, markup = sent_messages[0]
        assert chat_id == -100777
        assert "Phòng 301" in text
        callbacks = [btn.callback_data for row in markup.inline_keyboard for btn in row]
        assert CALLBACK_PREFIX_ROOM_JOIN in callbacks

        # 2. room:join callback
        join_update = Update.model_validate(
            {
                "update_id": 101,
                "callback_query": {
                    "id": "cb-join-1",
                    "from": {"id": 1002, "is_bot": False, "first_name": "Lan", "username": "lan"},
                    "chat_instance": "ci-1",
                    "data": CALLBACK_PREFIX_ROOM_JOIN,
                    "message": {
                        "message_id": 99,
                        "date": 1700000001,
                        "chat": {"id": -100777, "type": "supergroup", "title": "Phòng 301"},
                        "text": "welcome",
                    },
                },
            },
            context={"bot": engine.bot},
        )
        answer_cb = AsyncMock()
        with patch("aiogram.types.CallbackQuery.answer", new=answer_cb):
            await engine.dp.feed_update(engine.bot, join_update)

        assert room_service.register_member.await_count == 2
        answer_cb.assert_awaited_once()

        # 3. left_chat_member BR12 handling
        leave_update = Update.model_validate(
            {
                "update_id": 102,
                "message": {
                    "message_id": 100,
                    "date": 1700000002,
                    "chat": {"id": -100777, "type": "supergroup", "title": "Phòng 301"},
                    "from": {"id": 1001, "is_bot": False, "first_name": "Minh"},
                    "left_chat_member": {"id": 1001, "is_bot": False, "first_name": "Minh"},
                },
            },
            context={"bot": engine.bot},
        )
        await engine.dp.feed_update(engine.bot, leave_update)

        room_settings_service.handle_telegram_member_left.assert_awaited_once_with(-100777, 1001)
        assert len(sent_messages) == 2
        assert "Chờ tất toán" in sent_messages[1][1]
        assert "Trưởng phòng" in sent_messages[1][1]

    await engine.bot.session.close()


@pytest.mark.asyncio
async def test_welcome_member_list_threshold_and_new_member_greeting_dedup() -> None:
    settings = _test_settings()
    room_service = SimpleNamespace(register_member=AsyncMock())
    room_settings_service = SimpleNamespace(
        get_room_settings=AsyncMock(
            return_value=SimpleNamespace(
                members=(
                    SimpleNamespace(
                        telegram_user_id=1001, display_name="Minh", status=MemberStatus.ACTIVE
                    ),
                    SimpleNamespace(
                        telegram_user_id=1002, display_name="Lan", status=MemberStatus.ACTIVE
                    ),
                )
            )
        )
    )
    engine = AiogramEngine(
        settings,
        room_service=room_service,
        room_settings_service=room_settings_service,
    )
    engine.username = "tromate_bot"
    sent_messages: list[str] = []

    async def fake_send_message(_chat_id, text, **_kwargs):
        sent_messages.append(text)
        return SimpleNamespace(message_id=101)

    my_chat_update = Update.model_validate(
        {
            "update_id": 200,
            "my_chat_member": {
                "chat": {"id": -100888, "type": "supergroup", "title": "Phòng 302"},
                "from": {"id": 1001, "is_bot": False, "first_name": "Minh"},
                "date": 1700000100,
                "old_chat_member": {
                    "user": {"id": 999, "is_bot": True, "first_name": "TroMate"},
                    "status": "left",
                },
                "new_chat_member": {
                    "user": {"id": 999, "is_bot": True, "first_name": "TroMate"},
                    "status": "member",
                },
            },
        },
        context={"bot": engine.bot},
    )

    with (
        patch.object(engine.bot, "send_message", side_effect=fake_send_message),
        patch.object(engine.bot, "get_chat_administrators", AsyncMock(return_value=[])),
        patch.object(engine.bot, "get_chat_member_count", AsyncMock(side_effect=[3, 12])),
    ):
        await engine.dp.feed_update(engine.bot, my_chat_update)
        assert "Minh" in sent_messages[0] and "Lan" in sent_messages[0]

        await engine.dp.feed_update(engine.bot, my_chat_update)
        assert "11 thành viên" in sent_messages[1]
        assert "Lan" not in sent_messages[1]

        new_member_msg = Update.model_validate(
            {
                "update_id": 201,
                "message": {
                    "message_id": 102,
                    "date": 1700000101,
                    "chat": {"id": -100888, "type": "supergroup", "title": "Phòng 302"},
                    "from": {"id": 1001, "is_bot": False, "first_name": "Minh"},
                    "new_chat_members": [
                        {"id": 1003, "is_bot": False, "first_name": "An"}
                    ],
                },
            },
            context={"bot": engine.bot},
        )
        chat_member_join = Update.model_validate(
            {
                "update_id": 202,
                "chat_member": {
                    "chat": {"id": -100888, "type": "supergroup", "title": "Phòng 302"},
                    "from": {"id": 1001, "is_bot": False, "first_name": "Minh"},
                    "date": 1700000101,
                    "old_chat_member": {
                        "user": {"id": 1003, "is_bot": False, "first_name": "An"},
                        "status": "left",
                    },
                    "new_chat_member": {
                        "user": {"id": 1003, "is_bot": False, "first_name": "An"},
                        "status": "member",
                    },
                },
            },
            context={"bot": engine.bot},
        )
        await engine.dp.feed_update(engine.bot, new_member_msg)
        await engine.dp.feed_update(engine.bot, chat_member_join)
        assert len(sent_messages) == 3
        assert "Xin chào" in sent_messages[2]
        assert "An" in sent_messages[2]
        assert "vừa tham gia" in sent_messages[2]

    await engine.bot.session.close()


@pytest.mark.asyncio
async def test_new_photo_receipt_success_unreadable_and_quota_exhausted() -> None:
    settings = _test_settings()
    room_service = SimpleNamespace(register_member=AsyncMock())
    draft_id = uuid.uuid4()
    bill_service = SimpleNamespace(
        scan_receipt=AsyncMock(),
        create_expense_or_draft=AsyncMock(
            return_value=SimpleNamespace(
                expense_id=draft_id,
                description="Siêu thị Co.opmart",
                total_amount=240000,
                category_name="Groceries",
                splits=(
                    SimpleNamespace(display_name="Minh", share_amount=120000),
                    SimpleNamespace(display_name="Lan", share_amount=120000),
                ),
            )
        ),
    )
    engine = AiogramEngine(
        settings,
        room_service=room_service,
        bill_service=bill_service,
    )
    engine.username = "tromate_bot"
    replies: list[tuple[str, object]] = []

    async def fake_answer(self, text, **kwargs):
        replies.append((text, kwargs.get("reply_markup")))
        return None

    async def fake_download_file(file_path, destination):
        destination.write(b"\xff\xd8\xff\xe0fake-jpeg")

    photo_payload = {
        "update_id": 200,
        "message": {
            "message_id": 20,
            "date": 1700000010,
            "chat": {"id": -100888, "type": "supergroup", "title": "Phòng 302"},
            "from": {"id": 2001, "is_bot": False, "first_name": "Minh"},
            "caption": "/new Đi siêu thị",
            "photo": [
                {
                    "file_id": "small_id",
                    "file_unique_id": "u1",
                    "width": 90,
                    "height": 90,
                },
                {
                    "file_id": "large_id",
                    "file_unique_id": "u2",
                    "width": 800,
                    "height": 600,
                },
            ],
        },
    }

    with (
        patch.object(
            engine.bot,
            "get_file",
            new=AsyncMock(return_value=SimpleNamespace(file_path="p.jpg")),
        ),
        patch.object(engine.bot, "download_file", side_effect=fake_download_file),
        patch.object(Message, "answer", fake_answer),
        patch.object(engine, "_record_usage_event", new=AsyncMock()),
    ):
        # Case 1: success
        bill_service.scan_receipt.return_value = SimpleNamespace(
            attachment_id=uuid.uuid4(),
            status="OK",
            document_type="RECEIPT",
            total_amount=240000,
            description="Siêu thị Co.opmart",
            category_id=uuid.uuid4(),
            scans_remaining=19,
        )
        await engine.dp.feed_update(
            engine.bot, Update.model_validate(photo_payload, context={"bot": engine.bot})
        )
        assert len(replies) == 1
        assert "240,000đ" in replies[0][0]
        callbacks = [btn.callback_data for row in replies[0][1].inline_keyboard for btn in row]
        assert f"dbdraft:share:{draft_id}" in callbacks
        assert f"dbdraft:cancel:{draft_id}" in callbacks

        # Case 2: UNREADABLE
        bill_service.scan_receipt.return_value = SimpleNamespace(
            attachment_id=uuid.uuid4(),
            status="UNREADABLE",
            document_type="RECEIPT",
            total_amount=None,
            description="",
            category_id=None,
            scans_remaining=19,
        )
        await engine.dp.feed_update(
            engine.bot, Update.model_validate(photo_payload, context={"bot": engine.bot})
        )
        assert len(replies) == 2
        assert "bị mờ" in replies[1][0]

        # Case 3: SCAN_QUOTA_EXHAUSTED
        bill_service.scan_receipt.side_effect = ServiceError(
            "Hết lượt quét", code="SCAN_QUOTA_EXHAUSTED"
        )
        await engine.dp.feed_update(
            engine.bot, Update.model_validate(photo_payload, context={"bot": engine.bot})
        )
        assert len(replies) == 3
        assert "hết lượt quét" in replies[2][0].lower()

    await engine.bot.session.close()


@pytest.mark.asyncio
async def test_debts_and_window_commands() -> None:
    settings = _test_settings()
    room_service = SimpleNamespace(register_member=AsyncMock())
    settlement_service = SimpleNamespace(
        get_settlement_plan=AsyncMock(
            return_value=SettlementPlan(
                room_id=uuid.uuid4(),
                room_name="Phòng 303",
                telegram_chat_id=-100999,
                viewer_member_id=uuid.uuid4(),
                balances=(),
                suggested_transfers=(
                    SettlementSuggestedTransfer(
                        from_member_id=uuid.uuid4(),
                        from_name="Lan",
                        to_member_id=uuid.uuid4(),
                        to_name="Minh",
                        amount=150000,
                        recipient_has_bank_account=True,
                    ),
                ),
                pending_payments=(
                    PendingPaymentSummary(
                        payment_id=uuid.uuid4(),
                        payer_member_id=uuid.uuid4(),
                        payer_name="Lan",
                        recipient_member_id=uuid.uuid4(),
                        recipient_name="Minh",
                        amount=150000,
                        status="PAID",
                        reference_code="TM-1234",
                        transaction_ref="FT123456",
                        dispute_note=None,
                        proof_attachment_id=None,
                        created_at=datetime.now(UTC),
                        paid_at=datetime.now(UTC),
                    ),
                ),
                unconfirmed_expense_count=1,
                is_settled=False,
                generated_at=datetime.now(UTC),
            )
        )
    )
    room_settings_service = SimpleNamespace(
        get_room_settings=AsyncMock(
            return_value=RoomSettingsOverview(
                room_id=uuid.uuid4(),
                telegram_chat_id=-100999,
                name="Phòng 303",
                plan_type=PlanType.FREE,
                scans_remaining=20,
                review_timeout_minutes=48 * 60,
                viewer_member_id=uuid.uuid4(),
                viewer_role=MemberRole.ROOM_REP,
                members=(),
                active_vote=WindowVoteSummary(
                    id=uuid.uuid4(),
                    room_id=uuid.uuid4(),
                    opened_by_member_id=uuid.uuid4(),
                    source="REP_INIT",
                    voting_period_minutes=1440,
                    status=WindowVoteStatus.OPEN,
                    ends_at=datetime.now(UTC) + timedelta(hours=12),
                    closed_at=None,
                    adopted_window_minutes=None,
                    proposals=(),
                    active_member_count=3,
                    voted_member_count=1,
                ),
                active_change_request=None,
                cooldown_until=None,
                review_window_min_minutes=1440,
                review_window_max_minutes=43200,
            )
        )
    )
    engine = AiogramEngine(
        settings,
        room_service=room_service,
        settlement_service=settlement_service,
        room_settings_service=room_settings_service,
    )
    engine.username = "tromate_bot"
    replies: list[tuple[str, object]] = []

    async def fake_answer(self, text, **kwargs):
        replies.append((text, kwargs.get("reply_markup")))
        return None

    def cmd_payload(cmd: str) -> Update:
        return Update.model_validate(
            {
                "update_id": 300,
                "message": {
                    "message_id": 30,
                    "date": 1700000020,
                    "chat": {"id": -100999, "type": "supergroup", "title": "Phòng 303"},
                    "from": {"id": 3001, "is_bot": False, "first_name": "Lan"},
                    "text": cmd,
                    "entities": [{"type": "bot_command", "offset": 0, "length": len(cmd)}],
                },
            },
            context={"bot": engine.bot},
        )

    with patch.object(Message, "answer", fake_answer):
        await engine.dp.feed_update(engine.bot, cmd_payload("/debts"))
        await engine.dp.feed_update(engine.bot, cmd_payload("/window"))

    assert len(replies) == 2
    assert "Lan → Minh" in replies[0][0]
    assert "150,000đ" in replies[0][0]
    assert "2 ngày" in replies[1][0]
    assert "bình chọn" in replies[1][0]

    await engine.bot.session.close()


@pytest.mark.asyncio
async def test_telegram_scheduler_notifier_delivery_and_dm_fallback() -> None:
    bot = MagicMock()
    sent: list[tuple[int, str, object]] = []

    async def fake_send_message(chat_id, text, reply_markup=None):
        if chat_id == 5551:
            raise TelegramForbiddenError(
                method=SendMessage(chat_id=chat_id, text=text),
                message="Forbidden: bot was blocked by the user",
            )
        sent.append((chat_id, text, reply_markup))

    bot.send_message = AsyncMock(side_effect=fake_send_message)
    notifier = TelegramSchedulerNotifier(bot=bot, username="tromate_bot")

    room = SimpleNamespace(telegram_chat_id=-100555, name="Phòng 401")
    blocked_member = SimpleNamespace(
        id=uuid.uuid4(),
        user=SimpleNamespace(telegram_user_id=5551, display_name="Hùng"),
    )
    ok_member = SimpleNamespace(
        id=uuid.uuid4(),
        user=SimpleNamespace(telegram_user_id=5552, display_name="An"),
    )

    # DM blocked -> fallback to group chat tagging user
    await notifier.notify_debt_reminder(
        room=room,
        member=blocked_member,
        stage=1,
        net_balance=-200000,
        transfers=(
            SuggestedTransfer(
                from_member_id=blocked_member.id,
                from_name="Hùng",
                to_member_id=ok_member.id,
                to_name="An",
                amount=200000,
                recipient_has_bank_account=True,
            ),
        ),
    )
    assert len(sent) == 1
    assert sent[0][0] == -100555
    assert "tg://user?id=5551" in sent[0][1]
    assert "200,000đ" in sent[0][1]
    assert sent[0][2].inline_keyboard[0][0].text == "💳 Thanh toán VietQR"

    # DM succeeds for payment confirm reminder
    await notifier.notify_payment_confirm_reminder(
        room=room,
        payment=SimpleNamespace(id=uuid.uuid4(), amount=200000),
        payer=blocked_member,
        recipient=ok_member,
    )
    assert len(sent) == 2
    assert sent[1][0] == 5552
    assert "200,000đ" in sent[1][1]

    # Vote closed & auto-confirm group notifications
    await notifier.notify_vote_closed(
        room=room,
        vote=SimpleNamespace(
            id=uuid.uuid4(),
            status=WindowVoteStatus.ADOPTED,
            adopted_window_minutes=2880,
        ),
    )
    assert len(sent) == 3
    assert "2 ngày" in sent[2][1]

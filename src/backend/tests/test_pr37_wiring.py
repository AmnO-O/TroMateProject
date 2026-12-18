from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.types import Update
from fastapi import HTTPException
from starlette.requests import Request

from app.api import miniapp_deps
from app.bots.aiogram_bot import AiogramEngine
from app.bots.telegram_notifier import TelegramSchedulerNotifier
from app.core.config import Settings
from app.core.operator_auth import OperatorTokenError, verify_operator_token
from app.db.enums import MemberRole, PlanType, WindowRequestStatus
from app.db.models.expense_model import Expense
from app.main import create_app
from app.services.balance_service import SuggestedTransfer
from app.services.room_settings_service import RoomSettingsOverview, WindowChangeRequestSummary


def _test_settings() -> Settings:
    return Settings(
        app_env="test",
        telegram_bot_token="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
        miniapp_url="https://example.com/miniapp",
        operator_jwt_secret="test-secret-key-at-least-32-characters-long",
    )


def test_c1_create_app_scheduler_uses_uow_native_closers() -> None:
    app = create_app(_test_settings())
    scheduler = app.state.scheduler_service
    assert scheduler._vote_closer is None
    assert scheduler._request_expirer is None


@pytest.mark.asyncio
async def test_c2_notifier_reads_expense_total_amount() -> None:
    bot = MagicMock()
    sent: list[tuple[int, str]] = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text))

    bot.send_message = AsyncMock(side_effect=fake_send)
    notifier = TelegramSchedulerNotifier(bot=bot, username="tromate_bot")

    room = SimpleNamespace(telegram_chat_id=-100777, name="Phòng 101")
    payer_id = uuid.uuid4()
    creator_id = uuid.uuid4()
    members = {
        payer_id: SimpleNamespace(
            id=payer_id, user=SimpleNamespace(telegram_user_id=101, display_name="An")
        ),
        creator_id: SimpleNamespace(
            id=creator_id, user=SimpleNamespace(telegram_user_id=102, display_name="Bình")
        ),
    }
    expense = Expense(
        room_id=uuid.uuid4(),
        payer_member_id=payer_id,
        created_by_member_id=creator_id,
        total_amount=350000,
        description="Tiền điện tháng 12",
    )
    expense.id = uuid.uuid4()

    await notifier.notify_expense_auto_confirmed(
        room=room, expense=expense, members_by_id=members
    )
    await notifier.notify_expense_deadline_reminder(
        room=room,
        expense=expense,
        pending_members=[members[creator_id]],
        remaining=timedelta(hours=2),
    )
    await notifier.notify_dispute_reminder(
        room=room, expense=expense, members_by_id=members
    )

    assert len(sent) == 3
    for _, text in sent:
        assert "350,000đ" in text


@pytest.mark.asyncio
async def test_c3_window_command_renders_active_change_request() -> None:
    settings = _test_settings()
    now = datetime.now(UTC)
    room_id = uuid.uuid4()
    room_settings_service = SimpleNamespace(
        get_room_settings=AsyncMock(
            return_value=RoomSettingsOverview(
                room_id=room_id,
                telegram_chat_id=-100888,
                name="Phòng 202",
                plan_type=PlanType.FREE,
                scans_remaining=10,
                review_timeout_minutes=1440,
                viewer_member_id=uuid.uuid4(),
                viewer_role=MemberRole.MEMBER,
                members=(),
                active_vote=None,
                active_change_request=WindowChangeRequestSummary(
                    id=uuid.uuid4(),
                    room_id=room_id,
                    requested_by_member_id=uuid.uuid4(),
                    reason="Đổi sang 2 ngày",
                    status=WindowRequestStatus.OPEN,
                    ends_at=now + timedelta(hours=12),
                    closed_at=None,
                    agreement_count=2,
                    required_count=3,
                    active_member_count=3,
                    agreed_by_me=True,
                    agreed_member_ids=(),
                ),
                cooldown_until=None,
                review_window_min_minutes=15,
                review_window_max_minutes=43200,
            )
        )
    )
    engine = AiogramEngine(
        settings,
        room_service=SimpleNamespace(register_member=AsyncMock()),
        room_settings_service=room_settings_service,
    )

    replies: list[str] = []

    async def fake_make_request(bot, method, **kwargs):
        replies.append(method.text)
        return MagicMock()

    with patch.object(
        engine.bot.session, "make_request", new=AsyncMock(side_effect=fake_make_request)
    ):
        payload = {
            "update_id": 1,
            "message": {
                "message_id": 10,
                "date": int(now.timestamp()),
                "chat": {"id": -100888, "type": "supergroup", "title": "Phòng 202"},
                "from": {"id": 101, "is_bot": False, "first_name": "An"},
                "text": "/window",
                "entities": [{"offset": 0, "length": 7, "type": "bot_command"}],
            },
        }
        await engine.dp.feed_update(
            engine.bot, Update.model_validate(payload, context={"bot": engine.bot})
        )

    assert len(replies) == 1
    assert "2/3 ủng hộ" in replies[0]
    await engine.bot.session.close()


@pytest.mark.asyncio
async def test_c4_record_usage_event_uses_rooms_get_user_by_telegram_id() -> None:
    room_id = uuid.uuid4()
    user_id = uuid.uuid4()
    fake_rooms = SimpleNamespace(
        get_room_by_chat_id=AsyncMock(return_value=SimpleNamespace(id=room_id)),
        get_user_by_telegram_id=AsyncMock(return_value=SimpleNamespace(id=user_id)),
    )
    fake_uow = MagicMock()
    fake_uow.rooms = fake_rooms
    fake_uow._session = MagicMock()
    fake_uow.commit = AsyncMock()
    fake_uow.__aenter__ = AsyncMock(return_value=fake_uow)
    fake_uow.__aexit__ = AsyncMock(return_value=None)

    engine = AiogramEngine(_test_settings(), uow_factory=lambda: fake_uow)
    with patch("app.bots.aiogram_bot.UsageRepository") as mock_usage_cls:
        mock_repo = SimpleNamespace(record_event=AsyncMock())
        mock_usage_cls.return_value = mock_repo
        await engine._record_usage_event(
            "BOT_EXPENSE_LOG", telegram_chat_id=-1001, telegram_user_id=999
        )

    fake_rooms.get_user_by_telegram_id.assert_awaited_once_with(999)
    mock_repo.record_event.assert_awaited_once_with(
        "BOT_EXPENSE_LOG", user_id=user_id, room_id=room_id
    )
    fake_uow.commit.assert_awaited_once()
    await engine.bot.session.close()


def test_c6_extract_room_chat_id_supports_draft_prefix() -> None:
    session = SimpleNamespace(
        chat=None,
        start_param="draft_0123456789abcdef0123456789abcdef_-100555",
    )
    assert miniapp_deps.extract_room_chat_id(session) == -100555  # type: ignore[arg-type]


def test_s1_settings_reject_dev_jwt_secret_outside_test() -> None:
    with pytest.raises(ValueError, match="OPERATOR_JWT_SECRET"):
        Settings(
            app_env="local",
            public_base_url="https://example.com",
            telegram_bot_token="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
        )


def test_s5_verify_operator_token_rejects_unicode_with_token_error() -> None:
    with pytest.raises(OperatorTokenError):
        verify_operator_token("héader.payload.sig", "secret-key-at-least-32-characters-long")


@pytest.mark.asyncio
async def test_s3_read_request_body_limited_rejects_oversized_content_length() -> None:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/upload",
        "headers": [(b"content-length", b"99999999")],
    }
    request = Request(scope)
    with pytest.raises(HTTPException) as exc_info:
        await miniapp_deps.read_request_body_limited(request, 1024)
    assert exc_info.value.status_code == 413


@pytest.mark.asyncio
async def test_a1_debt_reminder_fallback_when_no_bank_account() -> None:
    bot = MagicMock()
    sent: list[tuple[int, str, object]] = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))

    bot.send_message = AsyncMock(side_effect=fake_send)
    notifier = TelegramSchedulerNotifier(bot=bot, username="tromate_bot")

    room = SimpleNamespace(telegram_chat_id=-100555, name="Phòng 401")
    debtor = SimpleNamespace(
        id=uuid.uuid4(),
        user=SimpleNamespace(telegram_user_id=5551, display_name="Hùng"),
    )
    await notifier.notify_debt_reminder(
        room=room,
        member=debtor,
        stage=1,
        net_balance=-150000,
        transfers=(
            SuggestedTransfer(
                from_member_id=debtor.id,
                from_name="Hùng",
                to_member_id=uuid.uuid4(),
                to_name="An",
                amount=150000,
                recipient_has_bank_account=False,
            ),
        ),
    )
    assert len(sent) == 1
    assert "chưa có STK ngân hàng" in sent[0][1]
    assert sent[0][2].inline_keyboard[0][0].text == "📱 Xem số dư phòng"

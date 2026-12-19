from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.types import Update
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from starlette.requests import Request

from app.api import miniapp_deps
from app.bots.aiogram_bot import AiogramEngine
from app.bots.telegram_notifier import TelegramSchedulerNotifier
from app.core.config import Settings
from app.core.operator_auth import OperatorTokenError, verify_operator_token
from app.db.enums import (
    MemberRole,
    MemberStatus,
    PaymentStatus,
    PlanType,
    ScheduledJobStatus,
    WindowRequestStatus,
)
from app.db.models.expense_model import Expense
from app.main import create_app
from app.repositories.scheduler_repository import SchedulerRepository
from app.services.balance_service import SuggestedTransfer
from app.services.debt_engine import simplify_debts
from app.services.errors import ConflictError
from app.services.room_service import RoomService
from app.services.room_settings_service import (
    RoomSettingsOverview,
    RoomSettingsService,
    WindowChangeRequestSummary,
)
from app.services.settlement_service import SettlementService
from app.services.split_math import compute_equal_shares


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


@pytest.mark.asyncio
async def test_c5_register_member_reactivates_left_pending_settlement() -> None:
    now = datetime.now(UTC)
    user = SimpleNamespace(telegram_user_id=777, username="lan", display_name="Lan")
    member = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role=MemberRole.MEMBER,
        status=MemberStatus.LEFT_PENDING_SETTLEMENT,
        left_at=now - timedelta(days=1),
        user=user,
    )
    room = SimpleNamespace(id=uuid.uuid4(), members=[member])
    fake_uow = MagicMock()
    fake_uow.rooms = SimpleNamespace(get_room_by_chat_id=AsyncMock(return_value=room))
    fake_uow.commit = AsyncMock()
    fake_uow.__aenter__ = AsyncMock(return_value=fake_uow)
    fake_uow.__aexit__ = AsyncMock(return_value=None)

    service = RoomService(uow_factory=lambda: fake_uow)
    # Non-reactivating lookup keeps LEFT_PENDING_SETTLEMENT
    await service.ensure_room_and_member_in_uow(
        fake_uow,
        telegram_chat_id=-1001,
        chat_title="Phòng",
        telegram_user_id=777,
        display_name="Lan",
        username="lan",
        reactivate=False,
    )
    assert member.status == MemberStatus.LEFT_PENDING_SETTLEMENT

    # Explicit rejoin reactivates member and clears left_at
    await service.register_member(
        telegram_chat_id=-1001,
        chat_title="Phòng",
        telegram_user_id=777,
        display_name="Lan",
        username="lan",
    )
    assert member.status == MemberStatus.ACTIVE
    assert member.left_at is None


@pytest.mark.asyncio
async def test_c7_cancel_payment_report_syncs_debt_timers() -> None:
    room_id = uuid.uuid4()
    payer_id = uuid.uuid4()
    recipient_id = uuid.uuid4()
    payer = SimpleNamespace(
        id=payer_id,
        user_id=uuid.uuid4(),
        status=MemberStatus.ACTIVE,
        debt_since=None,
        debt_reminder_stage=0,
        user=SimpleNamespace(telegram_user_id=101, display_name="Lan"),
    )
    recipient = SimpleNamespace(
        id=recipient_id,
        user_id=uuid.uuid4(),
        status=MemberStatus.ACTIVE,
        debt_since=None,
        debt_reminder_stage=0,
        user=SimpleNamespace(telegram_user_id=102, display_name="An"),
    )
    room = SimpleNamespace(
        id=room_id, telegram_chat_id=-1001, name="Phòng", members=[payer, recipient]
    )
    payment = SimpleNamespace(
        id=uuid.uuid4(),
        room_id=room_id,
        payer_member_id=payer_id,
        recipient_member_id=recipient_id,
        amount=100_000,
        status=PaymentStatus.PAID,
        bank_account_id=None,
        vietqr_payload="000201010212",
        reference_code="TM-1",
        proof_attachment_id=None,
        transaction_ref=None,
        dispute_note=None,
        paid_at=datetime.now(UTC),
        received_at=None,
        cancelled_at=None,
        cancelled_by_member_id=None,
        created_at=datetime.now(UTC),
    )

    fake_uow = MagicMock()
    fake_uow.scheduler = None
    fake_uow._session = None
    fake_uow.session = None
    del fake_uow._require_session
    fake_uow.rooms = SimpleNamespace(get_room=AsyncMock(return_value=room))
    fake_uow.ledger = SimpleNamespace(
        net_balances=AsyncMock(return_value={payer_id: -100_000, recipient_id: 100_000})
    )
    fake_uow.payments = SimpleNamespace(list_in_flight_payments_for_room=AsyncMock(return_value=[]))
    fake_uow.flush = AsyncMock()
    fake_uow.commit = AsyncMock()
    fake_uow.__aenter__ = AsyncMock(return_value=fake_uow)
    fake_uow.__aexit__ = AsyncMock(return_value=None)

    fake_repo = SimpleNamespace(
        get_payment=AsyncMock(return_value=payment),
        list_bank_accounts_by_user=AsyncMock(return_value=[]),
    )
    service = SettlementService(uow_factory=lambda: fake_uow)
    with (
        patch(
            "app.services.settlement_service._load_room_and_member",
            AsyncMock(return_value=(room, payer)),
        ),
        patch("app.services.settlement_service._payments", return_value=fake_repo),
    ):
        await service.cancel_payment_report(payment.id, -1001, 101)

    assert payment.status == PaymentStatus.CANCELLED
    assert payer.debt_since is not None


@pytest.mark.asyncio
async def test_c9_claim_due_jobs_reclaims_stale_and_fails_exhausted() -> None:
    now = datetime.now(UTC)
    reclaimable = SimpleNamespace(
        id=uuid.uuid4(),
        status=ScheduledJobStatus.RUNNING,
        locked_at=now - timedelta(minutes=10),
        attempts=2,
    )
    session = MagicMock()
    session.execute = AsyncMock()
    session.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: [reclaimable]))
    session.flush = AsyncMock()

    repo = SchedulerRepository(session)
    claimed = await repo.claim_due_jobs(now)

    # First execute() marks exhausted RUNNING jobs (attempts >= max_attempts) as FAILED
    session.execute.assert_awaited_once()
    assert claimed == [reclaimable]
    assert reclaimable.attempts == 3
    assert reclaimable.locked_at == now
    assert reclaimable.status == ScheduledJobStatus.RUNNING


@pytest.mark.asyncio
async def test_agree_change_request_maps_integrity_error_to_conflict() -> None:
    now = datetime.now(UTC)
    room = SimpleNamespace(id=uuid.uuid4(), review_timeout_minutes=1440)
    member = SimpleNamespace(id=uuid.uuid4())
    req = SimpleNamespace(
        id=uuid.uuid4(),
        room_id=room.id,
        requested_by_member_id=uuid.uuid4(),
        reason="Test",
        status=WindowRequestStatus.OPEN,
        ends_at=now + timedelta(hours=12),
        closed_at=None,
    )
    fake_repo = SimpleNamespace(
        get_change_request=AsyncMock(return_value=req),
        get_agreement=AsyncMock(return_value=None),
        add_agreement=AsyncMock(),
        list_active_members=AsyncMock(return_value=[member]),
        list_agreements_for_request=AsyncMock(return_value=[SimpleNamespace(member_id=member.id)]),
        add_vote=AsyncMock(side_effect=IntegrityError("stmt", {}, Exception("dup"))),
    )
    fake_uow = MagicMock()
    fake_uow.__aenter__ = AsyncMock(return_value=fake_uow)
    fake_uow.__aexit__ = AsyncMock(return_value=None)

    service = RoomSettingsService(uow_factory=lambda: fake_uow)
    with (
        patch.object(service, "_require_active_member", AsyncMock(return_value=(room, member))),
        patch("app.services.room_settings_service._vote_repo", return_value=fake_repo),
        pytest.raises(ConflictError),
    ):
        await service.agree_change_request(-1001, 101, req.id, now=now)


def test_parse_multipart_message_handles_non_ascii_content_type() -> None:
    boundary = "----TestBoundary"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="a.jpg"\r\n'
        "Content-Type: image/jpeg\r\n\r\n"
        "data\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    msg = miniapp_deps.parse_multipart_message(
        body, f"multipart/form-data; boundary={boundary}; note=tiếng-việt"
    )
    assert msg.is_multipart()


def test_r5_simplify_debts_finds_minimum_3_transfers() -> None:
    transfers = simplify_debts({"C1": 600, "C2": 500, "C3": 400, "D1": -900, "D2": -600})
    assert len(transfers) == 3
    by_pair = {(t.debtor, t.creditor): t.amount for t in transfers}
    assert by_pair == {("D2", "C1"): 600, ("D1", "C2"): 500, ("D1", "C3"): 400}


def test_s12_remainder_goes_to_first_listed_participant_when_payer_absent() -> None:
    zed_id = uuid.uuid4()
    an_id = uuid.uuid4()
    payer_id = uuid.uuid4()
    shares = compute_equal_shares(101, [zed_id, an_id], payer_member_id=payer_id)
    assert shares == {zed_id: 51, an_id: 50}


@pytest.mark.asyncio
async def test_s8_pay_deep_link_parsed_and_emitted_in_reminder() -> None:
    target_id = uuid.uuid4()
    session = SimpleNamespace(chat=None, start_param=f"pay_{target_id.hex}_-100555")
    assert miniapp_deps.extract_room_chat_id(session) == -100555  # type: ignore[arg-type]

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
                to_member_id=target_id,
                to_name="An",
                amount=150000,
                recipient_has_bank_account=True,
            ),
        ),
    )
    btn = sent[0][2].inline_keyboard[0][0]
    assert btn.text == "💳 Thanh toán VietQR"
    assert btn.url == f"https://t.me/tromate_bot?startapp=pay_{target_id.hex}_-100555"
    assert "chưa ghi nhận đã thanh toán" in sent[0][1]


@pytest.mark.asyncio
async def test_scrum152_debt_reminder_en_and_per_transfer_buttons() -> None:
    bot = MagicMock()
    sent: list[tuple[int, str, object]] = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))

    bot.send_message = AsyncMock(side_effect=fake_send)
    notifier = TelegramSchedulerNotifier(bot=bot, username="tromate_bot")
    room = SimpleNamespace(telegram_chat_id=-100555, name="Room 401")
    debtor = SimpleNamespace(
        id=uuid.uuid4(),
        user=SimpleNamespace(telegram_user_id=5551, display_name="Hung"),
    )
    an_id = uuid.uuid4()
    binh_id = uuid.uuid4()
    chi_id = uuid.uuid4()

    # Multiple transfers (2 with bank details, 1 without) in English
    await notifier.notify_debt_reminder(
        room=room,
        member=debtor,
        stage=2,
        net_balance=-350000,
        transfers=(
            SuggestedTransfer(
                from_member_id=debtor.id,
                from_name="Hung",
                to_member_id=an_id,
                to_name="An",
                amount=100000,
                recipient_has_bank_account=True,
            ),
            SuggestedTransfer(
                from_member_id=debtor.id,
                from_name="Hung",
                to_member_id=binh_id,
                to_name="Binh",
                amount=150000,
                recipient_has_bank_account=True,
            ),
            SuggestedTransfer(
                from_member_id=debtor.id,
                from_name="Hung",
                to_member_id=chi_id,
                to_name="Chi",
                amount=100000,
                recipient_has_bank_account=False,
            ),
        ),
        locale="en",
    )
    assert "does not mark this transfer as paid" in sent[0][1]
    assert "(no bank details yet)" in sent[0][1]
    rows = sent[0][2].inline_keyboard
    assert len(rows) == 2
    assert rows[0][0].text == "💳 Pay An (100,000đ)"
    assert rows[0][0].url == f"https://t.me/tromate_bot?startapp=pay_{an_id.hex}_-100555"
    assert rows[1][0].text == "💳 Pay Binh (150,000đ)"
    assert rows[1][0].url == f"https://t.me/tromate_bot?startapp=pay_{binh_id.hex}_-100555"

    # No bank details fallback in English
    await notifier.notify_debt_reminder(
        room=room,
        member=debtor,
        stage=1,
        net_balance=-100000,
        transfers=(
            SuggestedTransfer(
                from_member_id=debtor.id,
                from_name="Hung",
                to_member_id=chi_id,
                to_name="Chi",
                amount=100000,
                recipient_has_bank_account=False,
            ),
        ),
        locale="en",
    )
    assert "not available yet" in sent[1][1]
    assert sent[1][2].inline_keyboard[0][0].text == "📱 View room balances"

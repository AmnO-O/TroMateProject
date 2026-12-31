import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.core.config import DurationSettings
from app.db.enums import ApprovalDecision, RejectionReason, SplitType
from app.db.models.expense_model import ExpenseDelivery
from app.repositories.room_repository import RoomRepository
from app.services.errors import ConflictError, PermissionDeniedError, ValidationError
from app.services.expense_service import ExpenseEdit, ExpenseService
from app.services.room_service import RoomService
from tests.db.conftest import pytestmark  # noqa: F401
from tests.db.helpers import CHAT_ID, make_expense, make_room


async def test_edit_to_creator_only_confirms_without_ledger_entries(uow_factory):
    room = await make_room(uow_factory)
    expense = await make_expense(uow_factory, room)
    service = ExpenseService(uow_factory=uow_factory)
    result = await service.review(
        expense_id=expense.id,
        version=expense.version,
        action="edit",
        telegram_chat_id=CHAT_ID,
        telegram_user_id=1,
        edit=ExpenseEdit(
            "Personal groceries",
            expense.total_amount,
            expense.category_id,
            room.rep.member_id,
            {room.rep.member_id: expense.total_amount},
            SplitType.EQUAL,
        ),
    )
    assert result.status == "CONFIRMED"
    assert result.agreed_count == result.voter_count == 1
    assert result.review_deadline is None and not result.can_vote
    async with uow_factory() as uow:
        assert not await uow.ledger.list_by_expense(expense.id)


async def test_review_revision_and_ledger(uow_factory):
    room = await make_room(uow_factory)
    expense = await make_expense(uow_factory, room)
    service = ExpenseService(uow_factory=uow_factory)

    async def review(user, action, version, **kwargs):
        return await service.review(
            telegram_chat_id=CHAT_ID,
            telegram_user_id=user,
            expense_id=expense.id,
            action=action,
            version=version,
            **kwargs,
        )

    async def assert_approval_versions(expected_members):
        async with uow_factory() as uow:
            saved = await uow.expenses.get(expense.id)
            assert {a.member_id for a in saved.approvals} == expected_members
            assert all(a.expense_version == saved.version for a in saved.approvals)

    with pytest.raises(PermissionDeniedError):
        await review(4, "agree", 1)
    assert (await review(3, "agree", 1)).agreed_count == 1
    disputed = await review(2, "reject", 1, reason=RejectionReason.WRONG_AMOUNT)
    assert disputed.status == "DISPUTED"
    await assert_approval_versions({room.lan.member_id, room.minh.member_id})
    with pytest.raises(PermissionDeniedError):
        await review(2, "edit", disputed.version)
    revised = await review(
        1,
        "edit",
        disputed.version,
        edit=ExpenseEdit(
            "Updated groceries",
            expense.total_amount,
            expense.category_id,
            expense.payer_member_id,
            {s.member_id: s.share_amount for s in expense.splits},
            SplitType.EQUAL,
        ),
    )
    assert revised.description == "Updated groceries"
    assert revised.agreed_count == 1
    with pytest.raises(ConflictError):
        await review(3, "agree", 1)
    assert (await review(2, "agree", revised.version)).status == "PENDING"
    assert (await review(3, "agree", revised.version)).status == "CONFIRMED"
    await assert_approval_versions({room.rep.member_id, room.lan.member_id, room.minh.member_id})
    with pytest.raises(ConflictError):
        await review(3, "agree", revised.version)
    async with uow_factory() as uow:
        assert await uow.ledger.net_balances(room.room_id) == {
            room.rep.member_id: 200_000,
            room.lan.member_id: -100_000,
            room.minh.member_id: -100_000,
        }


async def test_share_edit_reject_cancel(uow_factory):
    room = await make_room(uow_factory)
    service = ExpenseService(uow_factory=uow_factory)
    draft = await service.prepare_expense_draft(
        telegram_chat_id=CHAT_ID,
        chat_title="P302",
        telegram_user_id=1,
        sender_display_name="Hao",
        sender_username=None,
        text="Lunch 100k chia Lan, Minh",
    )
    created = await service.share_expense_draft(draft)

    async def review(user, action, version, **kwargs):
        return await service.review(
            expense_id=created.expense_id,
            version=version,
            action=action,
            telegram_chat_id=CHAT_ID,
            telegram_user_id=user,
            **kwargs,
        )

    active = await review(1, "refresh", created.version)
    assert active.agreed_count == 1 and active.review_deadline is None
    category = next(k for k, v in active.categories.items() if v == "Utilities")
    with pytest.raises(PermissionDeniedError):
        await review(2, "edit", active.version)
    participant = await review(2, "refresh", active.version)
    assert participant.can_vote and not participant.can_edit and not participant.can_cancel
    assert active.can_edit and active.can_cancel and not active.can_vote
    with pytest.raises(ValidationError):
        await review(2, "reject", active.version)
    with pytest.raises(PermissionDeniedError):
        await review(2, "cancel", active.version)
    updated = await review(
        1,
        "edit",
        active.version,
        edit=ExpenseEdit(
            "Electricity",
            480_000,
            category,
            room.rep.member_id,
            {room.lan.member_id: 6500, room.minh.member_id: 3500},
            SplitType.CUSTOM_RATIO,
        ),
    )
    assert updated.version == active.version + 1 and updated.agreed_count == 1
    assert updated.total_amount == 480_000
    assert updated.content_revision == 2 and active.content_revision == 1
    assert updated.payer_name == "Hao" and updated.category_name == "Utilities"
    assert updated.shares == {room.lan.member_id: 312_000, room.minh.member_id: 168_000}
    assert updated.review_deadline is None
    creator_view = await review(1, "refresh", active.version)
    assert creator_view.can_cancel and not creator_view.can_vote
    with pytest.raises(PermissionDeniedError):
        await review(1, "reject", updated.version, reason=RejectionReason.WRONG_AMOUNT)
    with pytest.raises(ConflictError):
        await review(1, "edit", active.version)
    with pytest.raises(ValidationError):
        await review(3, "reject", updated.version, reason=RejectionReason.OTHER)
    disputed = await review(
        3, "reject", updated.version, reason=RejectionReason.OTHER, note="Sai kỳ"
    )
    assert "Sai kỳ" in disputed.rejection and not disputed.can_edit
    assert disputed.can_add_reason
    more = await review(3, "addreason", disputed.version, reason=RejectionReason.DUPLICATE)
    assert more.status == "DISPUTED" and disputed.rejection in more.rejection
    assert len(more.rejection.splitlines()) == 2
    creator_edit = await review(1, "refresh", more.version)
    assert creator_edit.rejection == more.rejection and creator_edit.can_edit
    delivered = []

    async def capture(job, expense, card, chat, creator):
        if job.kind == "notice":
            delivered.append((job.recipient or creator, job.body))

    while await service.deliver_next(capture):
        pass
    assert any(user == 1 and "Sai kỳ" in body for user, body in delivered)
    assert any(user == 2 and "Sai kỳ" in body for user, body in delivered)
    assert any(user == 1 and more.rejection.splitlines()[-1] in body for user, body in delivered)
    async with uow_factory() as uow:
        saved = await uow.expenses.get(created.expense_id)
        assert all(a.expense_version == more.version for a in saved.approvals)
    cancelled = await review(1, "cancel", more.version)
    assert cancelled.status == "CANCELLED"
    with pytest.raises(ConflictError):
        await review(2, "agree", cancelled.version)
    closed = await review(2, "refresh", more.version)
    assert closed.status == "CANCELLED" and not closed.can_vote and not closed.can_add_reason
    async with uow_factory() as uow:
        assert not await uow.ledger.list_by_expense(created.expense_id)


async def test_retry_after_confirmation_does_not_post_ledger_twice(uow_factory, session_factory):
    room = await make_room(uow_factory)
    expense = await make_expense(uow_factory, room, deadline=datetime.now(UTC) - timedelta(days=1))
    service = ExpenseService(uow_factory=uow_factory)
    await service.resolve_room(CHAT_ID)
    # The card update times out; the auto-confirmation notice behind it is still sent.
    send = AsyncMock(side_effect=[TimeoutError(), None, None])
    assert await service.deliver_next(send)
    assert await service.deliver_next(send)
    assert not await service.deliver_next(send)
    async with session_factory.begin() as session:
        job = (await session.scalars(select(ExpenseDelivery))).one()
        assert (job.kind, job.attempts) == ("card", 1)
        job.available_at = datetime.now(UTC) - timedelta(seconds=1)
    restarted = ExpenseService(uow_factory=uow_factory)
    assert await restarted.deliver_next(send)
    assert not await restarted.deliver_next(send)
    kinds = [call.args[0].kind for call in send.await_args_list]
    assert kinds == ["card", "auto_confirmed", "card"]
    async with uow_factory() as uow:
        assert len(await uow.ledger.list_by_expense(expense.id)) == 3


@pytest.mark.parametrize("stop_action", ["cancel", "edit"])
async def test_dispute_reminders_repeat_until_creator_acts(
    uow_factory, session_factory, stop_action
):
    room = await make_room(uow_factory)
    expense = await make_expense(uow_factory, room)
    # SCRUM-138: the reminder interval comes from settings (test env: 10 minutes).
    durations = DurationSettings(_env_file=None, dispute_reminder_interval_minutes=10)
    service = ExpenseService(uow_factory=uow_factory, durations=durations)
    args = dict(expense_id=expense.id, telegram_chat_id=CHAT_ID)
    start = datetime.now(UTC)
    disputed = await service.review(
        **args, telegram_user_id=2, version=1, action="reject", reason=RejectionReason.DUPLICATE
    )
    sent = []

    async def deliver(job, expense, review, chat_id, creator):
        sent.append((job.kind, job.recipient or creator))

    async def make_reminder_due():
        async with session_factory.begin() as session:
            job = (
                await session.scalars(
                    select(ExpenseDelivery).where(ExpenseDelivery.kind == "reminder")
                )
            ).one()
            assert start + timedelta(minutes=10) <= job.available_at
            assert job.available_at <= datetime.now(UTC) + timedelta(minutes=10)
            job.available_at = start - timedelta(seconds=1)

    while await service.deliver_next(deliver):
        pass
    assert ("notice", 1) in sent and ("reminder", 1) not in sent
    await make_reminder_due()
    assert await service.deliver_next(deliver)
    assert sent[-1] == ("reminder", 1)
    await make_reminder_due()
    assert await service.deliver_next(deliver)
    assert sent.count(("reminder", 1)) == 2
    assert (
        await service.review(**args, telegram_user_id=1, version=disputed.version, action="refresh")
    ).status == "DISPUTED"
    kwargs = {}
    if stop_action == "edit":
        kwargs["edit"] = ExpenseEdit(
            "Updated groceries",
            expense.total_amount,
            expense.category_id,
            room.rep.member_id,
            {s.member_id: s.share_amount for s in expense.splits},
            SplitType.EQUAL,
        )
    stopped = await service.review(
        **args, telegram_user_id=1, version=disputed.version, action=stop_action, **kwargs
    )
    assert stopped.status == ("CANCELLED" if stop_action == "cancel" else "PENDING")
    await make_reminder_due()
    while await service.deliver_next(deliver):
        pass
    assert sent.count(("reminder", 1)) == 2


@pytest.mark.parametrize("status", ["PENDING", "DISPUTED", "CONFIRMED", "CANCELLED"])
async def test_review_role_permissions_and_forged_actions(uow_factory, status):
    await make_room(uow_factory)
    await RoomService(uow_factory).register_member(
        telegram_chat_id=CHAT_ID, chat_title="P302", telegram_user_id=4, display_name="An"
    )
    service = ExpenseService(uow_factory=uow_factory)
    draft = await service.prepare_expense_draft(
        telegram_chat_id=CHAT_ID,
        chat_title="P302",
        telegram_user_id=1,
        sender_display_name="Hao",
        sender_username=None,
        text="Lunch 300k chia Lan, Minh",
    )
    created = await service.share_expense_draft(draft)
    args = dict(expense_id=created.expense_id, telegram_chat_id=CHAT_ID)
    current = await service.review(**args, telegram_user_id=1, version=1, action="refresh")
    if status == "DISPUTED":
        current = await service.review(
            **args,
            telegram_user_id=2,
            version=current.version,
            action="reject",
            reason=RejectionReason.WRONG_AMOUNT,
        )
    elif status == "CANCELLED":
        current = await service.review(
            **args, telegram_user_id=1, version=current.version, action="cancel"
        )
    elif status == "CONFIRMED":
        for user in (2, 3):
            current = await service.review(
                **args, telegram_user_id=user, version=current.version, action="agree"
            )
    args["version"] = current.version
    active = status in {"PENDING", "DISPUTED"}
    for user in (1, 2, 4):
        view = await service.review(**args, telegram_user_id=user, action="refresh")
        assert view.status == status
        assert (view.can_edit, view.can_cancel, view.can_vote, view.can_add_reason) == (
            active and user == 1,
            active and user == 1,
            status == "PENDING" and user == 2,
            status == "DISPUTED" and user == 2,
        )
    for action in ("agree", "reject", "edit", "cancel", "addreason"):
        with pytest.raises(PermissionDeniedError):
            await service.review(**args, telegram_user_id=4, action=action)
    if active:
        for action in ("agree", "reject"):
            with pytest.raises(PermissionDeniedError, match="đã được ghi nhận đồng ý"):
                await service.review(**args, telegram_user_id=1, action=action)
        for action in ("edit", "cancel"):
            with pytest.raises(PermissionDeniedError):
                await service.review(**args, telegram_user_id=2, action=action)
    else:
        with pytest.raises(ConflictError):
            await service.review(**args, telegram_user_id=2, action="agree")
    latest = await service.review(**args, telegram_user_id=1, action="refresh")
    assert latest.version == current.version and latest.status == status


async def test_edit_notifies_added_and_removed_members_and_blocks_old_vote(
    uow_factory, session_factory
):
    room = await make_room(uow_factory)
    new = await RoomService(uow_factory).register_member(
        telegram_chat_id=CHAT_ID, chat_title="P302", telegram_user_id=4, display_name="An"
    )
    expense = await make_expense(uow_factory, room)
    service = ExpenseService(uow_factory=uow_factory)
    args = dict(expense_id=expense.id, telegram_chat_id=CHAT_ID, version=1)
    revised = await service.review(
        **args,
        telegram_user_id=1,
        action="edit",
        edit=ExpenseEdit(
            "Groceries",
            expense.total_amount,
            expense.category_id,
            room.rep.member_id,
            {key: 1 for key in (room.rep.member_id, room.lan.member_id, new.member_id)},
            SplitType.EQUAL,
        ),
    )
    async with session_factory() as session:
        notices = list(
            await session.scalars(select(ExpenseDelivery).where(ExpenseDelivery.kind == "notice"))
        )
        assert {n.recipient for n in notices} == {3, 4}
    with pytest.raises(ConflictError):
        await service.review(**args, telegram_user_id=3, action="agree")
    latest = await service.review(**args, telegram_user_id=3, action="refresh")
    assert latest.version == revised.version and latest.last_change and not latest.can_vote


async def test_late_vote_resolves_overdue_once(uow_factory):
    room = await make_room(uow_factory)
    deadline = datetime.now(UTC) - timedelta(minutes=1)
    expense = await make_expense(uow_factory, room, deadline=deadline)
    service = ExpenseService(uow_factory=uow_factory)
    with pytest.raises(ConflictError):
        await service.review(
            expense_id=expense.id,
            version=1,
            action="reject",
            reason=RejectionReason.WRONG_AMOUNT,
            telegram_chat_id=CHAT_ID,
            telegram_user_id=2,
        )
    assert await service.resolve_room(CHAT_ID) == []
    async with uow_factory() as uow:
        saved = await uow.expenses.get(expense.id)
        assert saved.auto_resolved and saved.confirmed_at == deadline
        entries = await uow.ledger.list_by_expense(expense.id)
        assert len(entries) == 3 and all(e.effective_at == deadline for e in entries)


@pytest.mark.parametrize("dispute", [False, True], ids=["agree", "reject-and-add-reason"])
async def test_review_missing_payer_and_split_member(uow_factory, monkeypatch, dispute):
    room = await make_room(uow_factory)
    expense = await make_expense(uow_factory, room)
    async with uow_factory() as uow:
        members = await uow.rooms.list_members(room.room_id)
    partial_room = SimpleNamespace(
        id=room.room_id,
        members=[m for m in members if m.id != room.rep.member_id],
    )
    monkeypatch.setattr(RoomRepository, "get_room_by_chat_id", AsyncMock(return_value=partial_room))
    service = ExpenseService(uow_factory=uow_factory)
    args = dict(
        expense_id=expense.id,
        telegram_chat_id=CHAT_ID,
        telegram_user_id=2,
    )
    if dispute:
        rejected = await service.review(
            **args, version=expense.version, action="reject", reason=RejectionReason.WRONG_AMOUNT
        )
        card = await service.review(
            **args, version=rejected.version, action="addreason", reason=RejectionReason.DUPLICATE
        )
        assert card.status == "DISPUTED" and len(card.rejection.splitlines()) == 2
    else:
        card = await service.review(**args, version=expense.version, action="agree")
        assert card.agreed_count == 1
    assert card.payer_name == "Thành viên"
    assert {s.display_name for s in card.splits} == {"Thành viên", "Lan", "Minh"}


async def test_concurrent_final_votes_post_once(uow_factory):
    room = await make_room(uow_factory)
    expense = await make_expense(uow_factory, room)
    service = ExpenseService(uow_factory=uow_factory)

    async def vote(user):
        return await service.review(
            expense_id=expense.id,
            version=1,
            telegram_chat_id=CHAT_ID,
            telegram_user_id=user,
            action="agree",
        )

    async with uow_factory() as uow:
        await uow.expenses.upsert_approval(
            expense_id=expense.id,
            member_id=room.rep.member_id,
            decision=ApprovalDecision.AGREE,
            expense_version=1,
        )
        await uow.commit()
    results = await asyncio.gather(vote(2), vote(3))
    assert sorted(result.status.value for result in results) == ["CONFIRMED", "PENDING"]
    async with uow_factory() as uow:
        assert len(await uow.ledger.list_by_expense(expense.id)) == 3


async def test_failed_post_rolls_back_confirmation(uow_factory, monkeypatch):
    room = await make_room(uow_factory)
    expense = await make_expense(uow_factory, room)
    service = ExpenseService(uow_factory=uow_factory)

    async def vote(user):
        return await service.review(
            expense_id=expense.id,
            version=1,
            telegram_chat_id=CHAT_ID,
            telegram_user_id=user,
            action="agree",
        )

    async with uow_factory() as uow:
        await uow.expenses.upsert_approval(
            expense_id=expense.id,
            member_id=room.rep.member_id,
            decision=ApprovalDecision.AGREE,
            expense_version=1,
        )
        await uow.commit()
    await vote(2)
    monkeypatch.setattr(service, "_post_ledger", AsyncMock(side_effect=RuntimeError("failed post")))
    with pytest.raises(RuntimeError, match="failed post"):
        await vote(3)
    async with uow_factory() as uow:
        saved = await uow.expenses.get(expense.id)
        assert saved.status == "PENDING" and saved.version == 1
        assert len(saved.approvals) == 2 and not await uow.ledger.list_by_expense(expense.id)


async def test_overdue_confirm_and_manual_expense(uow_factory):
    room = await make_room(uow_factory)
    late = await make_expense(uow_factory, room, deadline=datetime.now(UTC) - timedelta(minutes=1))
    manual = await make_expense(uow_factory, room)
    service = ExpenseService(uow_factory=uow_factory)
    assert await service.resolve_room(CHAT_ID) == [(late.id, 1)]
    async with uow_factory() as uow:
        saved_late = await uow.expenses.get(late.id)
        assert saved_late.status == "CONFIRMED"
        assert saved_late.auto_resolved is True
        assert (await uow.expenses.get(manual.id)).status == "PENDING"
        assert await uow.ledger.net_balances(room.room_id) == {
            room.rep.member_id: 200_000,
            room.lan.member_id: -100_000,
            room.minh.member_id: -100_000,
        }


@pytest.mark.parametrize("manual_category", ["Rent", "Utilities"])
async def test_edit_restarts_share_window_after_manual_category(uow_factory, manual_category):
    room = await make_room(uow_factory)
    start = datetime.now(UTC)
    expense = await make_expense(uow_factory, room, deadline=start + timedelta(days=1))
    async with uow_factory() as uow:
        saved = await uow.expenses.get(expense.id)
        saved.review_window_minutes = 4320
        category = await uow.rooms.get_category_by_name(room.room_id, manual_category)
        await uow.commit()
    service = ExpenseService(uow_factory=uow_factory)

    async def edit(category_id, version, payer):
        return await service.review(
            expense_id=expense.id,
            telegram_chat_id=CHAT_ID,
            telegram_user_id=1,
            version=version,
            action="edit",
            edit=ExpenseEdit(
                "Dinner", 300_000, category_id, payer, {room.lan.member_id: 1}, SplitType.EQUAL
            ),
        )

    with pytest.raises(ValidationError):
        await edit(category.id, expense.version, room.lan.member_id)
    manual = await edit(category.id, expense.version, room.rep.member_id)
    assert manual.review_deadline is None
    before = datetime.now(UTC)
    eligible = await edit(expense.category_id, manual.version, room.rep.member_id)
    assert (
        before + timedelta(days=3)
        <= eligible.review_deadline
        <= datetime.now(UTC) + timedelta(days=3)
    )

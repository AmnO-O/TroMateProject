from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select

from app.core.operator_auth import generate_totp_code
from app.db.enums import ExpenseStatus, LedgerEntryType, PlanType, SourceType, SplitType
from app.db.models import (
    Expense,
    ExpenseSplit,
    LedgerEntry,
    OperatorAuditLog,
    Room,
    UsageEvent,
)
from app.repositories.usage_repository import UsageRepository
from app.services.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.services.operator_service import FREE_SCANS_QUOTA, PRO_SCANS_QUOTA, OperatorService
from tests.db.conftest import TEST_DATABASE_URL
from tests.db.helpers import make_room

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")

JWT_SECRET = "db-test-operator-jwt-secret-32-characters"


async def test_operator_auth_and_audit_log_db(uow_factory) -> None:
    service = OperatorService(uow_factory=uow_factory, jwt_secret=JWT_SECRET)
    op_id, totp_secret, otpauth_uri = await service.create_operator("db_admin", "DbSecret!123")
    assert otpauth_uri.startswith("otpauth://totp/")

    with pytest.raises(ConflictError):
        await service.create_operator("db_admin", "OtherSecret!123")

    # Wrong TOTP fails with 401 PermissionDeniedError
    with pytest.raises(PermissionDeniedError) as exc_bad:
        await service.login("db_admin", "DbSecret!123", "000000")
    assert exc_bad.value.http_status == 401

    # Valid login persists last_login_at & LOGIN audit log
    code = generate_totp_code(totp_secret)
    res = await service.login("db_admin", "DbSecret!123", code)
    assert res.operator_id == op_id

    async with uow_factory() as uow:
        repo = UsageRepository(uow._require_session())
        account = await repo.get_operator_by_id(op_id)
        assert account is not None
        assert account.last_login_at is not None
        logs = list(
            (
                await uow._require_session().scalars(
                    select(OperatorAuditLog).where(OperatorAuditLog.operator_id == op_id)
                )
            ).all()
        )
        assert [log.action for log in logs] == ["LOGIN_FAILED", "LOGIN"]


async def test_usage_analytics_zero_pii_and_room_plan_db(uow_factory) -> None:
    room = await make_room(uow_factory)
    service = OperatorService(uow_factory=uow_factory, jwt_secret=JWT_SECRET)
    op_id, _, _ = await service.create_operator("analytics_op", "DbSecret!123")

    # Seed expenses (TEXT manual, PHOTO auto_resolved, METER pending) + ledger + usage events
    t_curr = datetime(2026, 12, 10, 14, 15, tzinfo=UTC)
    t_prev = datetime(2026, 12, 3, 9, 30, tzinfo=UTC)

    async with uow_factory() as uow:
        session = uow._require_session()
        cat = await uow.rooms.get_category_by_name(room.room_id, "utilities")
        assert cat is not None

        # Current period expenses
        e1 = Expense(
            room_id=room.room_id,
            category_id=cat.id,
            created_by_member_id=room.rep.member_id,
            payer_member_id=room.rep.member_id,
            description="PII_SECRET_EXPENSE_TEXT",
            total_amount=90_000,
            split_type=SplitType.EQUAL,
            source_type=SourceType.TEXT,
            status=ExpenseStatus.CONFIRMED,
            auto_resolved=False,
            confirmed_at=t_curr,
            created_at=t_curr,
            splits=[ExpenseSplit(member_id=room.rep.member_id, share_amount=90_000)],
        )
        e2 = Expense(
            room_id=room.room_id,
            category_id=cat.id,
            created_by_member_id=room.lan.member_id,
            payer_member_id=room.lan.member_id,
            description="PII_SECRET_EXPENSE_PHOTO",
            total_amount=120_000,
            split_type=SplitType.EQUAL,
            source_type=SourceType.PHOTO,
            status=ExpenseStatus.CONFIRMED,
            auto_resolved=True,
            confirmed_at=t_curr,
            created_at=t_curr,
            splits=[ExpenseSplit(member_id=room.lan.member_id, share_amount=120_000)],
        )
        e3 = Expense(
            room_id=room.room_id,
            category_id=cat.id,
            created_by_member_id=room.minh.member_id,
            payer_member_id=room.minh.member_id,
            description="PII_SECRET_EXPENSE_METER",
            total_amount=150_000,
            split_type=SplitType.EQUAL,
            source_type=SourceType.METER,
            status=ExpenseStatus.PENDING,
            created_at=t_curr,
            splits=[ExpenseSplit(member_id=room.minh.member_id, share_amount=150_000)],
        )
        # Previous period expense
        e_prev = Expense(
            room_id=room.room_id,
            category_id=cat.id,
            created_by_member_id=room.rep.member_id,
            payer_member_id=room.rep.member_id,
            description="PII_SECRET_PREV_EXPENSE",
            total_amount=60_000,
            split_type=SplitType.EQUAL,
            source_type=SourceType.TEXT,
            status=ExpenseStatus.CONFIRMED,
            auto_resolved=False,
            confirmed_at=t_prev,
            created_at=t_prev,
            splits=[ExpenseSplit(member_id=room.rep.member_id, share_amount=60_000)],
        )
        session.add_all([e1, e2, e3, e_prev])
        await session.flush()

        session.add(
            LedgerEntry(
                room_id=room.room_id,
                member_id=room.rep.member_id,
                entry_type=LedgerEntryType.EXPENSE,
                expense_id=e1.id,
                amount_delta=90_000,
                effective_at=t_curr,
                created_at=t_curr,
            )
        )
        session.add(
            UsageEvent(
                user_id=room.lan.user_id,
                room_id=room.room_id,
                event_type="IMAGE_SCAN",
                created_at=t_curr,
            )
        )
        await uow.commit()

    # Invalid range (AF02)
    with pytest.raises(ValidationError):
        await service.get_usage_stats(op_id, date(2026, 12, 14), date(2026, 12, 8))

    # Zero activity period (AF03)
    zero_stats = await service.get_usage_stats(op_id, date(2024, 1, 1), date(2024, 1, 7))
    assert zero_stats["no_activity"] is True
    assert zero_stats["kpis"]["period_active_users"] == 0
    assert zero_stats["kpis"]["total_expenses"] == 0

    # Active period with comparison (AF04)
    stats = await service.get_usage_stats(
        op_id, date(2026, 12, 8), date(2026, 12, 14), grouping="day", compare=True
    )
    assert stats["no_activity"] is False
    assert stats["kpis"]["period_active_users"] == 3
    assert stats["kpis"]["active_rooms"] == 1
    assert stats["kpis"]["free_rooms"] == 1
    assert stats["kpis"]["pro_rooms"] == 0
    assert stats["expenses_by_source_type"] == {"TEXT": 1, "PHOTO": 1, "METER": 1}
    assert stats["expense_confirmations"] == {"manual": 1, "auto": 1}
    assert stats["kpis"]["image_scans_used"] == 2
    # Dec 10, 2026 is Thursday -> weekday index 3, hour 14 UTC
    assert stats["peak_hours_heatmap"][3][14] >= 3
    assert stats["compare"]["deltas"]["period_active_users"]["previous"] == 1
    assert stats["compare"]["deltas"]["period_active_users"]["delta"] == 2

    # BR09: Zero PII leaked in stats
    stats_text = str(stats)
    for pii in ("P302", "Hao", "Lan", "Minh", "PII_SECRET_EXPENSE"):
        assert pii not in stats_text

    # CSV export (AF05) + BR09
    csv_text = await service.export_stats_csv(op_id, date(2026, 12, 8), date(2026, 12, 14))
    rows = list(csv.reader(io.StringIO(csv_text)))
    assert rows[0] == ["section", "period", "metric", "value"]
    for pii in ("P302", "Hao", "Lan", "Minh", "PII_SECRET_EXPENSE"):
        assert pii not in csv_text

    # Toggle room plan PRO -> FREE
    pro_res = await service.set_room_plan(op_id, room.room_id, "PRO")
    assert pro_res.plan_type == PlanType.PRO
    assert pro_res.scans_remaining == PRO_SCANS_QUOTA

    free_res = await service.set_room_plan(op_id, room.room_id, "FREE")
    assert free_res.plan_type == PlanType.FREE
    assert free_res.scans_remaining == FREE_SCANS_QUOTA

    with pytest.raises(NotFoundError):
        await service.set_room_plan(op_id, uuid.uuid4(), "PRO")

    async with uow_factory() as uow:
        db_room = await uow._require_session().get(Room, room.room_id)
        assert db_room is not None
        assert db_room.plan_type == PlanType.FREE
        assert db_room.scans_remaining == FREE_SCANS_QUOTA
        assert db_room.scans_reset_at is not None

        logs = list(
            (
                await uow._require_session().scalars(
                    select(OperatorAuditLog)
                    .where(OperatorAuditLog.operator_id == op_id)
                    .order_by(OperatorAuditLog.created_at)
                )
            ).all()
        )
        actions = [log.action for log in logs]
        assert actions == [
            "VIEW_STATS",
            "VIEW_STATS",
            "EXPORT_CSV",
            "SET_ROOM_PLAN",
            "SET_ROOM_PLAN",
        ]

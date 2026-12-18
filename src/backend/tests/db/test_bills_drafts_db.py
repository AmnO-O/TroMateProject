from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from app.adapters.image_ocr import ImageOCRResult
from app.adapters.image_store import LocalImageStore
from app.db.enums import ExpenseStatus, PlanType, SourceType, SplitType, UtilityType
from app.db.models import Category, Expense, ExpenseSplit
from app.repositories.utility_repository import UtilityRepository
from app.services.bill_and_draft_service import (
    BillAndDraftService,
    BillExpenseItemInput,
    DuplicateUtilityBillError,
    on_utility_expense_confirmed,
)
from app.services.errors import NotFoundError, PermissionDeniedError
from tests.db.conftest import pytestmark  # noqa: F401
from tests.db.helpers import CHAT_ID, make_room


async def test_utility_repository_upsert_and_duplicate_check(uow_factory) -> None:
    room = await make_room(uow_factory)

    async with uow_factory() as uow:
        repo = UtilityRepository(uow._session)
        first = await repo.upsert_setting(
            room.room_id, UtilityType.ELECTRICITY, unit_price=3500
        )
        assert first.unit_price == 3500 and first.last_reading is None

        # Partial upsert preserves existing unit_price
        second = await repo.upsert_setting(
            room.room_id,
            UtilityType.ELECTRICITY,
            last_reading=1200,
            last_billing_period="2026-11",
        )
        assert second.unit_price == 3500
        assert second.last_reading == 1200
        assert second.last_billing_period == "2026-11"
        assert len(await repo.list_settings(room.room_id)) == 1
        await uow.commit()


async def test_db_draft_lifecycle_and_scan_quota(uow_factory, tmp_path) -> None:
    await make_room(uow_factory)
    ocr = AsyncMock()
    ocr.extract.return_value = ImageOCRResult(
        status="OK",
        document_type="RECEIPT",
        engine_used="gemini:test",
        total_amount=180_000,
        merchant="Bách Hóa Xanh",
    )
    service = BillAndDraftService(
        uow_factory=uow_factory,
        ocr_adapter=ocr,
        image_store=LocalImageStore(tmp_path),
    )

    scan = await service.scan_receipt(CHAT_ID, 1, b"\xff\xd8\xff\xe0jpg-bytes", "image/jpeg")
    assert scan.scans_remaining == 9
    got_bytes, got_mime = await service.get_attachment_bytes(scan.attachment_id, 2)
    assert got_bytes == b"\xff\xd8\xff\xe0jpg-bytes" and got_mime == "image/jpeg"

    draft = await service.create_expense_or_draft(
        CHAT_ID,
        1,
        description="BHX",
        total_amount=180_000,
        receipt_attachment_id=scan.attachment_id,
        as_draft=True,
    )
    assert draft.status is ExpenseStatus.DRAFT

    with pytest.raises(PermissionDeniedError):
        await service.get_draft(CHAT_ID, 2, draft.expense_id)

    updated = await service.update_draft(
        CHAT_ID, 1, draft.expense_id, description="Bách Hóa Xanh Q10", total_amount=210_000
    )
    assert updated.total_amount == 210_000

    shared = await service.share_draft(CHAT_ID, 1, draft.expense_id)
    assert shared.status is ExpenseStatus.PENDING
    assert shared.review_deadline is None  # PHOTO source -> BR02 manual approval

    draft2 = await service.create_expense_or_draft(
        CHAT_ID, 1, description="Discard me", total_amount=50_000, as_draft=True
    )
    await service.discard_draft(CHAT_ID, 1, draft2.expense_id)
    with pytest.raises(NotFoundError):
        await service.get_draft(CHAT_ID, 1, draft2.expense_id)


async def test_db_uc04_meter_duplicate_and_uc11_ledger_cap(uow_factory, tmp_path) -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    room = await make_room(uow_factory)
    ocr = AsyncMock()
    ocr.extract.return_value = ImageOCRResult(
        status="OK",
        document_type="ELECTRICITY_METER",
        engine_used="gemini:meter",
        meter_reading=250,
    )
    service = BillAndDraftService(
        uow_factory=uow_factory,
        ocr_adapter=ocr,
        image_store=LocalImageStore(tmp_path),
        now_fn=lambda: now,
    )

    # Regular member (telegram_user_id=2) configures & scans meter
    await service.upsert_utility_setting(
        CHAT_ID, 2, UtilityType.ELECTRICITY, unit_price=3500, last_reading=200
    )
    scan = await service.scan_utility_meter(
        CHAT_ID, 2, UtilityType.ELECTRICITY, "2026-12", b"\xff\xd8\xff\xe0meter", "image/jpeg"
    )
    assert scan.calculated_total == 175_000

    created = await service.commit_bill_expenses(
        CHAT_ID,
        2,
        "2026-12",
        [
            BillExpenseItemInput(
                description="Điện T12",
                utility_type=UtilityType.ELECTRICITY,
                curr_reading=250,
            )
        ],
        attachment_id=scan.attachment_id,
    )
    assert created[0].status is ExpenseStatus.PENDING and created[0].review_deadline is None

    with pytest.raises(DuplicateUtilityBillError):
        await service.scan_utility_meter(
            CHAT_ID, 3, UtilityType.ELECTRICITY, "2026-12", b"\xff\xd8\xff\xe0meter2", "image/jpeg"
        )

    async with uow_factory() as uow:
        exp = await uow.expenses.get(created[0].expense_id)
        assert exp is not None
        await on_utility_expense_confirmed(uow, exp)
        # Seed a custom category + old settled + old pending expense for UC11 check
        custom_cat = Category(room_id=room.room_id, name="Pet Care", is_default=False)
        uow._session.add(custom_cat)
        await uow.flush()

        old_settled = Expense(
            room_id=room.room_id,
            category_id=custom_cat.id,
            created_by_member_id=room.rep.member_id,
            payer_member_id=room.rep.member_id,
            description="Old settled",
            total_amount=100_000,
            split_type=SplitType.EQUAL,
            status=ExpenseStatus.CONFIRMED,
            source_type=SourceType.TEXT,
            created_at=now - timedelta(days=45),
            confirmed_at=now - timedelta(days=45),
            splits=[ExpenseSplit(member_id=room.rep.member_id, share_amount=100_000)],
        )
        recent_settled = Expense(
            room_id=room.room_id,
            category_id=custom_cat.id,
            created_by_member_id=room.rep.member_id,
            payer_member_id=room.rep.member_id,
            description="Recent custom",
            total_amount=90_000,
            split_type=SplitType.EQUAL,
            status=ExpenseStatus.CONFIRMED,
            source_type=SourceType.TEXT,
            created_at=now - timedelta(days=3),
            confirmed_at=now - timedelta(days=3),
            splits=[ExpenseSplit(member_id=room.rep.member_id, share_amount=90_000)],
        )
        await uow.expenses.add(old_settled)
        await uow.expenses.add(recent_settled)
        await uow.commit()

    settings = await service.get_utility_settings(CHAT_ID, 2)
    assert settings[0].last_reading == 250 and settings[0].last_billing_period == "2026-12"

    ledger_free = await service.get_filtered_ledger(CHAT_ID, 1, days=60)
    assert ledger_free.history_limited is True
    assert ledger_free.total_confirmed_spending == 90_000
    assert [e.description for e in ledger_free.expenses] == ["Điện T12", "Recent custom"]

    async with uow_factory() as uow:
        db_room = await uow.rooms.get_room(room.room_id)
        assert db_room is not None
        db_room.plan_type = PlanType.PRO
        await uow.commit()

    ledger_pro = await service.get_filtered_ledger(CHAT_ID, 1, days=60)
    assert ledger_pro.history_limited is False
    assert len(ledger_pro.expenses) == 3

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.adapters.image_ocr import ImageOCRResult, InvoiceLineItem
from app.adapters.image_store import LocalImageStore
from app.api import bills
from app.db.enums import (
    DEFAULT_CATEGORIES,
    ExpenseStatus,
    MemberRole,
    MemberStatus,
    PlanType,
    SourceType,
    SplitType,
    UtilityType,
)
from app.db.models import (
    Attachment,
    Category,
    Expense,
    ExpenseApproval,
    ExpenseSplit,
    LedgerEntry,
    Room,
    RoomMember,
    RoomUtilitySetting,
    User,
)
from app.repositories.utility_repository import CategorySpendRow, UtilityRepository
from app.services.bill_and_draft_service import (
    BillAndDraftService,
    BillExpenseItemInput,
    DuplicateUtilityBillError,
    on_utility_expense_confirmed,
)
from app.services.errors import NotFoundError, PermissionDeniedError, ValidationError
from tests.helpers import base_fields, sign_fields

# ---------------------------------------------------------------------------
# In-memory test doubles for UnitOfWork & Repositories
# ---------------------------------------------------------------------------


@dataclass
class InMemoryStore:
    rooms: dict[uuid.UUID, Room] = field(default_factory=dict)
    users: dict[uuid.UUID, User] = field(default_factory=dict)
    members: dict[uuid.UUID, RoomMember] = field(default_factory=dict)
    categories: dict[uuid.UUID, Category] = field(default_factory=dict)
    expenses: dict[uuid.UUID, Expense] = field(default_factory=dict)
    approvals: dict[tuple[uuid.UUID, uuid.UUID], ExpenseApproval] = field(default_factory=dict)
    attachments: dict[uuid.UUID, Attachment] = field(default_factory=dict)
    utility_settings: dict[tuple[uuid.UUID, UtilityType], RoomUtilitySetting] = field(
        default_factory=dict
    )
    ledger_entries: list[LedgerEntry] = field(default_factory=list)
    deliveries: list[Any] = field(default_factory=list)


class FakeRoomRepo:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def get_room(self, room_id: uuid.UUID) -> Room | None:
        return self._s.rooms.get(room_id)

    async def get_room_by_chat_id(self, telegram_chat_id: int, *, for_update=False) -> Room | None:
        return next(
            (r for r in self._s.rooms.values() if r.telegram_chat_id == telegram_chat_id),
            None,
        )

    async def try_consume_scan(self, room_id: uuid.UUID) -> bool:
        room = self._s.rooms.get(room_id)
        if room is None or room.scans_remaining <= 0:
            return False
        room.scans_remaining -= 1
        return True

    async def get_category(self, category_id: uuid.UUID) -> Category | None:
        return self._s.categories.get(category_id)

    async def get_category_by_name(self, room_id: uuid.UUID, name: str) -> Category | None:
        target = name.strip().lower()
        return next(
            (
                c
                for c in self._s.categories.values()
                if c.room_id == room_id and c.name.strip().lower() == target
            ),
            None,
        )

    async def list_categories(
        self, room_id: uuid.UUID, *, include_archived: bool = False
    ) -> list[Category]:
        return [
            c
            for c in self._s.categories.values()
            if c.room_id == room_id and (include_archived or not c.is_archived)
        ]


class FakeExpenseRepo:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def get(self, expense_id: uuid.UUID, *, for_update: bool = False) -> Expense | None:
        return self._s.expenses.get(expense_id)

    async def get_by_attachment(self, attachment_id: uuid.UUID) -> Expense | None:
        return next(
            (e for e in self._s.expenses.values() if e.receipt_attachment_id == attachment_id),
            None,
        )

    async def add(self, expense: Expense) -> Expense:
        if expense.id is None:
            expense.id = uuid.uuid4()
        if expense.version is None:
            expense.version = 1
        if expense.created_at is None:
            expense.created_at = datetime.now(UTC)
        if expense.auto_confirm_disabled is None:
            expense.auto_confirm_disabled = False
        self._s.expenses[expense.id] = expense
        for appr in expense.approvals:
            if appr.id is None:
                appr.id = uuid.uuid4()
            appr.expense_id = expense.id
            self._s.approvals[(expense.id, appr.member_id)] = appr
        return expense

    async def replace_splits(self, expense: Expense, splits: list[ExpenseSplit]) -> None:
        expense.splits = list(splits)

    async def update_if_version(
        self,
        expense_id: uuid.UUID,
        expected_version: int,
        *,
        expected_statuses: list[ExpenseStatus] | None = None,
        **values: Any,
    ) -> bool:
        expense = self._s.expenses.get(expense_id)
        if expense is None or expense.version != expected_version:
            return False
        if expected_statuses and expense.status not in expected_statuses:
            return False
        for key, val in values.items():
            setattr(expense, key, val)
        expense.version += 1
        return True

    async def upsert_approval(
        self,
        *,
        expense_id: uuid.UUID,
        member_id: uuid.UUID,
        decision: Any,
        expense_version: int,
        reason_code: Any = None,
        reason_note: str | None = None,
    ) -> ExpenseApproval:
        appr = ExpenseApproval(
            id=uuid.uuid4(),
            expense_id=expense_id,
            member_id=member_id,
            decision=decision,
            expense_version=expense_version,
            reason_code=reason_code,
            reason_note=reason_note,
            voted_at=datetime.now(UTC),
        )
        self._s.approvals[(expense_id, member_id)] = appr
        expense = self._s.expenses[expense_id]
        expense.approvals = [
            a for a in expense.approvals if a.member_id != member_id
        ] + [appr]
        return appr

    def enqueue(self, expense: Expense, kind: str = "card", **kwargs: Any) -> None:
        self._s.deliveries.append((expense.id, kind, kwargs))


class FakeLedgerRepo:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def append_many(self, entries: Any) -> list[LedgerEntry]:
        items = list(entries)
        self._s.ledger_entries.extend(items)
        return items


class FakeUtilityRepo:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def get_setting(
        self, room_id: uuid.UUID, utility_type: UtilityType
    ) -> RoomUtilitySetting | None:
        return self._s.utility_settings.get((room_id, utility_type))

    async def list_settings(self, room_id: uuid.UUID) -> list[RoomUtilitySetting]:
        return [
            s for (rid, _), s in sorted(self._s.utility_settings.items(), key=lambda kv: kv[0][1])
            if rid == room_id
        ]

    async def upsert_setting(
        self,
        room_id: uuid.UUID,
        utility_type: UtilityType,
        *,
        unit_price: int | None = None,
        last_reading: int | None = None,
        last_billing_period: str | None = None,
    ) -> RoomUtilitySetting:
        key = (room_id, utility_type)
        existing = self._s.utility_settings.get(key)
        if existing is None:
            existing = RoomUtilitySetting(
                id=uuid.uuid4(),
                room_id=room_id,
                utility_type=utility_type,
                unit_price=unit_price,
                last_reading=last_reading,
                last_billing_period=last_billing_period,
                updated_at=datetime.now(UTC),
            )
            self._s.utility_settings[key] = existing
        else:
            if unit_price is not None:
                existing.unit_price = unit_price
            if last_reading is not None:
                existing.last_reading = last_reading
            if last_billing_period is not None:
                existing.last_billing_period = last_billing_period
            existing.updated_at = datetime.now(UTC)
        return existing

    async def add_attachment(self, attachment: Attachment) -> Attachment:
        if attachment.id is None:
            attachment.id = uuid.uuid4()
        self._s.attachments[attachment.id] = attachment
        return attachment

    async def get_attachment(self, attachment_id: uuid.UUID) -> Attachment | None:
        return self._s.attachments.get(attachment_id)

    async def find_duplicate_utility_bill(
        self, room_id: uuid.UUID, utility_type: UtilityType, billing_period: str
    ) -> Expense | None:
        for exp in self._s.expenses.values():
            if (
                exp.room_id == room_id
                and exp.utility_type == utility_type
                and exp.billing_period == billing_period
                and exp.status in {ExpenseStatus.PENDING, ExpenseStatus.CONFIRMED}
            ):
                return exp
        return None

    async def delete_draft(self, expense: Expense) -> None:
        self._s.expenses.pop(expense.id, None)

    async def list_filtered_expenses(
        self,
        room_id: uuid.UUID,
        *,
        period_label: str | None = None,
        period_start: datetime | None = None,
        period_end: datetime | None = None,
        category_id: uuid.UUID | None = None,
        status: ExpenseStatus | None = None,
        settled_since: datetime | None = None,
        limit: int = 50,
    ) -> list[Expense]:
        out: list[Expense] = []
        for exp in self._s.expenses.values():
            if exp.room_id != room_id or exp.status == ExpenseStatus.DRAFT:
                continue
            if category_id is not None and exp.category_id != category_id:
                continue
            if status is not None and exp.status != status:
                continue
            eff_ts = exp.confirmed_at or exp.cancelled_at or exp.created_at
            if period_start is not None and period_end is not None:
                if exp.billing_period is not None:
                    if exp.billing_period != period_label:
                        continue
                elif not (period_start <= eff_ts < period_end):
                    continue
            if settled_since is not None and exp.status not in {
                ExpenseStatus.PENDING,
                ExpenseStatus.DISPUTED,
            }:
                if eff_ts < settled_since:
                    continue
            out.append(exp)
        out.sort(key=lambda e: (e.created_at, str(e.id)), reverse=True)
        return out[:limit]

    async def aggregate_category_spending(
        self,
        room_id: uuid.UUID,
        *,
        since: datetime,
        until: datetime,
        settled_since: datetime | None = None,
    ) -> list[CategorySpendRow]:
        effective_since = max(since, settled_since) if settled_since is not None else since
        if effective_since >= until:
            return []
        totals: dict[uuid.UUID, int] = {}
        counts: dict[uuid.UUID, int] = {}
        for exp in self._s.expenses.values():
            if (
                exp.room_id == room_id
                and exp.status == ExpenseStatus.CONFIRMED
                and exp.confirmed_at is not None
                and effective_since <= exp.confirmed_at < until
            ):
                totals[exp.category_id] = totals.get(exp.category_id, 0) + exp.total_amount
                counts[exp.category_id] = counts.get(exp.category_id, 0) + 1
        rows = [
            CategorySpendRow(
                category_id=cid,
                category_name=self._s.categories[cid].name,
                total_amount=amt,
                expense_count=counts[cid],
            )
            for cid, amt in totals.items()
        ]
        rows.sort(key=lambda r: (-r.total_amount, r.category_name))
        return rows


class FakeSession:
    def __init__(self, store: InMemoryStore) -> None:
        self.store = store


class FakeUnitOfWork:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store
        self._session = FakeSession(store)
        self.rooms = FakeRoomRepo(store)
        self.expenses = FakeExpenseRepo(store)
        self.ledger = FakeLedgerRepo(store)
        self.committed = False

    async def __aenter__(self) -> FakeUnitOfWork:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def flush(self) -> None:
        return None


@pytest.fixture(autouse=True)
def _patch_utility_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use FakeUtilityRepo when BillAndDraftService opens UtilityRepository(FakeSession)."""

    def open_repo(session: Any) -> Any:
        if isinstance(session, FakeSession):
            return FakeUtilityRepo(session.store)
        return UtilityRepository(session)

    # Patch the imported names: a patched ``__new__`` cannot be restored and breaks later tests.
    for service in ("bill_and_draft_service", "expense_service"):
        monkeypatch.setattr(f"app.services.{service}.UtilityRepository", open_repo)


def _seed_room(
    *,
    chat_id: int = -1001,
    plan_type: PlanType = PlanType.FREE,
    review_timeout_minutes: int | None = 1440,
    now: datetime | None = None,
) -> tuple[InMemoryStore, Room, list[RoomMember], dict[str, Category]]:
    store = InMemoryStore()
    room_id = uuid.uuid4()
    room = Room(
        id=room_id,
        telegram_chat_id=chat_id,
        name="P302",
        plan_type=plan_type,
        scans_remaining=10,
        scans_reset_at=None,
        ocr_error_count_window=0,
        ocr_error_window_start=None,
        review_timeout_minutes=review_timeout_minutes,
        members=[],
    )
    store.rooms[room_id] = room

    members: list[RoomMember] = []
    for tg_id, name, role in [
        (123456789, "Hao", MemberRole.ROOM_REP),
        (222, "Lan", MemberRole.MEMBER),
        (333, "Minh", MemberRole.MEMBER),
    ]:
        user = User(
            id=uuid.uuid4(),
            telegram_user_id=tg_id,
            username=name.lower(),
            display_name=name,
        )
        member = RoomMember(
            id=uuid.uuid4(),
            room_id=room_id,
            user_id=user.id,
            user=user,
            role=role,
            status=MemberStatus.ACTIVE,
            joined_at=now or datetime.now(UTC),
        )
        store.users[user.id] = user
        store.members[member.id] = member
        room.members.append(member)
        members.append(member)

    cats: dict[str, Category] = {}
    for cat_name in DEFAULT_CATEGORIES:
        cat = Category(
            id=uuid.uuid4(),
            room_id=room_id,
            name=cat_name,
            is_default=True,
            is_archived=False,
        )
        store.categories[cat.id] = cat
        cats[cat_name] = cat

    return store, room, members, cats


# ---------------------------------------------------------------------------
# Service unit tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_receipt_scan_quota_and_rate_limit(tmp_path) -> None:
    clock = [datetime(2026, 12, 14, 10, 0, tzinfo=UTC)]
    store, room, members, _ = _seed_room(now=clock[0])
    ocr = AsyncMock()
    image_store = LocalImageStore(tmp_path)
    service = BillAndDraftService(
        uow_factory=lambda: FakeUnitOfWork(store),
        ocr_adapter=ocr,
        image_store=image_store,
        now_fn=lambda: clock[0],
    )

    # 1. OK scan deducts 1 scan and stores attachment
    ocr.extract.return_value = ImageOCRResult(
        status="OK",
        document_type="RECEIPT",
        engine_used="gemini:test",
        total_amount=150_000,
        merchant="WinMart",
        line_items=[InvoiceLineItem("Sữa", 150_000, "Groceries")],
        confidence=0.95,
    )
    res_ok = await service.scan_receipt(
        -1001, 123456789, b"\xff\xd8\xff\xe0fake-jpeg", "image/jpeg"
    )
    assert res_ok.status == "OK"
    assert res_ok.counts_towards_quota is True
    assert res_ok.scans_remaining == 9
    assert res_ok.total_amount == 150_000
    assert res_ok.category_name == "Groceries"

    # Private image streaming works for member, 403 for outsider
    data, mime = await service.get_attachment_bytes(res_ok.attachment_id, 222)
    assert data == b"\xff\xd8\xff\xe0fake-jpeg" and mime == "image/jpeg"
    with pytest.raises(PermissionDeniedError):
        await service.get_attachment_bytes(res_ok.attachment_id, 999999)

    # 2. PARTIAL scan deducts 1 scan
    ocr.extract.return_value = ImageOCRResult(
        status="PARTIAL",
        document_type="RECEIPT",
        engine_used="gemini:test",
        total_amount=None,
        missing_fields=["total_amount"],
    )
    res_partial = await service.scan_receipt(
        -1001, 123456789, b"\xff\xd8\xff\xe0fake-jpeg-2", "image/jpeg"
    )
    assert res_partial.scans_remaining == 8

    # 3. 5 UNREADABLE / NOT_EXPENSE_DOC scans do NOT deduct scans_remaining, 6th is rate-limited
    for idx in range(5):
        ocr.extract.return_value = ImageOCRResult(
            status="NOT_EXPENSE_DOC" if idx % 2 else "UNREADABLE",
            document_type="RECEIPT",
            engine_used="gemini:test",
        )
        bad = await service.scan_receipt(-1001, 123456789, b"\xff\xd8\xff\xe0blur", "image/jpeg")
        assert bad.counts_towards_quota is False
        assert bad.scans_remaining == 8
    assert room.ocr_error_count_window == 5

    with pytest.raises(ValidationError) as exc_rate:
        await service.scan_receipt(-1001, 123456789, b"\xff\xd8\xff\xe0blur-6", "image/jpeg")
    assert exc_rate.value.code == "OCR_RATE_LIMITED"

    # After 1 hour + 1 second, rate limit window resets
    clock[0] += timedelta(hours=1, seconds=1)
    ocr.extract.return_value = ImageOCRResult(
        status="OK",
        document_type="RECEIPT",
        engine_used="gemini:test",
        total_amount=50_000,
    )
    after_wait = await service.scan_receipt(
        -1001, 123456789, b"\xff\xd8\xff\xe0good", "image/jpeg"
    )
    assert after_wait.scans_remaining == 7
    assert room.ocr_error_count_window == 0

    # 4. Exhaust remaining 7 scans -> SCAN_QUOTA_EXHAUSTED with reset date
    room.scans_remaining = 0
    with pytest.raises(ValidationError) as exc_quota:
        await service.scan_receipt(-1001, 123456789, b"\xff\xd8\xff\xe0good", "image/jpeg")
    assert exc_quota.value.code == "SCAN_QUOTA_EXHAUSTED"
    assert "01/01/2027" in exc_quota.value.message

    # Advance into Jan 2027 -> quota resets to 10 -> deducts 1 -> 9
    clock[0] = datetime(2027, 1, 1, 0, 5, tzinfo=UTC)
    reset_scan = await service.scan_receipt(-1001, 123456789, b"\xff\xd8\xff\xe0jan", "image/jpeg")
    assert reset_scan.scans_remaining == 9

    # 5. Pro room ignores scans_remaining == 0
    room.plan_type = PlanType.PRO
    room.scans_remaining = 0
    pro_scan = await service.scan_receipt(-1001, 123456789, b"\xff\xd8\xff\xe0pro", "image/jpeg")
    assert pro_scan.scans_remaining is None


@pytest.mark.asyncio
async def test_create_expense_br01_br02_br05_and_draft_lifecycle(tmp_path) -> None:
    clock = [datetime(2026, 12, 14, 12, 0, tzinfo=UTC)]
    store, room, members, cats = _seed_room(review_timeout_minutes=None, now=clock[0])
    rep, lan, minh = members
    service = BillAndDraftService(
        uow_factory=lambda: FakeUnitOfWork(store),
        image_store=LocalImageStore(tmp_path),
        now_fn=lambda: clock[0],
    )

    # BR01: payer != creator raises ValidationError
    with pytest.raises(ValidationError) as exc_br01:
        await service.create_expense_or_draft(
            -1001,
            123456789,
            description="Cơm",
            total_amount=90_000,
            payer_member_id=lan.id,
        )
    assert exc_br01.value.code == "BR01_PAYER_MUST_BE_CREATOR"

    # BR05: EQUAL deterministic remainder absorption (100_000 / 3 -> payer Hao gets 33_334)
    eq = await service.create_expense_or_draft(
        -1001,
        123456789,
        description="Ăn tối",
        total_amount=100_000,
        category_id=cats["Food & Drinks"].id,
        split_type=SplitType.EQUAL,
    )
    assert eq.status == ExpenseStatus.PENDING
    assert eq.review_deadline is None  # room has no window yet
    assert {s.member_id: s.share_amount for s in eq.splits} == {
        rep.id: 33_334,
        lan.id: 33_333,
        minh.id: 33_333,
    }

    # BR05: CUSTOM_RATIO with remainder absorption
    ratio = await service.create_expense_or_draft(
        -1001,
        123456789,
        description="Chia tỷ lệ",
        total_amount=100_001,
        category_id=cats["Groceries"].id,
        split_type=SplitType.CUSTOM_RATIO,
        shares={rep.id: 5000, lan.id: 3000, minh.id: 2000},
    )
    assert sum(s.share_amount for s in ratio.splits) == 100_001
    assert all(s.share_amount > 0 for s in ratio.splits)

    # DB Draft lifecycle + creator-only + BR03 latching at share_draft time
    draft = await service.create_expense_or_draft(
        -1001,
        123456789,
        description="Nháp siêu thị",
        total_amount=200_000,
        category_id=cats["Groceries"].id,
        as_draft=True,
    )
    assert draft.status == ExpenseStatus.DRAFT

    with pytest.raises(PermissionDeniedError):
        await service.get_draft(-1001, 222, draft.expense_id)
    with pytest.raises(PermissionDeniedError):
        await service.update_draft(-1001, 222, draft.expense_id, description="Hack")
    with pytest.raises(PermissionDeniedError):
        await service.share_draft(-1001, 222, draft.expense_id)
    with pytest.raises(PermissionDeniedError):
        await service.discard_draft(-1001, 222, draft.expense_id)

    updated = await service.update_draft(
        -1001,
        123456789,
        draft.expense_id,
        description="Siêu thị BigC",
        total_amount=300_000,
        split_type=SplitType.CUSTOM_AMOUNT,
        shares={rep.id: 100_000, lan.id: 100_000, minh.id: 100_000},
    )
    assert updated.description == "Siêu thị BigC" and updated.total_amount == 300_000

    # Room adopts a 720-min window AFTER draft creation -> share_draft latches 720 min
    room.review_timeout_minutes = 720
    shared = await service.share_draft(-1001, 123456789, draft.expense_id)
    assert shared.status == ExpenseStatus.PENDING
    assert shared.review_window_minutes == 720
    assert shared.review_deadline == clock[0] + timedelta(minutes=720)

    # Discard another draft
    draft2 = await service.create_expense_or_draft(
        -1001, 123456789, description="Nháp bỏ", total_amount=50_000, as_draft=True
    )
    await service.discard_draft(-1001, 123456789, draft2.expense_id)
    with pytest.raises(NotFoundError):
        await service.get_draft(-1001, 123456789, draft2.expense_id)


@pytest.mark.asyncio
async def test_uc04_utility_meter_and_landlord_invoice(tmp_path) -> None:
    store, room, members, cats = _seed_room(review_timeout_minutes=1440)
    rep_id = 123456789
    ocr = AsyncMock()
    service = BillAndDraftService(
        uow_factory=lambda: FakeUnitOfWork(store),
        ocr_adapter=ocr,
        image_store=LocalImageStore(tmp_path),
    )

    # The Room Rep can scan a meter even before settings exist (AF02/AF03)
    ocr.extract.return_value = ImageOCRResult(
        status="OK",
        document_type="ELECTRICITY_METER",
        engine_used="gemini:meter",
        meter_reading=1250,
    )
    first_scan = await service.scan_utility_meter(
        -1001, rep_id, UtilityType.ELECTRICITY, "2026-12", b"\xff\xd8\xff\xe0meter1", "image/jpeg"
    )
    assert first_scan.curr_reading == 1250
    assert first_scan.missing_prev_reading is True
    assert first_scan.missing_unit_price is True
    assert first_scan.calculated_total is None

    # The Room Rep updates the utility setting (prev=1200, unit_price=3500)
    setting = await service.upsert_utility_setting(
        -1001, rep_id, UtilityType.ELECTRICITY, unit_price=3500, last_reading=1200
    )
    assert setting.unit_price == 3500 and setting.last_reading == 1200

    # AF04: curr_reading < prev_reading flagged as invalid_reading
    ocr.extract.return_value = ImageOCRResult(
        status="OK",
        document_type="ELECTRICITY_METER",
        engine_used="gemini:meter",
        meter_reading=1100,
    )
    bad_reading = await service.scan_utility_meter(
        -1001, rep_id, UtilityType.ELECTRICITY, "2026-12", b"\xff\xd8\xff\xe0meter2", "image/jpeg"
    )
    assert bad_reading.invalid_reading is True
    assert bad_reading.consumption is None

    # Valid scan computes consumption = 50, total = 175_000
    ocr.extract.return_value = ImageOCRResult(
        status="OK",
        document_type="ELECTRICITY_METER",
        engine_used="gemini:meter",
        meter_reading=1250,
    )
    ok_scan = await service.scan_utility_meter(
        -1001, rep_id, UtilityType.ELECTRICITY, "2026-12", b"\xff\xd8\xff\xe0meter3", "image/jpeg"
    )
    assert ok_scan.consumption == 50 and ok_scan.calculated_total == 175_000

    # Commit meter expense -> PENDING with review_deadline=None (BR02)
    committed = await service.commit_bill_expenses(
        -1001,
        rep_id,
        "2026-12",
        [
            BillExpenseItemInput(
                description="Tiền điện T12",
                utility_type=UtilityType.ELECTRICITY,
                prev_reading=1200,
                curr_reading=1250,
                unit_price=3500,
            )
        ],
        attachment_id=ok_scan.attachment_id,
    )
    assert len(committed) == 1
    assert committed[0].total_amount == 175_000
    assert committed[0].status == ExpenseStatus.PENDING
    assert committed[0].review_deadline is None
    assert committed[0].source_type == SourceType.METER

    # AF05: duplicate electricity bill for 2026-12 blocked BEFORE consuming scan quota
    scans_before = room.scans_remaining
    with pytest.raises(DuplicateUtilityBillError) as exc_dup:
        await service.scan_utility_meter(
            -1001, rep_id, UtilityType.ELECTRICITY, "2026-12", b"\xff\xd8\xff\xe0dup", "image/jpeg"
        )
    assert exc_dup.value.existing_expense_id == committed[0].expense_id
    assert room.scans_remaining == scans_before

    # UC04 post-condition on confirmation updates last_reading & last_billing_period
    exp_row = store.expenses[committed[0].expense_id]
    async with FakeUnitOfWork(store) as uow:
        await on_utility_expense_confirmed(uow, exp_row)
    updated_settings = await service.get_utility_settings(-1001, 222)
    elec = next(s for s in updated_settings if s.utility_type == UtilityType.ELECTRICITY)
    assert elec.last_reading == 1250 and elec.last_billing_period == "2026-12"

    # Combined landlord invoice scan + split-by-category commit
    ocr.extract.return_value = ImageOCRResult(
        status="OK",
        document_type="LANDLORD_INVOICE",
        engine_used="gemini:receipt",
        total_amount=4_300_000,
        merchant="Cô Chủ Trọ",
        line_items=[
            InvoiceLineItem("Tiền phòng T12", 4_000_000, "Rent", utility_type="RENT"),
            InvoiceLineItem(
                "Tiền nước T12",
                300_000,
                "Utilities",
                utility_type="WATER",
                prev_reading=10,
                curr_reading=25,
                unit_price=20_000,
            ),
        ],
    )
    inv = await service.scan_landlord_invoice(
        -1001, rep_id, "2026-12", b"\x89PNG\r\n\x1a\ninv", "image/png"
    )
    assert inv.combined_rent_category_id == cats["Rent"].id
    assert len(inv.items) == 2

    inv_committed = await service.commit_bill_expenses(
        -1001,
        rep_id,
        "2026-12",
        [
            BillExpenseItemInput(
                description=line.description,
                amount=line.amount,
                category_id=line.category_id,
                utility_type=line.utility_type,
                prev_reading=line.prev_reading,
                curr_reading=line.curr_reading,
                unit_price=line.unit_price,
            )
            for line in inv.items
        ],
        attachment_id=inv.attachment_id,
    )
    assert len(inv_committed) == 2
    assert all(
        e.review_deadline is None and e.status == ExpenseStatus.PENDING for e in inv_committed
    )


@pytest.mark.asyncio
async def test_uc04_is_refused_to_a_member_who_is_not_the_room_rep(tmp_path) -> None:
    """SYS-DEF-02: Lan (222) cannot scan, record bills or change tariffs; nothing is written."""

    store, room, _, _ = _seed_room()
    ocr = AsyncMock()
    service = BillAndDraftService(
        uow_factory=lambda: FakeUnitOfWork(store),
        ocr_adapter=ocr,
        image_store=LocalImageStore(tmp_path),
    )
    scans_before = room.scans_remaining
    photo = (b"\xff\xd8\xff\xe0meter", "image/jpeg")
    bill = BillExpenseItemInput(
        description="Tiền điện", utility_type=UtilityType.ELECTRICITY, amount=100_000
    )
    calls = (
        lambda: service.scan_utility_meter(-1001, 222, UtilityType.ELECTRICITY, "2026-12", *photo),
        lambda: service.scan_landlord_invoice(-1001, 222, "2026-12", *photo),
        lambda: service.upsert_utility_setting(
            -1001, 222, UtilityType.ELECTRICITY, unit_price=1, last_reading=1
        ),
        lambda: service.commit_bill_expenses(-1001, 222, "2026-12", [bill]),
    )
    for call in calls:
        with pytest.raises(PermissionDeniedError):
            await call()
    ocr.extract.assert_not_awaited()
    assert room.scans_remaining == scans_before
    assert store.expenses == {}
    assert await service.get_utility_settings(-1001, 222) == []


@pytest.mark.asyncio
async def test_uc11_filtered_ledger_free_30d_cap_and_historical_image_access(tmp_path) -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    store, room, members, cats = _seed_room(now=now)
    rep, lan, _ = members

    # Add a custom category
    custom_cat = Category(
        id=uuid.uuid4(),
        room_id=room.id,
        name="Thú cưng",
        is_default=False,
        is_archived=False,
    )
    store.categories[custom_cat.id] = custom_cat

    # Old CONFIRMED (45 days ago -> hidden on FREE)
    old_confirmed = Expense(
        id=uuid.uuid4(),
        room_id=room.id,
        category_id=cats["Groceries"].id,
        created_by_member_id=rep.id,
        payer_member_id=rep.id,
        description="Cũ đã xác nhận",
        total_amount=500_000,
        split_type=SplitType.EQUAL,
        status=ExpenseStatus.CONFIRMED,
        source_type=SourceType.TEXT,
        created_at=now - timedelta(days=45),
        confirmed_at=now - timedelta(days=45),
        splits=[ExpenseSplit(member_id=rep.id, share_amount=500_000)],
    )
    # Old PENDING (45 days ago -> ALWAYS visible even on FREE!)
    old_pending = Expense(
        id=uuid.uuid4(),
        room_id=room.id,
        category_id=cats["Rent"].id,
        created_by_member_id=rep.id,
        payer_member_id=rep.id,
        description="Chưa duyệt từ tháng trước",
        total_amount=1_000_000,
        split_type=SplitType.EQUAL,
        status=ExpenseStatus.PENDING,
        source_type=SourceType.TEXT,
        created_at=now - timedelta(days=45),
        splits=[ExpenseSplit(member_id=lan.id, share_amount=1_000_000)],
    )
    # Recent CONFIRMED in custom category (5 days ago -> visible + in breakdown)
    recent_custom = Expense(
        id=uuid.uuid4(),
        room_id=room.id,
        category_id=custom_cat.id,
        created_by_member_id=rep.id,
        payer_member_id=rep.id,
        description="Cát mèo",
        total_amount=250_000,
        split_type=SplitType.EQUAL,
        status=ExpenseStatus.CONFIRMED,
        source_type=SourceType.TEXT,
        created_at=now - timedelta(days=5),
        confirmed_at=now - timedelta(days=5),
        splits=[
            ExpenseSplit(member_id=rep.id, share_amount=125_000),
            ExpenseSplit(member_id=lan.id, share_amount=125_000),
        ],
    )
    for exp in (old_confirmed, old_pending, recent_custom):
        store.expenses[exp.id] = exp

    service = BillAndDraftService(
        uow_factory=lambda: FakeUnitOfWork(store),
        image_store=LocalImageStore(tmp_path),
        now_fn=lambda: now,
    )

    # Request >30 days on FREE room -> history_limited=True, old confirmed hidden, old pending kept
    free_ledger = await service.get_filtered_ledger(-1001, 222, days=60)
    assert free_ledger.history_limited is True
    ids = {e.expense_id for e in free_ledger.expenses}
    assert old_confirmed.id not in ids
    assert old_pending.id in ids
    assert recent_custom.id in ids
    assert free_ledger.total_confirmed_spending == 250_000
    assert free_ledger.category_breakdown[0].category_name == "Thú cưng"

    # Upgrade to PRO -> days=60 returns old_confirmed too and history_limited=False
    room.plan_type = PlanType.PRO
    pro_ledger = await service.get_filtered_ledger(-1001, 222, days=60)
    assert pro_ledger.history_limited is False
    assert old_confirmed.id in {e.expense_id for e in pro_ledger.expenses}

    # Historical LEFT member can still read private room images, non-member gets 403
    lan.status = MemberStatus.LEFT
    img_store = service._image_store
    stored = await img_store.put(
        f"rooms/{room.id}/receipt/abc.jpg", b"\xff\xd8\xff\xe0imgbytes", "image/jpeg"
    )
    att = Attachment(
        id=uuid.uuid4(),
        room_id=room.id,
        uploaded_by_member_id=rep.id,
        object_key=stored.object_key,
        content_type=stored.content_type,
        size_bytes=stored.size_bytes,
        sha256_hash=stored.sha256_hash,
    )
    store.attachments[att.id] = att
    got_bytes, _ = await service.get_attachment_bytes(att.id, 222)
    assert got_bytes == b"\xff\xd8\xff\xe0imgbytes"


# ---------------------------------------------------------------------------
# FastAPI Router HTTP tests (mounted under /api/miniapp)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bills_router_endpoints_end_to_end(settings, tmp_path) -> None:
    store, room, members, cats = _seed_room(chat_id=-100)
    ocr = AsyncMock()
    ocr.extract.return_value = ImageOCRResult(
        status="OK",
        document_type="RECEIPT",
        engine_used="gemini:test",
        total_amount=120_000,
        merchant="Circle K",
    )
    bill_service = BillAndDraftService(
        uow_factory=lambda: FakeUnitOfWork(store),
        ocr_adapter=ocr,
        image_store=LocalImageStore(tmp_path),
    )

    test_app = FastAPI()
    test_app.state.settings = settings
    test_app.state.bill_and_draft_service = bill_service
    engine = AsyncMock()
    engine.wake_delivery = Mock()
    test_app.state.bot_engine = engine
    test_app.include_router(bills.router, prefix="/api/miniapp")

    init_rep = sign_fields(base_fields(start_param="room_-100"), settings.telegram_bot_token)
    outsider_fields = base_fields(start_param="room_-100")
    outsider_fields["user"] = '{"id":999999,"first_name":"Mallory"}'
    init_outsider = sign_fields(outsider_fields, settings.telegram_bot_token)

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        # 1. Receipt scan multipart upload
        scan_res = await client.post(
            "/api/miniapp/expenses/receipt-scan",
            headers={"X-Telegram-Init-Data": init_rep},
            files={"file": ("receipt.jpg", b"\xff\xd8\xff\xe0receipt", "image/jpeg")},
            data={"caption": "Đồ ăn đêm"},
        )
        assert scan_res.status_code == 200
        attachment_id = scan_res.json()["scan"]["attachment_id"]

        # 2. Private image streaming (200 for member, 403 for outsider, 401 without auth)
        assert (await client.get(f"/api/miniapp/images/{attachment_id}")).status_code == 401
        assert (
            await client.get(
                f"/api/miniapp/images/{attachment_id}",
                headers={"X-Telegram-Init-Data": init_outsider},
            )
        ).status_code == 403
        img_res = await client.get(
            f"/api/miniapp/images/{attachment_id}",
            headers={"X-Telegram-Init-Data": init_rep},
        )
        assert img_res.status_code == 200 and img_res.content == b"\xff\xd8\xff\xe0receipt"

        # 3. Draft create -> get -> patch -> share -> discard
        create_draft = await client.post(
            "/api/miniapp/expenses/create",
            headers={"X-Telegram-Init-Data": init_rep},
            json={
                "description": "Circle K",
                "total_amount": 120_000,
                "category_id": str(cats["Groceries"].id),
                "receipt_attachment_id": attachment_id,
                "as_draft": True,
            },
        )
        assert create_draft.status_code == 200
        draft_id = create_draft.json()["expense"]["id"]
        assert create_draft.json()["expense"]["status"] == "DRAFT"

        get_res = await client.get(
            f"/api/miniapp/drafts/{draft_id}",
            headers={"X-Telegram-Init-Data": init_rep},
        )
        assert get_res.status_code == 200

        patch_res = await client.patch(
            f"/api/miniapp/drafts/{draft_id}",
            headers={"X-Telegram-Init-Data": init_rep},
            json={"total_amount": 150_000},
        )
        assert patch_res.status_code == 200 and patch_res.json()["draft"]["total_amount"] == 150_000

        share_res = await client.post(
            f"/api/miniapp/drafts/{draft_id}/share",
            headers={"X-Telegram-Init-Data": init_rep},
        )
        assert share_res.status_code == 200 and share_res.json()["expense"]["status"] == "PENDING"

        # 3b. Draft create + delete
        del_draft = await client.post(
            "/api/miniapp/expenses/create",
            headers={"X-Telegram-Init-Data": init_rep},
            json={
                "description": "Nháp xóa",
                "total_amount": 50_000,
                "as_draft": True,
            },
        )
        del_id = del_draft.json()["expense"]["id"]
        del_res = await client.delete(
            f"/api/miniapp/drafts/{del_id}",
            headers={"X-Telegram-Init-Data": init_rep},
        )
        assert del_res.status_code == 200 and del_res.json()["deleted"] is True

        # 4. Utility settings PUT/GET + meter scan + commit + duplicate 409
        put_set = await client.put(
            "/api/miniapp/utility-settings",
            headers={"X-Telegram-Init-Data": init_rep},
            json={"utility_type": "WATER", "unit_price": 20_000, "last_reading": 100},
        )
        assert put_set.status_code == 200

        get_set = await client.get(
            "/api/miniapp/utility-settings",
            headers={"X-Telegram-Init-Data": init_rep},
        )
        assert get_set.status_code == 200 and len(get_set.json()["settings"]) == 1

        ocr.extract.return_value = ImageOCRResult(
            status="OK",
            document_type="WATER_METER",
            engine_used="gemini:meter",
            meter_reading=112,
        )
        meter_res = await client.post(
            "/api/miniapp/bills/meter-scan",
            headers={"X-Telegram-Init-Data": init_rep},
            files={"file": ("water.jpg", b"\xff\xd8\xff\xe0water-img", "image/jpeg")},
            data={"utility_type": "WATER", "billing_period": "2026-12"},
        )
        assert meter_res.status_code == 200
        assert meter_res.json()["scan"]["calculated_total"] == 240_000

        commit_res = await client.post(
            "/api/miniapp/bills/commit",
            headers={"X-Telegram-Init-Data": init_rep},
            json={
                "billing_period": "2026-12",
                "items": [
                    {
                        "description": "Tiền nước T12",
                        "utility_type": "WATER",
                        "curr_reading": 112,
                    }
                ],
            },
        )
        assert commit_res.status_code == 200
        assert commit_res.json()["expenses"][0]["total_amount"] == 240_000

        dup_res = await client.post(
            "/api/miniapp/bills/meter-scan",
            headers={"X-Telegram-Init-Data": init_rep},
            files={"file": ("water2.jpg", b"\xff\xd8\xff\xe0water-img2", "image/jpeg")},
            data={"utility_type": "WATER", "billing_period": "2026-12"},
        )
        assert dup_res.status_code == 409
        assert dup_res.json()["detail"]["code"] == "DUPLICATE_UTILITY_BILL"

        # 4b. Combined landlord invoice scan
        ocr.extract.return_value = ImageOCRResult(
            status="OK",
            document_type="LANDLORD_INVOICE",
            engine_used="gemini:receipt",
            total_amount=3_500_000,
            line_items=[InvoiceLineItem("Tiền phòng", 3_500_000, "Rent", utility_type="RENT")],
        )
        inv_res = await client.post(
            "/api/miniapp/bills/invoice-scan",
            headers={"X-Telegram-Init-Data": init_rep},
            files={"file": ("inv.png", b"\x89PNG\r\n\x1a\ninv-png", "image/png")},
            data={"billing_period": "2026-12"},
        )
        assert inv_res.status_code == 200 and len(inv_res.json()["scan"]["items"]) == 1

        # 5. Filtered ledger
        ledger_res = await client.get(
            "/api/miniapp/ledger?days=60",
            headers={"X-Telegram-Init-Data": init_rep},
        )
        assert ledger_res.status_code == 200
        assert ledger_res.json()["history_limited"] is True
        assert len(ledger_res.json()["expenses"]) == 2
        versions_by_desc = {
            exp["description"]: exp["version"] for exp in ledger_res.json()["expenses"]
        }
        assert versions_by_desc == {"Circle K": 3, "Tiền nước T12": 1}


def test_ledger_payload_exposes_expense_version() -> None:
    from app.api.bills import _ledger_payload
    from app.services.bill_and_draft_service import FilteredLedgerResult, LedgerItemInfo

    now = datetime.now(UTC)
    result = FilteredLedgerResult(
        room_id=uuid.uuid4(),
        room_name="Phòng 203",
        plan_type=PlanType.FREE,
        period=None,
        history_limited=False,
        total_confirmed_spending=0,
        category_breakdown=(),
        expenses=(
            LedgerItemInfo(
                expense_id=uuid.uuid4(),
                description="Tiền điện",
                total_amount=200_000,
                category_id=uuid.uuid4(),
                category_name="Utilities",
                payer_member_id=uuid.uuid4(),
                payer_name="Nam",
                status=ExpenseStatus.PENDING,
                source_type=SourceType.TEXT,
                utility_type=None,
                billing_period=None,
                receipt_attachment_id=None,
                viewer_share=100_000,
                created_at=now,
                confirmed_at=None,
                version=3,
                viewer_must_vote=True,
            ),
        ),
    )
    payload = _ledger_payload(result)
    assert payload["expenses"][0]["needs_my_vote"] is True
    assert payload["expenses"][0]["version"] == 3

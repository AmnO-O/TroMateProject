"""Application service for receipt OCR, DB drafts, UC04 bills, UC11 ledger, and private images."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.adapters.ai_extraction import AIExtractionAdapter
from app.adapters.image_ocr import (
    ImageOCRAdapter,
    ImageOCRResult,
    InvoiceLineItem,
    OCRDocumentType,
    OCRStatus,
)
from app.adapters.image_store import (
    IImageStore,
    ImageValidationError,
    LocalImageStore,
    ObjectNotFoundError,
    build_object_key,
    validate_image_upload,
)
from app.adapters.vnd_parser import extract_expense_fallback
from app.db.enums import (
    ApprovalDecision,
    ExpenseStatus,
    LedgerEntryType,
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
)
from app.db.unit_of_work import UnitOfWork, UnitOfWorkFactory
from app.repositories.usage_repository import UsageRepository
from app.repositories.utility_repository import CategorySpendRow, UtilityRepository
from app.services.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.services.expense_parser import ExpenseParser, MemberContext, normalize_vnd_amount
from app.services.expense_service import resolve_auto_confirm_window
from app.services.room_service import RoomService
from app.services.split_math import compute_custom_ratio_shares, compute_equal_shares

FREE_MONTHLY_SCAN_QUOTA = 10
FREE_HISTORY_DAYS = 30
MAX_OCR_ERRORS_PER_HOUR = 5
OCR_ERROR_WINDOW = timedelta(hours=1)
DEFAULT_LEDGER_LIMIT = 50
MAX_LEDGER_LIMIT = 100

_BILLING_PERIOD_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_MIME_TO_EXT: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}
_METER_DOC_TYPES: dict[UtilityType, OCRDocumentType] = {
    UtilityType.ELECTRICITY: "ELECTRICITY_METER",
    UtilityType.WATER: "WATER_METER",
}
_UTILITY_CATEGORY_MAP: dict[UtilityType, str] = {
    UtilityType.ELECTRICITY: "Utilities",
    UtilityType.WATER: "Utilities",
    UtilityType.RENT: "Rent",
    UtilityType.INTERNET: "Internet",
    UtilityType.OTHER: "Other",
}


class DuplicateUtilityBillError(ConflictError):
    """Raised on UC04-AF05 duplicate electricity/water bill for the same room + period."""

    def __init__(self, existing_expense_id: uuid.UUID, message: str) -> None:
        super().__init__(message, code="DUPLICATE_UTILITY_BILL")
        self.existing_expense_id = existing_expense_id


@dataclass(frozen=True, slots=True)
class SplitDetail:
    member_id: uuid.UUID
    display_name: str
    share_amount: int
    share_ratio: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ExpenseSummary:
    expense_id: uuid.UUID
    room_id: uuid.UUID
    version: int
    status: ExpenseStatus
    description: str
    total_amount: int
    category_id: uuid.UUID
    category_name: str
    payer_member_id: uuid.UUID
    payer_name: str
    created_by_member_id: uuid.UUID
    split_type: SplitType
    source_type: SourceType
    splits: tuple[SplitDetail, ...]
    review_window_minutes: int | None
    review_deadline: datetime | None
    auto_confirm_disabled: bool
    receipt_attachment_id: uuid.UUID | None
    utility_type: UtilityType | None
    billing_period: str | None
    meter_prev_reading: int | None
    meter_curr_reading: int | None
    meter_unit_price: int | None
    created_at: datetime
    confirmed_at: datetime | None
    # UC03a reading behind a receipt draft (merchant, date, items, total as printed).
    receipt: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ReceiptItemEdit:
    description: str
    amount: int | None


@dataclass(frozen=True, slots=True)
class ScanReviewResult:
    attachment_id: uuid.UUID
    status: OCRStatus
    document_type: OCRDocumentType
    engine_used: str
    counts_towards_quota: bool
    scans_remaining: int | None
    total_amount: int | None
    merchant: str | None
    date_text: str | None
    description: str
    category_id: uuid.UUID | None
    category_name: str | None
    line_items: tuple[InvoiceLineItem, ...]
    missing_fields: tuple[str, ...]
    confidence: float
    warnings: tuple[str, ...]
    caption: str


@dataclass(frozen=True, slots=True)
class UtilitySettingInfo:
    utility_type: UtilityType
    unit_price: int | None
    last_reading: int | None
    last_billing_period: str | None


@dataclass(frozen=True, slots=True)
class MeterScanResult:
    attachment_id: uuid.UUID
    status: OCRStatus
    utility_type: UtilityType
    billing_period: str
    curr_reading: int | None
    prev_reading: int | None
    unit_price: int | None
    consumption: int | None
    calculated_total: int | None
    missing_prev_reading: bool
    missing_unit_price: bool
    invalid_reading: bool
    scans_remaining: int | None
    engine_used: str
    confidence: float
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class InvoiceLinePreview:
    description: str
    amount: int | None
    category_hint: str
    category_id: uuid.UUID | None
    utility_type: UtilityType | None
    prev_reading: int | None
    curr_reading: int | None
    unit_price: int | None
    consumption: int | None


@dataclass(frozen=True, slots=True)
class LandlordInvoiceScanResult:
    attachment_id: uuid.UUID
    status: OCRStatus
    billing_period: str
    total_amount: int | None
    merchant: str | None
    date_text: str | None
    combined_rent_category_id: uuid.UUID | None
    items: tuple[InvoiceLinePreview, ...]
    scans_remaining: int | None
    engine_used: str
    confidence: float
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BillExpenseItemInput:
    description: str
    amount: int | None = None
    category_id: uuid.UUID | None = None
    category_name: str | None = None
    utility_type: UtilityType | None = None
    source_type: SourceType | None = None
    prev_reading: int | None = None
    curr_reading: int | None = None
    unit_price: int | None = None
    split_type: SplitType | None = None
    participant_member_ids: Sequence[uuid.UUID] | None = None
    shares: Mapping[uuid.UUID, int] | None = None


@dataclass(frozen=True, slots=True)
class LedgerItemInfo:
    expense_id: uuid.UUID
    description: str
    total_amount: int
    category_id: uuid.UUID
    category_name: str
    payer_member_id: uuid.UUID
    payer_name: str
    status: ExpenseStatus
    source_type: SourceType
    utility_type: UtilityType | None
    billing_period: str | None
    receipt_attachment_id: uuid.UUID | None
    viewer_share: int | None
    created_at: datetime
    confirmed_at: datetime | None
    version: int = 1
    viewer_must_vote: bool = False


@dataclass(frozen=True, slots=True)
class CategoryBreakdownItem:
    category_id: uuid.UUID
    category_name: str
    total_amount: int
    expense_count: int


@dataclass(frozen=True, slots=True)
class FilteredLedgerResult:
    room_id: uuid.UUID
    room_name: str
    plan_type: PlanType
    period: str
    history_limited: bool
    expenses: tuple[LedgerItemInfo, ...]
    category_breakdown: tuple[CategoryBreakdownItem, ...]
    total_confirmed_spending: int


async def on_utility_expense_confirmed(uow: UnitOfWork, expense: Expense) -> None:
    """UC04 post-condition: update last_reading & last_billing_period when meter bill confirms."""

    if (
        expense.utility_type in {UtilityType.ELECTRICITY, UtilityType.WATER}
        and expense.meter_curr_reading is not None
    ):
        utility_repo = UtilityRepository(uow._session)
        await utility_repo.upsert_setting(
            expense.room_id,
            expense.utility_type,
            unit_price=expense.meter_unit_price,
            last_reading=expense.meter_curr_reading,
            last_billing_period=expense.billing_period,
        )


def _parse_period(period: str) -> tuple[str, datetime, datetime]:
    cleaned = period.strip()
    match = _BILLING_PERIOD_RE.fullmatch(cleaned)
    if not match:
        raise ValidationError(
            "Kỳ thanh toán không hợp lệ; vui lòng dùng định dạng YYYY-MM (ví dụ 2026-12)."
        )
    year = int(match.group(1))
    month = int(match.group(2))
    start = datetime(year, month, 1, 0, 0, 0, tzinfo=UTC)
    end = (
        datetime(year + 1, 1, 1, 0, 0, 0, tzinfo=UTC)
        if month == 12
        else datetime(year, month + 1, 1, 0, 0, 0, tzinfo=UTC)
    )
    return cleaned, start, end


def _next_month_reset(now: datetime) -> datetime:
    utc_now = now.astimezone(UTC)
    if utc_now.month == 12:
        return datetime(utc_now.year + 1, 1, 1, 0, 0, 0, tzinfo=UTC)
    return datetime(utc_now.year, utc_now.month + 1, 1, 0, 0, 0, tzinfo=UTC)


class BillAndDraftService:
    """Service layer for receipt OCR, DB drafts, UC04 utilities/invoices, UC11 ledger, images."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory = UnitOfWork,
        ocr_adapter: ImageOCRAdapter | None = None,
        image_store: IImageStore | None = None,
        expense_parser: ExpenseParser | None = None,
        room_service: RoomService | None = None,
        *,
        caption_extractor: AIExtractionAdapter | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._ocr_adapter = ocr_adapter or ImageOCRAdapter()
        self._image_store = image_store or LocalImageStore(Path("storage"))
        self._expense_parser = expense_parser or ExpenseParser()
        self._caption_extractor = caption_extractor or AIExtractionAdapter()
        self._room_service = room_service or RoomService(uow_factory=uow_factory)
        self._now_fn = now_fn or (lambda: datetime.now(UTC))

    # --- Internal helpers ----------------------------------------------------

    @staticmethod
    async def _load_room_and_member(
        uow: UnitOfWork,
        chat_id: int,
        telegram_user_id: int,
        *,
        require_active: bool = True,
        require_rep: bool = False,
        lock_room: bool = False,
    ) -> tuple[Room, RoomMember]:
        room = await uow.rooms.get_room_by_chat_id(chat_id, for_update=lock_room)
        if room is None:
            raise NotFoundError("Không tìm thấy phòng trọ.")
        member = next(
            (m for m in room.members if m.user.telegram_user_id == telegram_user_id),
            None,
        )
        if member is None:
            raise PermissionDeniedError("Bạn không thuộc phòng này.")
        if require_active and member.status != MemberStatus.ACTIVE:
            raise PermissionDeniedError(
                "Chỉ thành viên đang hoạt động trong phòng mới có thể thực hiện thao tác này."
            )
        if require_rep and member.role != MemberRole.ROOM_REP:
            raise PermissionDeniedError("Chỉ trưởng phòng được ghi hóa đơn.")
        return room, member

    @staticmethod
    def _active_members_map(room: Room) -> dict[uuid.UUID, RoomMember]:
        return {m.id: m for m in room.members if m.status == MemberStatus.ACTIVE}

    @staticmethod
    def _validate_image(image_bytes: bytes, content_type: str) -> tuple[str, str]:
        try:
            normalized_mime = validate_image_upload(image_bytes, content_type)
        except ImageValidationError as exc:
            raise ValidationError(str(exc), code="INVALID_IMAGE") from exc
        return normalized_mime, _MIME_TO_EXT[normalized_mime]

    @staticmethod
    def _prepare_scan_quota_and_rate_limit(room: Room, now: datetime) -> None:
        if room.scans_reset_at is None:
            room.scans_reset_at = _next_month_reset(now)
        else:
            reset_at = (
                room.scans_reset_at.replace(tzinfo=UTC)
                if room.scans_reset_at.tzinfo is None
                else room.scans_reset_at
            )
            if now >= reset_at:
                room.scans_remaining = FREE_MONTHLY_SCAN_QUOTA
                room.scans_reset_at = _next_month_reset(now)

        if room.plan_type == PlanType.FREE and room.scans_remaining <= 0:
            reset_date = room.scans_reset_at.astimezone(UTC).strftime("%d/%m/%Y")
            raise ValidationError(
                f"Phòng đã hết lượt quét ảnh miễn phí trong tháng (10 lượt/tháng). "
                f"Lượt quét sẽ được làm mới vào ngày {reset_date}.",
                code="SCAN_QUOTA_EXHAUSTED",
            )

        if room.ocr_error_window_start is not None:
            win_start = (
                room.ocr_error_window_start.replace(tzinfo=UTC)
                if room.ocr_error_window_start.tzinfo is None
                else room.ocr_error_window_start
            )
            if now - win_start >= OCR_ERROR_WINDOW:
                room.ocr_error_count_window = 0
                room.ocr_error_window_start = None
            elif room.ocr_error_count_window >= MAX_OCR_ERRORS_PER_HOUR:
                raise ValidationError(
                    "Phòng đã gửi quá nhiều ảnh không đọc được (tối đa 5 lần/giờ). "
                    "Vui lòng thử lại sau.",
                    code="OCR_RATE_LIMITED",
                )

    @staticmethod
    async def _finalize_scan_quota(
        uow: UnitOfWork,
        room: Room,
        *,
        counts_towards_quota: bool,
        now: datetime,
        user_id: uuid.UUID | None = None,
    ) -> int | None:
        if counts_towards_quota:
            remaining: int | None = None
            if room.plan_type == PlanType.FREE:
                before = room.scans_remaining
                consumed = await uow.rooms.try_consume_scan(room.id)
                if not consumed:
                    reset_at = room.scans_reset_at or _next_month_reset(now)
                    reset_date = reset_at.astimezone(UTC).strftime("%d/%m/%Y")
                    raise ValidationError(
                        f"Phòng đã hết lượt quét ảnh miễn phí trong tháng (10 lượt/tháng). "
                        f"Lượt quét sẽ được làm mới vào ngày {reset_date}.",
                        code="SCAN_QUOTA_EXHAUSTED",
                    )
                remaining = (
                    room.scans_remaining if room.scans_remaining < before else max(0, before - 1)
                )
            session = getattr(uow, "_session", None)
            if session is not None and hasattr(session, "add") and hasattr(session, "flush"):
                await UsageRepository(session).record_event(
                    "IMAGE_SCAN", user_id=user_id, room_id=room.id
                )
            return remaining

        # Failed OCR (UNREADABLE / NOT_EXPENSE_DOC): never deduct monthly scan quota,
        # only increment the 1-hour spam error counter.
        win_start = room.ocr_error_window_start
        if win_start is not None and win_start.tzinfo is None:
            win_start = win_start.replace(tzinfo=UTC)
        if win_start is None or now - win_start >= OCR_ERROR_WINDOW:
            room.ocr_error_window_start = now
            room.ocr_error_count_window = 1
        else:
            room.ocr_error_count_window += 1
        return room.scans_remaining if room.plan_type == PlanType.FREE else None

    async def _store_attachment(
        self,
        uow: UnitOfWork,
        *,
        room_id: uuid.UUID,
        member_id: uuid.UUID,
        kind: str,
        image_bytes: bytes,
        normalized_mime: str,
        ext: str,
    ) -> Attachment:
        object_key = build_object_key(str(room_id), kind, ext)
        stored = await self._image_store.put(object_key, image_bytes, normalized_mime)
        utility_repo = UtilityRepository(uow._session)
        return await utility_repo.add_attachment(
            Attachment(
                room_id=room_id,
                uploaded_by_member_id=member_id,
                object_key=stored.object_key,
                content_type=stored.content_type,
                size_bytes=stored.size_bytes,
                sha256_hash=stored.sha256_hash,
            )
        )

    @staticmethod
    def _compute_splits(
        *,
        total_amount: int,
        split_type: SplitType,
        payer_member_id: uuid.UUID,
        active_members: dict[uuid.UUID, RoomMember],
        participant_member_ids: Sequence[uuid.UUID] | None = None,
        shares: Mapping[uuid.UUID, int] | None = None,
    ) -> list[ExpenseSplit]:
        if total_amount <= 0:
            raise ValidationError("Tổng tiền phải lớn hơn 0đ.")
        if not active_members:
            raise ValidationError("Phòng trọ phải có ít nhất một thành viên đang hoạt động.")

        if split_type == SplitType.EQUAL:
            if shares:
                targets = list(dict.fromkeys(shares.keys()))
            elif participant_member_ids:
                targets = list(dict.fromkeys(participant_member_ids))
            else:
                targets = list(active_members.keys())
            if not targets or any(mid not in active_members for mid in targets):
                raise ValidationError(
                    "Thành viên tham gia phải là thành viên đang hoạt động của phòng."
                )
            computed = compute_equal_shares(
                total_amount, targets, payer_member_id=payer_member_id
            )
            return [
                ExpenseSplit(member_id=mid, share_amount=amt)
                for mid, amt in computed.items()
            ]

        if not shares:
            raise ValidationError("Danh sách phần chia không được để trống.")
        if any(mid not in active_members for mid in shares):
            raise ValidationError(
                "Thành viên tham gia phải là thành viên đang hoạt động của phòng."
            )

        if split_type == SplitType.CUSTOM_AMOUNT:
            if min(shares.values()) <= 0 or sum(shares.values()) != total_amount:
                raise ValidationError("Tổng các phần chia dương phải bằng tổng tiền.")
            return [
                ExpenseSplit(member_id=mid, share_amount=amt)
                for mid, amt in shares.items()
            ]

        if split_type == SplitType.CUSTOM_RATIO:
            computed = compute_custom_ratio_shares(
                total_amount, shares, payer_member_id=payer_member_id
            )
            return [
                ExpenseSplit(
                    member_id=mid,
                    share_amount=computed[mid],
                    share_ratio=Decimal(shares[mid]) / 100,
                )
                for mid in shares
            ]

        raise ValidationError(f"Kiểu chia tiền không hợp lệ: {split_type}.")

    @staticmethod
    async def _resolve_category(
        uow: UnitOfWork,
        room_id: uuid.UUID,
        *,
        category_id: uuid.UUID | None = None,
        category_name: str | None = None,
        default_name: str = "Other",
        allow_archived_id: uuid.UUID | None = None,
    ) -> Category:
        if category_id is not None:
            category = await uow.rooms.get_category(category_id)
            if (
                category is None
                or category.room_id != room_id
                or (category.is_archived and category.id != allow_archived_id)
            ):
                raise ValidationError("Danh mục không hợp lệ.")
            return category
        lookup_name = (category_name or default_name).strip() or default_name
        category = await uow.rooms.get_category_by_name(room_id, lookup_name)
        if category is None or category.is_archived:
            category = await uow.rooms.get_category_by_name(room_id, default_name)
        if category is None:
            raise NotFoundError("Không tìm thấy danh mục mặc định của phòng.")
        return category

    @staticmethod
    async def _post_ledger(uow: UnitOfWork, expense: Expense, now: datetime) -> None:
        deltas = {s.member_id: -s.share_amount for s in expense.splits}
        payer = expense.payer_member_id
        deltas[payer] = deltas.get(payer, 0) + expense.total_amount
        if sum(deltas.values()) != 0:
            raise ValidationError("Tổng phần chia phải bằng tổng tiền.")
        entries = [
            LedgerEntry(
                room_id=expense.room_id,
                member_id=member_id,
                expense_id=expense.id,
                entry_type=LedgerEntryType.EXPENSE,
                amount_delta=delta,
                effective_at=now,
            )
            for member_id, delta in deltas.items()
            if delta != 0
        ]
        if entries:
            await uow.ledger.append_many(entries)

    @staticmethod
    def _to_summary(
        expense: Expense,
        *,
        category_name: str,
        members_by_id: dict[uuid.UUID, RoomMember],
        receipt: dict[str, Any] | None = None,
    ) -> ExpenseSummary:
        def _name(mid: uuid.UUID) -> str:
            m = members_by_id.get(mid)
            return m.user.display_name if m else "Thành viên"

        return ExpenseSummary(
            expense_id=expense.id,
            room_id=expense.room_id,
            version=expense.version,
            status=expense.status,
            description=expense.description,
            total_amount=expense.total_amount,
            category_id=expense.category_id,
            category_name=category_name,
            payer_member_id=expense.payer_member_id,
            payer_name=_name(expense.payer_member_id),
            created_by_member_id=expense.created_by_member_id,
            split_type=expense.split_type,
            source_type=expense.source_type,
            splits=tuple(
                SplitDetail(
                    member_id=sp.member_id,
                    display_name=_name(sp.member_id),
                    share_amount=sp.share_amount,
                    share_ratio=sp.share_ratio,
                )
                for sp in expense.splits
            ),
            review_window_minutes=expense.review_window_minutes,
            review_deadline=expense.review_deadline,
            auto_confirm_disabled=expense.auto_confirm_disabled,
            receipt_attachment_id=expense.receipt_attachment_id,
            utility_type=expense.utility_type,
            billing_period=expense.billing_period,
            meter_prev_reading=expense.meter_prev_reading,
            meter_curr_reading=expense.meter_curr_reading,
            meter_unit_price=expense.meter_unit_price,
            created_at=expense.created_at,
            confirmed_at=expense.confirmed_at,
            receipt=receipt,
        )

    # --- Receipt Scan (UC01-AF01/AF02, UC03a) --------------------------------

    async def scan_receipt(
        self,
        chat_id: int,
        telegram_user_id: int,
        image_bytes: bytes,
        content_type: str,
        caption: str = "",
    ) -> ScanReviewResult:
        normalized_mime, ext = self._validate_image(image_bytes, content_type)
        now = self._now_fn()

        async with self._uow_factory() as uow:
            room, member = await self._load_room_and_member(uow, chat_id, telegram_user_id)
            self._prepare_scan_quota_and_rate_limit(room, now)

            attachment = await self._store_attachment(
                uow,
                room_id=room.id,
                member_id=member.id,
                kind="receipt",
                image_bytes=image_bytes,
                normalized_mime=normalized_mime,
                ext=ext,
            )

            ocr_result: ImageOCRResult = await self._ocr_adapter.extract(
                image_bytes,
                mime_type=normalized_mime,
                expected_type="RECEIPT",
            )
            scans_remaining = await self._finalize_scan_quota(
                uow,
                room,
                counts_towards_quota=ocr_result.counts_towards_quota,
                now=now,
                user_id=member.user_id,
            )

            hint_name = (
                ocr_result.line_items[0].category_hint if ocr_result.line_items else "Other"
            )
            category = await self._resolve_category(uow, room.id, category_name=hint_name)
            cleaned_caption = caption.strip()
            receipt_name = (
                ocr_result.merchant
                or (ocr_result.line_items[0].description if len(ocr_result.line_items) == 1 else "")
                or "Chi tiêu từ hóa đơn"
            )
            description = cleaned_caption or receipt_name
            if ocr_result.counts_towards_quota:
                # Kept so a partly read receipt can be completed without spending another scan.
                attachment.scan_details = {
                    "document_type": ocr_result.document_type,
                    "total_amount": ocr_result.total_amount or None,
                    "total_entered": False,
                    "merchant": ocr_result.merchant,
                    "date_text": ocr_result.date_text,
                    "receipt_name": receipt_name,
                    "category_name": category.name,
                    "caption": cleaned_caption,
                    "line_items": [
                        {
                            "description": item.description[:200],
                            "amount": item.amount,
                            "entered": False,
                        }
                        for item in ocr_result.line_items[:100]
                    ],
                    "warnings": list(ocr_result.warnings),
                }
            await uow.commit()

        return ScanReviewResult(
            attachment_id=attachment.id,
            status=ocr_result.status,
            document_type=ocr_result.document_type,
            engine_used=ocr_result.engine_used,
            counts_towards_quota=ocr_result.counts_towards_quota,
            scans_remaining=scans_remaining,
            total_amount=ocr_result.total_amount,
            merchant=ocr_result.merchant,
            date_text=ocr_result.date_text,
            description=description[:500],
            category_id=category.id,
            category_name=category.name,
            line_items=tuple(ocr_result.line_items),
            missing_fields=tuple(ocr_result.missing_fields),
            confidence=ocr_result.confidence,
            warnings=tuple(ocr_result.warnings),
            caption=cleaned_caption,
        )

    async def create_receipt_draft(
        self,
        chat_id: int,
        telegram_user_id: int,
        attachment_id: uuid.UUID,
        *,
        reply: str | None = None,
    ) -> ExpenseSummary:
        """Turn a scanned receipt and its caption into a DRAFT for the member to review.

        ``reply`` is the member's answer when the scan could not be used as is: the total when it
        was unreadable (UC03a-AF02), otherwise a corrected caption (UC03b-AF02). Raises
        ``RECEIPT_TOTAL_REQUIRED`` or ``RECEIPT_CAPTION_INVALID`` when another answer is needed.
        """

        async with self._uow_factory() as uow:
            room, actor = await self._load_room_and_member(uow, chat_id, telegram_user_id)
            attachment = await UtilityRepository(uow._session).get_attachment(attachment_id)
            if attachment is None or attachment.room_id != room.id or not attachment.scan_details:
                raise NotFoundError("Không tìm thấy ảnh hóa đơn đã quét.")
            if attachment.uploaded_by_member_id != actor.id:
                raise PermissionDeniedError("Chỉ người gửi ảnh mới có thể bổ sung hóa đơn này.")
            if await uow.expenses.get_by_attachment(attachment.id) is not None:
                raise ConflictError("Ảnh hóa đơn này đã được dùng cho một khoản chi.")

            details = dict(attachment.scan_details)
            if details["total_amount"] is None:
                # The caption may already state the total the photo does not show.
                stated = extract_expense_fallback(details["caption"] if reply is None else reply)
                if stated is None or stated.split_type != SplitType.EQUAL:
                    raise ValidationError(
                        "Chưa đọc được tổng tiền trên hóa đơn.", code="RECEIPT_TOTAL_REQUIRED"
                    )
                details["total_amount"] = normalize_vnd_amount(stated.raw_amount)
                details["total_entered"] = True
            elif reply is not None:
                details["caption"] = reply.strip()
            attachment.scan_details = details
            members = [
                MemberContext(m.id, m.user.display_name, m.user.username)
                for m in self._active_members_map(room).values()
            ]
            sender_id = actor.id
            await uow.commit()

        proposal = await self._interpret_caption(details, sender_id, members)
        summary = await self.create_expense_or_draft(
            chat_id,
            telegram_user_id,
            total_amount=details["total_amount"],
            source_type=SourceType.PHOTO,
            receipt_attachment_id=attachment_id,
            auto_confirm_enabled=False,
            as_draft=True,
            **proposal,
        )
        return replace(summary, receipt=details)

    async def _interpret_caption(
        self, details: dict[str, Any], sender_id: uuid.UUID, members: list[MemberContext]
    ) -> dict[str, Any]:
        """UC03b on the caption: description, category and split. The receipt sets the total."""

        caption, total = details["caption"], details["total_amount"]
        proposal: dict[str, Any] = {
            "description": details["receipt_name"][:500],
            "category_name": details["category_name"],
        }
        if not caption:
            return proposal
        named = self._expense_parser.match_name_list(
            caption, sender_member_id=sender_id, room_members=members
        )
        if named:
            return proposal | {"participant_member_ids": named}

        try:
            stated = extract_expense_fallback(caption)
            repeats_total = stated and normalize_vnd_amount(stated.raw_amount) == total
            raw = await self._caption_extractor.extract(
                caption if repeats_total else f"{total}đ {caption}"
            )
            if raw is None:
                return proposal | {"description": caption[:500]}
            parsed = self._expense_parser.parse(
                replace(raw, raw_amount=str(total)),
                sender_member_id=sender_id,
                room_members=members,
            )
        except ValidationError as exc:
            if exc.code == "BR01_PAYER_MUST_BE_CREATOR":
                raise
            raise ValidationError(exc.message, code="RECEIPT_CAPTION_INVALID") from exc

        if parsed.description != "Chi tiêu chung":
            proposal["description"] = parsed.description[:500]
        if proposal["category_name"] == "Other":
            proposal["category_name"] = parsed.category_name
        proposal["split_type"] = parsed.split_type
        if parsed.split_type == SplitType.EQUAL:
            proposal["participant_member_ids"] = [s.member_id for s in parsed.splits]
        else:
            proposal["shares"] = {s.member_id: s.share_amount for s in parsed.splits}
        return proposal

    # --- Create Expense or DB Draft (UC01, UC01-AF03, UC03b) -----------------

    async def create_expense_or_draft(
        self,
        chat_id: int,
        telegram_user_id: int,
        *,
        description: str,
        total_amount: int,
        category_id: uuid.UUID | None = None,
        category_name: str | None = None,
        payer_member_id: uuid.UUID | None = None,
        split_type: SplitType = SplitType.EQUAL,
        participant_member_ids: Sequence[uuid.UUID] | None = None,
        shares: Mapping[uuid.UUID, int] | None = None,
        source_type: SourceType = SourceType.TEXT,
        receipt_attachment_id: uuid.UUID | None = None,
        auto_confirm_enabled: bool = True,
        as_draft: bool = False,
        now: datetime | None = None,
    ) -> ExpenseSummary:
        cleaned_desc = description.strip()
        if not cleaned_desc or len(cleaned_desc) > 500:
            raise ValidationError("Nhập mô tả từ 1 đến 500 ký tự.")

        effective_now = now or self._now_fn()
        effective_source = (
            SourceType.PHOTO
            if receipt_attachment_id is not None and source_type == SourceType.TEXT
            else source_type
        )

        async with self._uow_factory() as uow:
            room, actor = await self._load_room_and_member(uow, chat_id, telegram_user_id)
            if payer_member_id is not None and payer_member_id != actor.id:
                raise ValidationError(
                    "Chỉ người trực tiếp trả tiền mới có thể ghi nhận khoản chi (BR01).",
                    code="BR01_PAYER_MUST_BE_CREATOR",
                )
            if receipt_attachment_id is not None:
                att = await UtilityRepository(uow._session).get_attachment(receipt_attachment_id)
                if att is None or att.room_id != room.id:
                    raise ValidationError("Ảnh đính kèm không hợp lệ cho phòng này.")

            category = await self._resolve_category(
                uow, room.id, category_id=category_id, category_name=category_name
            )
            active_members = self._active_members_map(room)
            splits = self._compute_splits(
                total_amount=total_amount,
                split_type=split_type,
                payer_member_id=actor.id,
                active_members=active_members,
                participant_member_ids=participant_member_ids,
                shares=shares,
            )

            if as_draft:
                status = ExpenseStatus.DRAFT
                review_window = None
                review_deadline = None
                confirmed_at = None
                approvals: list[ExpenseApproval] = []
            else:
                creator_only = {s.member_id for s in splits} == {actor.id}
                review_window, review_deadline = resolve_auto_confirm_window(
                    source_type=effective_source,
                    category_name=category.name,
                    room_window_minutes=room.review_timeout_minutes,
                    auto_confirm_enabled=auto_confirm_enabled,
                    now=effective_now,
                )
                status = ExpenseStatus.CONFIRMED if creator_only else ExpenseStatus.PENDING
                confirmed_at = effective_now if creator_only else None
                if creator_only:
                    review_deadline = None
                approvals = [
                    ExpenseApproval(
                        member_id=actor.id,
                        decision=ApprovalDecision.AGREE,
                        expense_version=1,
                    )
                ]

            expense = Expense(
                room_id=room.id,
                category_id=category.id,
                created_by_member_id=actor.id,
                payer_member_id=actor.id,
                description=cleaned_desc,
                total_amount=total_amount,
                split_type=split_type,
                status=status,
                source_type=effective_source,
                receipt_attachment_id=receipt_attachment_id,
                review_window_minutes=review_window,
                review_deadline=review_deadline,
                auto_confirm_disabled=not auto_confirm_enabled,
                confirmed_at=confirmed_at,
                splits=splits,
                approvals=approvals,
            )
            await uow.expenses.add(expense)
            if status == ExpenseStatus.CONFIRMED:
                await self._post_ledger(uow, expense, effective_now)
            elif status == ExpenseStatus.PENDING:
                uow.expenses.enqueue(expense)
            await uow.commit()

            members_by_id = {m.id: m for m in room.members}
            return self._to_summary(
                expense, category_name=category.name, members_by_id=members_by_id
            )

    # --- DB Draft Lifecycle (UC01-AF03) --------------------------------------

    async def _load_creator_draft(
        self,
        uow: UnitOfWork,
        chat_id: int,
        telegram_user_id: int,
        draft_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> tuple[Room, RoomMember, Expense]:
        room, actor = await self._load_room_and_member(uow, chat_id, telegram_user_id)
        expense = await uow.expenses.get(draft_id, for_update=for_update)
        if expense is None or expense.room_id != room.id:
            raise NotFoundError("Không tìm thấy bản nháp khoản chi.")
        if expense.created_by_member_id != actor.id:
            raise PermissionDeniedError("Chỉ người tạo mới có quyền thao tác bản nháp này.")
        if expense.status != ExpenseStatus.DRAFT:
            raise ConflictError("Khoản chi này không còn ở trạng thái nháp.")
        return room, actor, expense

    async def get_draft(
        self,
        chat_id: int,
        telegram_user_id: int,
        draft_id: uuid.UUID,
    ) -> ExpenseSummary:
        async with self._uow_factory() as uow:
            room, _, expense = await self._load_creator_draft(
                uow, chat_id, telegram_user_id, draft_id
            )
            category = await uow.rooms.get_category(expense.category_id)
            members_by_id = {m.id: m for m in room.members}
            attachment = (
                await UtilityRepository(uow._session).get_attachment(expense.receipt_attachment_id)
                if expense.receipt_attachment_id
                else None
            )
            return self._to_summary(
                expense,
                category_name=category.name if category else "Other",
                members_by_id=members_by_id,
                receipt=attachment.scan_details if attachment else None,
            )

    async def attach_draft_card(
        self, chat_id: int, telegram_user_id: int, draft_id: uuid.UUID, message_id: int
    ) -> None:
        """Remember the group message of a draft, so sharing turns that card into the UC05 one."""

        async with self._uow_factory() as uow:
            _, _, expense = await self._load_creator_draft(
                uow, chat_id, telegram_user_id, draft_id, for_update=True
            )
            expense.card_message_id = message_id
            await uow.commit()

    async def update_draft(
        self,
        chat_id: int,
        telegram_user_id: int,
        draft_id: uuid.UUID,
        *,
        description: str | None = None,
        total_amount: int | None = None,
        category_id: uuid.UUID | None = None,
        payer_member_id: uuid.UUID | None = None,
        split_type: SplitType | None = None,
        participant_member_ids: Sequence[uuid.UUID] | None = None,
        shares: Mapping[uuid.UUID, int] | None = None,
        auto_confirm_enabled: bool | None = None,
        receipt_attachment_id: uuid.UUID | None = None,
        line_items: Sequence[ReceiptItemEdit] | None = None,
    ) -> ExpenseSummary:
        async with self._uow_factory() as uow:
            room, actor, expense = await self._load_creator_draft(
                uow, chat_id, telegram_user_id, draft_id, for_update=True
            )
            if payer_member_id is not None and payer_member_id != actor.id:
                raise ValidationError(
                    "Chỉ người trực tiếp trả tiền mới có thể ghi nhận khoản chi (BR01).",
                    code="BR01_PAYER_MUST_BE_CREATOR",
                )

            new_desc = expense.description if description is None else description.strip()
            if not new_desc or len(new_desc) > 500:
                raise ValidationError("Nhập mô tả từ 1 đến 500 ký tự.")

            new_total = expense.total_amount if total_amount is None else total_amount
            new_split_type = expense.split_type if split_type is None else split_type
            new_auto_disabled = (
                expense.auto_confirm_disabled
                if auto_confirm_enabled is None
                else not auto_confirm_enabled
            )

            new_attachment_id = expense.receipt_attachment_id
            new_source = expense.source_type
            if receipt_attachment_id is not None:
                att = await UtilityRepository(uow._session).get_attachment(receipt_attachment_id)
                if att is None or att.room_id != room.id:
                    raise ValidationError("Ảnh đính kèm không hợp lệ cho phòng này.")
                new_attachment_id = receipt_attachment_id
                if new_source == SourceType.TEXT:
                    new_source = SourceType.PHOTO

            receipt = None
            if new_attachment_id is not None:
                att = await UtilityRepository(uow._session).get_attachment(new_attachment_id)
                if att is not None and att.scan_details:
                    receipt = self._corrected_receipt(att.scan_details, total_amount, line_items)
                    att.scan_details = receipt

            category = await self._resolve_category(
                uow,
                room.id,
                category_id=category_id if category_id is not None else expense.category_id,
                allow_archived_id=expense.category_id,
            )

            effective_participants = participant_member_ids
            effective_shares = shares
            if (
                effective_participants is None
                and effective_shares is None
                and new_split_type == SplitType.EQUAL
            ):
                effective_participants = [sp.member_id for sp in expense.splits]
            elif effective_shares is None and new_split_type in {
                SplitType.CUSTOM_AMOUNT,
                SplitType.CUSTOM_RATIO,
            }:
                if new_split_type == SplitType.CUSTOM_AMOUNT:
                    effective_shares = {sp.member_id: sp.share_amount for sp in expense.splits}
                else:
                    effective_shares = {
                        sp.member_id: int(sp.share_ratio * 100)
                        for sp in expense.splits
                        if sp.share_ratio is not None
                    }

            active_members = self._active_members_map(room)
            new_splits = self._compute_splits(
                total_amount=new_total,
                split_type=new_split_type,
                payer_member_id=actor.id,
                active_members=active_members,
                participant_member_ids=effective_participants,
                shares=effective_shares,
            )

            await uow.expenses.replace_splits(expense, new_splits)
            ok = await uow.expenses.update_if_version(
                expense.id,
                expense.version,
                expected_statuses=[ExpenseStatus.DRAFT],
                description=new_desc,
                total_amount=new_total,
                category_id=category.id,
                split_type=new_split_type,
                source_type=new_source,
                receipt_attachment_id=new_attachment_id,
                auto_confirm_disabled=new_auto_disabled,
            )
            if not ok:
                raise ConflictError("Bản nháp đã thay đổi, vui lòng thử lại.")

            await uow.commit()
            updated = await uow.expenses.get(expense.id)
            assert updated is not None
            members_by_id = {m.id: m for m in room.members}
            return self._to_summary(
                updated, category_name=category.name, members_by_id=members_by_id, receipt=receipt
            )

    @staticmethod
    def _corrected_receipt(
        details: dict[str, Any],
        total_amount: int | None,
        line_items: Sequence[ReceiptItemEdit] | None,
    ) -> dict[str, Any]:
        """UC03a-AF03: apply the member's corrections and mark them as entered by the member."""

        corrected = dict(details)
        if total_amount is not None and total_amount != details["total_amount"]:
            corrected |= {"total_amount": total_amount, "total_entered": True}
        if line_items is not None:
            before = details["line_items"]
            corrected["line_items"] = []
            for index, item in enumerate(line_items):
                old = before[index] if index < len(before) else None
                same = old is not None and (old["description"], old["amount"]) == (
                    item.description,
                    item.amount,
                )
                corrected["line_items"].append(
                    {
                        "description": item.description,
                        "amount": item.amount,
                        "entered": old["entered"] if same else True,
                    }
                )
        return corrected

    async def share_draft(
        self,
        chat_id: int,
        telegram_user_id: int,
        draft_id: uuid.UUID,
        *,
        auto_confirm_enabled: bool | None = None,
        now: datetime | None = None,
    ) -> ExpenseSummary:
        effective_now = now or self._now_fn()

        async with self._uow_factory() as uow:
            room, actor, expense = await self._load_creator_draft(
                uow, chat_id, telegram_user_id, draft_id, for_update=True
            )
            category = await uow.rooms.get_category(expense.category_id)
            category_name = category.name if category else "Other"

            effective_auto_confirm = (
                not expense.auto_confirm_disabled
                if auto_confirm_enabled is None
                else auto_confirm_enabled
            )
            # BR03: latch room.review_timeout_minutes at share time.
            review_window, review_deadline = resolve_auto_confirm_window(
                source_type=expense.source_type,
                category_name=category_name,
                room_window_minutes=room.review_timeout_minutes,
                auto_confirm_enabled=effective_auto_confirm,
                now=effective_now,
            )
            creator_only = {sp.member_id for sp in expense.splits} == {actor.id}
            new_status = ExpenseStatus.CONFIRMED if creator_only else ExpenseStatus.PENDING
            confirmed_at = effective_now if creator_only else None
            if creator_only:
                review_deadline = None

            old_version = expense.version
            ok = await uow.expenses.update_if_version(
                expense.id,
                old_version,
                expected_statuses=[ExpenseStatus.DRAFT],
                status=new_status,
                review_window_minutes=review_window,
                review_deadline=review_deadline,
                auto_confirm_disabled=not effective_auto_confirm,
                confirmed_at=confirmed_at,
            )
            if not ok:
                raise ConflictError("Bản nháp đã thay đổi, vui lòng thử lại.")

            await uow.expenses.upsert_approval(
                expense_id=expense.id,
                member_id=actor.id,
                decision=ApprovalDecision.AGREE,
                expense_version=old_version + 1,
            )

            refreshed = await uow.expenses.get(expense.id)
            assert refreshed is not None
            if new_status == ExpenseStatus.CONFIRMED:
                await self._post_ledger(uow, refreshed, effective_now)
                await on_utility_expense_confirmed(uow, refreshed)
            else:
                uow.expenses.enqueue(refreshed)

            await uow.commit()
            members_by_id = {m.id: m for m in room.members}
            return self._to_summary(
                refreshed, category_name=category_name, members_by_id=members_by_id
            )

    async def discard_draft(
        self,
        chat_id: int,
        telegram_user_id: int,
        draft_id: uuid.UUID,
    ) -> None:
        async with self._uow_factory() as uow:
            _, _, expense = await self._load_creator_draft(
                uow, chat_id, telegram_user_id, draft_id, for_update=True
            )
            await UtilityRepository(uow._session).delete_draft(expense)
            await uow.commit()

    # --- UC04 Utility Settings, Meter Scan & Landlord Invoice ----------------

    async def get_utility_settings(
        self, chat_id: int, telegram_user_id: int
    ) -> list[UtilitySettingInfo]:
        async with self._uow_factory() as uow:
            room, _ = await self._load_room_and_member(uow, chat_id, telegram_user_id)
            rows = await UtilityRepository(uow._session).list_settings(room.id)
            return [
                UtilitySettingInfo(
                    utility_type=row.utility_type,
                    unit_price=row.unit_price,
                    last_reading=row.last_reading,
                    last_billing_period=row.last_billing_period,
                )
                for row in rows
            ]

    async def upsert_utility_setting(
        self,
        chat_id: int,
        telegram_user_id: int,
        utility_type: UtilityType,
        *,
        unit_price: int | None = None,
        last_reading: int | None = None,
        last_billing_period: str | None = None,
    ) -> UtilitySettingInfo:
        if unit_price is None and last_reading is None and last_billing_period is None:
            raise ValidationError("Cần cung cấp đơn giá hoặc chỉ số công tơ để cập nhật.")
        if unit_price is not None and unit_price <= 0:
            raise ValidationError("Đơn giá phải lớn hơn 0đ.")
        if last_reading is not None and last_reading < 0:
            raise ValidationError("Chỉ số công tơ không được âm.")
        if last_billing_period is not None:
            last_billing_period, _, _ = _parse_period(last_billing_period)

        async with self._uow_factory() as uow:
            room, _ = await self._load_room_and_member(
                uow, chat_id, telegram_user_id, require_rep=True
            )
            row: RoomUtilitySetting = await UtilityRepository(uow._session).upsert_setting(
                room.id,
                utility_type,
                unit_price=unit_price,
                last_reading=last_reading,
                last_billing_period=last_billing_period,
            )
            await uow.commit()
            return UtilitySettingInfo(
                utility_type=row.utility_type,
                unit_price=row.unit_price,
                last_reading=row.last_reading,
                last_billing_period=row.last_billing_period,
            )

    async def scan_utility_meter(
        self,
        chat_id: int,
        telegram_user_id: int,
        utility_type: UtilityType,
        billing_period: str,
        image_bytes: bytes,
        content_type: str,
    ) -> MeterScanResult:
        if utility_type not in _METER_DOC_TYPES:
            raise ValidationError("Chỉ hỗ trợ quét công tơ ELECTRICITY hoặc WATER.")
        period_norm, _, _ = _parse_period(billing_period)
        normalized_mime, ext = self._validate_image(image_bytes, content_type)
        now = self._now_fn()

        async with self._uow_factory() as uow:
            room, member = await self._load_room_and_member(
                uow, chat_id, telegram_user_id, require_rep=True
            )
            utility_repo = UtilityRepository(uow._session)

            # UC04-AF05: block duplicate before consuming scan quota.
            duplicate = await utility_repo.find_duplicate_utility_bill(
                room.id, utility_type, period_norm
            )
            if duplicate is not None:
                raise DuplicateUtilityBillError(
                    duplicate.id,
                    f"Hóa đơn {utility_type.value} kỳ {period_norm} đã tồn tại "
                    f"(ID: {duplicate.id}).",
                )

            self._prepare_scan_quota_and_rate_limit(room, now)
            attachment = await self._store_attachment(
                uow,
                room_id=room.id,
                member_id=member.id,
                kind="meter",
                image_bytes=image_bytes,
                normalized_mime=normalized_mime,
                ext=ext,
            )

            ocr_result = await self._ocr_adapter.extract(
                image_bytes,
                mime_type=normalized_mime,
                expected_type=_METER_DOC_TYPES[utility_type],
            )
            scans_remaining = await self._finalize_scan_quota(
                uow,
                room,
                counts_towards_quota=ocr_result.counts_towards_quota,
                now=now,
                user_id=member.user_id,
            )

            setting = await utility_repo.get_setting(room.id, utility_type)
            prev_reading = setting.last_reading if setting else None
            unit_price = setting.unit_price if setting else None
            curr_reading = ocr_result.meter_reading

            missing_prev = prev_reading is None
            missing_price = unit_price is None
            invalid_reading = (
                curr_reading is not None
                and prev_reading is not None
                and curr_reading < prev_reading
            )
            consumption: int | None = None
            calculated_total: int | None = None
            if (
                curr_reading is not None
                and prev_reading is not None
                and curr_reading >= prev_reading
            ):
                consumption = curr_reading - prev_reading
                if unit_price is not None:
                    calculated_total = consumption * unit_price

            await uow.commit()

        return MeterScanResult(
            attachment_id=attachment.id,
            status=ocr_result.status,
            utility_type=utility_type,
            billing_period=period_norm,
            curr_reading=curr_reading,
            prev_reading=prev_reading,
            unit_price=unit_price,
            consumption=consumption,
            calculated_total=calculated_total,
            missing_prev_reading=missing_prev,
            missing_unit_price=missing_price,
            invalid_reading=invalid_reading,
            scans_remaining=scans_remaining,
            engine_used=ocr_result.engine_used,
            confidence=ocr_result.confidence,
            warnings=tuple(ocr_result.warnings),
        )

    async def scan_landlord_invoice(
        self,
        chat_id: int,
        telegram_user_id: int,
        billing_period: str,
        image_bytes: bytes,
        content_type: str,
    ) -> LandlordInvoiceScanResult:
        period_norm, _, _ = _parse_period(billing_period)
        normalized_mime, ext = self._validate_image(image_bytes, content_type)
        now = self._now_fn()

        async with self._uow_factory() as uow:
            room, member = await self._load_room_and_member(
                uow, chat_id, telegram_user_id, require_rep=True
            )
            self._prepare_scan_quota_and_rate_limit(room, now)

            attachment = await self._store_attachment(
                uow,
                room_id=room.id,
                member_id=member.id,
                kind="invoice",
                image_bytes=image_bytes,
                normalized_mime=normalized_mime,
                ext=ext,
            )

            ocr_result = await self._ocr_adapter.extract(
                image_bytes,
                mime_type=normalized_mime,
                expected_type="LANDLORD_INVOICE",
            )
            scans_remaining = await self._finalize_scan_quota(
                uow,
                room,
                counts_towards_quota=ocr_result.counts_towards_quota,
                now=now,
                user_id=member.user_id,
            )

            utility_repo = UtilityRepository(uow._session)
            settings_by_type = {
                s.utility_type: s for s in await utility_repo.list_settings(room.id)
            }
            categories = await uow.rooms.list_categories(room.id)
            cat_by_lower = {c.name.strip().lower(): c for c in categories}
            rent_cat = cat_by_lower.get("rent")
            other_cat = cat_by_lower.get("other")

            previews: list[InvoiceLinePreview] = []
            for item in ocr_result.line_items:
                u_type = UtilityType(item.utility_type) if item.utility_type else None
                saved = settings_by_type.get(u_type) if u_type else None
                prev_r = (
                    item.prev_reading
                    if item.prev_reading is not None
                    else (saved.last_reading if saved else None)
                )
                unit_p = (
                    item.unit_price
                    if item.unit_price is not None
                    else (saved.unit_price if saved else None)
                )
                curr_r = item.curr_reading
                consumption = (
                    curr_r - prev_r
                    if curr_r is not None and prev_r is not None and curr_r >= prev_r
                    else None
                )
                amt = item.amount
                if amt is None and consumption is not None and unit_p is not None:
                    amt = consumption * unit_p

                matched_cat = cat_by_lower.get(item.category_hint.strip().lower()) or other_cat
                previews.append(
                    InvoiceLinePreview(
                        description=item.description,
                        amount=amt,
                        category_hint=item.category_hint,
                        category_id=matched_cat.id if matched_cat else None,
                        utility_type=u_type,
                        prev_reading=prev_r,
                        curr_reading=curr_r,
                        unit_price=unit_p,
                        consumption=consumption,
                    )
                )

            if not previews and ocr_result.total_amount is not None:
                previews.append(
                    InvoiceLinePreview(
                        description=f"Tiền phòng & dịch vụ kỳ {period_norm}",
                        amount=ocr_result.total_amount,
                        category_hint="Rent",
                        category_id=(
                            rent_cat.id
                            if rent_cat
                            else (other_cat.id if other_cat else None)
                        ),
                        utility_type=UtilityType.RENT,
                        prev_reading=None,
                        curr_reading=None,
                        unit_price=None,
                        consumption=None,
                    )
                )

            inferred_total = ocr_result.total_amount
            if inferred_total is None and previews and all(p.amount is not None for p in previews):
                inferred_total = sum(p.amount for p in previews if p.amount is not None)

            await uow.commit()

        return LandlordInvoiceScanResult(
            attachment_id=attachment.id,
            status=ocr_result.status,
            billing_period=period_norm,
            total_amount=inferred_total,
            merchant=ocr_result.merchant,
            date_text=ocr_result.date_text,
            combined_rent_category_id=rent_cat.id if rent_cat else None,
            items=tuple(previews),
            scans_remaining=scans_remaining,
            engine_used=ocr_result.engine_used,
            confidence=ocr_result.confidence,
            warnings=tuple(ocr_result.warnings),
        )

    async def commit_bill_expenses(
        self,
        chat_id: int,
        telegram_user_id: int,
        billing_period: str,
        items: Sequence[BillExpenseItemInput],
        *,
        attachment_id: uuid.UUID | None = None,
        split_type: SplitType = SplitType.EQUAL,
        participant_member_ids: Sequence[uuid.UUID] | None = None,
        shares: Mapping[uuid.UUID, int] | None = None,
        now: datetime | None = None,
    ) -> list[ExpenseSummary]:
        if not items:
            raise ValidationError("Cần ít nhất một khoản chi để tạo hóa đơn.")
        period_norm, _, _ = _parse_period(billing_period)
        effective_now = now or self._now_fn()

        async with self._uow_factory() as uow:
            # Serialize the duplicate check and insert with landlord invoice sharing.
            room, actor = await self._load_room_and_member(
                uow, chat_id, telegram_user_id, require_rep=True, lock_room=True
            )
            utility_repo = UtilityRepository(uow._session)

            if attachment_id is not None:
                att = await utility_repo.get_attachment(attachment_id)
                if att is None or att.room_id != room.id:
                    raise ValidationError("Ảnh đính kèm không hợp lệ cho phòng này.")

            active_members = self._active_members_map(room)
            members_by_id = {m.id: m for m in room.members}
            seen_meter_types: set[UtilityType] = set()
            summaries: list[ExpenseSummary] = []

            for item in items:
                desc = item.description.strip()
                if not desc or len(desc) > 500:
                    raise ValidationError("Nhập mô tả từ 1 đến 500 ký tự.")

                is_meter_utility = item.utility_type in {
                    UtilityType.ELECTRICITY,
                    UtilityType.WATER,
                }
                effective_prev = item.prev_reading
                effective_price = item.unit_price
                curr_reading = item.curr_reading

                if is_meter_utility:
                    assert item.utility_type is not None
                    if item.utility_type in seen_meter_types:
                        raise ConflictError(
                            f"Trùng loại hóa đơn {item.utility_type.value} "
                            f"trong cùng kỳ {period_norm}.",
                            code="DUPLICATE_UTILITY_BILL",
                        )
                    seen_meter_types.add(item.utility_type)

                    duplicate = await utility_repo.find_duplicate_utility_bill(
                        room.id, item.utility_type, period_norm
                    )
                    if duplicate is not None:
                        raise DuplicateUtilityBillError(
                            duplicate.id,
                            f"Hóa đơn {item.utility_type.value} kỳ {period_norm} đã tồn tại "
                            f"(ID: {duplicate.id}).",
                        )

                    setting = await utility_repo.get_setting(room.id, item.utility_type)
                    if effective_price is not None and effective_price <= 0:
                        raise ValidationError("Đơn giá phải lớn hơn 0đ.")
                    if effective_prev is not None and effective_prev < 0:
                        raise ValidationError("Chỉ số cũ không được âm.")
                    if effective_prev is not None or effective_price is not None:
                        setting = await utility_repo.upsert_setting(
                            room.id,
                            item.utility_type,
                            unit_price=effective_price,
                            last_reading=effective_prev,
                        )
                    if effective_prev is None and setting is not None:
                        effective_prev = setting.last_reading
                    if effective_price is None and setting is not None:
                        effective_price = setting.unit_price

                if curr_reading is not None:
                    if curr_reading < 0:
                        raise ValidationError("Chỉ số mới không được âm.")
                    if effective_prev is None:
                        raise ValidationError(
                            "Thiếu chỉ số công tơ kỳ trước.",
                            code="MISSING_PREV_READING",
                        )
                    if curr_reading < effective_prev:
                        raise ValidationError(
                            f"Chỉ số mới ({curr_reading}) không thể nhỏ hơn "
                            f"chỉ số cũ ({effective_prev}).",
                            code="INVALID_METER_READING",
                        )

                total_amount = item.amount
                if total_amount is None:
                    if curr_reading is None or effective_prev is None:
                        raise ValidationError("Cần nhập số tiền hoặc chỉ số công tơ.")
                    if effective_price is None:
                        raise ValidationError(
                            "Thiếu đơn giá điện/nước.",
                            code="MISSING_UNIT_PRICE",
                        )
                    total_amount = (curr_reading - effective_prev) * effective_price
                if total_amount <= 0:
                    raise ValidationError("Tổng tiền phải lớn hơn 0đ.")

                default_cat = (
                    _UTILITY_CATEGORY_MAP.get(item.utility_type, "Other")
                    if item.utility_type is not None
                    else "Other"
                )
                category = await self._resolve_category(
                    uow,
                    room.id,
                    category_id=item.category_id,
                    category_name=item.category_name,
                    default_name=default_cat,
                )

                item_split_type = item.split_type or split_type
                item_participants = (
                    item.participant_member_ids
                    if item.participant_member_ids is not None
                    else participant_member_ids
                )
                item_shares = item.shares if item.shares is not None else shares
                splits = self._compute_splits(
                    total_amount=total_amount,
                    split_type=item_split_type,
                    payer_member_id=actor.id,
                    active_members=active_members,
                    participant_member_ids=item_participants,
                    shares=item_shares,
                )

                if item.source_type is not None:
                    item_source = item.source_type
                elif is_meter_utility and curr_reading is not None:
                    item_source = SourceType.METER
                elif attachment_id is not None:
                    item_source = SourceType.PHOTO
                else:
                    item_source = SourceType.TEXT

                creator_only = {sp.member_id for sp in splits} == {actor.id}
                status = ExpenseStatus.CONFIRMED if creator_only else ExpenseStatus.PENDING
                confirmed_at = effective_now if creator_only else None

                # BR02: Utility/Rent/bill commitments require manual approval.
                expense = Expense(
                    room_id=room.id,
                    category_id=category.id,
                    created_by_member_id=actor.id,
                    payer_member_id=actor.id,
                    description=desc,
                    total_amount=total_amount,
                    split_type=item_split_type,
                    status=status,
                    source_type=item_source,
                    utility_type=item.utility_type,
                    billing_period=period_norm,
                    meter_prev_reading=effective_prev,
                    meter_curr_reading=curr_reading,
                    meter_unit_price=effective_price,
                    receipt_attachment_id=attachment_id,
                    review_window_minutes=None,
                    review_deadline=None,
                    auto_confirm_disabled=True,
                    confirmed_at=confirmed_at,
                    splits=splits,
                    approvals=[
                        ExpenseApproval(
                            member_id=actor.id,
                            decision=ApprovalDecision.AGREE,
                            expense_version=1,
                        )
                    ],
                )
                await uow.expenses.add(expense)
                if status == ExpenseStatus.CONFIRMED:
                    await self._post_ledger(uow, expense, effective_now)
                    await on_utility_expense_confirmed(uow, expense)
                else:
                    uow.expenses.enqueue(expense)

                summaries.append(
                    self._to_summary(
                        expense, category_name=category.name, members_by_id=members_by_id
                    )
                )

            await uow.commit()
            return summaries

    async def on_utility_expense_confirmed(self, uow: UnitOfWork, expense: Expense) -> None:
        await on_utility_expense_confirmed(uow, expense)

    # --- UC11 Filtered Ledger & Private Image Streaming ----------------------

    async def get_filtered_ledger(
        self,
        chat_id: int,
        telegram_user_id: int,
        *,
        period: str | None = None,
        category_id: uuid.UUID | None = None,
        status: ExpenseStatus | None = None,
        days: int | None = None,
        limit: int = DEFAULT_LEDGER_LIMIT,
    ) -> FilteredLedgerResult:
        if status == ExpenseStatus.DRAFT:
            raise ValidationError("Bản nháp riêng tư không nằm trong sổ chi tiêu chung.")
        if days is not None and days <= 0:
            raise ValidationError("Số ngày lọc phải lớn hơn 0.")

        limit = max(1, min(limit, MAX_LEDGER_LIMIT))
        now = self._now_fn()

        if period is not None:
            period_label, period_start, period_end = _parse_period(period)
        else:
            period_label = now.astimezone(UTC).strftime("%Y-%m")
            _, period_start, period_end = _parse_period(period_label)

        async with self._uow_factory() as uow:
            room, viewer = await self._load_room_and_member(
                uow, chat_id, telegram_user_id, require_active=False
            )
            if viewer.status == MemberStatus.LEFT:
                raise PermissionDeniedError("Bạn đã rời phòng này.")

            history_limited = False
            settled_since: datetime | None = None
            if room.plan_type == PlanType.FREE:
                cutoff_30d = now - timedelta(days=FREE_HISTORY_DAYS)
                if days is not None and days > FREE_HISTORY_DAYS:
                    history_limited = True
                    settled_since = cutoff_30d
                elif days is not None:
                    settled_since = now - timedelta(days=days)
                else:
                    settled_since = cutoff_30d
                if period is not None and period_start < cutoff_30d:
                    history_limited = True
            elif days is not None:
                settled_since = now - timedelta(days=days)

            utility_repo = UtilityRepository(uow._session)
            expenses = await utility_repo.list_filtered_expenses(
                room.id,
                period_label=period_label if period is not None else None,
                period_start=period_start if period is not None else None,
                period_end=period_end if period is not None else None,
                category_id=category_id,
                status=status,
                settled_since=settled_since,
                limit=limit,
            )
            breakdown_rows: list[CategorySpendRow] = await utility_repo.aggregate_category_spending(
                room.id,
                since=period_start,
                until=period_end,
                settled_since=(now - timedelta(days=FREE_HISTORY_DAYS))
                if room.plan_type == PlanType.FREE
                else None,
            )
            categories = {
                c.id: c.name
                for c in await uow.rooms.list_categories(room.id, include_archived=True)
            }

        names = {m.id: m.user.display_name for m in room.members}
        items = tuple(
            LedgerItemInfo(
                expense_id=exp.id,
                description=exp.description,
                total_amount=exp.total_amount,
                category_id=exp.category_id,
                category_name=categories.get(exp.category_id, ""),
                payer_member_id=exp.payer_member_id,
                payer_name=names.get(exp.payer_member_id, "Thành viên"),
                status=exp.status,
                source_type=exp.source_type,
                utility_type=exp.utility_type,
                billing_period=exp.billing_period,
                receipt_attachment_id=exp.receipt_attachment_id,
                viewer_share=next(
                    (sp.share_amount for sp in exp.splits if sp.member_id == viewer.id),
                    None,
                ),
                created_at=exp.created_at,
                confirmed_at=exp.confirmed_at,
                version=exp.version,
                viewer_must_vote=exp.status == ExpenseStatus.PENDING
                and viewer.id != exp.created_by_member_id
                and viewer.id in {exp.payer_member_id, *(sp.member_id for sp in exp.splits)}
                and all(a.member_id != viewer.id for a in exp.approvals),
            )
            for exp in expenses
        )
        breakdown = tuple(
            CategoryBreakdownItem(
                category_id=row.category_id,
                category_name=row.category_name,
                total_amount=row.total_amount,
                expense_count=row.expense_count,
            )
            for row in breakdown_rows
        )
        return FilteredLedgerResult(
            room_id=room.id,
            room_name=room.name,
            plan_type=room.plan_type,
            period=period_label,
            history_limited=history_limited,
            expenses=items,
            category_breakdown=breakdown,
            total_confirmed_spending=sum(row.total_amount for row in breakdown),
        )

    async def get_attachment_bytes(
        self,
        attachment_id: uuid.UUID,
        telegram_user_id: int,
    ) -> tuple[bytes, str]:
        async with self._uow_factory() as uow:
            attachment = await UtilityRepository(uow._session).get_attachment(attachment_id)
            if attachment is None:
                raise NotFoundError("Không tìm thấy ảnh đính kèm.")
            room = await uow.rooms.get_room(attachment.room_id)
            if room is None:
                raise NotFoundError("Không tìm thấy phòng chứa ảnh này.")
            is_member = any(
                m.user.telegram_user_id == telegram_user_id for m in room.members
            )
            if not is_member:
                raise PermissionDeniedError("Bạn không có quyền xem ảnh này.")
            object_key = attachment.object_key
            fallback_mime = attachment.content_type

        try:
            data, content_type = await self._image_store.get(object_key)
        except ObjectNotFoundError as exc:
            raise NotFoundError("Không tìm thấy tệp ảnh trên hệ thống lưu trữ.") from exc
        return data, content_type or fallback_mime

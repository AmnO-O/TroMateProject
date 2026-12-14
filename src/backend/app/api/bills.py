from __future__ import annotations

import email.parser
import email.policy
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from app.adapters.image_ocr import ImageOCRAdapter
from app.adapters.image_store import MAX_IMAGE_BYTES, create_image_store
from app.core.init_data import InitDataError, ValidatedInitData, validate_init_data
from app.db.enums import ExpenseStatus, SourceType, SplitType, UtilityType
from app.services.bill_and_draft_service import (
    DEFAULT_LEDGER_LIMIT,
    MAX_LEDGER_LIMIT,
    BillAndDraftService,
    BillExpenseItemInput,
    DuplicateUtilityBillError,
    ExpenseSummary,
    FilteredLedgerResult,
    LandlordInvoiceScanResult,
    MeterScanResult,
    ScanReviewResult,
    UtilitySettingInfo,
)
from app.services.errors import ServiceError

router = APIRouter()

_MAX_MULTIPART_BYTES = MAX_IMAGE_BYTES + 512 * 1024


def _validate_init_data(raw_init_data: str | None, request: Request) -> ValidatedInitData:
    if not raw_init_data:
        raise HTTPException(
            status_code=401,
            detail={
                "code": "MISSING_INIT_DATA",
                "message": "X-Telegram-Init-Data header is required",
            },
        )
    settings = request.app.state.settings
    try:
        return validate_init_data(
            raw_init_data,
            settings.telegram_bot_token,
            max_age_seconds=settings.miniapp_initdata_max_age_seconds,
            max_length=settings.miniapp_initdata_max_length,
        )
    except InitDataError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


def _extract_chat_id(session: ValidatedInitData) -> int | None:
    if session.chat and "id" in session.chat:
        return int(session.chat["id"])
    param = session.start_param or ""
    try:
        if param.startswith("room_"):
            return int(param.removeprefix("room_"))
        if param.startswith("expense_"):
            return int(param.split("_")[2])
    except (IndexError, ValueError):
        return None
    return None


def _service_http_error(exc: ServiceError) -> HTTPException:
    detail: dict[str, Any] = {"code": exc.code, "message": exc.message}
    if isinstance(exc, DuplicateUtilityBillError):
        detail["existing_expense_id"] = str(exc.existing_expense_id)
    return HTTPException(status_code=exc.http_status, detail=detail)


async def _sync_room(request: Request, chat_id: int, user_id: int) -> None:
    engine = getattr(request.app.state, "bot_engine", None)
    if engine is not None and hasattr(engine, "resolve_room"):
        try:
            await engine.resolve_room(chat_id, user_id=user_id)
        except ServiceError as exc:
            raise _service_http_error(exc) from exc


def _wake_delivery(request: Request) -> None:
    engine = getattr(request.app.state, "bot_engine", None)
    if engine is not None and hasattr(engine, "wake_delivery"):
        engine.wake_delivery()


async def _room_context(
    init_data: str | None,
    request: Request,
    *,
    explicit_chat_id: int | None = None,
    sync_room: bool = True,
) -> tuple[int, int]:
    session = _validate_init_data(init_data, request)
    if not session.user or "id" not in session.user:
        raise HTTPException(
            status_code=400,
            detail={"code": "MISSING_USER", "message": "initData does not identify a user"},
        )
    user_id = int(session.user["id"])
    token_chat_id = _extract_chat_id(session)
    if (
        token_chat_id is not None
        and explicit_chat_id is not None
        and token_chat_id != explicit_chat_id
    ):
        raise HTTPException(
            status_code=403,
            detail={"code": "ROOM_MISMATCH", "message": "chat_id does not match initData room"},
        )
    chat_id = token_chat_id if token_chat_id is not None else explicit_chat_id
    if chat_id is None:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "MISSING_ROOM_CONTEXT",
                "message": "Room context is required (initData chat/start_param or chat_id)",
            },
        )
    if sync_room:
        await _sync_room(request, chat_id, user_id)
    return user_id, chat_id


def _user_context(init_data: str | None, request: Request) -> int:
    session = _validate_init_data(init_data, request)
    if not session.user or "id" not in session.user:
        raise HTTPException(
            status_code=400,
            detail={"code": "MISSING_USER", "message": "initData does not identify a user"},
        )
    return int(session.user["id"])


def _bill_service(request: Request) -> BillAndDraftService:
    service = getattr(request.app.state, "bill_and_draft_service", None)
    if service is None:
        settings = getattr(request.app.state, "settings", None)
        image_store = (
            create_image_store(
                backend=settings.image_storage_backend,
                local_root=settings.local_storage_dir,
                r2_endpoint_url=settings.r2_endpoint_url,
                r2_access_key_id=settings.r2_access_key_id,
                r2_secret_access_key=settings.r2_secret_access_key,
                r2_bucket_name=settings.r2_bucket_name,
            )
            if settings is not None
            else None
        )
        ocr_adapter = (
            ImageOCRAdapter(
                api_key=settings.gemini_api_key,
                receipt_model=settings.gemini_model,
                meter_model=settings.gemini_meter_model,
            )
            if settings is not None
            else None
        )
        service = BillAndDraftService(ocr_adapter=ocr_adapter, image_store=image_store)
        request.app.state.bill_and_draft_service = service
    return service


async def _parse_multipart_upload(request: Request) -> tuple[bytes, str, dict[str, str]]:
    content_type = request.headers.get("content-type", "")
    if not content_type.lower().startswith("multipart/form-data"):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_CONTENT_TYPE",
                "message": "Expected multipart/form-data upload",
            },
        )
    body = await request.body()
    if len(body) > _MAX_MULTIPART_BYTES:
        raise HTTPException(
            status_code=413,
            detail={"code": "PAYLOAD_TOO_LARGE", "message": "Uploaded image exceeds size limit"},
        )
    raw_msg = (
        b"Content-Type: "
        + content_type.encode("latin-1", errors="ignore")
        + b"\r\nMIME-Version: 1.0\r\n\r\n"
        + body
    )
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(raw_msg)
    if not msg.is_multipart():
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_MULTIPART", "message": "Malformed multipart/form-data body"},
        )

    image_bytes: bytes | None = None
    image_mime = "application/octet-stream"
    fields: dict[str, str] = {}

    for part in msg.iter_parts():
        field_name = part.get_param("name", header="content-disposition")
        filename = part.get_filename()
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        if filename is not None or field_name in {"file", "image", "photo"}:
            image_bytes = payload
            image_mime = part.get_content_type() or "application/octet-stream"
        elif field_name:
            fields[field_name] = payload.decode("utf-8", errors="replace")

    if image_bytes is None:
        raise HTTPException(
            status_code=422,
            detail={"code": "MISSING_FILE", "message": "Missing image file part"},
        )
    return image_bytes, image_mime, fields


def _optional_int_field(raw: str | None, field_name: str) -> int | None:
    if raw is None or not raw.strip():
        return None
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_INPUT", "message": f"{field_name} must be an integer"},
        ) from exc


# --- Request / Response Serializers ------------------------------------------


class CreateExpenseRequest(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    total_amount: int = Field(gt=0, le=9_007_199_254_740_991)
    category_id: UUID | None = None
    payer_member_id: UUID | None = None
    split_type: SplitType = SplitType.EQUAL
    participant_member_ids: list[UUID] | None = None
    shares: dict[UUID, int] | None = None
    source_type: SourceType = SourceType.TEXT
    receipt_attachment_id: UUID | None = None
    auto_confirm_enabled: bool = True
    as_draft: bool = False
    chat_id: int | None = None


class UpdateDraftRequest(BaseModel):
    description: str | None = Field(default=None, min_length=1, max_length=500)
    total_amount: int | None = Field(default=None, gt=0, le=9_007_199_254_740_991)
    category_id: UUID | None = None
    payer_member_id: UUID | None = None
    split_type: SplitType | None = None
    participant_member_ids: list[UUID] | None = None
    shares: dict[UUID, int] | None = None
    auto_confirm_enabled: bool | None = None
    receipt_attachment_id: UUID | None = None
    chat_id: int | None = None


class ShareDraftRequest(BaseModel):
    auto_confirm_enabled: bool | None = None
    chat_id: int | None = None


class UpsertUtilitySettingRequest(BaseModel):
    utility_type: UtilityType
    unit_price: int | None = Field(default=None, gt=0, le=9_007_199_254_740_991)
    last_reading: int | None = Field(default=None, ge=0)
    last_billing_period: str | None = Field(default=None, max_length=16)
    chat_id: int | None = None


class BillItemPayload(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    amount: int | None = Field(default=None, gt=0, le=9_007_199_254_740_991)
    category_id: UUID | None = None
    category_name: str | None = None
    utility_type: UtilityType | None = None
    source_type: SourceType | None = None
    prev_reading: int | None = Field(default=None, ge=0)
    curr_reading: int | None = Field(default=None, ge=0)
    unit_price: int | None = Field(default=None, gt=0, le=9_007_199_254_740_991)
    split_type: SplitType | None = None
    participant_member_ids: list[UUID] | None = None
    shares: dict[UUID, int] | None = None


class CommitBillsRequest(BaseModel):
    billing_period: str = Field(min_length=1, max_length=16)
    items: list[BillItemPayload] = Field(min_length=1)
    attachment_id: UUID | None = None
    split_type: SplitType = SplitType.EQUAL
    participant_member_ids: list[UUID] | None = None
    shares: dict[UUID, int] | None = None
    chat_id: int | None = None


def _expense_payload(summary: ExpenseSummary) -> dict[str, Any]:
    return {
        "id": str(summary.expense_id),
        "room_id": str(summary.room_id),
        "version": summary.version,
        "status": summary.status.value,
        "description": summary.description,
        "total_amount": summary.total_amount,
        "category_id": str(summary.category_id),
        "category_name": summary.category_name,
        "payer_member_id": str(summary.payer_member_id),
        "payer_name": summary.payer_name,
        "created_by_member_id": str(summary.created_by_member_id),
        "split_type": summary.split_type.value,
        "source_type": summary.source_type.value,
        "splits": [
            {
                "member_id": str(sp.member_id),
                "display_name": sp.display_name,
                "share_amount": sp.share_amount,
                "share_ratio": float(sp.share_ratio) if sp.share_ratio is not None else None,
            }
            for sp in summary.splits
        ],
        "review_window_minutes": summary.review_window_minutes,
        "review_deadline": summary.review_deadline.isoformat()
        if summary.review_deadline
        else None,
        "auto_confirm_disabled": summary.auto_confirm_disabled,
        "receipt_attachment_id": str(summary.receipt_attachment_id)
        if summary.receipt_attachment_id
        else None,
        "utility_type": summary.utility_type.value if summary.utility_type else None,
        "billing_period": summary.billing_period,
        "meter_prev_reading": summary.meter_prev_reading,
        "meter_curr_reading": summary.meter_curr_reading,
        "meter_unit_price": summary.meter_unit_price,
        "created_at": summary.created_at.isoformat(),
        "confirmed_at": summary.confirmed_at.isoformat() if summary.confirmed_at else None,
    }


def _scan_review_payload(scan: ScanReviewResult) -> dict[str, Any]:
    return {
        "attachment_id": str(scan.attachment_id),
        "status": scan.status,
        "document_type": scan.document_type,
        "engine_used": scan.engine_used,
        "counts_towards_quota": scan.counts_towards_quota,
        "scans_remaining": scan.scans_remaining,
        "total_amount": scan.total_amount,
        "merchant": scan.merchant,
        "date_text": scan.date_text,
        "description": scan.description,
        "category_id": str(scan.category_id) if scan.category_id else None,
        "category_name": scan.category_name,
        "line_items": [
            {
                "description": item.description,
                "amount": item.amount,
                "category_hint": item.category_hint,
                "utility_type": item.utility_type,
                "prev_reading": item.prev_reading,
                "curr_reading": item.curr_reading,
                "unit_price": item.unit_price,
            }
            for item in scan.line_items
        ],
        "missing_fields": list(scan.missing_fields),
        "confidence": scan.confidence,
        "warnings": list(scan.warnings),
        "caption": scan.caption,
    }


def _utility_setting_payload(item: UtilitySettingInfo) -> dict[str, Any]:
    return {
        "utility_type": item.utility_type.value,
        "unit_price": item.unit_price,
        "last_reading": item.last_reading,
        "last_billing_period": item.last_billing_period,
    }


def _meter_scan_payload(scan: MeterScanResult) -> dict[str, Any]:
    return {
        "attachment_id": str(scan.attachment_id),
        "status": scan.status,
        "utility_type": scan.utility_type.value,
        "billing_period": scan.billing_period,
        "curr_reading": scan.curr_reading,
        "prev_reading": scan.prev_reading,
        "unit_price": scan.unit_price,
        "consumption": scan.consumption,
        "calculated_total": scan.calculated_total,
        "missing_prev_reading": scan.missing_prev_reading,
        "missing_unit_price": scan.missing_unit_price,
        "invalid_reading": scan.invalid_reading,
        "scans_remaining": scan.scans_remaining,
        "engine_used": scan.engine_used,
        "confidence": scan.confidence,
        "warnings": list(scan.warnings),
    }


def _invoice_scan_payload(scan: LandlordInvoiceScanResult) -> dict[str, Any]:
    return {
        "attachment_id": str(scan.attachment_id),
        "status": scan.status,
        "billing_period": scan.billing_period,
        "total_amount": scan.total_amount,
        "merchant": scan.merchant,
        "date_text": scan.date_text,
        "combined_rent_category_id": str(scan.combined_rent_category_id)
        if scan.combined_rent_category_id
        else None,
        "items": [
            {
                "description": item.description,
                "amount": item.amount,
                "category_hint": item.category_hint,
                "category_id": str(item.category_id) if item.category_id else None,
                "utility_type": item.utility_type.value if item.utility_type else None,
                "prev_reading": item.prev_reading,
                "curr_reading": item.curr_reading,
                "unit_price": item.unit_price,
                "consumption": item.consumption,
            }
            for item in scan.items
        ],
        "scans_remaining": scan.scans_remaining,
        "engine_used": scan.engine_used,
        "confidence": scan.confidence,
        "warnings": list(scan.warnings),
    }


def _ledger_payload(result: FilteredLedgerResult) -> dict[str, Any]:
    return {
        "ok": True,
        "currency": "VND",
        "room": {"id": str(result.room_id), "name": result.room_name},
        "plan_type": result.plan_type.value,
        "period": result.period,
        "history_limited": result.history_limited,
        "total_confirmed_spending": result.total_confirmed_spending,
        "category_breakdown": [
            {
                "category_id": str(row.category_id),
                "category_name": row.category_name,
                "total_amount": row.total_amount,
                "expense_count": row.expense_count,
            }
            for row in result.category_breakdown
        ],
        "expenses": [
            {
                "id": str(item.expense_id),
                "description": item.description,
                "total_amount": item.total_amount,
                "category_id": str(item.category_id),
                "category_name": item.category_name,
                "payer_member_id": str(item.payer_member_id),
                "payer_name": item.payer_name,
                "status": item.status.value,
                "source_type": item.source_type.value,
                "utility_type": item.utility_type.value if item.utility_type else None,
                "billing_period": item.billing_period,
                "receipt_attachment_id": str(item.receipt_attachment_id)
                if item.receipt_attachment_id
                else None,
                "my_share": item.viewer_share,
                "created_at": item.created_at.isoformat(),
                "confirmed_at": item.confirmed_at.isoformat() if item.confirmed_at else None,
            }
            for item in result.expenses
        ],
    }


# --- Routes ------------------------------------------------------------------


@router.post("/expenses/create")
async def create_expense_or_draft(
    payload: CreateExpenseRequest,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    user_id, chat_id = await _room_context(init_data, request, explicit_chat_id=payload.chat_id)
    try:
        summary = await _bill_service(request).create_expense_or_draft(
            chat_id,
            user_id,
            description=payload.description,
            total_amount=payload.total_amount,
            category_id=payload.category_id,
            payer_member_id=payload.payer_member_id,
            split_type=payload.split_type,
            participant_member_ids=payload.participant_member_ids,
            shares=payload.shares,
            source_type=payload.source_type,
            receipt_attachment_id=payload.receipt_attachment_id,
            auto_confirm_enabled=payload.auto_confirm_enabled,
            as_draft=payload.as_draft,
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    if summary.status == ExpenseStatus.PENDING:
        _wake_delivery(request)
    return {"ok": True, "expense": _expense_payload(summary)}


@router.post("/expenses/receipt-scan")
async def scan_receipt(
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
) -> dict[str, Any]:
    image_bytes, image_mime, fields = await _parse_multipart_upload(request)
    explicit_chat_id = (
        chat_id
        if chat_id is not None
        else _optional_int_field(fields.get("chat_id"), "chat_id")
    )
    user_id, resolved_chat_id = await _room_context(
        init_data, request, explicit_chat_id=explicit_chat_id, sync_room=False
    )
    try:
        scan = await _bill_service(request).scan_receipt(
            resolved_chat_id,
            user_id,
            image_bytes,
            image_mime,
            caption=fields.get("caption", ""),
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "scan": _scan_review_payload(scan)}


@router.get("/drafts/{draft_id}")
async def get_draft(
    draft_id: UUID,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _room_context(
        init_data, request, explicit_chat_id=chat_id, sync_room=False
    )
    try:
        summary = await _bill_service(request).get_draft(resolved_chat_id, user_id, draft_id)
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "draft": _expense_payload(summary)}


@router.patch("/drafts/{draft_id}")
async def update_draft(
    draft_id: UUID,
    payload: UpdateDraftRequest,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    user_id, chat_id = await _room_context(
        init_data, request, explicit_chat_id=payload.chat_id, sync_room=False
    )
    try:
        summary = await _bill_service(request).update_draft(
            chat_id,
            user_id,
            draft_id,
            description=payload.description,
            total_amount=payload.total_amount,
            category_id=payload.category_id,
            payer_member_id=payload.payer_member_id,
            split_type=payload.split_type,
            participant_member_ids=payload.participant_member_ids,
            shares=payload.shares,
            auto_confirm_enabled=payload.auto_confirm_enabled,
            receipt_attachment_id=payload.receipt_attachment_id,
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "draft": _expense_payload(summary)}


@router.post("/drafts/{draft_id}/share")
async def share_draft(
    draft_id: UUID,
    request: Request,
    payload: Annotated[ShareDraftRequest | None, Body()] = None,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
) -> dict[str, Any]:
    explicit_chat_id = payload.chat_id if payload and payload.chat_id is not None else chat_id
    user_id, resolved_chat_id = await _room_context(
        init_data, request, explicit_chat_id=explicit_chat_id
    )
    try:
        summary = await _bill_service(request).share_draft(
            resolved_chat_id,
            user_id,
            draft_id,
            auto_confirm_enabled=payload.auto_confirm_enabled if payload else None,
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    if summary.status == ExpenseStatus.PENDING:
        _wake_delivery(request)
    return {"ok": True, "expense": _expense_payload(summary)}


@router.delete("/drafts/{draft_id}")
async def discard_draft(
    draft_id: UUID,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _room_context(
        init_data, request, explicit_chat_id=chat_id, sync_room=False
    )
    try:
        await _bill_service(request).discard_draft(resolved_chat_id, user_id, draft_id)
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "deleted": True, "draft_id": str(draft_id)}


@router.get("/utility-settings")
async def get_utility_settings(
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _room_context(
        init_data, request, explicit_chat_id=chat_id, sync_room=False
    )
    try:
        settings_list = await _bill_service(request).get_utility_settings(
            resolved_chat_id, user_id
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "settings": [_utility_setting_payload(item) for item in settings_list]}


@router.put("/utility-settings")
async def upsert_utility_setting(
    payload: UpsertUtilitySettingRequest,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    user_id, chat_id = await _room_context(
        init_data, request, explicit_chat_id=payload.chat_id, sync_room=False
    )
    try:
        setting = await _bill_service(request).upsert_utility_setting(
            chat_id,
            user_id,
            payload.utility_type,
            unit_price=payload.unit_price,
            last_reading=payload.last_reading,
            last_billing_period=payload.last_billing_period,
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "setting": _utility_setting_payload(setting)}


@router.post("/bills/meter-scan")
async def scan_utility_meter(
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
) -> dict[str, Any]:
    image_bytes, image_mime, fields = await _parse_multipart_upload(request)
    explicit_chat_id = (
        chat_id
        if chat_id is not None
        else _optional_int_field(fields.get("chat_id"), "chat_id")
    )
    user_id, resolved_chat_id = await _room_context(
        init_data, request, explicit_chat_id=explicit_chat_id, sync_room=False
    )
    raw_utility_type = (fields.get("utility_type") or "").strip().upper()
    try:
        utility_type = UtilityType(raw_utility_type)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_INPUT",
                "message": "utility_type must be ELECTRICITY or WATER",
            },
        ) from exc
    billing_period = fields.get("billing_period", "")
    try:
        scan = await _bill_service(request).scan_utility_meter(
            resolved_chat_id,
            user_id,
            utility_type,
            billing_period,
            image_bytes,
            image_mime,
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "scan": _meter_scan_payload(scan)}


@router.post("/bills/invoice-scan")
async def scan_landlord_invoice(
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
) -> dict[str, Any]:
    image_bytes, image_mime, fields = await _parse_multipart_upload(request)
    explicit_chat_id = (
        chat_id
        if chat_id is not None
        else _optional_int_field(fields.get("chat_id"), "chat_id")
    )
    user_id, resolved_chat_id = await _room_context(
        init_data, request, explicit_chat_id=explicit_chat_id, sync_room=False
    )
    billing_period = fields.get("billing_period", "")
    try:
        scan = await _bill_service(request).scan_landlord_invoice(
            resolved_chat_id,
            user_id,
            billing_period,
            image_bytes,
            image_mime,
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "scan": _invoice_scan_payload(scan)}


@router.post("/bills/commit")
async def commit_bill_expenses(
    payload: CommitBillsRequest,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    user_id, chat_id = await _room_context(init_data, request, explicit_chat_id=payload.chat_id)
    items = [
        BillExpenseItemInput(
            description=item.description,
            amount=item.amount,
            category_id=item.category_id,
            category_name=item.category_name,
            utility_type=item.utility_type,
            source_type=item.source_type,
            prev_reading=item.prev_reading,
            curr_reading=item.curr_reading,
            unit_price=item.unit_price,
            split_type=item.split_type,
            participant_member_ids=item.participant_member_ids,
            shares=item.shares,
        )
        for item in payload.items
    ]
    try:
        summaries = await _bill_service(request).commit_bill_expenses(
            chat_id,
            user_id,
            payload.billing_period,
            items,
            attachment_id=payload.attachment_id,
            split_type=payload.split_type,
            participant_member_ids=payload.participant_member_ids,
            shares=payload.shares,
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    if any(s.status == ExpenseStatus.PENDING for s in summaries):
        _wake_delivery(request)
    return {"ok": True, "expenses": [_expense_payload(s) for s in summaries]}


@router.get("/ledger")
async def get_filtered_ledger(
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    period: str | None = Query(default=None),
    category_id: Annotated[UUID | None, Query()] = None,
    status: Annotated[ExpenseStatus | None, Query()] = None,
    days: int | None = Query(default=None, ge=1),
    limit: int = Query(default=DEFAULT_LEDGER_LIMIT, ge=1, le=MAX_LEDGER_LIMIT),
    chat_id: int | None = Query(default=None),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _room_context(
        init_data, request, explicit_chat_id=chat_id
    )
    try:
        result = await _bill_service(request).get_filtered_ledger(
            resolved_chat_id,
            user_id,
            period=period,
            category_id=category_id,
            status=status,
            days=days,
            limit=limit,
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return _ledger_payload(result)


@router.get("/images/{attachment_id}")
async def stream_private_image(
    attachment_id: UUID,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> Response:
    user_id = _user_context(init_data, request)
    try:
        data, content_type = await _bill_service(request).get_attachment_bytes(
            attachment_id, user_id
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return Response(
        content=data,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=300"},
    )

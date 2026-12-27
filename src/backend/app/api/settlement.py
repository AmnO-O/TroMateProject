from __future__ import annotations

import base64
import binascii
import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request
from pydantic import BaseModel, Field

from app.adapters.image_store import MAX_IMAGE_BYTES
from app.adapters.vietqr import VIETNAM_BANKS
from app.api import miniapp_deps
from app.core.init_data import ValidatedInitData
from app.services.errors import ServiceError
from app.services.settlement_service import (
    BankAccountInfo,
    PaymentDetail,
    PendingPaymentSummary,
    SettlementPlan,
    SettlementService,
)

router = APIRouter()


class AddBankAccountRequest(BaseModel):
    bank_bin: str = Field(min_length=1, max_length=16)
    account_number: str = Field(min_length=1, max_length=32)
    account_name: str = Field(min_length=1, max_length=128)
    set_default: bool = True


class CreatePaymentRequest(BaseModel):
    recipient_member_id: UUID
    amount: int = Field(gt=0, le=9_007_199_254_740_991)


class OptionalNoteRequest(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


class SubmitTxRefRequest(BaseModel):
    transaction_ref: str = Field(min_length=1, max_length=128)


def _settlement_service(request: Request) -> SettlementService:
    service = getattr(request.app.state, "settlement_service", None)
    if service is None:
        service = SettlementService()
        request.app.state.settlement_service = service
    return service


async def _user_context(init_data: str | None, request: Request) -> tuple[ValidatedInitData, int]:
    return miniapp_deps.validate_session(init_data, request)


async def _room_context(
    init_data: str | None, request: Request
) -> tuple[ValidatedInitData, int, int]:
    session, user_id, chat_id = await miniapp_deps.resolve_room_context(
        init_data, request, require_room=True, sync=True
    )
    assert chat_id is not None
    return session, user_id, chat_id


def _serialize_bank_account(account: BankAccountInfo) -> dict[str, Any]:
    return {
        "id": str(account.id),
        "bank_bin": account.bank_bin,
        "bank_code": account.bank_code,
        "bank_name": account.bank_name,
        "account_number": account.account_number,
        "account_name": account.account_name,
        "is_default": account.is_default,
        "created_at": account.created_at.isoformat(),
    }


def _serialize_pending_payment(item: PendingPaymentSummary) -> dict[str, Any]:
    return {
        "id": str(item.payment_id),
        "payer_member_id": str(item.payer_member_id),
        "payer_name": item.payer_name,
        "recipient_member_id": str(item.recipient_member_id),
        "recipient_name": item.recipient_name,
        "amount": item.amount,
        "status": item.status.value,
        "reference_code": item.reference_code,
        "transaction_ref": item.transaction_ref,
        "dispute_note": item.dispute_note,
        "proof_attachment_id": (
            str(item.proof_attachment_id) if item.proof_attachment_id else None
        ),
        "paid_at": item.paid_at.isoformat() if item.paid_at else None,
        "created_at": item.created_at.isoformat(),
    }


def _serialize_settlement_plan(plan: SettlementPlan) -> dict[str, Any]:
    return {
        "ok": True,
        "currency": "VND",
        "generated_at": plan.generated_at.isoformat(),
        "room": {"id": str(plan.room_id), "name": plan.room_name},
        "settled": plan.is_settled,
        "unconfirmed_expense_count": plan.unconfirmed_expense_count,
        "balances": [
            {
                "member_id": str(b.member_id),
                "telegram_user_id": b.telegram_user_id,
                "name": b.display_name,
                "amount": b.amount,
                "is_me": b.member_id == plan.viewer_member_id,
            }
            for b in plan.balances
        ],
        "transfers": [
            {
                "from_member_id": str(t.from_member_id),
                "from_name": t.from_name,
                "to_member_id": str(t.to_member_id),
                "to_name": t.to_name,
                "amount": t.amount,
                "recipient_has_bank_account": t.recipient_has_bank_account,
            }
            for t in plan.suggested_transfers
        ],
        "pending_payments": [_serialize_pending_payment(p) for p in plan.pending_payments],
    }


def _serialize_payment(detail: PaymentDetail) -> dict[str, Any]:
    return {
        "id": str(detail.payment_id),
        "room_id": str(detail.room_id),
        "payer_member_id": str(detail.payer_member_id),
        "payer_name": detail.payer_name,
        "payer_telegram_user_id": detail.payer_telegram_user_id,
        "recipient_member_id": str(detail.recipient_member_id),
        "recipient_name": detail.recipient_name,
        "recipient_telegram_user_id": detail.recipient_telegram_user_id,
        "bank_account_id": str(detail.bank_account_id) if detail.bank_account_id else None,
        "bank_bin": detail.bank_bin,
        "bank_code": detail.bank_code,
        "bank_name": detail.bank_name,
        "account_number": detail.account_number,
        "account_name": detail.account_name,
        "amount": detail.amount,
        "reference_code": detail.reference_code,
        "vietqr_payload": detail.vietqr_payload,
        "vietqr_svg": detail.vietqr_svg,
        "vietqr_png_data_uri": detail.vietqr_png_data_uri,
        "status": detail.status.value,
        "proof_attachment_id": (
            str(detail.proof_attachment_id) if detail.proof_attachment_id else None
        ),
        "transaction_ref": detail.transaction_ref,
        "dispute_note": detail.dispute_note,
        "paid_at": detail.paid_at.isoformat() if detail.paid_at else None,
        "received_at": detail.received_at.isoformat() if detail.received_at else None,
        "cancelled_at": detail.cancelled_at.isoformat() if detail.cancelled_at else None,
        "cancelled_by_member_id": (
            str(detail.cancelled_by_member_id) if detail.cancelled_by_member_id else None
        ),
        "created_at": detail.created_at.isoformat(),
    }


_MAX_SETTLEMENT_BODY_BYTES = 14 * 1024 * 1024
_MAX_BASE64_CHARS = (MAX_IMAGE_BYTES * 4) // 3 + 1024


async def _extract_proof_from_request(request: Request) -> tuple[bytes | None, str | None]:
    raw_body = await miniapp_deps.read_request_body_limited(request, _MAX_SETTLEMENT_BODY_BYTES)
    if not raw_body:
        return None, None

    content_type = request.headers.get("content-type", "")
    lower_ct = content_type.lower()

    if lower_ct.startswith("multipart/form-data"):
        msg = miniapp_deps.parse_multipart_message(raw_body, content_type)
        for part in msg.iter_parts():
            field_name = part.get_param("name", header="content-disposition")
            filename = part.get_filename()
            if field_name in {"proof", "file", "image"} or filename is not None:
                payload = part.get_payload(decode=True)
                if payload is None:
                    continue
                return payload, part.get_content_type()
        return None, None

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            400, {"code": "INVALID_JSON", "message": "Request body must be valid JSON"}
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(
            422, {"code": "INVALID_INPUT", "message": "JSON body must be an object"}
        )

    raw_b64 = payload.get("proof_base64")
    if raw_b64 is None:
        return None, None
    if not isinstance(raw_b64, str) or not raw_b64.strip():
        raise HTTPException(
            422, {"code": "INVALID_INPUT", "message": "proof_base64 must be a non-empty string"}
        )

    proof_content_type = payload.get("proof_content_type")
    b64_data = raw_b64.strip()
    if b64_data.startswith("data:") and ";base64," in b64_data:
        header_part, b64_data = b64_data.split(";base64,", 1)
        if not proof_content_type:
            proof_content_type = header_part.removeprefix("data:")

    if len(b64_data) > _MAX_BASE64_CHARS:
        raise HTTPException(
            413, {"code": "PAYLOAD_TOO_LARGE", "message": "Uploaded image exceeds size limit"}
        )
    try:
        proof_bytes = base64.b64decode(b64_data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            422, {"code": "INVALID_INPUT", "message": "proof_base64 is not valid base64"}
        ) from exc

    return proof_bytes, proof_content_type


# --- Bank catalog & user bank accounts ---------------------------------------


@router.get("/banks")
async def list_banks() -> dict[str, Any]:
    """Return the supported Vietnamese bank catalog (NAPAS 247 / VietQR)."""

    return {
        "ok": True,
        "banks": [
            {
                "bin": bank.bin,
                "code": bank.code,
                "short_name": bank.short_name,
                "full_name": bank.full_name,
            }
            for bank in VIETNAM_BANKS.values()
        ],
    }


@router.get("/bank-accounts")
async def list_bank_accounts(
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id = await _user_context(init_data, request)
    try:
        accounts = await _settlement_service(request).list_bank_accounts(user_id)
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    return {
        "ok": True,
        "bank_accounts": [_serialize_bank_account(a) for a in accounts],
    }


@router.post("/bank-accounts")
async def add_bank_account(
    payload: AddBankAccountRequest,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id = await _user_context(init_data, request)
    try:
        account = await _settlement_service(request).add_bank_account(
            user_id,
            payload.bank_bin,
            payload.account_number,
            payload.account_name,
            set_default=payload.set_default,
        )
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    return {"ok": True, "bank_account": _serialize_bank_account(account)}


@router.post("/bank-accounts/{bank_account_id}/default")
async def set_default_bank_account(
    bank_account_id: UUID,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id = await _user_context(init_data, request)
    try:
        account = await _settlement_service(request).set_default_bank_account(
            user_id, bank_account_id
        )
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    return {"ok": True, "bank_account": _serialize_bank_account(account)}


@router.delete("/bank-accounts/{bank_account_id}")
async def delete_bank_account(
    bank_account_id: UUID,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id = await _user_context(init_data, request)
    try:
        await _settlement_service(request).delete_bank_account(user_id, bank_account_id)
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    return {"ok": True}


# --- Settlement plan (UC07) --------------------------------------------------


@router.get("/settlement-plan")
async def get_settlement_plan(
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id, chat_id = await _room_context(init_data, request)
    try:
        plan = await _settlement_service(request).get_settlement_plan(chat_id, user_id)
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    return _serialize_settlement_plan(plan)


# --- Payments (UC08 + UC09) --------------------------------------------------


@router.post("/payments")
async def create_payment(
    payload: CreatePaymentRequest,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id, chat_id = await _room_context(init_data, request)
    try:
        payment = await _settlement_service(request).create_payment(
            chat_id, user_id, payload.recipient_member_id, payload.amount
        )
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    return {"ok": True, "payment": _serialize_payment(payment)}


@router.get("/payments/{payment_id}")
async def get_payment(
    payment_id: UUID,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id, chat_id = await _room_context(init_data, request)
    try:
        payment = await _settlement_service(request).get_payment(payment_id, chat_id, user_id)
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    return {"ok": True, "payment": _serialize_payment(payment)}


@router.post("/payments/{payment_id}/paid")
async def mark_payment_paid(
    payment_id: UUID,
    request: Request,
    background: BackgroundTasks,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id, chat_id = await _room_context(init_data, request)
    proof_bytes, proof_content_type = await _extract_proof_from_request(request)
    try:
        payment = await _settlement_service(request).mark_paid(
            payment_id,
            chat_id,
            user_id,
            proof_bytes=proof_bytes,
            proof_content_type=proof_content_type,
        )
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    background.add_task(_settlement_service(request).notify_status, chat_id, payment)
    return {"ok": True, "payment": _serialize_payment(payment)}


@router.post("/payments/{payment_id}/confirm")
async def confirm_payment_received(
    payment_id: UUID,
    request: Request,
    background: BackgroundTasks,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id, chat_id = await _room_context(init_data, request)
    try:
        payment = await _settlement_service(request).confirm_received(payment_id, chat_id, user_id)
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    background.add_task(_settlement_service(request).notify_status, chat_id, payment)
    return {"ok": True, "payment": _serialize_payment(payment)}


@router.post("/payments/{payment_id}/not-received")
async def mark_payment_not_received(
    payment_id: UUID,
    request: Request,
    background: BackgroundTasks,
    payload: OptionalNoteRequest | None = None,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id, chat_id = await _room_context(init_data, request)
    try:
        payment = await _settlement_service(request).mark_not_received(
            payment_id,
            chat_id,
            user_id,
            note=payload.note if payload else None,
        )
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    background.add_task(_settlement_service(request).notify_status, chat_id, payment)
    return {"ok": True, "payment": _serialize_payment(payment)}


@router.post("/payments/{payment_id}/tx-ref")
async def submit_payment_tx_ref(
    payment_id: UUID,
    payload: SubmitTxRefRequest,
    request: Request,
    background: BackgroundTasks,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id, chat_id = await _room_context(init_data, request)
    try:
        payment = await _settlement_service(request).submit_transaction_ref(
            payment_id, chat_id, user_id, payload.transaction_ref
        )
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    background.add_task(_settlement_service(request).notify_status, chat_id, payment)
    return {"ok": True, "payment": _serialize_payment(payment)}


@router.post("/payments/{payment_id}/cancel")
async def cancel_payment(
    payment_id: UUID,
    request: Request,
    background: BackgroundTasks,
    payload: OptionalNoteRequest | None = None,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id, chat_id = await _room_context(init_data, request)
    try:
        payment = await _settlement_service(request).cancel_payment(
            payment_id,
            chat_id,
            user_id,
            note=payload.note if payload else None,
        )
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    background.add_task(_settlement_service(request).notify_status, chat_id, payment)
    return {"ok": True, "payment": _serialize_payment(payment)}


@router.post("/payments/{payment_id}/wrong-bank")
async def report_wrong_bank_details(
    payment_id: UUID,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id, chat_id = await _room_context(init_data, request)
    try:
        result = await _settlement_service(request).report_wrong_bank_details(
            payment_id, chat_id, user_id
        )
    except ServiceError as exc:
        raise miniapp_deps.service_http_error(exc) from exc
    return {
        "ok": True,
        "notice": result.notice,
        "payment": _serialize_payment(result.payment),
    }

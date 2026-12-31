"""Shared Telegram Mini App auth, room-context, and streaming-limit helpers."""

from __future__ import annotations

import email.parser
import email.policy
from email.message import Message
from typing import Any

from fastapi import HTTPException, Request

from app.core.config import Settings, get_settings
from app.core.init_data import InitDataError, ValidatedInitData, validate_init_data
from app.services.bill_and_draft_service import DuplicateUtilityBillError
from app.services.errors import ServiceError


def service_http_error(exc: ServiceError) -> HTTPException:
    detail: dict[str, Any] = {"code": exc.code, "message": exc.message}
    if isinstance(exc, DuplicateUtilityBillError):
        detail["existing_expense_id"] = str(exc.existing_expense_id)
    return HTTPException(status_code=exc.http_status, detail=detail)


def validate_raw_init_data(raw_init_data: str, request: Request) -> ValidatedInitData:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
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


def validate_session(init_data: str | None, request: Request) -> tuple[ValidatedInitData, int]:
    if not init_data:
        raise HTTPException(
            status_code=401,
            detail={
                "code": "MISSING_INIT_DATA",
                "message": "X-Telegram-Init-Data header is required",
            },
        )
    session = validate_raw_init_data(init_data, request)
    if not session.user or "id" not in session.user:
        raise HTTPException(
            status_code=400,
            detail={"code": "MISSING_USER", "message": "initData does not identify a user"},
        )
    return session, int(session.user["id"])


def extract_room_chat_id(session: ValidatedInitData) -> int | None:
    """Extract room chat_id from initData chat or start_param.

    Supported prefixes: ``room_``, ``settings_``, ``expense_``, ``draft_``, ``pay_``.
    """

    if session.chat and "id" in session.chat:
        return int(session.chat["id"])
    param = session.start_param or ""
    try:
        if param.startswith("room_"):
            return int(param.removeprefix("room_"))
        if param.startswith("settings_"):
            return int(param.removeprefix("settings_"))
        if param.startswith(("expense_", "draft_", "pay_")):
            return int(param.split("_")[2])
    except (IndexError, ValueError):
        return None
    return None


async def sync_room(request: Request, chat_id: int, user_id: int) -> None:
    """Apply due auto-confirmations so endpoints read fresh state (no-op without bot_engine)."""

    engine = getattr(request.app.state, "bot_engine", None)
    if engine is not None and hasattr(engine, "resolve_room"):
        try:
            await engine.resolve_room(chat_id, user_id=user_id)
        except ServiceError as exc:
            raise service_http_error(exc) from exc


async def resolve_room_context(
    init_data: str | None,
    request: Request,
    *,
    chat_id: int | None = None,
    x_room_chat_id: int | None = None,
    require_room: bool = True,
    sync: bool = True,
) -> tuple[ValidatedInitData, int, int | None]:
    session, user_id = validate_session(init_data, request)
    param_chat_id = extract_room_chat_id(session)
    explicit_chat_id = chat_id if chat_id is not None else x_room_chat_id
    if (
        explicit_chat_id is not None
        and param_chat_id is not None
        and explicit_chat_id != param_chat_id
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "ROOM_MISMATCH",
                "message": "Room context does not match Telegram initData.",
            },
        )
    resolved_chat_id = explicit_chat_id if explicit_chat_id is not None else param_chat_id
    if require_room and resolved_chat_id is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "MISSING_ROOM_CONTEXT", "message": "Không xác định được phòng."},
        )
    if sync and resolved_chat_id is not None:
        await sync_room(request, resolved_chat_id, user_id)
    return session, user_id, resolved_chat_id


async def read_request_body_limited(request: Request, max_bytes: int) -> bytes:
    """Read request body up to ``max_bytes``, rejecting oversized payloads before buffering."""

    raw_len = request.headers.get("content-length")
    if raw_len is not None:
        try:
            content_length = int(raw_len)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_CONTENT_LENGTH", "message": "Invalid Content-Length"},
            ) from exc
        if content_length > max_bytes:
            raise HTTPException(
                status_code=413,
                detail={
                    "code": "PAYLOAD_TOO_LARGE",
                    "message": "Uploaded payload exceeds size limit",
                },
            )

    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail={
                    "code": "PAYLOAD_TOO_LARGE",
                    "message": "Uploaded payload exceeds size limit",
                },
            )
        chunks.append(chunk)
    return b"".join(chunks)


def parse_multipart_message(raw_body: bytes, content_type: str) -> Message:
    """Parse a multipart/form-data body tolerating non-ASCII header characters."""

    raw_msg = (
        b"Content-Type: "
        + content_type.encode("latin-1", errors="ignore")
        + b"\r\nMIME-Version: 1.0\r\n\r\n"
        + raw_body
    )
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(raw_msg)
    if not msg.is_multipart():
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_MULTIPART", "message": "Malformed multipart/form-data body"},
        )
    return msg

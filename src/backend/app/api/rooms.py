"""Mini App HTTP endpoints for room settings, UC12 categories, UC13/UC15 voting, and BR09/BR12."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app.api import miniapp_deps
from app.core.init_data import ValidatedInitData
from app.services.errors import ServiceError
from app.services.room_settings_service import (
    CategorySummary,
    ChangeRequestResult,
    LeaveRoomResult,
    ProposalResult,
    RoomMemberSummary,
    RoomSettingsOverview,
    RoomSettingsService,
    UserRoomSummary,
    WindowChangeRequestSummary,
    WindowVoteSummary,
)

router = APIRouter()


class CategoryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class CategoryRenameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class OpenVoteRequest(BaseModel):
    voting_period_hours: int


class AddProposalRequest(BaseModel):
    proposed_minutes: int = Field(gt=0)


class CreateChangeRequestBody(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class TransferRepRequest(BaseModel):
    new_rep_member_id: UUID


class LeaveRoomRequest(BaseModel):
    successor_member_id: UUID | None = None


def _validate_session(init_data: str | None, request: Request) -> tuple[ValidatedInitData, int]:
    return miniapp_deps.validate_session(init_data, request)


async def _resolve_room_context(
    init_data: str | None,
    request: Request,
    chat_id: int | None,
    x_room_chat_id: int | None,
) -> tuple[int, int]:
    _, user_id, resolved_chat_id = await miniapp_deps.resolve_room_context(
        init_data,
        request,
        chat_id=chat_id,
        x_room_chat_id=x_room_chat_id,
        require_room=True,
        sync=True,
    )
    assert resolved_chat_id is not None
    return user_id, resolved_chat_id


def _service(request: Request) -> RoomSettingsService:
    svc = getattr(request.app.state, "room_settings_service", None)
    if svc is None:
        settings = getattr(request.app.state, "settings", None)
        svc = RoomSettingsService(durations=settings)
        request.app.state.room_settings_service = svc
    return svc


def _service_http_error(exc: ServiceError) -> HTTPException:
    return HTTPException(exc.http_status, {"code": exc.code, "message": exc.message})


def _serialize_room_item(item: UserRoomSummary) -> dict[str, Any]:
    return jsonable_encoder(item)


def _serialize_member(member: RoomMemberSummary) -> dict[str, Any]:
    return jsonable_encoder(member)


def _serialize_category(category: CategorySummary) -> dict[str, Any]:
    return jsonable_encoder(category)


def _serialize_vote(vote: WindowVoteSummary) -> dict[str, Any]:
    return jsonable_encoder(vote)


def _serialize_change_request(req: WindowChangeRequestSummary) -> dict[str, Any]:
    return jsonable_encoder(req)


def _serialize_overview(overview: RoomSettingsOverview) -> dict[str, Any]:
    return jsonable_encoder(overview)


def _serialize_proposal_result(result: ProposalResult) -> dict[str, Any]:
    return jsonable_encoder(result)


def _serialize_change_request_result(result: ChangeRequestResult) -> dict[str, Any]:
    return jsonable_encoder(result)


def _serialize_leave_result(result: LeaveRoomResult) -> dict[str, Any]:
    return jsonable_encoder(result)


# --- Multi-room & Overview ---------------------------------------------------


@router.get("/rooms")
async def list_rooms(
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
) -> dict[str, Any]:
    _, user_id = _validate_session(init_data, request)
    try:
        rooms = await _service(request).list_user_rooms(user_id)
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "rooms": [_serialize_room_item(r) for r in rooms]}


@router.get("/rooms/current")
async def get_current_room(
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    try:
        overview = await _service(request).get_room_settings(resolved_chat_id, user_id)
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, **_serialize_overview(overview)}


# --- UC12 Custom Categories --------------------------------------------------


@router.get("/categories")
async def list_categories(
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    include_archived: bool = Query(default=False),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    try:
        categories = await _service(request).list_categories(
            resolved_chat_id, user_id, include_archived=include_archived
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "categories": [_serialize_category(c) for c in categories]}


@router.post("/categories")
async def create_category(
    payload: CategoryCreateRequest,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    try:
        category = await _service(request).create_category(
            resolved_chat_id, user_id, payload.name
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "category": _serialize_category(category)}


@router.patch("/categories/{category_id}")
async def rename_category(
    category_id: UUID,
    payload: CategoryRenameRequest,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    try:
        category = await _service(request).rename_category(
            resolved_chat_id, user_id, category_id, payload.name
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "category": _serialize_category(category)}


@router.delete("/categories/{category_id}")
async def archive_category(
    category_id: UUID,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    try:
        category = await _service(request).archive_category(
            resolved_chat_id, user_id, category_id
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "category": _serialize_category(category)}


# --- UC13 Window Vote --------------------------------------------------------


@router.post("/window-vote/open")
async def open_window_vote(
    payload: OpenVoteRequest,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    try:
        vote = await _service(request).open_initial_vote(
            resolved_chat_id, user_id, payload.voting_period_hours
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "vote": _serialize_vote(vote)}


@router.post("/window-vote/proposals")
async def add_vote_proposal(
    payload: AddProposalRequest,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    try:
        result = await _service(request).add_proposal(
            resolved_chat_id, user_id, payload.proposed_minutes
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, **_serialize_proposal_result(result)}


@router.post("/window-vote/ballots/{proposal_id}")
async def cast_vote_ballot(
    proposal_id: UUID,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    try:
        vote = await _service(request).cast_vote(resolved_chat_id, user_id, proposal_id)
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "vote": _serialize_vote(vote)}


@router.delete("/window-vote/ballots/{proposal_id}")
async def remove_vote_ballot(
    proposal_id: UUID,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    try:
        vote = await _service(request).remove_vote(resolved_chat_id, user_id, proposal_id)
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "vote": _serialize_vote(vote)}


# --- UC15 Window Change Request ----------------------------------------------


@router.post("/window-change-request")
async def create_window_change_request(
    request: Request,
    payload: CreateChangeRequestBody | None = None,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    reason = payload.reason if payload is not None else None
    try:
        result = await _service(request).create_change_request(
            resolved_chat_id, user_id, reason=reason
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, **_serialize_change_request_result(result)}


@router.post("/window-change-request/{request_id}/agree")
async def agree_window_change_request(
    request_id: UUID,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    try:
        result = await _service(request).agree_change_request(
            resolved_chat_id, user_id, request_id
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, **_serialize_change_request_result(result)}


# --- BR09 & BR12 Membership & Room Rep Transfer ------------------------------


@router.post("/room/transfer-rep")
async def transfer_room_rep(
    payload: TransferRepRequest,
    request: Request,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    try:
        new_rep = await _service(request).transfer_room_rep(
            resolved_chat_id, user_id, payload.new_rep_member_id
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "new_rep": _serialize_member(new_rep)}


@router.post("/room/leave")
async def leave_room(
    request: Request,
    payload: LeaveRoomRequest | None = None,
    init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    chat_id: int | None = Query(default=None),
    x_room_chat_id: int | None = Header(default=None, alias="X-Room-Chat-Id"),
) -> dict[str, Any]:
    user_id, resolved_chat_id = await _resolve_room_context(
        init_data, request, chat_id, x_room_chat_id
    )
    successor_id = payload.successor_member_id if payload is not None else None
    try:
        result = await _service(request).leave_room(
            resolved_chat_id, user_id, successor_member_id=successor_id
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, "result": _serialize_leave_result(result)}

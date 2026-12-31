"""FastAPI router for the App Operator Console & Usage Analytics (UC14)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from app.services.errors import ServiceError
from app.services.operator_service import OperatorService

router = APIRouter()


class OperatorLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    totp_code: str = Field(min_length=6, max_length=12)


class RoomPlanUpdateRequest(BaseModel):
    plan_type: Literal["FREE", "PRO"]


def _service_http_error(exc: ServiceError) -> HTTPException:
    return HTTPException(
        status_code=exc.http_status,
        detail={"code": exc.code, "message": exc.message},
    )


def _operator_service(request: Request) -> OperatorService:
    service = getattr(request.app.state, "operator_service", None)
    if service is not None:
        return service
    settings = getattr(request.app.state, "settings", None)
    if settings is not None:
        return OperatorService(
            jwt_secret=settings.operator_jwt_secret,
            session_ttl_minutes=settings.operator_session_ttl_minutes,
        )
    return OperatorService()


async def _require_operator(
    request: Request,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> uuid.UUID:
    if not authorization:
        raise HTTPException(
            status_code=401,
            detail={"code": "MISSING_TOKEN", "message": "Authorization Bearer token is required"},
        )
    scheme, _, token = authorization.strip().partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status_code=401,
            detail={
                "code": "INVALID_AUTH_HEADER",
                "message": "Authorization header must use Bearer scheme",
            },
        )
    service = _operator_service(request)
    try:
        payload = await service.verify_token(token.strip())
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    try:
        return uuid.UUID(payload.operator_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_TOKEN", "message": "Invalid operator token subject"},
        ) from exc


def _resolve_date_range(start_date: date | None, end_date: date | None) -> tuple[date, date]:
    today = datetime.now(UTC).date()
    resolved_end = end_date if end_date is not None else today
    resolved_start = (
        start_date if start_date is not None else resolved_end - timedelta(days=29)
    )
    return resolved_start, resolved_end


@router.post("/login")
async def operator_login(payload: OperatorLoginRequest, request: Request) -> dict[str, Any]:
    """Authenticate an operator with password and 6-digit TOTP code (UC14)."""

    service = _operator_service(request)
    try:
        result = await service.login(payload.username, payload.password, payload.totp_code)
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {
        "ok": True,
        "access_token": result.access_token,
        "token_type": result.token_type,
        "expires_in": result.expires_in,
        "operator_id": str(result.operator_id),
    }


@router.get("/stats")
async def get_usage_stats(
    request: Request,
    operator_id: Annotated[uuid.UUID, Depends(_require_operator)],
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    grouping: Annotated[Literal["day", "week", "month"], Query()] = "day",
    compare: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    """Return zero-PII aggregated usage analytics for the requested date window."""

    resolved_start, resolved_end = _resolve_date_range(start_date, end_date)
    service = _operator_service(request)
    try:
        stats = await service.get_usage_stats(
            operator_id,
            resolved_start,
            resolved_end,
            grouping=grouping,
            compare=compare,
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {"ok": True, **stats}


@router.get("/stats/export.csv")
async def export_usage_stats_csv(
    request: Request,
    operator_id: Annotated[uuid.UUID, Depends(_require_operator)],
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    grouping: Annotated[Literal["day", "week", "month"], Query()] = "day",
) -> Response:
    """Export anonymized usage statistics as a UTF-8 CSV download (UC14-AF05)."""

    resolved_start, resolved_end = _resolve_date_range(start_date, end_date)
    service = _operator_service(request)
    try:
        csv_text = await service.export_stats_csv(
            operator_id,
            resolved_start,
            resolved_end,
            grouping=grouping,
        )
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    filename = f"tromate-stats-{resolved_start.isoformat()}-to-{resolved_end.isoformat()}.csv"
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.patch("/rooms/{room_id}/plan")
async def update_room_plan(
    room_id: uuid.UUID,
    payload: RoomPlanUpdateRequest,
    request: Request,
    operator_id: Annotated[uuid.UUID, Depends(_require_operator)],
) -> dict[str, Any]:
    """Toggle a room between ``FREE`` and ``PRO`` using only its anonymized room UUID."""

    service = _operator_service(request)
    try:
        result = await service.set_room_plan(operator_id, room_id, payload.plan_type)
    except ServiceError as exc:
        raise _service_http_error(exc) from exc
    return {
        "ok": True,
        "room_id": str(result.room_id),
        "plan_type": result.plan_type.value,
        "scans_remaining": result.scans_remaining,
        "updated_at": result.updated_at.isoformat(),
    }

"""Business logic for the App Operator Console & Usage Analytics (UC14)."""

from __future__ import annotations

import csv
import io
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from app.core.config import get_settings
from app.core.operator_auth import (
    OperatorTokenError,
    OperatorTokenPayload,
    build_totp_uri,
    create_operator_token,
    generate_totp_secret,
    hash_password,
    verify_operator_token,
    verify_password,
    verify_totp_code_step,
)
from app.db.enums import PlanType
from app.db.models import OperatorAccount
from app.db.unit_of_work import UnitOfWork, UnitOfWorkFactory
from app.repositories.usage_repository import GroupingType, UsageRepository
from app.services.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError

FREE_SCANS_QUOTA = 10
PRO_SCANS_QUOTA = 999_999
MAX_ANALYTICS_SPAN_DAYS = 3660
_VALID_GROUPINGS: tuple[GroupingType, ...] = ("day", "week", "month")

# Precomputed dummy scrypt hash (16-byte salt + 32-byte digest) for constant-time missing checks.
_DUMMY_PASSWORD_HASH = (
    "scrypt$16384$8$1$"
    "000102030405060708090a0b0c0d0e0f$"
    "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f"
)


class OperatorAuthDeniedError(PermissionDeniedError):
    """401 error raised on failed operator login without leaking account state (UC14-AF01)."""

    code = "INVALID_CREDENTIALS"
    http_status = 401


@dataclass(frozen=True, slots=True)
class OperatorLoginResult:
    access_token: str
    token_type: str
    expires_in: int
    operator_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class RoomPlanUpdateResult:
    room_id: uuid.UUID
    plan_type: PlanType
    scans_remaining: int
    updated_at: datetime


def _usage_repo(uow: Any) -> UsageRepository:
    if hasattr(uow, "usage"):
        return uow.usage
    session = uow._require_session() if hasattr(uow, "_require_session") else uow._session
    return UsageRepository(session)


def _date_bounds_utc(start_date: date, end_date: date) -> tuple[datetime, datetime]:
    start_dt = datetime.combine(start_date, time.min, tzinfo=UTC)
    end_dt = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=UTC)
    return start_dt, end_dt


def _delta_entry(current: int, previous: int) -> dict[str, int | float | None]:
    delta = current - previous
    if previous > 0:
        pct_change: float | None = round((delta / previous) * 100.0, 2)
    elif current == 0:
        pct_change = 0.0
    else:
        pct_change = None
    return {"current": current, "previous": previous, "delta": delta, "pct_change": pct_change}


def _validate_period_args(start_date: date, end_date: date, grouping: str) -> GroupingType:
    if start_date > end_date:
        raise ValidationError("start_date must not be after end_date")
    if (end_date - start_date).days + 1 > MAX_ANALYTICS_SPAN_DAYS:
        raise ValidationError(f"Date range must not exceed {MAX_ANALYTICS_SPAN_DAYS} days")
    if grouping not in _VALID_GROUPINGS:
        raise ValidationError("grouping must be one of: day, week, month")
    return grouping  # type: ignore[return-value]


class OperatorService:
    """Operator authentication, zero-PII usage analytics, CSV export, and room plan toggles."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory = UnitOfWork,
        jwt_secret: str | None = None,
        session_ttl_minutes: int | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._jwt_secret = jwt_secret
        self._session_ttl_minutes = session_ttl_minutes
        # shortcut: in-memory lockout/TOTP-replay and plaintext totp_secret;
        # upgrade to DB/Redis + encrypted secret post-MVP
        self._failed_attempts: dict[str, list[datetime]] = {}
        self._locked_until: dict[str, datetime] = {}
        self._used_totp_steps: dict[uuid.UUID, int] = {}

    def _resolve_jwt_secret(self) -> str:
        if self._jwt_secret is not None:
            return self._jwt_secret
        return get_settings().operator_jwt_secret

    def _resolve_ttl_minutes(self) -> int:
        if self._session_ttl_minutes is not None:
            return self._session_ttl_minutes
        return get_settings().operator_session_ttl_minutes

    async def create_operator(
        self, username: str, password: str
    ) -> tuple[uuid.UUID, str, str]:
        """Provision an operator account and return ``(account_id, totp_secret, otpauth_uri)``."""

        clean_username = username.strip()
        if (
            not clean_username
            or len(clean_username) > 64
            or any(c.isspace() for c in clean_username)
        ):
            raise ValidationError("username must be 1-64 non-whitespace characters")
        if not password:
            raise ValidationError("password must not be empty")

        password_hash = hash_password(password)
        totp_secret = generate_totp_secret()
        otpauth_uri = build_totp_uri(clean_username, totp_secret)

        async with self._uow_factory() as uow:
            repo = _usage_repo(uow)
            existing = await repo.get_operator_by_username(clean_username)
            if existing is not None:
                raise ConflictError("Operator username already exists")
            account = OperatorAccount(
                username=clean_username,
                password_hash=password_hash,
                totp_secret=totp_secret,
                is_active=True,
            )
            await repo.add_operator(account)
            await uow.commit()
            return account.id, totp_secret, otpauth_uri

    async def login(
        self, username: str, password: str, totp_code: str
    ) -> OperatorLoginResult:
        """Authenticate an operator with password + TOTP and return a signed bearer token."""

        clean_username = username.strip()
        now = datetime.now(UTC)
        lock_key = clean_username.lower()
        locked_until = self._locked_until.get(lock_key)
        if locked_until is not None:
            if now < locked_until:
                raise OperatorAuthDeniedError("Invalid operator credentials")
            self._locked_until.pop(lock_key, None)

        async with self._uow_factory() as uow:
            repo = _usage_repo(uow)
            account = (
                await repo.get_operator_by_username(clean_username) if clean_username else None
            )
            password_hash = account.password_hash if account is not None else _DUMMY_PASSWORD_HASH
            password_ok = verify_password(password, password_hash)
            totp_step = (
                verify_totp_code_step(account.totp_secret, totp_code)
                if account is not None
                else None
            )
            totp_replay = (
                account is not None
                and totp_step is not None
                and totp_step <= self._used_totp_steps.get(account.id, -1)
            )

            if (
                account is None
                or not account.is_active
                or not password_ok
                or totp_step is None
                or totp_replay
            ):
                if lock_key:
                    cutoff = now - timedelta(minutes=5)
                    attempts = [t for t in self._failed_attempts.get(lock_key, []) if t > cutoff]
                    attempts.append(now)
                    self._failed_attempts[lock_key] = attempts
                    if len(attempts) >= 5:
                        self._locked_until[lock_key] = now + timedelta(minutes=5)
                if account is not None:
                    reason = (
                        "inactive"
                        if not account.is_active
                        else ("totp_replay" if totp_replay else "invalid_credentials")
                    )
                    await repo.add_audit_log(account.id, "LOGIN_FAILED", {"reason": reason})
                    await uow.commit()
                raise OperatorAuthDeniedError("Invalid operator credentials")

            self._failed_attempts.pop(lock_key, None)
            self._locked_until.pop(lock_key, None)
            self._used_totp_steps[account.id] = totp_step
            account.last_login_at = now
            await repo.add_audit_log(
                account.id,
                "LOGIN",
                {"method": "password_totp"},
            )
            await uow.commit()

            ttl_minutes = self._resolve_ttl_minutes()
            token = create_operator_token(
                str(account.id),
                account.username,
                self._resolve_jwt_secret(),
                ttl_minutes=ttl_minutes,
            )
            return OperatorLoginResult(
                access_token=token,
                token_type="bearer",
                expires_in=ttl_minutes * 60,
                operator_id=account.id,
            )

    async def verify_token(
        self, token: str, *, check_active: bool = True
    ) -> OperatorTokenPayload:
        """Validate an operator bearer token and optionally verify active DB status."""

        try:
            payload = verify_operator_token(token, self._resolve_jwt_secret())
        except OperatorTokenError as exc:
            raise OperatorAuthDeniedError(exc.message, code=exc.code) from exc

        if check_active:
            try:
                op_id = uuid.UUID(payload.operator_id)
            except ValueError as exc:
                raise OperatorAuthDeniedError("Invalid operator token") from exc
            async with self._uow_factory() as uow:
                repo = _usage_repo(uow)
                account = await repo.get_operator_by_id(op_id)
                if account is None or not account.is_active:
                    raise OperatorAuthDeniedError("Operator account is inactive or unavailable")
        return payload

    async def _collect_period_kpis(
        self,
        repo: UsageRepository,
        start_date: date,
        end_date: date,
    ) -> tuple[dict[str, int], dict[str, int], dict[str, int], dict[str, int]]:
        start_dt, end_dt = _date_bounds_utc(start_date, end_date)
        dau = await repo.count_distinct_active_users(end_dt - timedelta(days=1), end_dt)
        wau = await repo.count_distinct_active_users(end_dt - timedelta(days=7), end_dt)
        mau = await repo.count_distinct_active_users(end_dt - timedelta(days=30), end_dt)
        period_active_users = await repo.count_distinct_active_users(start_dt, end_dt)
        new_rooms = await repo.count_new_rooms(start_dt, end_dt)
        active_rooms = await repo.count_active_rooms(start_dt, end_dt)
        rooms_by_plan = await repo.count_rooms_by_plan()
        expenses_by_source = await repo.get_expense_source_breakdown(start_dt, end_dt)
        confirmations = await repo.get_expense_confirmation_breakdown(start_dt, end_dt)
        image_scans_used = await repo.count_image_scans_used(start_dt, end_dt)
        total_expenses = sum(expenses_by_source.values())

        kpis = {
            "dau": dau,
            "wau": wau,
            "mau": mau,
            "period_active_users": period_active_users,
            "new_rooms": new_rooms,
            "active_rooms": active_rooms,
            "free_rooms": rooms_by_plan.get(PlanType.FREE.value, 0),
            "pro_rooms": rooms_by_plan.get(PlanType.PRO.value, 0),
            "total_rooms": (
                rooms_by_plan.get(PlanType.FREE.value, 0)
                + rooms_by_plan.get(PlanType.PRO.value, 0)
            ),
            "total_expenses": total_expenses,
            "image_scans_used": image_scans_used,
        }
        return kpis, expenses_by_source, confirmations, rooms_by_plan

    async def _build_stats_payload(
        self,
        repo: UsageRepository,
        start_date: date,
        end_date: date,
        grouping: GroupingType,
        *,
        compare: bool,
    ) -> dict[str, Any]:
        start_dt, end_dt = _date_bounds_utc(start_date, end_date)
        period_days = (end_date - start_date).days + 1
        kpis, expenses_by_source, confirmations, _ = await self._collect_period_kpis(
            repo, start_date, end_date
        )
        heatmap = await repo.get_peak_hours_heatmap(start_dt, end_dt)
        peak_months = await repo.get_peak_months(end_dt, months=12)
        series = await repo.get_activity_series(start_dt, end_dt, grouping=grouping)

        no_activity = (
            kpis["period_active_users"] == 0
            and kpis["new_rooms"] == 0
            and kpis["active_rooms"] == 0
            and kpis["total_expenses"] == 0
            and confirmations["manual"] == 0
            and confirmations["auto"] == 0
            and kpis["image_scans_used"] == 0
        )

        compare_block: dict[str, Any] | None = None
        if compare:
            prev_end = start_date - timedelta(days=1)
            prev_start = prev_end - timedelta(days=period_days - 1)
            prev_kpis, _, prev_confirmations, _ = await self._collect_period_kpis(
                repo, prev_start, prev_end
            )
            compare_block = {
                "previous_period": {
                    "start_date": prev_start.isoformat(),
                    "end_date": prev_end.isoformat(),
                    "days": period_days,
                },
                "kpis": prev_kpis,
                "deltas": {
                    metric: _delta_entry(kpis[metric], prev_kpis[metric])
                    for metric in (
                        "dau",
                        "wau",
                        "mau",
                        "period_active_users",
                        "new_rooms",
                        "active_rooms",
                        "total_expenses",
                        "image_scans_used",
                    )
                },
                "expense_confirmations": {
                    "manual": _delta_entry(confirmations["manual"], prev_confirmations["manual"]),
                    "auto": _delta_entry(confirmations["auto"], prev_confirmations["auto"]),
                },
            }

        return {
            "period": {
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "grouping": grouping,
                "days": period_days,
            },
            "no_activity": no_activity,
            "kpis": kpis,
            "expenses_by_source_type": expenses_by_source,
            "expense_confirmations": confirmations,
            "peak_hours_heatmap": heatmap,
            "peak_months": peak_months,
            "series": series,
            "compare": compare_block,
        }

    async def get_usage_stats(
        self,
        operator_id: uuid.UUID,
        start_date: date,
        end_date: date,
        grouping: str = "day",
        compare: bool = False,
    ) -> dict[str, Any]:
        """Return anonymized usage analytics (BR09) and record a ``VIEW_STATS`` audit log."""

        valid_grouping = _validate_period_args(start_date, end_date, grouping)
        async with self._uow_factory() as uow:
            repo = _usage_repo(uow)
            payload = await self._build_stats_payload(
                repo,
                start_date,
                end_date,
                valid_grouping,
                compare=compare,
            )
            await repo.add_audit_log(
                operator_id,
                "VIEW_STATS",
                {
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "grouping": valid_grouping,
                    "compare": compare,
                },
            )
            await uow.commit()
            return payload

    async def export_stats_csv(
        self,
        operator_id: uuid.UUID,
        start_date: date,
        end_date: date,
        grouping: str = "day",
    ) -> str:
        """Export zero-PII aggregated metrics as UTF-8 CSV and record ``EXPORT_CSV`` (UC14-AF05)."""

        valid_grouping = _validate_period_args(start_date, end_date, grouping)
        async with self._uow_factory() as uow:
            repo = _usage_repo(uow)
            stats = await self._build_stats_payload(
                repo,
                start_date,
                end_date,
                valid_grouping,
                compare=False,
            )
            await repo.add_audit_log(
                operator_id,
                "EXPORT_CSV",
                {
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "grouping": valid_grouping,
                },
            )
            await uow.commit()

        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(["section", "period", "metric", "value"])

        period_label = f"{start_date.isoformat()}..{end_date.isoformat()}"
        for metric, value in stats["kpis"].items():
            writer.writerow(["summary", period_label, metric, value])
        writer.writerow(["summary", period_label, "no_activity", str(stats["no_activity"]).lower()])

        for source_type, count in stats["expenses_by_source_type"].items():
            writer.writerow(["expenses_by_source_type", period_label, source_type, count])
        for mode, count in stats["expense_confirmations"].items():
            writer.writerow(["expense_confirmations", period_label, mode, count])

        for row in stats["series"]:
            bucket = row["period"]
            for metric in ("active_users", "new_rooms", "expenses_count", "image_scans"):
                writer.writerow(["series", bucket, metric, row[metric]])

        for item in stats["peak_months"]:
            writer.writerow(["peak_months", item["month"], "activity_count", item["count"]])

        return buf.getvalue()

    async def set_room_plan(
        self,
        operator_id: uuid.UUID,
        room_id: uuid.UUID,
        plan_type: PlanType | str,
    ) -> RoomPlanUpdateResult:
        """Toggle a room between ``FREE`` and ``PRO``, adjusting scan quota and logging audit."""

        try:
            plan = (
                plan_type
                if isinstance(plan_type, PlanType)
                else PlanType(plan_type.strip().upper())
            )
        except ValueError as exc:
            raise ValidationError("plan_type must be FREE or PRO") from exc

        now = datetime.now(UTC)
        scans_remaining = PRO_SCANS_QUOTA if plan == PlanType.PRO else FREE_SCANS_QUOTA

        async with self._uow_factory() as uow:
            repo = _usage_repo(uow)
            updated = await repo.set_room_plan(
                room_id,
                plan,
                scans_remaining=scans_remaining,
                reset_at=now,
            )
            if updated is None:
                raise NotFoundError(f"Room {room_id} not found")
            await repo.add_audit_log(
                operator_id,
                "SET_ROOM_PLAN",
                {
                    "room_id": str(room_id),
                    "plan_type": plan.value,
                    "scans_remaining": scans_remaining,
                },
            )
            await uow.commit()
            return RoomPlanUpdateResult(
                room_id=updated["room_id"],
                plan_type=updated["plan_type"],
                scans_remaining=updated["scans_remaining"],
                updated_at=updated["updated_at"],
            )

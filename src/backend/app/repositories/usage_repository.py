"""Persistence and zero-PII aggregated analytics queries for the Operator Console (UC14)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select, union, union_all, update

from app.db.enums import ExpenseStatus, PlanType, SourceType
from app.db.models import (
    Expense,
    LedgerEntry,
    OperatorAccount,
    OperatorAuditLog,
    Room,
    RoomMember,
    UsageEvent,
)
from app.repositories.base_repository import BaseRepository

GroupingType = Literal["day", "week", "month"]


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta
    return total // 12, (total % 12) + 1


def _bucket_key(value: datetime | date, grouping: GroupingType) -> str:
    if grouping == "month":
        return value.strftime("%Y-%m")
    return value.strftime("%Y-%m-%d")


def _generate_bucket_keys(start_date: date, end_date: date, grouping: GroupingType) -> list[str]:
    keys: list[str] = []
    if grouping == "day":
        cur = start_date
        while cur <= end_date:
            keys.append(cur.strftime("%Y-%m-%d"))
            cur += timedelta(days=1)
        return keys
    if grouping == "week":
        cur = start_date - timedelta(days=start_date.weekday())
        end_monday = end_date - timedelta(days=end_date.weekday())
        while cur <= end_monday:
            keys.append(cur.strftime("%Y-%m-%d"))
            cur += timedelta(days=7)
        return keys
    cur_y, cur_m = start_date.year, start_date.month
    end_ym = (end_date.year, end_date.month)
    while (cur_y, cur_m) <= end_ym:
        keys.append(f"{cur_y:04d}-{cur_m:02d}")
        cur_y, cur_m = _shift_month(cur_y, cur_m, 1)
    return keys


class UsageRepository(BaseRepository):
    """Operator accounts, audit logs, usage events, and anonymized analytics queries.

    By design (BR09), no query in this repository selects PII columns such as
    ``display_name``, ``username`` (from ``users``), ``room.name``, ``description``,
    or bank account details.
    """

    # --- usage events --------------------------------------------------------

    async def record_event(
        self,
        event_type: str,
        *,
        user_id: uuid.UUID | None = None,
        room_id: uuid.UUID | None = None,
    ) -> UsageEvent:
        event = UsageEvent(event_type=event_type, user_id=user_id, room_id=room_id)
        self._session.add(event)
        await self._session.flush()
        return event

    # --- operator accounts & audit logs --------------------------------------

    async def get_operator_by_username(self, username: str) -> OperatorAccount | None:
        stmt = select(OperatorAccount).where(OperatorAccount.username == username)
        return (await self._session.scalars(stmt)).one_or_none()

    async def get_operator_by_id(self, op_id: uuid.UUID) -> OperatorAccount | None:
        return await self._session.get(OperatorAccount, op_id)

    async def add_operator(self, account: OperatorAccount) -> OperatorAccount:
        self._session.add(account)
        await self._session.flush()
        return account

    async def add_audit_log(
        self,
        operator_id: uuid.UUID,
        action: str,
        details: dict[str, Any] | None = None,
    ) -> OperatorAuditLog:
        entry = OperatorAuditLog(
            operator_id=operator_id,
            action=action,
            details=details if details is not None else {},
        )
        self._session.add(entry)
        await self._session.flush()
        return entry

    # --- room plan management ------------------------------------------------

    async def set_room_plan(
        self,
        room_id: uuid.UUID,
        plan_type: PlanType,
        *,
        scans_remaining: int,
        reset_at: datetime,
    ) -> dict[str, Any] | None:
        """Update a room's plan and scan quota returning only anonymized fields."""

        stmt = (
            update(Room)
            .where(Room.id == room_id)
            .values(
                plan_type=plan_type,
                scans_remaining=scans_remaining,
                scans_reset_at=reset_at,
            )
            .returning(Room.id, Room.plan_type, Room.scans_remaining)
            .execution_options(synchronize_session="fetch")
        )
        row = (await self._session.execute(stmt)).first()
        if row is None:
            return None
        return {
            "room_id": row.id,
            "plan_type": PlanType(row.plan_type),
            "scans_remaining": int(row.scans_remaining),
            "updated_at": reset_at,
        }

    # --- anonymized analytics queries ----------------------------------------

    async def count_distinct_active_users(self, start_dt: datetime, end_dt: datetime) -> int:
        """Count distinct users active in ``usage_events``, ``expenses``, or ``ledger_entries``."""

        q_events = select(UsageEvent.user_id.label("user_id")).where(
            UsageEvent.user_id.is_not(None),
            UsageEvent.created_at >= start_dt,
            UsageEvent.created_at < end_dt,
        )
        q_expenses = (
            select(RoomMember.user_id.label("user_id"))
            .join(Expense, Expense.created_by_member_id == RoomMember.id)
            .where(Expense.created_at >= start_dt, Expense.created_at < end_dt)
        )
        q_ledger = (
            select(RoomMember.user_id.label("user_id"))
            .join(LedgerEntry, LedgerEntry.member_id == RoomMember.id)
            .where(LedgerEntry.created_at >= start_dt, LedgerEntry.created_at < end_dt)
        )
        combined = union(q_events, q_expenses, q_ledger).subquery()
        stmt = select(func.count()).select_from(combined)
        return int((await self._session.scalar(stmt)) or 0)

    async def count_new_rooms(self, start_dt: datetime, end_dt: datetime) -> int:
        stmt = select(func.count(Room.id)).where(
            Room.created_at >= start_dt,
            Room.created_at < end_dt,
        )
        return int((await self._session.scalar(stmt)) or 0)

    async def count_active_rooms(self, start_dt: datetime, end_dt: datetime) -> int:
        q_events = select(UsageEvent.room_id.label("room_id")).where(
            UsageEvent.room_id.is_not(None),
            UsageEvent.created_at >= start_dt,
            UsageEvent.created_at < end_dt,
        )
        q_expenses = select(Expense.room_id.label("room_id")).where(
            Expense.created_at >= start_dt,
            Expense.created_at < end_dt,
        )
        q_ledger = select(LedgerEntry.room_id.label("room_id")).where(
            LedgerEntry.created_at >= start_dt,
            LedgerEntry.created_at < end_dt,
        )
        combined = union(q_events, q_expenses, q_ledger).subquery()
        stmt = select(func.count()).select_from(combined)
        return int((await self._session.scalar(stmt)) or 0)

    async def count_rooms_by_plan(self) -> dict[str, int]:
        stmt = select(Room.plan_type, func.count(Room.id)).group_by(Room.plan_type)
        counts = {PlanType.FREE.value: 0, PlanType.PRO.value: 0}
        for plan_type, cnt in (await self._session.execute(stmt)).all():
            key = plan_type.value if isinstance(plan_type, PlanType) else str(plan_type)
            counts[key] = int(cnt)
        return counts

    async def get_peak_hours_heatmap(
        self, start_dt: datetime, end_dt: datetime
    ) -> list[list[int]]:
        """Return a 7x24 matrix (Mon=0..Sun=6, hour 0..23 UTC) of activity counts."""

        q_events = select(UsageEvent.created_at.label("ts")).where(
            UsageEvent.created_at >= start_dt,
            UsageEvent.created_at < end_dt,
        )
        q_expenses = select(Expense.created_at.label("ts")).where(
            Expense.created_at >= start_dt,
            Expense.created_at < end_dt,
        )
        combined = union_all(q_events, q_expenses).subquery()
        ts_utc = func.timezone("UTC", combined.c.ts)
        dow_col = func.extract("isodow", ts_utc).label("dow")
        hour_col = func.extract("hour", ts_utc).label("hr")
        stmt = select(dow_col, hour_col, func.count().label("cnt")).group_by(dow_col, hour_col)

        matrix = [[0 for _ in range(24)] for _ in range(7)]
        for dow, hr, cnt in (await self._session.execute(stmt)).all():
            row_idx = int(dow) - 1
            col_idx = int(hr)
            if 0 <= row_idx < 7 and 0 <= col_idx < 24:
                matrix[row_idx][col_idx] = int(cnt)
        return matrix

    async def get_peak_months(
        self, end_dt: datetime, *, months: int = 12
    ) -> list[dict[str, Any]]:
        """Return monthly activity counts over the trailing ``months`` months up to ``end_dt``."""

        end_ref = end_dt - timedelta(microseconds=1)
        start_year, start_month = _shift_month(end_ref.year, end_ref.month, -(months - 1))
        window_start = datetime(start_year, start_month, 1, tzinfo=UTC)

        month_keys: list[str] = []
        y, m = start_year, start_month
        for _ in range(months):
            month_keys.append(f"{y:04d}-{m:02d}")
            y, m = _shift_month(y, m, 1)

        q_events = select(UsageEvent.created_at.label("ts")).where(
            UsageEvent.created_at >= window_start,
            UsageEvent.created_at < end_dt,
        )
        q_expenses = select(Expense.created_at.label("ts")).where(
            Expense.created_at >= window_start,
            Expense.created_at < end_dt,
        )
        combined = union_all(q_events, q_expenses).subquery()
        month_col = func.to_char(func.timezone("UTC", combined.c.ts), "YYYY-MM").label("month")
        stmt = select(month_col, func.count().label("cnt")).group_by(month_col)

        counts: dict[str, int] = {}
        for month_str, cnt in (await self._session.execute(stmt)).all():
            counts[str(month_str)] = int(cnt)
        return [{"month": key, "count": counts.get(key, 0)} for key in month_keys]

    async def get_expense_source_breakdown(
        self, start_dt: datetime, end_dt: datetime
    ) -> dict[str, int]:
        stmt = (
            select(Expense.source_type, func.count(Expense.id))
            .where(
                Expense.created_at >= start_dt,
                Expense.created_at < end_dt,
                Expense.status != ExpenseStatus.DRAFT,
            )
            .group_by(Expense.source_type)
        )
        breakdown = {
            SourceType.TEXT.value: 0,
            SourceType.PHOTO.value: 0,
            SourceType.METER.value: 0,
        }
        for source_type, cnt in (await self._session.execute(stmt)).all():
            key = source_type.value if isinstance(source_type, SourceType) else str(source_type)
            breakdown[key] = int(cnt)
        return breakdown

    async def get_expense_confirmation_breakdown(
        self, start_dt: datetime, end_dt: datetime
    ) -> dict[str, int]:
        stmt = (
            select(Expense.auto_resolved, func.count(Expense.id))
            .where(
                Expense.status == ExpenseStatus.CONFIRMED,
                Expense.confirmed_at >= start_dt,
                Expense.confirmed_at < end_dt,
            )
            .group_by(Expense.auto_resolved)
        )
        manual = 0
        auto = 0
        for auto_resolved, cnt in (await self._session.execute(stmt)).all():
            if auto_resolved:
                auto = int(cnt)
            else:
                manual = int(cnt)
        return {"manual": manual, "auto": auto}

    async def count_image_scans_used(self, start_dt: datetime, end_dt: datetime) -> int:
        scan_events_stmt = select(func.count(UsageEvent.id)).where(
            UsageEvent.event_type == "IMAGE_SCAN",
            UsageEvent.created_at >= start_dt,
            UsageEvent.created_at < end_dt,
        )
        photo_meter_stmt = select(func.count(Expense.id)).where(
            Expense.created_at >= start_dt,
            Expense.created_at < end_dt,
            Expense.status != ExpenseStatus.DRAFT,
            Expense.source_type.in_((SourceType.PHOTO, SourceType.METER)),
        )
        scan_events = int((await self._session.scalar(scan_events_stmt)) or 0)
        photo_meter = int((await self._session.scalar(photo_meter_stmt)) or 0)
        return max(scan_events, photo_meter)

    async def get_activity_series(
        self,
        start_dt: datetime,
        end_dt: datetime,
        grouping: GroupingType = "day",
    ) -> list[dict[str, Any]]:
        start_d = start_dt.date()
        end_d = (end_dt - timedelta(microseconds=1)).date()
        bucket_keys = _generate_bucket_keys(start_d, end_d, grouping)

        # Active users per bucket
        u_events = select(
            UsageEvent.user_id.label("user_id"),
            func.date_trunc(grouping, func.timezone("UTC", UsageEvent.created_at)).label("bucket"),
        ).where(
            UsageEvent.user_id.is_not(None),
            UsageEvent.created_at >= start_dt,
            UsageEvent.created_at < end_dt,
        )
        u_expenses = (
            select(
                RoomMember.user_id.label("user_id"),
                func.date_trunc(grouping, func.timezone("UTC", Expense.created_at)).label("bucket"),
            )
            .join(Expense, Expense.created_by_member_id == RoomMember.id)
            .where(Expense.created_at >= start_dt, Expense.created_at < end_dt)
        )
        u_ledger = (
            select(
                RoomMember.user_id.label("user_id"),
                func.date_trunc(grouping, func.timezone("UTC", LedgerEntry.created_at)).label(
                    "bucket"
                ),
            )
            .join(LedgerEntry, LedgerEntry.member_id == RoomMember.id)
            .where(LedgerEntry.created_at >= start_dt, LedgerEntry.created_at < end_dt)
        )
        u_union = union(u_events, u_expenses, u_ledger).subquery()
        users_stmt = select(u_union.c.bucket, func.count()).group_by(u_union.c.bucket)
        active_users_map: dict[str, int] = {}
        for bucket_dt, cnt in (await self._session.execute(users_stmt)).all():
            active_users_map[_bucket_key(bucket_dt, grouping)] = int(cnt)

        # New rooms per bucket
        room_bucket = func.date_trunc(grouping, func.timezone("UTC", Room.created_at)).label(
            "bucket"
        )
        rooms_stmt = (
            select(room_bucket, func.count(Room.id))
            .where(Room.created_at >= start_dt, Room.created_at < end_dt)
            .group_by(room_bucket)
        )
        new_rooms_map: dict[str, int] = {}
        for bucket_dt, cnt in (await self._session.execute(rooms_stmt)).all():
            new_rooms_map[_bucket_key(bucket_dt, grouping)] = int(cnt)

        # Expenses per bucket
        exp_bucket = func.date_trunc(grouping, func.timezone("UTC", Expense.created_at)).label(
            "bucket"
        )
        exp_stmt = (
            select(exp_bucket, func.count(Expense.id))
            .where(
                Expense.created_at >= start_dt,
                Expense.created_at < end_dt,
                Expense.status != ExpenseStatus.DRAFT,
            )
            .group_by(exp_bucket)
        )
        expenses_map: dict[str, int] = {}
        for bucket_dt, cnt in (await self._session.execute(exp_stmt)).all():
            expenses_map[_bucket_key(bucket_dt, grouping)] = int(cnt)

        # Image scans per bucket
        scan_bucket = func.date_trunc(grouping, func.timezone("UTC", UsageEvent.created_at)).label(
            "bucket"
        )
        scan_ev_stmt = (
            select(scan_bucket, func.count(UsageEvent.id))
            .where(
                UsageEvent.event_type == "IMAGE_SCAN",
                UsageEvent.created_at >= start_dt,
                UsageEvent.created_at < end_dt,
            )
            .group_by(scan_bucket)
        )
        scan_ev_map: dict[str, int] = {}
        for bucket_dt, cnt in (await self._session.execute(scan_ev_stmt)).all():
            scan_ev_map[_bucket_key(bucket_dt, grouping)] = int(cnt)

        pm_bucket = func.date_trunc(grouping, func.timezone("UTC", Expense.created_at)).label(
            "bucket"
        )
        pm_stmt = (
            select(pm_bucket, func.count(Expense.id))
            .where(
                Expense.created_at >= start_dt,
                Expense.created_at < end_dt,
                Expense.status != ExpenseStatus.DRAFT,
                Expense.source_type.in_((SourceType.PHOTO, SourceType.METER)),
            )
            .group_by(pm_bucket)
        )
        pm_map: dict[str, int] = {}
        for bucket_dt, cnt in (await self._session.execute(pm_stmt)).all():
            pm_map[_bucket_key(bucket_dt, grouping)] = int(cnt)

        return [
            {
                "period": key,
                "active_users": active_users_map.get(key, 0),
                "new_rooms": new_rooms_map.get(key, 0),
                "expenses_count": expenses_map.get(key, 0),
                "image_scans": max(scan_ev_map.get(key, 0), pm_map.get(key, 0)),
            }
            for key in bucket_keys
        ]

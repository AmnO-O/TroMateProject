from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert

from app.db.enums import ExpenseStatus, UtilityType
from app.db.models import Attachment, Category, Expense, RoomUtilitySetting
from app.repositories.base_repository import BaseRepository

OUTSTANDING_STATUSES: tuple[ExpenseStatus, ...] = (
    ExpenseStatus.PENDING,
    ExpenseStatus.DISPUTED,
)


@dataclass(frozen=True, slots=True)
class CategorySpendRow:
    """Aggregated confirmed spending for one category over a calendar month."""

    category_id: uuid.UUID
    category_name: str
    total_amount: int
    expense_count: int


class UtilityRepository(BaseRepository):
    """Persistence for room utility settings, attachments, utility checks, and ledger queries."""

    # --- RoomUtilitySetting --------------------------------------------------

    async def get_setting(
        self, room_id: uuid.UUID, utility_type: UtilityType
    ) -> RoomUtilitySetting | None:
        stmt = select(RoomUtilitySetting).where(
            RoomUtilitySetting.room_id == room_id,
            RoomUtilitySetting.utility_type == utility_type,
        )
        return (await self._session.scalars(stmt)).one_or_none()

    async def list_settings(self, room_id: uuid.UUID) -> list[RoomUtilitySetting]:
        stmt = (
            select(RoomUtilitySetting)
            .where(RoomUtilitySetting.room_id == room_id)
            .order_by(RoomUtilitySetting.utility_type)
        )
        return list((await self._session.scalars(stmt)).all())

    async def advance_reading(
        self, room_id: uuid.UUID, utility_type: UtilityType, reading: int, period: str
    ) -> None:
        """Late approvals must not replace a newer period or a saved tariff."""
        stmt = insert(RoomUtilitySetting).values(
            id=uuid.uuid4(),
            room_id=room_id,
            utility_type=utility_type,
            last_reading=reading,
            last_billing_period=period,
        )
        await self._session.execute(
            stmt.on_conflict_do_update(
                index_elements=[RoomUtilitySetting.room_id, RoomUtilitySetting.utility_type],
                set_={
                    "last_reading": reading,
                    "last_billing_period": period,
                    "updated_at": func.now(),
                },
                where=or_(
                    RoomUtilitySetting.last_billing_period.is_(None),
                    RoomUtilitySetting.last_billing_period < period,
                ),
            )
        )

    async def upsert_setting(
        self,
        room_id: uuid.UUID,
        utility_type: UtilityType,
        *,
        unit_price: int | None = None,
        last_reading: int | None = None,
        last_billing_period: str | None = None,
    ) -> RoomUtilitySetting:
        set_values: dict[str, object] = {"updated_at": func.now()}
        if unit_price is not None:
            set_values["unit_price"] = unit_price
        if last_reading is not None:
            set_values["last_reading"] = last_reading
        if last_billing_period is not None:
            set_values["last_billing_period"] = last_billing_period

        stmt = (
            insert(RoomUtilitySetting)
            .values(
                id=uuid.uuid4(),
                room_id=room_id,
                utility_type=utility_type,
                unit_price=unit_price,
                last_reading=last_reading,
                last_billing_period=last_billing_period,
            )
            .on_conflict_do_update(
                index_elements=[RoomUtilitySetting.room_id, RoomUtilitySetting.utility_type],
                set_=set_values,
            )
            .returning(RoomUtilitySetting)
            .execution_options(populate_existing=True)
        )
        return (await self._session.scalars(stmt)).one()

    # --- Attachments ---------------------------------------------------------

    async def add_attachment(self, attachment: Attachment) -> Attachment:
        self._session.add(attachment)
        await self._session.flush()
        return attachment

    async def get_attachment(self, attachment_id: uuid.UUID) -> Attachment | None:
        return await self._session.get(Attachment, attachment_id)

    # --- Utility duplicate check & drafts ------------------------------------

    async def find_duplicate_utility_bill(
        self,
        room_id: uuid.UUID,
        utility_type: UtilityType,
        billing_period: str,
    ) -> Expense | None:
        """UC04-AF05: detect an active/confirmed meter bill for the same room + period."""

        stmt = (
            select(Expense)
            .where(
                Expense.room_id == room_id,
                or_(
                    Expense.utility_type == utility_type,
                    Expense.invoice_details[utility_type.value.lower()].astext.is_not(None),
                ),
                Expense.billing_period == billing_period,
                Expense.status.in_(
                    (ExpenseStatus.PENDING, ExpenseStatus.CONFIRMED, ExpenseStatus.DISPUTED)
                ),
            )
            .order_by(Expense.created_at.desc())
            .limit(1)
        )
        return (await self._session.scalars(stmt)).first()

    async def delete_draft(self, expense: Expense) -> None:
        await self._session.delete(expense)
        await self._session.flush()

    # --- UC11 Filtered Ledger & Category Breakdown ---------------------------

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
        stmt = select(Expense).where(
            Expense.room_id == room_id,
            Expense.status != ExpenseStatus.DRAFT,
        )
        if category_id is not None:
            stmt = stmt.where(Expense.category_id == category_id)
        if status is not None:
            stmt = stmt.where(Expense.status == status)

        effective_ts = func.coalesce(
            Expense.confirmed_at, Expense.cancelled_at, Expense.created_at
        )
        if period_start is not None and period_end is not None:
            date_match = and_(effective_ts >= period_start, effective_ts < period_end)
            if period_label is not None:
                stmt = stmt.where(
                    or_(
                        Expense.billing_period == period_label,
                        and_(Expense.billing_period.is_(None), date_match),
                    )
                )
            else:
                stmt = stmt.where(date_match)

        if settled_since is not None:
            # UC11-AF03: always keep outstanding items (PENDING/DISPUTED) visible;
            # cap only settled/closed items (CONFIRMED/CANCELLED) to the 30-day window.
            stmt = stmt.where(
                or_(
                    Expense.status.in_(OUTSTANDING_STATUSES),
                    effective_ts >= settled_since,
                )
            )

        stmt = stmt.order_by(Expense.created_at.desc(), Expense.id).limit(limit)
        return list((await self._session.scalars(stmt)).all())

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

        stmt = (
            select(
                Category.id,
                Category.name,
                func.coalesce(func.sum(Expense.total_amount), 0),
                func.count(Expense.id),
            )
            .join(Category, Expense.category_id == Category.id)
            .where(
                Expense.room_id == room_id,
                Expense.status == ExpenseStatus.CONFIRMED,
                Expense.confirmed_at.is_not(None),
                Expense.confirmed_at >= effective_since,
                Expense.confirmed_at < until,
            )
            .group_by(Category.id, Category.name)
            .order_by(func.sum(Expense.total_amount).desc(), Category.name.asc())
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            CategorySpendRow(
                category_id=row[0],
                category_name=row[1],
                total_amount=int(row[2]),
                expense_count=int(row[3]),
            )
            for row in rows
        ]

from __future__ import annotations

import uuid
from collections.abc import Collection

from sqlalchemy import func, or_, select, update

from app.db.enums import ExpenseStatus, PaymentStatus
from app.db.models import Attachment, BankAccount, Expense, Payment, User
from app.repositories.base_repository import BaseRepository

IN_FLIGHT_PAYMENT_STATUSES: tuple[PaymentStatus, ...] = (
    PaymentStatus.PAID,
    PaymentStatus.UNDER_REVIEW,
)
UNCONFIRMED_EXPENSE_STATUSES: tuple[ExpenseStatus, ...] = (
    ExpenseStatus.PENDING,
    ExpenseStatus.DISPUTED,
)


class PaymentRepository(BaseRepository):
    """Persistence for ``bank_accounts``, ``payments``, and proof ``attachments``."""

    # --- bank accounts -------------------------------------------------------

    async def list_bank_accounts_by_user(self, user_id: uuid.UUID) -> list[BankAccount]:
        stmt = (
            select(BankAccount)
            .where(BankAccount.user_id == user_id)
            .order_by(BankAccount.created_at, BankAccount.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def get_bank_account(self, bank_account_id: uuid.UUID) -> BankAccount | None:
        return await self._session.get(BankAccount, bank_account_id)

    async def add_bank_account(self, bank_account: BankAccount) -> BankAccount:
        self._session.add(bank_account)
        await self._session.flush()
        return bank_account

    async def delete_bank_account(self, bank_account: BankAccount) -> None:
        await self._session.delete(bank_account)
        await self._session.flush()

    async def set_user_default_bank_account(
        self, user_id: uuid.UUID, bank_account_id: uuid.UUID | None
    ) -> None:
        stmt = (
            update(User)
            .where(User.id == user_id)
            .values(default_bank_account_id=bank_account_id)
            .execution_options(synchronize_session="fetch")
        )
        await self._session.execute(stmt)
        await self._session.flush()

    # --- payments ------------------------------------------------------------

    async def add_payment(self, payment: Payment) -> Payment:
        self._session.add(payment)
        await self._session.flush()
        return payment

    async def get_payment(
        self, payment_id: uuid.UUID, *, for_update: bool = False
    ) -> Payment | None:
        stmt = (
            select(Payment)
            .where(Payment.id == payment_id)
            .execution_options(populate_existing=True)
        )
        if for_update:
            stmt = stmt.with_for_update(of=Payment)
        return (await self._session.scalars(stmt)).one_or_none()

    async def list_payments_by_room(
        self,
        room_id: uuid.UUID,
        *,
        statuses: Collection[PaymentStatus] | None = None,
        limit: int | None = None,
    ) -> list[Payment]:
        stmt = select(Payment).where(Payment.room_id == room_id)
        if statuses:
            stmt = stmt.where(Payment.status.in_(list(statuses)))
        stmt = stmt.order_by(Payment.created_at.desc(), Payment.id)
        if limit is not None:
            stmt = stmt.limit(limit)
        return list((await self._session.scalars(stmt)).all())

    async def list_in_flight_payments_for_room(self, room_id: uuid.UUID) -> list[Payment]:
        stmt = (
            select(Payment)
            .where(
                Payment.room_id == room_id,
                Payment.status.in_(IN_FLIGHT_PAYMENT_STATUSES),
            )
            .order_by(Payment.created_at, Payment.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def list_payments_by_member(
        self,
        member_id: uuid.UUID,
        *,
        statuses: Collection[PaymentStatus] | None = None,
    ) -> list[Payment]:
        stmt = select(Payment).where(
            or_(
                Payment.payer_member_id == member_id,
                Payment.recipient_member_id == member_id,
            )
        )
        if statuses:
            stmt = stmt.where(Payment.status.in_(list(statuses)))
        stmt = stmt.order_by(Payment.created_at.desc(), Payment.id)
        return list((await self._session.scalars(stmt)).all())

    # --- attachments & expense counts ---------------------------------------

    async def add_attachment(self, attachment: Attachment) -> Attachment:
        self._session.add(attachment)
        await self._session.flush()
        return attachment

    async def get_attachment(self, attachment_id: uuid.UUID) -> Attachment | None:
        return await self._session.get(Attachment, attachment_id)

    async def count_unconfirmed_expenses(self, room_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(Expense)
            .where(
                Expense.room_id == room_id,
                Expense.status.in_(UNCONFIRMED_EXPENSE_STATUSES),
            )
        )
        return int((await self._session.scalar(stmt)) or 0)

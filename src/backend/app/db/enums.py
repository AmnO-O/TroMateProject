"""Enumerations stored as VARCHAR + CHECK columns.

Values follow the SCRUM-117 data dictionary, corrected where the Use-case
Specification v2.0 (SCRUM-114) is more specific; see ``docs`` notes in the README.
"""

from __future__ import annotations

from enum import StrEnum


class PlanType(StrEnum):
    FREE = "FREE"
    PRO = "PRO"


class MemberRole(StrEnum):
    MEMBER = "MEMBER"
    ROOM_REP = "ROOM_REP"


class MemberStatus(StrEnum):
    ACTIVE = "ACTIVE"
    LEFT_PENDING_SETTLEMENT = "LEFT_PENDING_SETTLEMENT"
    LEFT = "LEFT"


class SplitType(StrEnum):
    EQUAL = "EQUAL"
    CUSTOM_AMOUNT = "CUSTOM_AMOUNT"
    CUSTOM_RATIO = "CUSTOM_RATIO"


class ExpenseStatus(StrEnum):
    """Expense state machine (BR01, BR04).

    PENDING -> CONFIRMED  every involved member agreed, or the deadline passed (UC06 auto-confirm)
    PENDING -> DISPUTED   a member rejected; only the creator may edit or cancel
    PENDING/DISPUTED -> PENDING  edited: new version, approvals cleared except the editor's
    PENDING/DISPUTED -> CANCELLED  creator cancelled

    CONFIRMED and CANCELLED are closed. Only CONFIRMED expenses reach the ledger.
    """

    DRAFT = "DRAFT"
    PENDING = "PENDING"
    DISPUTED = "DISPUTED"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class SourceType(StrEnum):
    TEXT = "TEXT"
    PHOTO = "PHOTO"
    METER = "METER"


class ApprovalDecision(StrEnum):
    AGREE = "AGREE"
    REJECT = "REJECT"


class RejectionReason(StrEnum):
    """Reasons offered in UC05-AF02."""

    WRONG_AMOUNT = "WRONG_AMOUNT"
    WRONG_PARTICIPANTS = "WRONG_PARTICIPANTS"
    NOT_MY_EXPENSE = "NOT_MY_EXPENSE"
    DUPLICATE = "DUPLICATE"
    OTHER = "OTHER"


class PaymentStatus(StrEnum):
    PENDING = "PENDING"
    PAID = "PAID"
    UNDER_REVIEW = "UNDER_REVIEW"
    RECEIVED = "RECEIVED"
    CANCELLED = "CANCELLED"


class LedgerEntryType(StrEnum):
    EXPENSE = "EXPENSE"
    SETTLEMENT = "SETTLEMENT"


class UtilityType(StrEnum):
    ELECTRICITY = "ELECTRICITY"
    WATER = "WATER"
    RENT = "RENT"
    INTERNET = "INTERNET"
    OTHER = "OTHER"


class WindowVoteStatus(StrEnum):
    OPEN = "OPEN"
    ADOPTED = "ADOPTED"
    FAILED = "FAILED"


class WindowRequestStatus(StrEnum):
    OPEN = "OPEN"
    APPROVED = "APPROVED"
    EXPIRED = "EXPIRED"


class ScheduledJobType(StrEnum):
    EXPENSE_AUTO_CONFIRM = "EXPENSE_AUTO_CONFIRM"
    EXPENSE_DEADLINE_REMINDER = "EXPENSE_DEADLINE_REMINDER"
    DISPUTE_REMINDER = "DISPUTE_REMINDER"
    DEBT_REMINDER_24H = "DEBT_REMINDER_24H"
    DEBT_REMINDER_48H = "DEBT_REMINDER_48H"
    PAYMENT_CONFIRM_REMINDER = "PAYMENT_CONFIRM_REMINDER"
    WINDOW_VOTE_REMINDER = "WINDOW_VOTE_REMINDER"
    WINDOW_VOTE_CLOSE = "WINDOW_VOTE_CLOSE"
    WINDOW_REQUEST_EXPIRE = "WINDOW_REQUEST_EXPIRE"


class ScheduledJobStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DONE = "DONE"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


# BR06: system categories seeded for every room; they cannot be renamed or archived.
DEFAULT_CATEGORIES: tuple[str, ...] = (
    "Food & Drinks",
    "Groceries",
    "Household Supplies",
    "Utilities",
    "Rent",
    "Internet",
    "Other",
)

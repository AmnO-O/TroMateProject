"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from app.db.base import Base
from app.db.models.attachment_model import Attachment
from app.db.models.bank_account_model import BankAccount
from app.db.models.category_model import Category
from app.db.models.expense_approval_model import ExpenseApproval
from app.db.models.expense_model import Expense
from app.db.models.expense_split_model import ExpenseSplit
from app.db.models.ledger_entry_model import LedgerEntry
from app.db.models.operator_account_model import OperatorAccount, OperatorAuditLog
from app.db.models.payment_model import Payment
from app.db.models.room_member_model import RoomMember
from app.db.models.room_model import Room
from app.db.models.room_utility_setting_model import RoomUtilitySetting
from app.db.models.scheduled_job_model import ScheduledJob
from app.db.models.usage_event_model import UsageEvent
from app.db.models.user_model import User
from app.db.models.webhook_state_model import WebhookState
from app.db.models.window_vote_model import (
    WindowChangeAgreement,
    WindowChangeRequest,
    WindowVote,
    WindowVoteBallot,
    WindowVoteProposal,
)

__all__ = [
    "Attachment",
    "BankAccount",
    "Base",
    "Category",
    "Expense",
    "ExpenseApproval",
    "ExpenseSplit",
    "LedgerEntry",
    "OperatorAccount",
    "OperatorAuditLog",
    "Payment",
    "Room",
    "RoomMember",
    "RoomUtilitySetting",
    "ScheduledJob",
    "UsageEvent",
    "User",
    "WebhookState",
    "WindowChangeAgreement",
    "WindowChangeRequest",
    "WindowVote",
    "WindowVoteBallot",
    "WindowVoteProposal",
]

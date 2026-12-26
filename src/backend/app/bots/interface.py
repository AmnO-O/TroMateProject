"""Interface contract and command definitions for the TroMate Telegram Bot (SCRUM-123)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True, slots=True)
class BotCommandSpec:
    """Metadata for one Telegram slash command registered via ``set_my_commands``."""

    command: str
    description: str
    scope: Literal["all", "private", "group"] = "all"
    usage_example: str = ""


TROMATE_BOT_COMMANDS: tuple[BotCommandSpec, ...] = (
    BotCommandSpec(
        command="start",
        description="Khởi động TroMate và mở Mini App",
        scope="all",
        usage_example="/start",
    ),
    BotCommandSpec(
        command="help",
        description="Hướng dẫn sử dụng các lệnh TroMate",
        scope="all",
        usage_example="/help",
    ),
    BotCommandSpec(
        command="app",
        description="Mở TroMate Mini App",
        scope="all",
        usage_example="/app",
    ),
    BotCommandSpec(
        command="balance",
        description="Xem số dư công nợ của phòng",
        scope="group",
        usage_example="/balance",
    ),
    BotCommandSpec(
        command="new",
        description="Ghi khoản chi chung (chữ hoặc ảnh hóa đơn)",
        scope="group",
        usage_example="/new Đi chợ 150k chia tao với Nam",
    ),
    BotCommandSpec(
        command="debts",
        description="Xem chi tiết nợ cần trả & thanh toán VietQR",
        scope="group",
        usage_example="/debts",
    ),
    BotCommandSpec(
        command="window",
        description="Xem & quản lý thời gian tự xác nhận của phòng",
        scope="group",
        usage_example="/window",
    ),
)

CALLBACK_PREFIX_EXPENSE_AGREE = "expense:agree"
CALLBACK_PREFIX_EXPENSE_REJECT = "expense:reject"
CALLBACK_PREFIX_EXPENSE_EDIT = "expense:edit"
CALLBACK_PREFIX_BALANCE_REFRESH = "balance:refresh"
CALLBACK_PREFIX_ROOM_JOIN = "room:join"

CALLBACK_PREFIX_DRAFT = "draft"
CALLBACK_PREFIX_DRAFT_SHARE = "draft:share"
CALLBACK_PREFIX_DRAFT_TURN_OFF = "draft:off"
CALLBACK_PREFIX_DRAFT_EDIT = "draft:edit"
CALLBACK_PREFIX_DRAFT_CANCEL = "draft:cancel"
CALLBACK_PREFIX_DRAFT_MENU = "draft:menu"
CALLBACK_PREFIX_DRAFT_BACK = "draft:back"
CALLBACK_PREFIX_DRAFT_TEXT = "draft:text"
CALLBACK_PREFIX_DRAFT_CAT = "draft:cat"
CALLBACK_PREFIX_DRAFT_SELECT_CAT = "draft:sc"
CALLBACK_PREFIX_DRAFT_MEM = "draft:mem"
CALLBACK_PREFIX_DRAFT_SELECT_MEM = "draft:sm"


def build_agree_callback(expense_id: uuid.UUID, version: int) -> str:
    """Build callback data for ``[Agree]`` within Telegram's 64-byte limit."""

    return f"{CALLBACK_PREFIX_EXPENSE_AGREE}:{expense_id}:{version}"


def build_reject_callback(expense_id: uuid.UUID, version: int) -> str:
    """Build callback data for ``[Reject]`` within Telegram's 64-byte limit."""

    return f"{CALLBACK_PREFIX_EXPENSE_REJECT}:{expense_id}:{version}"


def build_edit_callback(expense_id: uuid.UUID, version: int) -> str:
    """Build fallback callback data for ``[Edit]`` when Mini App deep link is unavailable."""

    return f"{CALLBACK_PREFIX_EXPENSE_EDIT}:{expense_id}:{version}"


def build_draft_share_callback(draft_id: uuid.UUID) -> str:
    """Build callback data for ``[Share]`` on a UC01 v3.0 draft summary (<= 64 bytes)."""

    return f"{CALLBACK_PREFIX_DRAFT_SHARE}:{draft_id}"


def build_draft_turn_off_callback(draft_id: uuid.UUID) -> str:
    """Build callback data for ``[Turn off auto-confirm]`` on a UC01 v3.0 draft summary."""

    return f"{CALLBACK_PREFIX_DRAFT_TURN_OFF}:{draft_id}"


def build_draft_edit_callback(draft_id: uuid.UUID) -> str:
    """Build callback data for ``[Edit]`` on a UC01 v3.0 draft summary."""

    return f"{CALLBACK_PREFIX_DRAFT_EDIT}:{draft_id}"


def build_draft_cancel_callback(draft_id: uuid.UUID) -> str:
    """Build callback data for ``[Cancel]`` on a UC01 v3.0 draft summary."""

    return f"{CALLBACK_PREFIX_DRAFT_CANCEL}:{draft_id}"


def build_draft_menu_callback(draft_id: uuid.UUID) -> str:
    """Build callback data to return to the draft inline edit menu (<= 64 bytes)."""

    return f"{CALLBACK_PREFIX_DRAFT_MENU}:{draft_id.hex}"


def build_draft_back_callback(draft_id: uuid.UUID) -> str:
    """Build callback data to return to the draft summary card (<= 64 bytes)."""

    return f"{CALLBACK_PREFIX_DRAFT_BACK}:{draft_id.hex}"


def build_draft_text_callback(draft_id: uuid.UUID) -> str:
    """Build callback data to open the ForceReply text/amount edit prompt (<= 64 bytes)."""

    return f"{CALLBACK_PREFIX_DRAFT_TEXT}:{draft_id.hex}"


def build_draft_cat_callback(draft_id: uuid.UUID) -> str:
    """Build callback data to open the category picker (<= 64 bytes)."""

    return f"{CALLBACK_PREFIX_DRAFT_CAT}:{draft_id.hex}"


def build_draft_select_category_callback(draft_id: uuid.UUID, index: int) -> str:
    """Build callback data to select a category by index (<= 64 bytes)."""

    return f"{CALLBACK_PREFIX_DRAFT_SELECT_CAT}:{draft_id.hex}:{index}"


def build_draft_mem_callback(draft_id: uuid.UUID) -> str:
    """Build callback data to open the participant toggle picker (<= 64 bytes)."""

    return f"{CALLBACK_PREFIX_DRAFT_MEM}:{draft_id.hex}"


def build_draft_select_member_callback(draft_id: uuid.UUID, index: int) -> str:
    """Build callback data to toggle a room member by index (<= 64 bytes)."""

    return f"{CALLBACK_PREFIX_DRAFT_SELECT_MEM}:{draft_id.hex}:{index}"


@dataclass(frozen=True, slots=True)
class SplitLineDTO:
    """One participant line displayed inside a confirmation card."""

    display_name: str
    share_amount: int
    decision: Literal["PENDING", "AGREE", "REJECT"] = "PENDING"
    telegram_user_id: int | None = None


@dataclass(frozen=True, slots=True)
class DraftSummaryDTO:
    """Presentation payload for the UC01 v3.0 inline draft summary before sharing."""

    draft_id: uuid.UUID
    description: str
    total_amount: int
    payer_name: str
    category_name: str
    splits: tuple[SplitLineDTO, ...]
    room_window_minutes: int | None
    auto_confirm_enabled: bool
    manual_reason: str | None = None
    extraction_source: str = "fallback"


@dataclass(frozen=True, slots=True)
class ConfirmationCardDTO:
    """Presentation payload for the UC01 inline confirmation card."""

    expense_id: uuid.UUID
    version: int
    description: str
    total_amount: int
    payer_name: str
    category_name: str
    status: Literal["DRAFT", "PENDING", "DISPUTED", "CONFIRMED", "CANCELLED"]
    splits: tuple[SplitLineDTO, ...]
    review_deadline: datetime | None = None
    review_window_minutes: int | None = None
    miniapp_edit_url: str = ""
    extraction_source: str = "fallback"
    agreed_count: int = 0
    voter_count: int = 0
    payer_decision: str = "PENDING"
    split_method: str = ""
    balances: tuple[tuple[str, int], ...] = ()
    rejection: str | None = None

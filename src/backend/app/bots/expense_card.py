"""Telegram HTML card renderer and inline keyboard builder for UC01 expenses."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, timedelta, timezone
from html import escape

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bots.interface import (
    ConfirmationCardDTO,
    DraftSummaryDTO,
    build_draft_back_callback,
    build_draft_cancel_callback,
    build_draft_cat_callback,
    build_draft_edit_callback,
    build_draft_mem_callback,
    build_draft_menu_callback,
    build_draft_select_category_callback,
    build_draft_select_member_callback,
    build_draft_share_callback,
    build_draft_text_callback,
    build_draft_turn_off_callback,
)
from app.services.durations import format_duration_vi

_VN_TZ = timezone(timedelta(hours=7))

_DECISION_LABELS = {
    "AGREE": "✓ Đồng ý",
    "REJECT": "✕ Từ chối",
    "PENDING": "⏳ Chờ duyệt",
}


def _decision_label(decision: str) -> str:
    return escape(_DECISION_LABELS.get(decision, decision))


_STATUS_LABELS: dict[str, str] = {
    "PENDING": "Chờ xác nhận",
    "CONFIRMED": "Đã xác nhận",
    "DRAFT": "Bản nháp",
    "DISPUTED": "Đã từ chối",
    "CANCELLED": "Đã hủy",
}


def format_review_window(minutes: int) -> str:
    """Format a review window in minutes into Vietnamese days/hours/minutes."""

    return format_duration_vi(minutes)


def render_draft_summary_html(summary: DraftSummaryDTO) -> str:
    """Format the UC01 v3.0 draft summary card shown to the group before sharing."""

    lines = [
        "📝 <b>Xem lại khoản chi (bản nháp)</b>",
        f"🧾 <b>{escape(summary.description)}</b>",
        f"💰 Tổng tiền: <b>{summary.total_amount:,}đ</b>",
        f"🏷️ Danh mục: {escape(summary.category_name)}",
        f"👤 Người trả: {escape(summary.payer_name)}",
        "",
        "<b>Chi tiết chia tiền:</b>",
    ]
    for split in summary.splits:
        lines.append(f"• {escape(split.display_name)}: {split.share_amount:,}đ")

    if summary.auto_confirm_enabled and summary.room_window_minutes is not None:
        window_label = format_review_window(summary.room_window_minutes)
        lines.append(f"\n⏱️ Tự động xác nhận: <b>Bật</b> (window phòng: <b>{window_label}</b>)")
    elif summary.manual_reason == "NO_ROOM_WINDOW" or summary.room_window_minutes is None:
        lines.append(
            "\n🔒 Tự động xác nhận: <b>Duyệt thủ công</b> — "
            "Phòng chưa có window auto-confirm (BR03)"
        )
    elif summary.manual_reason == "CREATOR_DISABLED":
        window_label = format_review_window(summary.room_window_minutes)
        lines.append(
            f"\n🔒 Tự động xác nhận: <b>Đã tắt (Duyệt thủ công)</b> (window phòng: {window_label})"
        )
    elif summary.manual_reason == "MANUAL_CATEGORY":
        lines.append(
            "\n🔒 Tự động xác nhận: <b>Duyệt thủ công (BR02)</b> — "
            "Danh mục này luôn cần duyệt thủ công"
        )
    else:
        lines.append(
            "\n🔒 Tự động xác nhận: <b>Duyệt thủ công (BR02)</b> — "
            "Khoản chi không phải text cần duyệt thủ công"
        )

    return "\n".join(lines)


def build_draft_summary_keyboard(summary: DraftSummaryDTO) -> InlineKeyboardMarkup:
    """Build inline buttons for the UC01 v3.0 draft summary."""

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="✓ Chia sẻ",
                callback_data=build_draft_share_callback(summary.draft_id),
            ),
            InlineKeyboardButton(
                text="✎ Chỉnh sửa",
                callback_data=build_draft_edit_callback(summary.draft_id),
            ),
            InlineKeyboardButton(
                text="✕ Hủy",
                callback_data=build_draft_cancel_callback(summary.draft_id),
            ),
        ]
    ]
    if summary.auto_confirm_enabled:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🔕 Tắt tự động xác nhận",
                    callback_data=build_draft_turn_off_callback(summary.draft_id),
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def render_draft_edit_menu_html(summary: DraftSummaryDTO) -> str:
    """Format the inline edit menu showing current draft values (SCRUM-169)."""

    lines = [
        "✎ <b>Chỉnh sửa bản nháp</b>",
        f"🧾 Nội dung: <b>{escape(summary.description)}</b>",
        f"💰 Số tiền: <b>{summary.total_amount:,}đ</b>",
        f"🏷️ Danh mục: {escape(summary.category_name)}",
        f"👤 Người trả: {escape(summary.payer_name)}",
        "👥 Người tham gia:",
    ]
    for split in summary.splits:
        lines.append(f"• {escape(split.display_name)}: {split.share_amount:,}đ")
    return "\n".join(lines)


def build_draft_edit_menu_keyboard(draft_id: uuid.UUID) -> InlineKeyboardMarkup:
    """Build inline buttons for the draft edit menu (SCRUM-169)."""

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✏️ Sửa nội dung / tiền",
                    callback_data=build_draft_text_callback(draft_id),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🏷️ Đổi danh mục",
                    callback_data=build_draft_cat_callback(draft_id),
                ),
                InlineKeyboardButton(
                    text="👥 Đổi người tham gia",
                    callback_data=build_draft_mem_callback(draft_id),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="↩️ Quay lại bản nháp",
                    callback_data=build_draft_back_callback(draft_id),
                )
            ],
        ]
    )


def build_draft_category_keyboard(
    draft_id: uuid.UUID,
    categories: Sequence[tuple[uuid.UUID, str, bool]],
    current_category_id: uuid.UUID,
) -> InlineKeyboardMarkup:
    """Build category picker buttons for editing a text draft."""

    rows: list[list[InlineKeyboardButton]] = []
    for idx, (cid, name, is_manual) in enumerate(categories):
        prefix = "✓ " if cid == current_category_id else ""
        suffix = " (thủ công)" if is_manual else ""
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{prefix}{name}{suffix}",
                    callback_data=build_draft_select_category_callback(draft_id, idx),
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="↩️ Quay lại",
                callback_data=build_draft_menu_callback(draft_id),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_draft_members_keyboard(
    draft_id: uuid.UUID,
    members: Sequence[tuple[uuid.UUID, str, int]],
    selected_amounts: Mapping[uuid.UUID, int],
) -> InlineKeyboardMarkup:
    """Build participant toggle buttons showing current equal split amounts."""

    rows: list[list[InlineKeyboardButton]] = []
    for idx, (mid, name, _tg_id) in enumerate(members):
        if mid in selected_amounts:
            label = f"✓ {name} ({selected_amounts[mid]:,}đ)"
        else:
            label = name
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=build_draft_select_member_callback(draft_id, idx),
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="↩️ Quay lại",
                callback_data=build_draft_menu_callback(draft_id),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def render_confirmation_card_html(card: ConfirmationCardDTO) -> str:
    """Format a ``PENDING`` expense confirmation card aligned with UI Design (SCRUM-121)."""

    status_label = _STATUS_LABELS.get(card.status, card.status)
    status_line = (
        f"📌 Trạng thái: <b>{escape(status_label)} (Duyệt thủ công — BR02)</b>"
        if card.review_deadline is None and card.status == "PENDING"
        else f"📌 Trạng thái: <b>{escape(status_label)}</b>"
    )

    payer_line = f"👤 Người trả: {escape(card.payer_name)}"
    if card.voter_count:
        payer_line += f" · {_decision_label(card.payer_decision)}"

    lines = [
        f"🧾 <b>{escape(card.description)}</b>",
        f"💰 Tổng tiền: <b>{card.total_amount:,}đ</b>",
        f"🏷️ Danh mục: {escape(card.category_name)}",
        payer_line,
        status_line,
        "",
        "<b>Chi tiết chia tiền:</b>",
    ]
    for split in card.splits:
        lines.append(f"• {escape(split.display_name)}: {split.share_amount:,}đ")

        if card.voter_count:
            lines[-1] += f" · {_decision_label(split.decision)}"

    if card.status == "PENDING" and card.review_deadline is not None:
        deadline_dt = (
            card.review_deadline.replace(tzinfo=UTC)
            if card.review_deadline.tzinfo is None
            else card.review_deadline
        )
        deadline_str = deadline_dt.astimezone(_VN_TZ).strftime("%H:%M %d/%m (GMT+7)")
        lines.append(f"\n⏳ Hạn xác nhận: {deadline_str}")
    elif card.status == "PENDING":
        lines.append("\n🔒 Không tự động xác nhận (bắt buộc 100% thành viên đồng ý)")

    if card.voter_count:
        lines.append(f"Đồng ý: {card.agreed_count}/{card.voter_count}")
    if card.split_method:
        methods = {
            "EQUAL": "Chia đều",
            "CUSTOM_AMOUNT": "Theo số tiền",
            "CUSTOM_RATIO": "Theo tỷ lệ",
        }
        lines.append(f"Cách chia: {escape(methods.get(card.split_method, card.split_method))}")
    if card.rejection:
        lines.append(f"Lý do từ chối: {escape(card.rejection)}")
    if card.balances:
        lines.append("Số dư sau xác nhận:")
        lines.extend(f"{escape(name)}: {value:+,}đ" for name, value in card.balances)
    return "\n".join(lines)


def build_confirmation_keyboard(card: ConfirmationCardDTO) -> InlineKeyboardMarkup:
    """Open the personal review screen from a keyboard shared by the whole group."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Xem khoản chi", url=card.miniapp_edit_url + "_review")]
        ]
    )

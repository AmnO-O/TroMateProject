"""Telegram implementation of ``SchedulerNotifier`` for UC05/UC06/UC08/UC10/UC13/UC15."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import timedelta
from html import escape
from typing import Any, Literal

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bots.common import format_vnd, miniapp_direct_link
from app.db.enums import WindowVoteStatus
from app.db.models import (
    Expense,
    Payment,
    Room,
    RoomMember,
    WindowChangeRequest,
    WindowVote,
)
from app.services.balance_service import SuggestedTransfer

logger = logging.getLogger(__name__)


_DEBT_REMINDER_COPY: dict[str, dict[str, str]] = {
    "vi": {
        "title": "{prefix} <b>Nhắc thanh toán công nợ phòng {room}</b>",
        "greeting": "Chào {member}, bạn đang có số dư cần trả là <b>{owed}</b>.",
        "transfers_header": "Gợi ý chuyển khoản:",
        "no_bank_suffix": " (chưa có STK ngân hàng)",
        "qr_next": (
            "👉 Mở Mini App để quét mã VietQR và xác nhận chuyển khoản.\n"
            "ℹ️ Việc mở mã QR chưa ghi nhận đã thanh toán — số dư chỉ cập nhật "
            "sau khi bạn báo đã chuyển và người nhận xác nhận đã nhận."
        ),
        "fallback": (
            "⚠️ Hiện chưa có thông tin ngân hàng của người nhận. "
            "Vui lòng hỏi trực tiếp người nhận hoặc xem số dư phòng trong Mini App. "
            "Khoản nợ vẫn giữ nguyên đến khi hai bên xác nhận."
        ),
        "btn_pay_single": "💳 Thanh toán VietQR",
        "btn_pay_multi": "💳 Trả {recipient} ({amount})",
        "btn_view_room": "📱 Xem số dư phòng",
    },
    "en": {
        "title": "{prefix} <b>Friendly Payment Reminder — {room}</b>",
        "greeting": "Hi {member}, you have an outstanding balance of <b>{owed}</b>.",
        "transfers_header": "Suggested transfers:",
        "no_bank_suffix": " (no bank details yet)",
        "qr_next": (
            "👉 Open the Mini App to scan the VietQR code and report your transfer.\n"
            "ℹ️ Opening the QR code does not mark this transfer as paid — balances update "
            "only after you report payment and the recipient confirms receipt."
        ),
        "fallback": (
            "⚠️ Bank details or VietQR data are not available yet. "
            "Please ask the recipient directly or check room balances in the Mini App. "
            "This debt remains outstanding until confirmed."
        ),
        "btn_pay_single": "💳 Pay via VietQR",
        "btn_pay_multi": "💳 Pay {recipient} ({amount})",
        "btn_view_room": "📱 View room balances",
    },
}


def _format_remaining(remaining: timedelta) -> str:
    total_minutes = max(1, int(remaining.total_seconds() // 60))
    hours, minutes = divmod(total_minutes, 60)
    if hours >= 24:
        days, rem_hours = divmod(hours, 24)
        return f"{days} ngày {rem_hours} giờ" if rem_hours else f"{days} ngày"
    if hours > 0:
        return f"{hours} giờ {minutes} phút" if minutes else f"{hours} giờ"
    return f"{minutes} phút"


def _format_window_minutes(minutes: int) -> str:
    if minutes % (24 * 60) == 0:
        return f"{minutes // (24 * 60)} ngày"
    if minutes % 60 == 0:
        return f"{minutes // 60} giờ"
    return f"{minutes} phút"


def _member_name(member: RoomMember | None, fallback: str = "Thành viên") -> str:
    if member is None:
        return fallback
    user = getattr(member, "user", None)
    if user is not None and getattr(user, "display_name", None):
        return str(user.display_name)
    return fallback


def _member_tg_id(member: RoomMember | None) -> int | None:
    if member is None:
        return None
    user = getattr(member, "user", None)
    return getattr(user, "telegram_user_id", None) if user is not None else None


def _mention_html(member: RoomMember | None, fallback: str = "Thành viên") -> str:
    name = escape(_member_name(member, fallback))
    tg_id = _member_tg_id(member)
    if tg_id is None:
        return name
    return f'<a href="tg://user?id={tg_id}">{name}</a>'


class TelegramSchedulerNotifier:
    """Sends Vietnamese Telegram notifications for background scheduler events."""

    def __init__(
        self,
        *,
        bot: Any | None = None,
        bot_provider: Callable[[], Any] | None = None,
        username: str = "",
    ) -> None:
        self._bot = bot
        self._bot_provider = bot_provider
        self._username = username

    def _resolve_bot(self) -> Any | None:
        if self._bot is not None:
            return self._bot
        if self._bot_provider is not None:
            engine = self._bot_provider()
            if engine is not None:
                return getattr(engine, "bot", None)
        return None

    def _resolve_username(self) -> str:
        if self._username:
            return self._username
        if self._bot_provider is not None:
            engine = self._bot_provider()
            if engine is not None:
                return getattr(engine, "username", "") or ""
        return ""

    def _miniapp_keyboard(
        self, chat_id: int, label: str = "📱 Mở TroMate Mini App"
    ) -> InlineKeyboardMarkup:
        url = miniapp_direct_link(self._resolve_username(), chat_id)
        return InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text=label, url=url)]]
        )

    def _expense_keyboard(
        self, expense: Expense, chat_id: int, label: str = "📱 Xem trong Mini App"
    ) -> InlineKeyboardMarkup:
        username = self._resolve_username()
        url = (
            f"https://t.me/{username or 'your_bot'}?startapp="
            f"expense_{expense.id.hex}_{chat_id}_{expense.version}"
        )
        return InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text=label, url=url)]]
        )

    async def _send_group(
        self,
        chat_id: int,
        text: str,
        *,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> None:
        bot = self._resolve_bot()
        if bot is None:
            logger.debug("TelegramSchedulerNotifier: bot unavailable, skipping group message")
            return
        try:
            await bot.send_message(chat_id, text, reply_markup=reply_markup)
        except Exception:
            logger.exception("Failed to send group notification to chat %s", chat_id)

    async def _send_dm_or_group_fallback(
        self,
        *,
        member: RoomMember,
        chat_id: int,
        text: str,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> None:
        bot = self._resolve_bot()
        if bot is None:
            logger.debug("TelegramSchedulerNotifier: bot unavailable, skipping DM notification")
            return
        tg_id = _member_tg_id(member)
        if tg_id is not None:
            try:
                await bot.send_message(tg_id, text, reply_markup=reply_markup)
                return
            except (TelegramForbiddenError, TelegramBadRequest) as exc:
                logger.info(
                    "DM to user %s failed (%s); falling back to group %s",
                    tg_id,
                    exc,
                    chat_id,
                )
            except Exception:
                logger.exception(
                    "Unexpected error sending DM to user %s; falling back to group %s",
                    tg_id,
                    chat_id,
                )

        mention = _mention_html(member)
        await self._send_group(chat_id, f"{mention} · {text}", reply_markup=reply_markup)

    # --- SchedulerNotifier protocol methods ---------------------------------

    async def notify_expense_auto_confirmed(
        self,
        *,
        room: Room,
        expense: Expense,
        members_by_id: dict[uuid.UUID, RoomMember],
    ) -> None:
        payer = members_by_id.get(expense.payer_member_id)
        payer_name = escape(_member_name(payer))
        text = (
            f"✅ <b>Khoản chi đã tự động xác nhận</b>\n"
            f"• Nội dung: <b>{escape(expense.description)}</b>\n"
            f"• Số tiền: <b>{format_vnd(expense.total_amount)}</b> (người trả: {payer_name})\n"
            f"Đã ghi nhận vào sổ công nợ của phòng."
        )
        await self._send_group(
            room.telegram_chat_id,
            text,
            reply_markup=self._expense_keyboard(expense, room.telegram_chat_id),
        )

    async def notify_expense_deadline_reminder(
        self,
        *,
        room: Room,
        expense: Expense,
        pending_members: list[RoomMember],
        remaining: timedelta,
    ) -> None:
        mentions = ", ".join(_mention_html(m) for m in pending_members) or "mọi người"
        text = (
            f"⏰ <b>Nhắc xác nhận khoản chi</b>\n"
            f"• Nội dung: <b>{escape(expense.description)}</b> "
            f"({format_vnd(expense.total_amount)})\n"
            f"• Còn lại: <b>{_format_remaining(remaining)}</b> trước khi tự động xác nhận.\n"
            f"• Chưa phản hồi: {mentions}"
        )
        await self._send_group(
            room.telegram_chat_id,
            text,
            reply_markup=self._expense_keyboard(
                expense, room.telegram_chat_id, label="📱 Xem & phản hồi"
            ),
        )

    async def notify_dispute_reminder(
        self,
        *,
        room: Room,
        expense: Expense,
        members_by_id: dict[uuid.UUID, RoomMember],
    ) -> None:
        creator = members_by_id.get(expense.created_by_member_id)
        creator_tag = _mention_html(creator, "Người tạo")
        text = (
            f"⚠️ <b>Nhắc xử lý khoản chi đang tranh chấp</b>\n"
            f"• Nội dung: <b>{escape(expense.description)}</b> "
            f"({format_vnd(expense.total_amount)})\n"
            f"• {creator_tag} vui lòng kiểm tra, chỉnh sửa hoặc hủy khoản chi trong Mini App."
        )
        await self._send_group(
            room.telegram_chat_id,
            text,
            reply_markup=self._expense_keyboard(
                expense, room.telegram_chat_id, label="✎ Xử lý trong Mini App"
            ),
        )

    async def notify_debt_reminder(
        self,
        *,
        room: Room,
        member: RoomMember,
        stage: int,
        net_balance: int,
        transfers: tuple[SuggestedTransfer, ...],
        locale: Literal["vi", "en"] = "vi",
    ) -> None:
        copy = _DEBT_REMINDER_COPY.get(locale, _DEBT_REMINDER_COPY["vi"])
        owed = abs(net_balance)
        prefix = "🔔" if stage <= 1 else "⏰"
        member_tag = _mention_html(member)
        lines = [
            copy["title"].format(prefix=prefix, room=escape(room.name)),
            copy["greeting"].format(member=member_tag, owed=format_vnd(owed)),
        ]
        if transfers:
            lines.append(copy["transfers_header"])
            for t in transfers:
                suffix = "" if t.recipient_has_bank_account else copy["no_bank_suffix"]
                lines.append(
                    f"• {escape(t.from_name)} → {escape(t.to_name)}: "
                    f"<b>{format_vnd(t.amount)}</b>{suffix}"
                )
        bank_transfers = [t for t in transfers if t.recipient_has_bank_account]
        if bank_transfers:
            lines.append(copy["qr_next"])
            username = self._resolve_username() or "your_bot"
            rows: list[list[InlineKeyboardButton]] = []
            for t in bank_transfers:
                to_id = t.to_member_id
                target_id = getattr(to_id, "hex", str(to_id))
                pay_url = f"https://t.me/{username}?startapp=pay_{target_id}_{room.telegram_chat_id}"
                label = (
                    copy["btn_pay_single"]
                    if len(bank_transfers) == 1
                    else copy["btn_pay_multi"].format(
                        recipient=t.to_name, amount=format_vnd(t.amount)
                    )
                )
                rows.append([InlineKeyboardButton(text=label, url=pay_url)])
            reply_markup = InlineKeyboardMarkup(inline_keyboard=rows)
        else:
            lines.append(copy["fallback"])
            reply_markup = self._miniapp_keyboard(
                room.telegram_chat_id, label=copy["btn_view_room"]
            )
        await self._send_dm_or_group_fallback(
            member=member,
            chat_id=room.telegram_chat_id,
            text="\n".join(lines),
            reply_markup=reply_markup,
        )

    async def notify_payment_confirm_reminder(
        self,
        *,
        room: Room,
        payment: Payment,
        payer: RoomMember,
        recipient: RoomMember,
    ) -> None:
        payer_name = escape(_member_name(payer))
        text = (
            f"💸 <b>Nhắc xác nhận đã nhận tiền ({escape(room.name)})</b>\n"
            f"{payer_name} đã đánh dấu thanh toán <b>{format_vnd(payment.amount)}</b> cho bạn.\n"
            f"Vui lòng kiểm tra tài khoản và xác nhận trong Mini App nhé."
        )
        await self._send_dm_or_group_fallback(
            member=recipient,
            chat_id=room.telegram_chat_id,
            text=text,
            reply_markup=self._miniapp_keyboard(
                room.telegram_chat_id, label="✅ Xác nhận trong Mini App"
            ),
        )

    async def notify_vote_reminder(
        self,
        *,
        room: Room,
        vote: WindowVote,
        non_voters: list[RoomMember],
        remaining: timedelta,
    ) -> None:
        mentions = ", ".join(_mention_html(m) for m in non_voters) or "mọi người"
        text = (
            f"🗳️ <b>Nhắc bình chọn thời gian tự xác nhận</b>\n"
            f"• Còn lại: <b>{_format_remaining(remaining)}</b> trước khi đóng bình chọn.\n"
            f"• Chưa bỏ phiếu: {mentions}"
        )
        await self._send_group(
            room.telegram_chat_id,
            text,
            reply_markup=self._miniapp_keyboard(
                room.telegram_chat_id, label="🗳️ Bình chọn trong Mini App"
            ),
        )

    async def notify_vote_closed(
        self,
        *,
        room: Room,
        vote: WindowVote,
    ) -> None:
        if vote.status == WindowVoteStatus.ADOPTED and vote.adopted_window_minutes:
            window_label = _format_window_minutes(vote.adopted_window_minutes)
            text = (
                f"🎉 <b>Kết quả bình chọn phòng {escape(room.name)}</b>\n"
                f"Phòng đã thông qua thời gian tự động xác nhận mới: <b>{window_label}</b>."
            )
        else:
            text = (
                f"📊 <b>Kết quả bình chọn phòng {escape(room.name)}</b>\n"
                "Cuộc bình chọn đã kết thúc nhưng chưa đạt đồng thuận, "
                "giữ nguyên cài đặt hiện tại."
            )
        await self._send_group(
            room.telegram_chat_id,
            text,
            reply_markup=self._miniapp_keyboard(room.telegram_chat_id),
        )

    async def notify_change_request_expired(
        self,
        *,
        room: Room,
        request: WindowChangeRequest,
    ) -> None:
        text = (
            f"⌛ <b>Đề xuất đổi thời gian xác nhận đã hết hạn</b>\n"
            f"Đề xuất tại phòng {escape(room.name)} chưa đủ số người ủng hộ "
            "trong thời gian quy định."
        )
        await self._send_group(
            room.telegram_chat_id,
            text,
            reply_markup=self._miniapp_keyboard(room.telegram_chat_id),
        )

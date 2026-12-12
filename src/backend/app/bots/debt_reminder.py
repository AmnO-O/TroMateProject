"""Telegram HTML reminder renderer and VietQR action keyboard for UC10."""

from __future__ import annotations

from html import escape

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bots.common import format_vnd
from app.bots.interface import DebtReminderDTO, build_debt_pay_callback

_TEMPLATES: dict[str, dict[str, str]] = {
    "vi": {
        "title": "🔔 <b>Nhắc nhở thanh toán nhẹ nhàng ({hours}h)</b>",
        "room": "🏠 Phòng: <b>{room}</b>",
        "greeting": "Chào {mention}, bạn có một khoản cần chuyển cho <b>{recipient}</b>:",
        "amount": "💰 Số tiền: <b>{amount}</b>",
        "reference": "📝 Nội dung chuyển khoản: <code>{reference}</code>",
        "qr_next": (
            "👉 Bấm nút <b>Thanh toán (VietQR)</b> bên dưới "
            "để mở mã QR và thông tin chuyển khoản.\n"
            "ℹ️ Việc mở xem chi tiết chưa ghi nhận đã thanh toán — "
            "số dư chỉ cập nhật sau khi bạn xác nhận đã chuyển và {recipient} xác nhận đã nhận."
        ),
        "fallback_no_bank": (
            "⚠️ Hiện chưa có thông tin ngân hàng hoặc mã VietQR của <b>{recipient}</b>.\n"
            "👉 Vui lòng hỏi trực tiếp <b>{recipient}</b> để lấy số tài khoản, "
            "hoặc kiểm tra lại trong Mini App. Khoản nợ vẫn giữ nguyên đến khi hai bên xác nhận."
        ),
        "btn_pay": "💳 Thanh toán (VietQR)",
        "btn_view_room": "📱 Xem số dư phòng",
    },
    "en": {
        "title": "🔔 <b>Friendly Payment Reminder ({hours}h)</b>",
        "room": "🏠 Room: <b>{room}</b>",
        "greeting": "Hi {mention}, you have an outstanding transfer to <b>{recipient}</b>:",
        "amount": "💰 Amount: <b>{amount}</b>",
        "reference": "📝 Payment reference: <code>{reference}</code>",
        "qr_next": (
            "👉 Tap <b>Pay via VietQR</b> below to open the VietQR code and transfer details.\n"
            "ℹ️ Opening payment details does not mark this transfer as paid — "
            "balances update only after you report payment and {recipient} confirms receipt."
        ),
        "fallback_no_bank": (
            "⚠️ Bank details or VietQR data for <b>{recipient}</b> are not available yet.\n"
            "👉 Please ask <b>{recipient}</b> directly for transfer details or check the Mini App. "
            "This debt remains outstanding until confirmed."
        ),
        "btn_pay": "💳 Pay via VietQR",
        "btn_view_room": "📱 View room balances",
    },
}


def _format_debtor_mention(reminder: DebtReminderDTO) -> str:
    safe_name = escape(reminder.debtor_name)
    if reminder.debtor_telegram_id is not None:
        return f'<a href="tg://user?id={reminder.debtor_telegram_id}">{safe_name}</a>'
    return safe_name


def _has_qr_action(reminder: DebtReminderDTO) -> bool:
    return bool(reminder.vietqr_url) or (reminder.has_bank_details and bool(reminder.transfer_id))


def render_debt_reminder_html(reminder: DebtReminderDTO) -> str:
    """Render a polite UC10 debt reminder in Vietnamese or English HTML."""

    if reminder.amount <= 0:
        raise ValueError("Debt reminder amount must be positive")
    if reminder.threshold_hours <= 0:
        raise ValueError("Debt reminder threshold_hours must be positive")

    copy = _TEMPLATES.get(reminder.locale, _TEMPLATES["vi"])
    safe_recipient = escape(reminder.recipient_name)
    lines = [
        copy["title"].format(hours=reminder.threshold_hours),
        copy["room"].format(room=escape(reminder.room_name)),
        copy["greeting"].format(mention=_format_debtor_mention(reminder), recipient=safe_recipient),
        copy["amount"].format(amount=escape(format_vnd(reminder.amount))),
    ]
    if reminder.payment_reference.strip():
        lines.append(copy["reference"].format(reference=escape(reminder.payment_reference.strip())))

    lines.append("")
    if _has_qr_action(reminder):
        lines.append(copy["qr_next"].format(recipient=safe_recipient))
    else:
        lines.append(copy["fallback_no_bank"].format(recipient=safe_recipient))

    return "\n".join(lines)


def build_debt_reminder_keyboard(reminder: DebtReminderDTO) -> InlineKeyboardMarkup | None:
    """Build the per-transfer VietQR button or safe Mini App fallback keyboard."""

    copy = _TEMPLATES.get(reminder.locale, _TEMPLATES["vi"])

    if _has_qr_action(reminder):
        if reminder.vietqr_url:
            btn = InlineKeyboardButton(text=copy["btn_pay"], url=reminder.vietqr_url)
        else:
            btn = InlineKeyboardButton(
                text=copy["btn_pay"],
                callback_data=build_debt_pay_callback(reminder.transfer_id),
            )
        return InlineKeyboardMarkup(inline_keyboard=[[btn]])

    if reminder.miniapp_url:
        btn = InlineKeyboardButton(text=copy["btn_view_room"], url=reminder.miniapp_url)
        return InlineKeyboardMarkup(inline_keyboard=[[btn]])

    return None

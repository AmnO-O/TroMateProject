from __future__ import annotations

import pytest

pytest.importorskip("aiogram")

from app.bots.debt_reminder import build_debt_reminder_keyboard, render_debt_reminder_html  # noqa: E402
from app.bots.interface import DebtReminderDTO, build_debt_pay_callback  # noqa: E402


def _make_reminder(**overrides) -> DebtReminderDTO:
    defaults = {
        "transfer_id": "tr-123",
        "room_name": "Phòng 203",
        "debtor_name": "An",
        "debtor_telegram_id": 1001,
        "recipient_name": "Minh",
        "amount": 150_000,
        "threshold_hours": 24,
        "payment_reference": "TM-P203-123",
        "has_bank_details": True,
        "vietqr_url": "https://t.me/tromate_bot/app?startapp=pay_tr-123",
        "miniapp_url": "https://t.me/tromate_bot?startapp=room_-100",
        "locale": "vi",
    }
    defaults.update(overrides)
    return DebtReminderDTO(**defaults)


def test_vi_reminder_includes_context_mention_and_vietqr_url_button() -> None:
    reminder = _make_reminder()
    html = render_debt_reminder_html(reminder)
    kb = build_debt_reminder_keyboard(reminder)

    assert "Nhắc nhở thanh toán nhẹ nhàng (24h)" in html
    assert '<a href="tg://user?id=1001">An</a>' in html
    assert "<b>Minh</b>" in html
    assert "<b>150,000đ</b>" in html
    assert "TM-P203-123" in html
    assert "chưa ghi nhận đã thanh toán" in html

    assert kb is not None
    btn = kb.inline_keyboard[0][0]
    assert btn.text == "💳 Thanh toán (VietQR)"
    assert btn.url == "https://t.me/tromate_bot/app?startapp=pay_tr-123"
    assert btn.callback_data is None


def test_en_reminder_includes_context_and_does_not_claim_paid() -> None:
    reminder = _make_reminder(locale="en", threshold_hours=48, debtor_telegram_id=None)
    html = render_debt_reminder_html(reminder)
    kb = build_debt_reminder_keyboard(reminder)

    assert "Friendly Payment Reminder (48h)" in html
    assert "Hi An," in html
    assert "<b>Minh</b>" in html
    assert "<b>150,000đ</b>" in html
    assert "does not mark this transfer as paid" in html

    assert kb is not None
    assert kb.inline_keyboard[0][0].text == "💳 Pay via VietQR"


def test_callback_button_used_when_vietqr_url_absent() -> None:
    reminder = _make_reminder(vietqr_url="")
    kb = build_debt_reminder_keyboard(reminder)

    assert kb is not None
    btn = kb.inline_keyboard[0][0]
    assert btn.callback_data == "debt:pay:tr-123"
    assert btn.url is None


def test_fallback_when_bank_details_unavailable_hides_vietqr_button() -> None:
    reminder = _make_reminder(has_bank_details=False, vietqr_url="")
    html = render_debt_reminder_html(reminder)
    kb = build_debt_reminder_keyboard(reminder)

    assert "chưa có thông tin ngân hàng hoặc mã VietQR" in html
    assert "vẫn giữ nguyên" in html
    assert kb is not None
    btn = kb.inline_keyboard[0][0]
    assert btn.text == "📱 Xem số dư phòng"
    assert btn.url == "https://t.me/tromate_bot?startapp=room_-100"


def test_fallback_returns_no_keyboard_when_no_miniapp_url() -> None:
    reminder = _make_reminder(has_bank_details=False, vietqr_url="", miniapp_url="", locale="en")
    html = render_debt_reminder_html(reminder)
    kb = build_debt_reminder_keyboard(reminder)

    assert "Bank details or VietQR data for <b>Minh</b> are not available yet" in html
    assert "remains outstanding until confirmed" in html
    assert kb is None


def test_html_escapes_user_fields() -> None:
    reminder = _make_reminder(
        room_name="<Room & 1>",
        debtor_name="<An>",
        recipient_name="<Minh>",
        payment_reference="<REF>",
    )
    html = render_debt_reminder_html(reminder)
    assert "&lt;Room &amp; 1&gt;" in html
    assert "&lt;An&gt;" in html
    assert "&lt;Minh&gt;" in html
    assert "&lt;REF&gt;" in html


def test_rejects_non_positive_amount_threshold_and_oversized_callback() -> None:
    with pytest.raises(ValueError):
        render_debt_reminder_html(_make_reminder(amount=0))
    with pytest.raises(ValueError):
        render_debt_reminder_html(_make_reminder(threshold_hours=0))
    with pytest.raises(ValueError):
        build_debt_pay_callback("x" * 60)


def test_explicit_vietqr_url_renders_pay_action() -> None:
    reminder = _make_reminder(has_bank_details=False)
    html = render_debt_reminder_html(reminder)
    kb = build_debt_reminder_keyboard(reminder)

    assert "Thanh toán (VietQR)" in html
    assert kb is not None
    assert kb.inline_keyboard[0][0].url == reminder.vietqr_url

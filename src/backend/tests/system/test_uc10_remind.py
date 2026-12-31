"""UC10 Remind Unpaid Member."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from tests.system.features import scenario
from tests.system.harness import DAY, Room, confirmed_debts, start_param_of

REMINDER = "Nhắc thanh toán công nợ phòng"


@pytest.fixture
def room(system) -> Room:
    """Minh owes Lan 200,000 and An owes Huy 100,000; Lan has a bank account."""

    room = system.room()
    confirmed_debts(room)
    room["Lan"].add_bank()
    return room


def report_payment(room: Room) -> str:
    minh = room["Minh"]
    body = {"recipient_member_id": room["Lan"].member_id, "amount": 200_000}
    payment = minh.api("POST", "/payments", json=body).json()["payment"]
    minh.api("POST", f"/payments/{payment['id']}/paid")
    return payment["id"]


@scenario("UC10-S01", "normal", "S7.1", "S8.1", "S2.2")
def test_first_reminder(room, ui):
    """After 24 hours Minh gets a private reminder whose Pay button marks the transfer."""

    minh = room["Minh"]
    minh.start_private_chat()
    room.age_debts(DAY)
    reminder = minh.wait_private(REMINDER)
    assert "🔔" in reminder.text
    assert "Minh → Lan: 200,000đ" in reminder.text
    assert "chưa ghi nhận đã thanh toán" in reminder.text
    assert room.messages(REMINDER, "Minh → Lan") == []
    page = ui.open(minh, start_param_of(reminder.button("Thanh toán VietQR")["url"]))
    expect(page.locator("[data-pay-target=true]")).to_contain_text("Minh → Lan")
    assert room.balances()["Minh"] == -200_000


@scenario("UC10-S02", "boundary", "S7.1", "S7.2", baseline="UC10-TC02, UC10-TC03")
def test_reminder_times(system, room):
    """Nothing at 23:59, one reminder at 24:00, a second and last one at 48:00."""

    def sent() -> int:
        system.scheduler_pass()
        return len(room.messages(REMINDER, "Minh → Lan"))

    counts = []
    for minutes in (DAY - 1, DAY, 2 * DAY - 1, 2 * DAY, 5 * DAY):
        room.age_debts(minutes)
        counts.append(sent())
    assert counts == [0, 1, 1, 2, 2]
    assert "⏰" in room.messages(REMINDER, "Minh → Lan")[-1].text


@scenario("UC10-S03", "alternative", "S7.3", baseline="UC10-TC05")
def test_no_reminder_after_report(system, room):
    """Minh reported the payment, so only An is reminded."""

    report_payment(room)
    room.age_debts(DAY)
    room.wait_message(REMINDER, "An → Huy: 100,000đ")
    system.scheduler_pass()
    assert room.messages(REMINDER, "Minh → Lan") == []


@scenario("UC10-S04", "alternative", "S7.3", baseline="UC10-TC04")
def test_no_second_reminder_after_settlement(system, room):
    """The debt is settled after the first reminder; no second one follows."""

    room.age_debts(DAY)
    room.wait_message(REMINDER, "Minh → Lan")
    payment = report_payment(room)
    assert room["Lan"].api("POST", f"/payments/{payment}/confirm").status_code == 200
    room.age_debts(2 * DAY)
    system.scheduler_pass()
    assert len(room.messages(REMINDER, "Minh → Lan")) == 1
    assert len(room.messages(REMINDER, "An → Huy")) >= 1


@scenario("UC10-S05", "alternative", "S8.1")
def test_reminder_falls_back_to_group(room):
    """Minh never started the bot, so the reminder mentions Minh in the group."""

    room.age_debts(DAY)
    reminder = room.wait_message(REMINDER, "Minh → Lan: 200,000đ")
    assert reminder.mentions(room["Minh"].id)
    assert reminder.button("Thanh toán VietQR")


@scenario("UC10-S06", "alternative", "S8.3")
def test_recipient_without_bank_account(room, ui):
    """Huy has no bank account, so An's reminder links to the room balance instead."""

    an = room["An"]
    an.start_private_chat()
    room.age_debts(DAY)
    reminder = an.wait_private(REMINDER)
    assert "An → Huy: 100,000đ (chưa có STK ngân hàng)" in reminder.text
    assert "hỏi trực tiếp người nhận" in reminder.text
    [label] = reminder.buttons
    assert "Xem số dư phòng" in label
    page = ui.open(an, start_param_of(reminder.button("Xem số dư phòng")["url"]))
    page.click("[data-tab=balance]")
    expect(page.locator("#stat-pay")).to_have_text("100.000đ")

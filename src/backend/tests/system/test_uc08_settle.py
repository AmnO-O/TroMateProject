"""UC08 Settle Net Debt.

Most scenarios call the Mini App API; the last ones use its payment sheet, including UC09.
"""

from __future__ import annotations

from typing import Any

import pytest
from playwright.sync_api import expect

from tests.system.features import scenario
from tests.system.harness import DATA_DIR, DAY, Member, Room, confirmed_debts

DEBTS = {"Lan": 200_000, "Huy": 100_000, "An": -100_000, "Minh": -200_000}


def step(member: Member, payment: dict[str, Any], action: str, **request: Any) -> Any:
    return member.api("POST", f"/payments/{payment['id']}/{action}", **request)


def status_of(room: Room, payment: dict[str, Any]) -> str:
    return room["Minh"].api("GET", f"/payments/{payment['id']}").json()["payment"]["status"]


@pytest.fixture
def room(system) -> Room:
    """Minh owes Lan 200,000 and Lan has a bank account."""

    room = system.room()
    confirmed_debts(room)
    room["Lan"].add_bank()
    return room


@pytest.fixture
def payment(room) -> dict[str, Any]:
    """Minh's opened payment of 200,000 to Lan."""

    body = {"recipient_member_id": room["Lan"].member_id, "amount": 200_000}
    response = room["Minh"].api("POST", "/payments", json=body)
    assert response.status_code == 200, response.text
    return response.json()["payment"]


@scenario("UC08-S01", "normal", "S3.1", "S3.3", baseline="UC08-TC03")
def test_pay_and_confirm(room, payment):
    """Reporting changes no balance; Lan's confirmation settles the debt exactly once."""

    assert payment["status"] == "PENDING"
    assert step(room["Minh"], payment, "paid").json()["payment"]["status"] == "PAID"
    assert room.balances() == DEBTS
    confirmed = step(room["Lan"], payment, "confirm").json()["payment"]
    assert confirmed["status"] == "RECEIVED" and confirmed["received_at"]
    settled = {"Huy": 100_000, "Lan": 0, "Minh": 0, "An": -100_000}
    assert room.balances() == settled
    assert step(room["Lan"], payment, "confirm").status_code == 409
    assert room.balances() == settled


@scenario("UC08-S02", "alternative", "S3.2")
def test_payment_screenshot(system, room, payment):
    """Minh attaches a screenshot. Lan can open it; someone outside the room cannot."""

    image = (DATA_DIR / "bank_transfer.jpg").read_bytes()
    files = {"proof": ("bank_transfer.jpg", image, "image/jpeg")}
    paid = step(room["Minh"], payment, "paid", files=files).json()["payment"]
    path = f"/images/{paid['proof_attachment_id']}"
    opened = room["Lan"].api("GET", path)
    assert (opened.status_code, opened.content) == (200, image)
    outsider = system.room("Bình", "Chi", title="Phòng 305")["Bình"]
    assert outsider.api("GET", path).status_code == 403


@scenario("UC08-S03", "error", "S3.2")
def test_screenshot_is_not_an_image(room, payment):
    """A text file is refused and the payment is still waiting to be paid."""

    files = {"proof": ("proof.jpg", b"not an image", "image/jpeg")}
    assert step(room["Minh"], payment, "paid", files=files).status_code == 422
    assert status_of(room, payment) == "PENDING"


@scenario("UC08-S04", "error", "S3.3", "S3.1")
def test_only_the_right_party_acts(room, payment):
    """Only Minh can report the payment and only Lan can confirm it, after it was reported."""

    assert step(room["Lan"], payment, "paid").status_code == 403
    assert step(room["Lan"], payment, "confirm").status_code == 409
    step(room["Minh"], payment, "paid")
    for name in ("Minh", "Huy"):
        assert step(room[name], payment, "confirm").status_code == 403
        assert step(room[name], payment, "not-received").status_code == 403
    assert status_of(room, payment) == "PAID"
    assert room.balances() == DEBTS


@scenario("UC08-S05", "alternative", "S3.4", baseline="UC08-TC06")
def test_not_received(room, payment):
    """Lan has not received the money; Minh sends the bank reference and Lan then confirms."""

    step(room["Minh"], payment, "paid")
    note = {"note": "Chưa thấy tiền vào tài khoản"}
    review = step(room["Lan"], payment, "not-received", json=note).json()["payment"]
    assert (review["status"], review["dispute_note"]) == ("UNDER_REVIEW", note["note"])
    assert room.balances() == DEBTS
    reference = {"transaction_ref": "FT26359123456789"}
    assert step(room["Minh"], payment, "tx-ref", json=reference).status_code == 200
    seen = room["Lan"].api("GET", f"/payments/{payment['id']}").json()["payment"]
    assert seen["transaction_ref"] == reference["transaction_ref"]
    assert step(room["Lan"], payment, "confirm").json()["payment"]["status"] == "RECEIVED"
    assert room.balances()["Minh"] == 0


@scenario("UC08-S06", "alternative", "S3.5", baseline="UC08-TC04")
def test_cancel_payment(room, payment):
    """Lan cannot cancel Minh's payment; Minh can, and the debt stays."""

    assert step(room["Lan"], payment, "cancel").status_code == 403
    step(room["Minh"], payment, "paid")
    assert step(room["Minh"], payment, "cancel").json()["payment"]["status"] == "CANCELLED"
    assert step(room["Lan"], payment, "confirm").status_code == 409
    assert room.balances() == DEBTS
    assert ("Minh", "Lan", 200_000) in room.transfers()


@scenario("UC08-S07", "boundary", "S3.6", baseline="UC08-TC07")
def test_confirmation_reminder(system, room, payment):
    """Lan is reminded 24 hours after the report, not a minute earlier, and only once."""

    lan = room["Lan"]
    lan.start_private_chat()
    step(room["Minh"], payment, "paid")

    def reported(minutes: int) -> None:
        system.db.value(
            "UPDATE payments SET paid_at = now() - make_interval(mins => $2) WHERE id = $1",
            payment["id"], minutes,
        )  # fmt: skip

    reported(DAY - 1)
    system.scheduler_pass()
    assert lan.private_messages("Nhắc xác nhận đã nhận tiền") == []
    reported(DAY)
    assert "Minh đã đánh dấu thanh toán 200,000đ" in lan.wait_private("Nhắc xác nhận").text
    system.scheduler_pass()
    assert len(lan.private_messages("Nhắc xác nhận đã nhận tiền")) == 1
    assert status_of(room, payment) == "PAID"


@scenario("UC08-S08", "normal", "S3.7", baseline="UC08-TC02")
def test_status_change_notices(room, payment):
    """Each step is announced to the person who acts next, and the settlement to both."""

    lan, minh = room["Lan"], room["Minh"]
    lan.start_private_chat()
    minh.start_private_chat()
    marker = room.marker
    image = (DATA_DIR / "bank_transfer.jpg").read_bytes()
    step(minh, payment, "paid", files={"proof": ("bank_transfer.jpg", image, "image/jpeg")})
    reported = lan.wait_private("báo đã chuyển tiền", "200,000đ", payment["reference_code"])
    assert reported.has_photo and reported.button("Xác nhận trong Mini App")
    step(lan, payment, "not-received", json={"note": "Chưa thấy <tiền>"})
    minh.wait_private("Lan chưa nhận được tiền", "Chưa thấy <tiền>")
    step(minh, payment, "tx-ref", json={"transaction_ref": "FT26359123456789"})
    lan.wait_private("đã gửi mã giao dịch", "FT26359123456789")
    step(lan, payment, "confirm")
    for member in (lan, minh):
        member.wait_private("Lan đã nhận tiền từ Minh")
    assert len(minh.private_messages("200,000đ")) == 2
    assert room.messages("200,000đ", after=marker) == []


@scenario("UC08-S13", "alternative", "S3.7")
def test_notices_without_a_private_chat(room, payment):
    """Members who never started the bot are mentioned in the group, without the screenshot."""

    lan, minh = room["Lan"], room["Minh"]
    marker = room.marker
    image = (DATA_DIR / "bank_transfer.jpg").read_bytes()
    step(minh, payment, "paid", files={"proof": ("bank_transfer.jpg", image, "image/jpeg")})
    reported = room.wait_message("báo đã chuyển tiền", after=marker)
    assert reported.mentions(lan.id) and not reported.has_photo
    step(minh, payment, "cancel")
    cancelled = room.wait_message("Minh đã hủy báo chuyển tiền", after=marker)
    assert cancelled.mentions(lan.id) and not cancelled.mentions(minh.id)

    body = {"recipient_member_id": lan.member_id, "amount": 200_000}
    second = minh.api("POST", "/payments", json=body).json()["payment"]
    step(minh, second, "paid")
    step(lan, second, "confirm")
    settled = room.wait_message("Lan đã nhận tiền từ Minh", after=marker)
    assert settled.mentions(lan.id) and settled.mentions(minh.id)
    assert len(room.messages("Lan đã nhận tiền từ Minh", after=marker)) == 1


@scenario("UC08-S09", "error", "S3.3")
def test_debt_is_settled_once(room, payment):
    """Minh reports two payments for the same 200,000 debt; only one can settle it."""

    body = {"recipient_member_id": room["Lan"].member_id, "amount": 200_000}
    second = room["Minh"].api("POST", "/payments", json=body)
    payments = [payment] + ([second.json()["payment"]] if second.is_success else [])
    for item in payments:
        step(room["Minh"], item, "paid")
        step(room["Lan"], item, "confirm")
    assert room.balances() == {"Huy": 100_000, "Lan": 0, "Minh": 0, "An": -100_000}


def open_balance(ui, member: Member, start_param: str | None = None) -> Any:
    page = ui.open(member, start_param)
    page.click("[data-tab=balance]")
    return page


@scenario("UC08-S10", "normal", "S3.8", "S4.6", baseline="UC08-TC01, UC08-TC02, UC09-TC01")
def test_pay_and_confirm_on_screen(system, ui):
    """Lan adds her account, Minh pays from the QR code and Lan confirms, all in the Mini App."""

    room = system.room()
    confirmed_debts(room)
    lan = open_balance(ui, room["Lan"])
    lan.click("#bank-card summary")
    expect(lan.locator("#bank-current")).to_contain_text("chưa có tài khoản")
    lan.select_option("#bank-bin", "970436")
    lan.fill("#bank-number", "0123456789")
    lan.fill("#bank-owner", "NGUYEN THI LAN")
    lan.click("#bank-form button")
    expect(lan.locator("#bank-current")).to_contain_text("Vietcombank · 0123456789")

    minh = open_balance(ui, room["Minh"])
    minh.click("#transfers button:text('Thanh toán')")
    details = minh.locator("#payment-details")
    for text in ("Vietcombank", "0123456789", "NGUYEN THI LAN", "200.000đ", "TROMATE P203"):
        expect(details).to_contain_text(text)
    assert minh.locator("#payment-qr").evaluate("image => image.decode().then(() => image.width)")
    minh.set_input_files("#payment-proof", DATA_DIR / "bank_transfer.jpg")
    minh.click("text=Tôi đã chuyển")
    expect(minh.locator("#payment-status")).to_have_text("Chờ người nhận xác nhận")
    expect(minh.locator("#payment-qr")).to_be_hidden()
    expect(minh.locator("#transfers")).to_contain_text("Chờ người nhận xác nhận")
    expect(minh.locator("#transfers button:text('Thanh toán')")).to_have_count(0)
    assert room.balances() == DEBTS

    lan.click("#recheck")
    lan.click("#transfers button:text('Xác nhận')")
    expect(lan.locator("#payment-proof-image")).to_be_visible()
    lan.click("text=Tôi đã nhận được tiền")
    expect(lan.locator("#payment-status")).to_have_text("Đã nhận tiền")
    expect(lan.locator("#payment-actions button")).to_have_count(0)
    lan.click("#payment-close")
    expect(lan.locator("#transfers")).not_to_contain_text("Minh")
    assert room.balances() == {"Huy": 100_000, "Lan": 0, "Minh": 0, "An": -100_000}


@scenario("UC08-S11", "alternative", "S3.8", "S3.9", "S4.7", baseline="UC08-TC05, UC09-TC07")
def test_unsure_then_not_received_on_screen(room, ui):
    """A reminder link opens the payment; Minh is unsure, reports it, then sends the reference."""

    recipient = room["Lan"].member_id.replace("-", "")
    minh = ui.open(room["Minh"], f"pay_{recipient}_{room.chat_id}")
    expect(minh.locator("#payment-qr")).to_be_visible()
    minh.context.grant_permissions(["clipboard-read", "clipboard-write"])
    for label, value in (("số tài khoản", "0123456789"), ("số tiền", "200000")):
        minh.click(f"[aria-label='Chép {label}']")
        expect(minh.locator(f"[aria-label='Chép {label}']")).to_have_text("Đã chép")
        assert minh.evaluate("navigator.clipboard.readText()") == value
    minh.click("text=Chưa chắc đã chuyển được")
    expect(minh.locator("#payment-feedback")).to_contain_text("lịch sử giao dịch")
    minh.click("#payment-close")
    assert ("Minh", "Lan", 200_000) in room.transfers()

    minh.click("#transfers button:text('Thanh toán')")
    minh.click("text=Tôi đã chuyển")
    expect(minh.locator("#payment-status")).to_have_text("Chờ người nhận xác nhận")
    lan = open_balance(ui, room["Lan"])
    lan.click("#transfers button:text('Xác nhận')")
    lan.click("text=Chưa nhận được")
    expect(lan.locator("#payment-status")).to_have_text("Đang đối soát")

    minh.click("#payment-close")
    minh.click("#recheck")
    minh.click("#transfers button:text('Xem')")
    minh.fill("#payment-ref", "FT26359123456789")
    minh.click("text=Gửi mã giao dịch")
    expect(minh.locator("#payment-details")).to_contain_text("FT26359123456789")
    assert room.balances() == DEBTS

    # Huy is not part of this payment: he sees it but gets no action.
    huy = open_balance(ui, room["Huy"])
    expect(huy.locator("#transfers")).to_contain_text("Đang đối soát")
    expect(huy.locator("#transfers button")).to_have_count(0)


@scenario("UC08-S12", "error", "S4.3", "S4.4", "S4.6", baseline="UC09-TC05, UC09-TC06")
def test_bank_problems_on_screen(room, ui):
    """An sees why there is no QR code; Minh reports wrong details and the QR code goes away."""

    an = open_balance(ui, room["An"])
    an.click("#transfers button:text('Thanh toán')")
    expect(an.locator("#payment-feedback")).to_contain_text("chưa thêm tài khoản ngân hàng")
    expect(an.locator("#payment-qr")).to_be_hidden()

    minh = open_balance(ui, room["Minh"])
    minh.click("#transfers button:text('Thanh toán')")
    minh.click("text=Thông tin tài khoản sai")
    expect(minh.locator("#payment-feedback")).to_contain_text("nhắc Lan")
    expect(minh.locator("#payment-status")).to_have_text("Đã hủy")
    expect(minh.locator("#payment-qr")).to_be_hidden()
    assert room.balances() == DEBTS

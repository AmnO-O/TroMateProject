"""UC08 Settle Net Debt.

The release has no payment screen, so the scenarios call the Mini App API that it would use.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.system.features import known_defect, scenario, specified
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
@known_defect("SYS-DEF-04", "Payment status changes send no Telegram message")
def test_status_change_notices(room, payment):
    """Lan is told that Minh reported the payment (UC08 step 5)."""

    room["Lan"].start_private_chat()
    marker = room.marker
    step(room["Minh"], payment, "paid")
    with specified():
        room.system.until(
            lambda: room["Lan"].private_messages("200,000đ")
            or room.messages("200,000đ", after=marker),
            "a message about the reported payment",
        )


@scenario("UC08-S09", "error", "S3.3")
@known_defect("SYS-DEF-06", "One debt can be paid and settled several times")
def test_debt_is_settled_once(room, payment):
    """Minh reports two payments for the same 200,000 debt; only one can settle it."""

    body = {"recipient_member_id": room["Lan"].member_id, "amount": 200_000}
    second = room["Minh"].api("POST", "/payments", json=body)
    payments = [payment] + ([second.json()["payment"]] if second.is_success else [])
    for item in payments:
        step(room["Minh"], item, "paid")
        step(room["Lan"], item, "confirm")
    with specified():
        assert room.balances() == {"Huy": 100_000, "Lan": 0, "Minh": 0, "An": -100_000}

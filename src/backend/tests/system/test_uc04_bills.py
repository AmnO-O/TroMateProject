"""UC04 Scan Utility Meter and Landlord Invoice.

The Mini App has a form for landlord invoices but none for single meter bills, so the meter
scenarios call the API that such a form would use.
"""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.system.features import scenario
from tests.system.harness import DATA_DIR, Member, Room


def scan_meter(member: Member, image: str, utility: str, period: str) -> httpx.Response:
    return member.api(
        "POST",
        "/bills/meter-scan",
        files={"file": (image, (DATA_DIR / image).read_bytes(), "image/jpeg")},
        data={"utility_type": utility, "billing_period": period},
    )


def commit(member: Member, period: str, utility: str, reading: int, **item: Any) -> httpx.Response:
    names = {"ELECTRICITY": "Tiền điện", "WATER": "Tiền nước"}
    return member.api(
        "POST",
        "/bills/commit",
        json={
            "billing_period": period,
            "items": [
                {
                    "description": f"{names[utility]} {period}",
                    "utility_type": utility,
                    "curr_reading": reading,
                    **item,
                }
            ],
        },
    )


def save_reading(member: Member, utility: str, reading: int, price: int | None = None) -> None:
    body = {"utility_type": utility, "last_reading": reading, "unit_price": price}
    assert member.api("PUT", "/utility-settings", json=body).status_code == 200


def error_code(response: httpx.Response) -> str:
    return response.json()["detail"]["code"]


def approve_bill(room: Room) -> None:
    """Everyone except the payer Minh agrees to the room's only bill."""

    for name in ("Lan", "Huy", "An"):
        [bill] = room.expenses()
        response = room[name].api(
            "POST",
            "/expense",
            start_param=f"expense_{bill['id'].hex}_{room.chat_id}_{bill['version']}_review",
            json={"action": "agree", "version": bill["version"]},
        )
        assert response.status_code == 200, response.text
    assert room.expenses()[0]["status"] == "CONFIRMED"


def open_invoice(ui: Any, member: Member) -> Page:
    page = ui.open(member)
    page.click("#invoice-card summary")
    page.fill("[name=period]", "2026-11")
    return page


@scenario("UC04-S01", "normal", "S5.1", "S5.2", baseline="UC04-TC01, UC03a-TC02")
def test_electricity_bill_from_meter_photo(system):
    """Minh photographs the meter at 1,380 kWh; 130 kWh at 5,000 is shared as 650,000."""

    room = system.room()
    minh = room["Minh"]
    save_reading(minh, "ELECTRICITY", 1250, 5000)
    system.telegram.script_image(
        {"status": "OK", "document_type": "ELECTRICITY_METER", "whole_digits": "01380"}
    )
    scan = scan_meter(minh, "electricity_meter.jpg", "ELECTRICITY", "2026-10").json()["scan"]
    assert (scan["prev_reading"], scan["curr_reading"], scan["consumption"]) == (1250, 1380, 130)
    assert (scan["unit_price"], scan["calculated_total"]) == (5000, 650_000)

    response = commit(minh, "2026-10", "ELECTRICITY", scan["curr_reading"])
    [bill] = response.json()["expenses"]
    assert (bill["status"], bill["total_amount"], bill["category_name"]) == (
        "PENDING", 650_000, "Utilities",
    )  # fmt: skip
    assert {s["share_amount"] for s in bill["splits"]} == {162_500}
    assert bill["review_deadline"] is None
    room.wait_message("Tiền điện 2026-10", "650,000đ", "Duyệt thủ công")
    assert set(room.balances().values()) == {0}


@scenario("UC04-S02", "alternative", "S5.1", "S5.3", baseline="UC04-TC03, UC04-TC04")
def test_first_water_bill(system):
    """The first bill needs a previous reading and a tariff; the next month reuses the tariff."""

    room = system.room()
    minh = room["Minh"]
    # Gemini is unavailable here, so the local engine reads the digits.
    scan = scan_meter(minh, "water_meter.jpg", "WATER", "2026-10").json()["scan"]
    assert scan["curr_reading"] == 70
    assert scan["missing_prev_reading"] and scan["missing_unit_price"]
    assert error_code(commit(minh, "2026-10", "WATER", 70)) == "MISSING_PREV_READING"
    refused = commit(minh, "2026-10", "WATER", 70, prev_reading=52)
    assert error_code(refused) == "MISSING_UNIT_PRICE"
    assert room.expenses() == []

    accepted = commit(minh, "2026-10", "WATER", 70, prev_reading=52, unit_price=15_000)
    assert accepted.json()["expenses"][0]["total_amount"] == 270_000
    approve_bill(room)
    november = commit(minh, "2026-11", "WATER", 80).json()["expenses"][0]
    assert (november["meter_prev_reading"], november["total_amount"]) == (70, 150_000)


@scenario("UC04-S03", "boundary", "S5.4", baseline="UC04-TC05")
def test_reading_below_previous(system):
    """1,249 after 1,250 is blocked with both readings; 1,380 is accepted."""

    room = system.room()
    save_reading(room["Minh"], "ELECTRICITY", 1250, 5000)
    refused = commit(room["Minh"], "2026-10", "ELECTRICITY", 1249)
    assert error_code(refused) == "INVALID_METER_READING"
    assert "1249" in refused.text and "1250" in refused.text
    assert room.expenses() == []
    accepted = commit(room["Minh"], "2026-10", "ELECTRICITY", 1380)
    assert accepted.json()["expenses"][0]["total_amount"] == 650_000


@scenario("UC04-S04", "error", "S5.5", baseline="UC04-TC06")
def test_duplicate_period(system):
    """A second October electricity bill is refused before a scan is used; water is allowed."""

    room = system.room()
    minh = room["Minh"]
    save_reading(minh, "ELECTRICITY", 1250, 5000)
    save_reading(minh, "WATER", 52, 15_000)
    first = commit(minh, "2026-10", "ELECTRICITY", 1380).json()["expenses"][0]
    again = scan_meter(minh, "electricity_meter.jpg", "ELECTRICITY", "2026-10")
    assert again.status_code == 409
    assert again.json()["detail"]["existing_expense_id"] == first["id"]
    assert commit(minh, "2026-10", "ELECTRICITY", 1390).status_code == 409
    assert room.row["scans_remaining"] == 10
    assert commit(minh, "2026-10", "WATER", 70).status_code == 200


@scenario("UC04-S05", "normal", "S5.7", baseline="UC04-TC10")
def test_reading_carried_over(system):
    """After everyone agreed to October, November starts from its reading."""

    room = system.room()
    minh = room["Minh"]
    save_reading(minh, "ELECTRICITY", 1250, 5000)
    commit(minh, "2026-10", "ELECTRICITY", 1380)
    settings = minh.api("GET", "/utility-settings").json()["settings"]
    assert settings[0]["last_reading"] == 1250, "a Pending bill must not move the reading"
    approve_bill(room)
    system.telegram.script_image(
        {"status": "OK", "document_type": "ELECTRICITY_METER", "whole_digits": "01500"}
    )
    scan = scan_meter(minh, "electricity_meter.jpg", "ELECTRICITY", "2026-11").json()["scan"]
    assert (scan["prev_reading"], scan["consumption"]) == (1380, 120)


@scenario("UC04-S06", "error", "S5.6", baseline="UC04-TC09")
def test_invoice_is_for_room_rep(system, ui):
    """Lan, who is not the Room Rep, sees no invoice form and the server refuses her invoice."""

    room = system.room()
    page = ui.open(room["Lan"])
    expect(page.locator("#period-card")).to_be_visible()
    page.wait_for_load_state("networkidle")  # the page asks the server before it shows the form
    page.wait_for_timeout(500)
    expect(page.locator("#invoice-card")).to_be_hidden()
    body = {"period": "2026-11", "rent": 4_000_000}
    response = room["Lan"].api("POST", "/invoice", json=body)
    assert response.status_code == 403
    assert room.expenses() == []


@scenario("UC04-S07", "error", "S5.6", baseline="UC04-TC09")
def test_meter_bill_is_for_room_rep(system):
    """The server refuses a meter bill from Lan, who is not the Room Rep."""

    room = system.room()
    save_reading(room["Minh"], "ELECTRICITY", 1250, 5000)
    response = commit(room["Lan"], "2026-10", "ELECTRICITY", 1380)
    tariff = {"utility_type": "ELECTRICITY", "last_reading": 1, "unit_price": 1}
    change = room["Lan"].api("PUT", "/utility-settings", json=tariff)
    assert (response.status_code, change.status_code) == (403, 403)
    assert room.expenses() == []


@scenario("UC04-S08", "normal", "S6.1", "S6.2", "S6.4", baseline="UC04-TC02")
def test_landlord_invoice(system, ui):
    """Minh itemises an invoice, fixes a wrong printed total and shares a Pending rent expense."""

    room = system.room()
    page = open_invoice(ui, room["Minh"])
    page.fill("[name=rent]", "4000000")
    page.fill("[name=electricity_previous]", "1250")
    page.fill("[name=electricity_current]", "1380")
    page.fill("[name=electricity_unit_price]", "5000")
    page.fill("[name=water_amount]", "300000")
    page.fill("[name=water_previous]", "52")
    page.fill("[name=water_current]", "70")
    page.fill("[name=water_unit_price]", "15000")
    page.click("#add-fee")
    page.locator("#fees input").nth(0).fill("Phí dịch vụ")
    page.locator("#fees input").nth(1).fill("200000")
    page.fill("[name=printed_total]", "5000000")
    page.click("text=Xem lại hóa đơn")
    result = page.locator("#bill-result")
    expect(result).to_contain_text("5.150.000đ, cao hơn tổng in trên hóa đơn 150.000đ")
    # The gap is the headline and the printed total is marked as the field to check.
    expect(result.locator("strong")).to_have_text("Chưa khớp: lệch 150.000đ")
    expect(page.locator("[name=printed_total]")).to_have_class("is-wrong")
    expect(page.locator("#bill-share")).to_be_hidden()

    page.fill("[name=printed_total]", "5150000")
    page.click("text=Xem lại hóa đơn")
    for line in ("Tiền phòng: +4.000.000đ", "Điện: +650.000đ", "(1380 − 1250) × 5000",
                 "Nước: +300.000đ", "Tiền nước khác số tính từ công tơ (270000 đ)",
                 "Phí dịch vụ: +200.000đ", "Tổng: +5.150.000đ"):  # fmt: skip
        expect(result).to_contain_text(line)
    assert room.expenses() == []
    page.click("#bill-share")
    expect(result).to_contain_text("Đã chia sẻ")

    room.wait_message("Hóa đơn tiền phòng 2026-11", "5,150,000đ", "Duyệt thủ công")
    [bill] = room.expenses()
    assert (bill["status"], bill["category"], bill["review_deadline"]) == ("PENDING", "Rent", None)


@scenario("UC04-S09", "alternative", "S6.3", "S1.1", baseline="UC03a-TC03")
def test_invoice_from_photo(system, ui):
    """Reading the invoice photo prefills the form for Minh to check."""

    room = system.room()
    charges = [
        {"description": "Tiền phòng", "amount": 4_000_000, "category_hint": "Rent"},
        {"description": "Điện", "amount": 650_000, "category_hint": "Utilities",
         "utility_type": "ELECTRICITY", "prev_reading": 1250, "curr_reading": 1380,
         "unit_price": 5000},
        {"description": "Phí dịch vụ", "amount": 200_000, "category_hint": "Other"},
    ]  # fmt: skip
    system.telegram.script_image(
        {
            "status": "OK",
            "document_type": "LANDLORD_INVOICE",
            "total_amount": 4_850_000,
            "line_items": charges,
        }
    )
    page = open_invoice(ui, room["Minh"])
    page.set_input_files("#bill-photo", DATA_DIR / "landlord_invoice.jpg")
    expect(page.locator("#bill-image")).to_be_visible()
    page.click("#bill-scan")
    expect(page.locator("#bill-result")).to_contain_text("Còn 9 lượt quét")
    expect(page.locator("[name=rent]")).to_have_value("4000000")
    expect(page.locator("[name=electricity_current]")).to_have_value("1380")
    expect(page.locator("#fees input").first).to_have_value("Phí dịch vụ")
    expect(page.locator("[name=printed_total]")).to_have_value("4850000")
    page.click("text=Xem lại hóa đơn")
    expect(page.locator("#bill-result")).to_contain_text("Tổng: +4.850.000đ")


@scenario("UC04-S10", "boundary", "S6.5", baseline="UC04-TC07, UC04-TC08")
def test_bill_split_changes(system, ui):
    """Without An, 650,000 splits as 216,668 for the payer Minh and 216,666 for the others."""

    room = system.room()
    page = open_invoice(ui, room["Minh"])
    page.fill("[name=rent]", "650000")
    page.get_by_role("checkbox", name="An", exact=True).uncheck()
    page.click("text=Xem lại hóa đơn")
    result = page.locator("#bill-result")
    for line in ("Minh: +216.668đ", "Lan: +216.666đ", "Huy: +216.666đ"):
        expect(result).to_contain_text(line)
    expect(result).not_to_contain_text("An:")

    page.select_option("[name=split_type]", "CUSTOM_AMOUNT")
    amounts = page.locator("#bill-members label")
    for name, amount in (("Minh", "250000"), ("Lan", "200000"), ("Huy", "200000")):
        amounts.filter(has_text=name).locator("[type=number]").fill(amount)
    page.click("text=Xem lại hóa đơn")
    expect(result).to_contain_text("Minh: +250.000đ")
    page.click("#bill-share")
    expect(result).to_contain_text("Đã chia sẻ")
    shares = system.db.rows(
        "SELECT share_amount FROM expense_splits WHERE expense_id = $1", room.expenses()[0]["id"]
    )
    assert sorted(s["share_amount"] for s in shares) == [200_000, 200_000, 250_000]


@scenario("UC04-S11", "error", "S5.5")
def test_duplicate_invoice_period(system):
    """The Room Rep cannot share two landlord invoices for one month."""

    room = system.room()
    minh = room["Minh"]
    body = {"period": "2026-11", "rent": 4_000_000}
    review = minh.api("POST", "/invoice", json=body).json()
    headers = {"X-Invoice-Review": review["token"]}
    assert minh.api("POST", "/invoice", json=body, headers=headers).status_code == 200
    again = minh.api("POST", "/invoice", json=body, headers=headers)
    assert again.status_code == 409
    assert len(room.expenses()) == 1

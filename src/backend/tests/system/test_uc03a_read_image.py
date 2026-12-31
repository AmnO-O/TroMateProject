"""UC03a Read Expense Details from an Image."""

from __future__ import annotations

from datetime import UTC, datetime

from playwright.sync_api import expect

from tests.system.features import scenario
from tests.system.harness import start_param_of

ITEMS = [
    {"description": "Gạo ST25", "amount": 150_000, "category_hint": "Groceries"},
    {"description": "Rau cải", "amount": 35_000, "category_hint": "Groceries"},
    {"description": "Trứng gà", "amount": 60_000, "category_hint": "Groceries"},
]


def reading(**changes) -> dict:
    """What Gemini returns for ``data/receipt.jpg``."""

    return {
        "status": "OK",
        "document_type": "RECEIPT",
        "total_amount": 245_000,
        "merchant": "Bách Hóa Xanh",
        "date_text": "20/12/2026",
        "line_items": ITEMS,
        "missing_fields": [],
        "confidence": 0.97,
        "warnings": [],
    } | changes


@scenario("UC03a-S01", "normal", "S1.1", "S1.5", baseline="UC03a-TC01, UC01-TC04")
def test_read_clear_receipt(system):
    """Huy sends a clear receipt, checks the values read and shares it for manual approval."""

    room = system.room()
    system.telegram.script_image(reading())
    marker = room["Huy"].send_photo("receipt.jpg", "/new Lan và Minh và tôi")
    draft = room.wait_message("Kiểm tra hóa đơn", after=marker)
    for part in ("Bách Hóa Xanh", "20/12/2026", "Gạo ST25: 150,000đ", "Rau cải: 35,000đ",
                 "Trứng gà: 60,000đ", "Tổng tiền: 245,000đ", "Còn 9 lượt quét"):  # fmt: skip
        assert part in draft.text
    assert [e["status"] for e in room.expenses()] == ["DRAFT"]

    expense = room["Huy"].share(draft, "Đúng, chia sẻ")
    expense.wait_card("Duyệt thủ công", "Không tự động xác nhận")
    row = expense.row
    assert (row["status"], row["source_type"], row["review_deadline"]) == ("PENDING", "PHOTO", None)
    assert sum(expense.shares.values()) == 245_000
    assert set(expense.shares) == {"Huy", "Lan", "Minh"}
    assert set(room.balances().values()) == {0}


@scenario("UC03a-S02", "alternative", "S1.2", baseline="UC03a-TC06")
def test_correct_reading_in_mini_app(system, ui):
    """The scanner reads 248,000; Huy sees the photo and corrects the total to 245,000."""

    room = system.room()
    system.telegram.script_image(reading(total_amount=248_000))
    marker = room["Huy"].send_photo("receipt.jpg")
    draft = room.wait_message("Tổng tiền: 248,000đ", "khác tổng tiền", after=marker)

    page = ui.open(room["Huy"], start_param_of(draft.button("Sửa trong Mini App")["url"]))
    expect(page.locator("#draft-image")).to_be_visible()
    assert page.evaluate("document.querySelector('#draft-image').naturalWidth") == 720
    expect(page.locator("#draft-items input").first).to_have_value("Gạo ST25")
    expect(page.locator("#draft-sum")).to_contain_text("khác tổng tiền")
    page.fill("#draft-total", "245000")
    expect(page.locator("#draft-sum")).to_be_empty()
    page.click("#draft-share")
    expect(page.locator("#draft-feedback")).to_contain_text("Đã chia sẻ")
    [expense] = room.expenses()
    assert (expense["status"], expense["total_amount"]) == ("PENDING", 245_000)
    room.wait_message("245,000đ", "Trạng thái: Chờ xác nhận")


@scenario("UC03a-S03", "alternative", "S1.3", baseline="UC03a-TC04")
def test_retry_unreadable_photo(system):
    """A blurred photo is refused without using a scan; the clear photo then works."""

    room = system.room()
    system.telegram.script_image({"status": "UNREADABLE", "document_type": "RECEIPT"})
    marker = room["Huy"].send_photo("receipt_blurred.jpg")
    refusal = room.wait_message("Không đọc được hóa đơn", after=marker)
    assert "tổng tiền" in refusal.text and "gửi lại ảnh rõ hơn" in refusal.text
    assert room.row["scans_remaining"] == 10

    system.telegram.script_image(reading())
    marker = room["Huy"].send_photo("receipt.jpg")
    room.wait_message("Tổng tiền: 245,000đ", after=marker)
    assert room.row["scans_remaining"] == 9


@scenario("UC03a-S04", "error", "S1.3", baseline="UC03a-TC07")
def test_photo_is_not_a_receipt(system):
    """A landscape photo and a meter photo create no expense."""

    room = system.room()
    system.telegram.script_image({"status": "NOT_EXPENSE_DOC"})
    marker = room["An"].send_photo("not_a_receipt.jpg")
    room.wait_message("Không tìm thấy hóa đơn trong ảnh này", after=marker)

    system.telegram.script_image(
        {"status": "OK", "document_type": "ELECTRICITY_METER", "whole_digits": "01380"}
    )
    marker = room["An"].send_photo("electricity_meter.jpg")
    room.wait_message("Đây là ảnh đồng hồ điện/nước", after=marker)
    assert room.expenses() == []


@scenario("UC03a-S05", "alternative", "S1.4", baseline="UC03a-TC05")
def test_enter_missing_total(system):
    """The total line is torn off; Lan answers with 152k and the draft is completed."""

    room = system.room()
    system.telegram.script_image(
        reading(status="PARTIAL", total_amount=None, missing_fields=["total_amount"])
    )
    marker = room["Lan"].send_photo("receipt.jpg")
    prompt = room.wait_message("Chưa đọc được tổng tiền trên hóa đơn", after=marker)
    draft = room["Lan"].ask("152k", reply_to=prompt)
    assert "Tổng tiền: 152,000đ (bạn nhập)" in draft.text
    assert "Các món cộng lại là 245,000đ, khác tổng tiền" in draft.text
    assert room.row["scans_remaining"] == 9
    assert room["Lan"].share(draft, "Đúng, chia sẻ").row["total_amount"] == 152_000


@scenario("UC03a-S06", "boundary", "S1.6", baseline="UC01-TC05, UC01-TC06")
def test_free_scan_allowance(system):
    """The tenth scan of the month works; the eleventh is refused and text entry still works."""

    room = system.room()
    system.db.value("UPDATE rooms SET scans_remaining = 1 WHERE id = $1", room.row["id"])
    system.telegram.script_image(reading())
    marker = room["Lan"].send_photo("receipt.jpg")
    room.wait_message("Còn 0 lượt quét", after=marker)

    requests = len(system.telegram.gemini_requests)
    marker = room["Lan"].send_photo("receipt.jpg")
    refusal = room.wait_message("hết lượt quét ảnh miễn phí", after=marker)
    today = datetime.now(UTC)
    reset = datetime(today.year + today.month // 12, today.month % 12 + 1, 1)
    assert reset.strftime("%d/%m/%Y") in refusal.text
    assert "Bạn vẫn có thể ghi bằng chữ" in refusal.text
    assert len(system.telegram.gemini_requests) == requests
    assert room["Lan"].log("Mua giấy vệ sinh 85k cho cả phòng").row["total_amount"] == 85_000


@scenario("UC03a-S07", "alternative", "S1.7", baseline="UC01-TC07")
def test_pro_room_has_no_scan_limit(system):
    """A Pro room reads a receipt although no free scan is left."""

    room = system.room()
    system.db.value(
        "UPDATE rooms SET plan_type = 'PRO', scans_remaining = 0 WHERE id = $1", room.row["id"]
    )
    system.telegram.script_image(reading())
    marker = room["Huy"].send_photo("receipt.jpg")
    draft = room.wait_message("Tổng tiền: 245,000đ", after=marker)
    assert "lượt quét" not in draft.text


@scenario("UC03a-S08", "error", "S1.8")
def test_gemini_unavailable(system):
    """Gemini answers 503; the local OCR engine reads the same total from the photo."""

    room = system.room()
    marker = room["Huy"].send_photo("receipt.jpg")
    draft = room.wait_message("Kiểm tra hóa đơn", after=marker)
    assert "Tổng tiền: 245,000đ" in draft.text
    # Which engine read the photo is our concern, not the member's.
    assert "OCR" not in draft.text and "Gemini" not in draft.text


@scenario("UC03a-S09", "boundary", "S1.3")
def test_unreadable_photo_limit(system):
    """After five unreadable photos in an hour the sixth is refused before it is read."""

    room = system.room()
    for _ in range(5):
        system.telegram.script_image({"status": "UNREADABLE"})
        marker = room["An"].send_photo("receipt_blurred.jpg")
        room.wait_message("Không đọc được hóa đơn", after=marker)
    requests = len(system.telegram.gemini_requests)
    marker = room["An"].send_photo("receipt.jpg")
    room.wait_message("quá nhiều ảnh không đọc được", after=marker)
    assert len(system.telegram.gemini_requests) == requests


@scenario("UC03a-S10", "alternative", "R1.4")
def test_discard_receipt_draft(system, ui):
    """Huy discards one receipt draft in the group and another in the Mini App."""

    room = system.room()
    drafts = []
    for _ in range(2):
        system.telegram.script_image(reading())
        marker = room["Huy"].send_photo("receipt.jpg")
        drafts.append(room.wait_message("Kiểm tra hóa đơn", after=marker))
    refused = room["Lan"].tap(drafts[0], "Hủy")
    assert refused.alert and len(room.expenses()) == 2
    assert room["Huy"].tap(drafts[0], "Hủy").text == "Đã hủy."
    page = ui.open(room["Huy"], start_param_of(drafts[1].button("Sửa trong Mini App")["url"]))
    page.click("#draft-cancel")
    expect(page.locator("#draft-feedback")).to_contain_text("Đã hủy bản nháp")
    assert all(e["status"] in {"DRAFT", "CANCELLED"} for e in room.expenses())
    assert room["Huy"].tap(drafts[1], "Đúng, chia sẻ").alert

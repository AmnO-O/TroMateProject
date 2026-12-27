"""UC01 Log Shared Expense."""

from __future__ import annotations

from playwright.sync_api import expect

from tests.system.features import scenario

GROCERIES = "Mua đồ chợ 300k cho Lan, Minh và tôi"


@scenario("UC01-S01", "normal", "R1.1", "R1.2", "R2.1", baseline="UC01-TC02")
def test_share_text_expense(system):
    """Huy previews and shares a text expense; it is Pending and no balance changes."""

    room = system.room()
    huy = room["Huy"]

    draft = huy.ask(f"/new {GROCERIES}")
    for part in ("bản nháp", "Mua đồ chợ", "Tổng tiền: 300,000đ", "Groceries", "Người trả: Huy",
                 "Huy: 100,000đ", "Lan: 100,000đ", "Minh: 100,000đ", "Bật", "2 ngày"):  # fmt: skip
        assert part in draft.text
    assert room.expenses() == []

    expense = huy.share(draft)
    card = expense.wait_card("Trạng thái: Chờ xác nhận", "Hạn xác nhận", "Đồng ý: 1/3")
    assert "Huy: 100,000đ · ✓ Đồng ý" in card.text
    assert "Lan: 100,000đ · ⏳ Chờ duyệt" in card.text
    row = expense.row
    assert row["status"] == "PENDING"
    assert (row["review_deadline"] - row["created_at"]).total_seconds() // 60 in (2879, 2880)
    assert set(room.balances().values()) == {0}
    assert room.transfers() == []


@scenario("UC01-S02", "alternative", "R1.3")
def test_edit_draft(system):
    """Huy corrects the total by replying to the edit prompt; only the new total is shared."""

    room = system.room()
    huy = room["Huy"]
    draft = huy.ask(f"/new {GROCERIES}")
    marker = room.marker
    huy.tap(draft, "Chỉnh sửa")
    huy.tap(draft, "Sửa nội dung / tiền")
    prompt = room.wait_message("Nhập lại nội dung khoản chi", after=marker)
    updated = huy.ask("Mua đồ chợ 360k cho Lan, Minh và tôi", reply_to=prompt)
    assert "Tổng tiền: 360,000đ" in updated.text
    expense = huy.share(updated)
    assert expense.shares == {"Huy": 120_000, "Lan": 120_000, "Minh": 120_000}
    assert [e["total_amount"] for e in room.expenses()] == [360_000]


@scenario("UC01-S03", "alternative", "R1.4", baseline="UC01-TC09")
def test_cancel_draft(system):
    """An discards a draft; nothing is stored and the old buttons stop working."""

    room = system.room()
    draft = room["An"].ask("/new Tiền ga 120k cho cả phòng")
    share_button = draft.button("Chia sẻ")["callback_data"]
    assert room["An"].tap(draft, "Hủy").text == "Đã hủy."
    assert "Không có dữ liệu nào được lưu" in draft.text
    assert draft.buttons == {}
    late = room["An"].press(draft, share_button)
    assert late.alert and "hết hạn hoặc đã xử lý" in late.text
    assert room.expenses() == []


@scenario("UC01-S04", "alternative", "R1.5", "R4.3", baseline="UC01-TC11, UC06-TC11")
def test_turn_off_auto_confirmation(system):
    """Huy turns auto-confirmation off for one expense; it is shared without a deadline."""

    room = system.room()
    draft = room["Huy"].ask(f"/new {GROCERIES}")
    assert room["Huy"].tap(draft, "Tắt tự động xác nhận").text == "Đã tắt tự động xác nhận."
    assert "Đã tắt (Duyệt thủ công)" in draft.text
    assert not any("Tắt tự động" in label for label in draft.buttons)
    expense = room["Huy"].share(draft)
    expense.wait_card("Duyệt thủ công", "Không tự động xác nhận")
    assert expense.row["review_deadline"] is None


@scenario("UC01-S05", "alternative", "R1.2", baseline="UC01-TC12")
def test_room_without_window(system):
    """In a room without an adopted window the expense needs everyone's approval."""

    room = system.room(window=None)
    draft = room["Lan"].ask("/new Mua đồ chợ 60k cho cả phòng")
    assert "Phòng chưa có window auto-confirm (BR03)" in draft.text
    assert not any("Tắt tự động" in label for label in draft.buttons)
    expense = room["Lan"].share(draft)
    assert expense.row["review_deadline"] is None


@scenario("UC01-S06", "error", "R1.6")
def test_refused_entries(system):
    """An entry without an amount, an empty /new and /new in a private chat store nothing."""

    room = system.room()
    an = room["An"]
    assert "Không nhận diện được số tiền" in an.ask("/new Mua đồ ăn sáng cho cả phòng").text
    assert "Vui lòng nhập nội dung chi tiêu" in an.ask("/new").text
    an.start_private_chat()
    an.say("/new Đi chợ 150k", private=True)
    an.wait_private("chỉ dùng trong nhóm chat phòng trọ")
    assert room.expenses() == []


@scenario("UC01-S07", "error", "R1.6")
def test_draft_belongs_to_creator(system):
    """Lan cannot share, edit or cancel Huy's draft."""

    room = system.room()
    draft = room["Huy"].ask(f"/new {GROCERIES}")
    for label in ("Chia sẻ", "Chỉnh sửa", "Hủy"):
        toast = room["Lan"].tap(draft, label)
        assert toast.alert and "Chỉ người tạo khoản chi" in toast.text
    assert room.expenses() == []
    room["Huy"].share(draft)


@scenario("UC01-S08", "normal", "R1.7")
def test_record_from_mini_app(system, ui):
    """Lan records an equal-split expense with the Mini App form."""

    room = system.room()
    page = ui.open(room["Lan"])
    page.click("#new-expense-btn")
    page.fill("#new-exp-desc", "Mua nước rửa chén")
    page.fill("#new-exp-amount", "45000")
    page.click("#new-exp-submit")
    expect(page.locator("#new-expense-modal")).to_be_hidden()
    expect(page.locator("#recent-expenses")).to_contain_text("Mua nước rửa chén")
    expect(page.locator("#recent-expenses")).to_contain_text("Chờ xác nhận")
    room.wait_message("Mua nước rửa chén", "45,000đ", "Chờ xác nhận")
    [expense] = room.expenses()
    assert (expense["status"], expense["total_amount"]) == ("PENDING", 45_000)

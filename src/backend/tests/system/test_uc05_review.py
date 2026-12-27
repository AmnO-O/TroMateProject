"""UC05 Confirm, Reject or Edit Pending Expense."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Locator, Page, expect

from tests.system.features import scenario
from tests.system.harness import Member, SharedExpense, start_param_of

GROCERIES = "Mua đồ chợ 300k cho Lan, Minh và tôi"


def open_review(ui: Any, member: Member, expense: SharedExpense) -> Page:
    """Open the expense from the button on its group card."""

    page = ui.open(member, start_param_of(expense.card.button("Xem khoản chi")["url"]))
    expect(page.locator("#expense-heading")).to_have_text("Mua đồ chợ")
    return page


def person(page: Page, name: str) -> Locator:
    """A member's row on the review screen: name, share and answer."""

    return page.locator("#expense-summary li").filter(has_text=name)


def actions(page: Page) -> list[str]:
    return page.locator("#expense-actions button").all_inner_texts()


@scenario("UC05-S01", "normal", "R3.1", "R3.6", baseline="UC05-TC01, UC05-TC02, UC05-TC03")
def test_everyone_agrees(system, ui):
    """Lan and Minh agree in the Mini App; the last agreement posts the balances once."""

    room = system.room()
    expense = room["Huy"].log(GROCERIES)
    lan = open_review(ui, room["Lan"], expense)
    for part in ("Chờ duyệt", "Groceries", "Huy", "300.000đ", "Chia đều"):
        expect(lan.locator("#expense-summary section").first).to_contain_text(part)
    expect(person(lan, "Huy")).to_have_text("Huy100.000đĐã đồng ý")
    expect(person(lan, "Lan")).to_have_text("Lan100.000đChờ duyệt")
    expect(lan.locator("#expense-time")).to_contain_text("Thời gian còn lại")
    assert actions(lan) == ["Đồng ý", "Từ chối"]
    lan.get_by_role("button", name="Đồng ý", exact=True).click()
    expect(lan.locator("#expense-feedback")).to_contain_text("Đã lưu")
    expect(person(lan, "Lan")).to_contain_text("Đã đồng ý")
    expense.wait_card("Đồng ý: 2/3", "Minh: 100,000đ · ⏳ Chờ duyệt")
    assert set(room.balances().values()) == {0}

    minh = open_review(ui, room["Minh"], expense)
    minh.get_by_role("button", name="Đồng ý", exact=True).click()
    expense.wait_card("Đã xác nhận", "Đồng ý: 3/3", "Huy: +200,000đ", "Lan: -100,000đ")
    assert expense.card.buttons == {}
    expected = {"Huy": 200_000, "Lan": -100_000, "Minh": -100_000, "An": 0}
    assert room.balances() == expected
    assert expense.review(room["Minh"], "agree").status_code == 409
    assert room.balances() == expected


@scenario("UC05-S02", "alternative", "R3.2", "R3.8", baseline="UC05-TC04, UC05-TC05")
def test_reject_with_reason(system, ui):
    """Lan rejects with her own words; the expense is Disputed and the others are told."""

    room = system.room()
    room["Huy"].start_private_chat()
    expense = room["Huy"].log(GROCERIES)
    page = open_review(ui, room["Lan"], expense)
    page.get_by_role("button", name="Từ chối", exact=True).click()
    page.select_option("#expense-reason", "OTHER")
    page.fill("#expense-note", "Tôi chỉ lấy 50k")
    page.click("#expense-submit")
    expect(page.locator("#expense-feedback")).to_contain_text("Đã lưu")

    expense.wait_card("Đã từ chối", "Lan: Lý do khác · Tôi chỉ lấy 50k")
    row = expense.row
    assert (row["status"], row["review_deadline"]) == ("DISPUTED", None)
    room["Huy"].wait_private("Lý do khác · Tôi chỉ lấy 50k")
    # Minh never started the bot, so the notice falls back to a mention in the group.
    fallback = room.wait_message("Thông báo", "Tôi chỉ lấy 50k", after=expense.card.message_id)
    assert fallback.mentions(room["Minh"].id)
    assert set(room.balances().values()) == {0}


@scenario("UC05-S03", "error", "R3.2", baseline="UC05-TC15")
def test_reject_needs_reason(system, ui):
    """A rejection without a reason, or "other" without a note, is not accepted."""

    room = system.room()
    expense = room["Huy"].log(GROCERIES)
    page = open_review(ui, room["Minh"], expense)
    page.get_by_role("button", name="Từ chối", exact=True).click()
    page.click("#expense-submit")
    assert page.evaluate("!document.querySelector('#expense-reason').checkValidity()")
    page.select_option("#expense-reason", "OTHER")
    page.click("#expense-submit")
    assert page.evaluate("!document.querySelector('#expense-note').checkValidity()")
    assert expense.review(room["Minh"], "reject").status_code == 422
    refused = expense.review(room["Minh"], "reject", reason="OTHER")
    assert refused.status_code == 422
    assert "giải thích nếu chọn lý do khác" in refused.text
    row = expense.row
    assert row["status"] == "PENDING" and row["review_deadline"] is not None


@scenario("UC05-S04", "alternative", "R3.4", baseline="UC05-TC13, UC05-TC11")
def test_creator_edits(system, ui):
    """After Lan agreed, Huy changes the total; her vote is cleared and a new card replaces the
    old one."""

    room = system.room()
    expense = room["Huy"].log(GROCERIES)
    expense.agree("Lan")
    expense.wait_card("Đồng ý: 2/3")
    page = open_review(ui, room["Huy"], expense)
    page.get_by_role("button", name="Chỉnh sửa", exact=True).click()
    expect(page.locator("#expense-payer")).to_have_text("Huy")
    page.fill("#expense-total", "330000")
    page.click("#expense-submit")
    expect(page.locator("#expense-feedback")).to_contain_text("Đã lưu")

    expense.wait_card("Phiên bản cũ")
    assert expense.card.buttons == {}
    card = room.wait_message("330,000đ", "Phiên bản 2: tổng tiền, phần chia")
    for part in ("Đồng ý: 1/3", "Lan: 110,000đ · ⏳ Chờ duyệt", "Huy: 110,000đ · ✓ Đồng ý"):
        assert part in card.text
    assert card.mentions(room["Lan"].id) and card.mentions(room["Minh"].id)
    assert expense.row["status"] == "PENDING"


@scenario("UC05-S05", "alternative", "R3.5", baseline="UC05-TC07")
def test_creator_cancels(system, ui):
    """Huy confirms the cancellation; the card closes and balances stay at zero."""

    room = system.room()
    expense = room["Huy"].log(GROCERIES)
    page = open_review(ui, room["Huy"], expense)
    page.get_by_role("button", name="Hủy khoản chi", exact=True).click()
    assert expense.row["status"] == "PENDING"
    page.get_by_role("button", name="Xác nhận hủy khoản chi", exact=True).click()
    expect(page.locator("#expense-feedback")).to_contain_text("Đã lưu")
    expense.wait_card("Trạng thái: Đã hủy")
    assert expense.card.buttons == {}
    assert expense.row["status"] == "CANCELLED"
    assert set(room.balances().values()) == {0}


@scenario("UC05-S06", "error", "R3.6", baseline="UC05-TC06, UC05-TC08, UC05-TC12, UC05-TC14")
def test_actions_follow_role(system, ui):
    """The creator, a participant and an uninvolved member see and may do different things."""

    room = system.room()
    expense = room["Huy"].log(GROCERIES)
    assert actions(open_review(ui, room["Huy"], expense)) == ["Chỉnh sửa", "Hủy khoản chi"]
    assert actions(open_review(ui, room["Lan"], expense)) == ["Đồng ý", "Từ chối"]
    an = open_review(ui, room["An"], expense)
    expect(an.locator("#expense-feedback")).to_have_text("Chỉ xem.")
    assert actions(an) == []
    for name, action in (("Lan", "cancel"), ("Lan", "edit"), ("An", "agree"), ("Huy", "agree")):
        assert expense.review(room[name], action).status_code == 403, (name, action)
    assert expense.row["version"] == 1


@scenario("UC05-S07", "error", "R3.7", baseline="UC05-TC19, UC05-TC20, UC05-TC09")
def test_outdated_card(system, ui):
    """Lan uses the link of the first version after an edit, and later a confirmed expense."""

    room = system.room()
    expense = room["Huy"].log(GROCERIES)
    old_link = start_param_of(expense.card.button("Xem khoản chi")["url"])
    edit(expense, room, total=330_000)
    page = ui.open(room["Lan"], old_link)
    expect(page.locator("#expense-feedback")).to_contain_text("Khoản chi đã thay đổi")
    expect(page.locator("#expense-summary")).to_contain_text("330.000đ")
    assert expense.review(room["Lan"], "agree", version=1).status_code == 409
    toast = room["Lan"].press(expense.card, f"expense:agree:{expense.id}:1")
    assert toast.alert and "đã thay đổi" in toast.text
    assert set(room.balances().values()) == {0}

    expense.agree("Lan", "Minh")
    refused = expense.review(room["Minh"], "reject", reason="WRONG_AMOUNT")
    assert refused.status_code == 409
    closed = ui.open(room["Minh"], expense.link())
    expect(closed.locator("#expense-summary")).to_contain_text("Đã xác nhận")
    assert actions(closed) == []


@scenario("UC05-S08", "alternative", "R3.3", baseline="UC05-TC10, UC05-TC21")
def test_add_reason(system, ui):
    """Lan adds a reason to the expense Minh rejected; Huy sees both before editing."""

    room = system.room()
    expense = room["Huy"].log(GROCERIES)
    assert expense.review(room["Minh"], "reject", reason="WRONG_AMOUNT").status_code == 200
    expense.wait_card("Đã từ chối")
    lan = open_review(ui, room["Lan"], expense)
    expect(lan.locator("#expense-summary")).to_contain_text("Chỉ người tạo được chỉnh sửa")
    assert actions(lan) == ["Thêm lý do"]
    lan.get_by_role("button", name="Thêm lý do", exact=True).click()
    lan.select_option("#expense-reason", "WRONG_PARTICIPANTS")
    lan.click("#expense-submit")
    expense.wait_card("Minh: Sai số tiền", "Lan: Sai thành viên")
    huy = open_review(ui, room["Huy"], expense)
    for reason in ("Minh: Sai số tiền", "Lan: Sai thành viên"):
        expect(huy.locator("#expense-summary")).to_contain_text(reason)
    assert expense.row["status"] == "DISPUTED"


@scenario("UC05-S09", "alternative", "R3.4", "R3.8", baseline="UC05-TC18, UC05-TC16")
def test_participants_change(system):
    """Huy replaces Minh with An and moves the expense to Rent; both are told, and the new
    version has no deadline."""

    room = system.room()
    for name in ("Minh", "An"):
        room[name].start_private_chat()
    expense = room["Huy"].log(GROCERIES)
    edit(expense, room, people=("Huy", "Lan", "An"), category="Rent")
    room["Minh"].wait_private("Bạn được bỏ khỏi khoản chi Mua đồ chợ")
    room["An"].wait_private("Bạn được thêm vào khoản chi Mua đồ chợ")
    assert expense.shares == {"Huy": 100_000, "Lan": 100_000, "An": 100_000}
    row = expense.row
    assert (row["status"], row["review_deadline"]) == ("PENDING", None)
    room.wait_message("Phiên bản 2: danh mục, người tham gia, phần chia", "Duyệt thủ công")


@scenario("UC05-S10", "alternative", "R3.9", baseline="UC05-TC22")
def test_dispute_reminder(system):
    """Three days after a rejection the creator is reminded; the expense stays Disputed."""

    room = system.room()
    huy = room["Huy"]
    huy.start_private_chat()
    expense = huy.log(GROCERIES)
    expense.review(room["Minh"], "reject", reason="DUPLICATE")
    huy.wait_private("Trùng khoản chi")
    [job] = system.db.rows(
        "SELECT id, extract(epoch FROM available_at - now()) / 86400 AS days "
        "FROM expense_deliveries WHERE expense_id = $1 AND kind = 'reminder'",
        expense.id,
    )
    assert 2.99 < job["days"] <= 3
    assert huy.private_messages("Nhắc xử lý khoản chi") == []
    system.db.value("UPDATE expense_deliveries SET available_at = now() WHERE id = $1", job["id"])
    huy.wait_private("Nhắc xử lý khoản chi đang tranh chấp: Mua đồ chợ")
    assert expense.row["status"] == "DISPUTED"


def edit(
    expense: SharedExpense,
    room: Any,
    *,
    total: int = 300_000,
    people: tuple[str, ...] = ("Huy", "Lan", "Minh"),
    category: str = "Groceries",
) -> None:
    """Save an equal-split edit as the creator Huy."""

    view = expense.review(room["Huy"], "refresh").json()
    category_id = next(key for key, name in view["categories"].items() if name == category)
    fields = {
        "description": view["description"],
        "total_amount": total,
        "category_id": category_id,
        "payer_id": view["payer_id"],
        "shares": {room[name].member_id: 0 for name in people},
        "split_type": "EQUAL",
    }
    response = expense.review(room["Huy"], "edit", edit=fields)
    assert response.status_code == 200, response.text

"""UC11 View Expense Dashboard and History."""

from __future__ import annotations

import time

from playwright.sync_api import expect

from tests.system.fakes import BOT_USERNAME
from tests.system.features import scenario
from tests.system.harness import confirmed_debts, start_param_of


@scenario("UC11-S01", "normal", "R6.1", "S10.1", "S11.1", "S11.2", "S9.1", baseline="UC11-TC01")
def test_dashboard(system, ui):
    """Minh sees the period total, the net balance, who owes whom and spending by category."""

    room = system.room()
    confirmed_debts(room)
    room["An"].log("Mua nồi 90k cho Minh và tôi")
    minh = room["Minh"]
    page = ui.open(minh)
    expect(page.locator("#status")).to_have_text("Đã xác thực")
    expect(page.locator("#period-total")).to_have_text("700.000đ")
    expect(page.locator("#period-my-share")).to_have_text("200.000đ")
    expect(page.locator("#period-count")).to_have_text("2")
    expect(page.locator("#recent-expenses")).to_contain_text("Mua nồi")
    page.click("[data-tab=balance]")
    expect(page.locator("#hero-amount")).to_contain_text("200.000đ")
    expect(page.locator("#hero-chip-wrap")).to_contain_text("1 khoản chờ duyệt")
    rows = page.locator("#balances li")
    expect(rows.filter(has_text="Minh (bạn)")).to_contain_text("200.000đ")
    expect(rows.filter(has_text="Lan")).to_contain_text("Được nhận")
    expect(page.locator("#transfers")).to_contain_text("An → Huy")
    page.click("[data-tab=history]")
    expect(page.locator("#categories")).to_contain_text("Food & Drinks")
    expect(page.locator("#categories")).to_contain_text("400.000đ")

    chat = minh.ask("/balance").text
    assert "Minh → Lan: 200,000đ" in chat and "An → Huy: 100,000đ" in chat


@scenario("UC11-S02", "alternative", "S10.2", baseline="UC11-TC04")
def test_history_filters(system, ui):
    """The history shows status and own share, and each filter narrows it."""

    room = system.room()
    confirmed_debts(room)
    room["An"].log("Mua nồi 90k cho Lan và tôi")
    room["Huy"].log("Mua rau 60k cho Minh và tôi").review(
        room["Minh"], "reject", reason="WRONG_AMOUNT"
    )
    page = ui.open(room["Minh"])
    page.click("[data-tab=history]")
    items, count = page.locator("#expenses > li"), page.locator("#history-count")
    expect(count).to_have_text("4 khoản")
    groceries = items.filter(has_text="Mua đồ chợ")
    expect(groceries).to_contain_text("Đã xác nhận")
    expect(groceries).to_contain_text("100.000đ")

    page.click("#status-pills [data-status=CONFIRMED]")
    expect(count).to_have_text("2 khoản")
    page.click("#status-pills [data-status=DISPUTED]")
    expect(count).to_have_text("1 khoản")
    expect(items).to_contain_text("Mua rau")
    page.click("#status-pills [data-status=ALL]")
    page.check("#filter-mine")
    expect(count).to_have_text("3 khoản")
    page.uncheck("#filter-mine")
    page.select_option("#filter-payer", "Lan")
    expect(items).to_contain_text("Ăn tối")
    expect(count).to_have_text("1 khoản")
    page.select_option("#filter-payer", "ALL")
    page.select_option("#filter-category", "Groceries")
    page.fill("#filter-search", "đồ chợ")
    expect(count).to_have_text("1 khoản")


@scenario("UC11-S03", "alternative", "S10.3", baseline="UC11-TC06, UC11-TC08")
def test_review_from_history(system, ui):
    """Lan opens a Pending expense from the history and continues to its review screen."""

    room = system.room()
    expense = room["Huy"].log("Mua đồ chợ 300k cho Lan, Minh và tôi")
    before = expense.row["version"]
    page = ui.open(room["Lan"])
    page.click("[data-tab=history]")
    page.locator("#expenses > li").filter(has_text="Mua đồ chợ").click()
    expect(page.locator("#modal-details")).to_contain_text("Huy")
    page.click("#modal-review-btn")
    [link] = page.evaluate("window.openedLinks")
    assert link.startswith(f"https://t.me/{BOT_USERNAME}?startapp=expense_")
    assert (expense.row["status"], expense.row["version"]) == ("PENDING", before)
    assert set(room.balances().values()) == {0}

    review = ui.open(room["Lan"], start_param_of(link))
    expect(review.locator("#expense-actions button")).to_have_text(["Đồng ý", "Từ chối"])


@scenario("UC11-S04", "boundary", "S9.3", baseline="UC11-TC03")
def test_empty_room(system, ui):
    """A new room shows zeros and empty lists without an error."""

    room = system.room()
    an = room["An"]
    balance = an.api("GET", "/balance").json()
    assert {b["amount"] for b in balance["balances"]} == {0} and balance["transfers"] == []
    assert an.api("GET", "/expenses").json()["expenses"] == []
    assert an.api("GET", "/ledger").json()["expenses"] == []
    page = ui.open(an)
    expect(page.locator("#main-tabs")).to_be_visible()  # the static page already shows 0đ
    expect(page.locator("#period-total")).to_have_text("0đ")
    page.click("[data-tab=balance]")
    expect(page.locator("#hero-chip-wrap")).to_contain_text("Đã cân bằng")
    page.click("[data-tab=history]")
    expect(page.locator("#history-count")).to_have_text("0 khoản")
    expect(page.locator("#error-card")).to_be_hidden()


@scenario("UC11-S05", "boundary", "S10.2", baseline="UC11-TC05")
def test_free_history_limit(system, ui):
    """A Free room sees 29 days back but not 31; the unsettled old expense stays visible."""

    room = system.room()
    recent, old = confirmed_debts(room)
    pending = room["An"].log("Mua nồi 90k cho Lan và tôi")
    for expense, days in ((recent, 29), (old, 31), (pending, 40)):
        system.db.value(
            "UPDATE expenses SET created_at = now() - make_interval(days => $2), "
            "confirmed_at = confirmed_at - make_interval(days => $2) WHERE id = $1",
            expense.id, days,
        )  # fmt: skip
    page = ui.open(room["Minh"])
    page.click("[data-tab=history]")
    items = page.locator("#expenses > li")
    page.click("#range-pills [data-days='90']")
    expect(page.locator("#history-cap-banner")).to_be_visible()
    expect(items.filter(has_text="Mua đồ chợ")).to_have_count(1)
    expect(items.filter(has_text="Mua nồi")).to_have_count(1)
    expect(items.filter(has_text="Ăn tối")).to_have_count(0)

    system.db.value("UPDATE rooms SET plan_type = 'PRO' WHERE id = $1", room.row["id"])
    pro = ui.open(room["Minh"])
    pro.click("[data-tab=history]")
    pro.click("#range-pills [data-days='90']")
    expect(pro.locator("#expenses > li")).to_have_count(3)


@scenario("UC11-S06", "error", "R6.2")
def test_untrusted_sessions(system, ui):
    """Forged, expired and missing sessions get no room data."""

    room = system.room()
    confirmed_debts(room)
    minh = room["Minh"]
    genuine = minh.init_data()
    forged = genuine.replace(str(minh.id), str(room["Lan"].id))
    assert forged != genuine
    sessions = {
        "forged": forged,
        "expired": minh.init_data(issued=time.time() - 3700),
        "garbage": "hash=0",
    }
    for name, init_data in sessions.items():
        for path in ("/balance", "/expenses", "/ledger", "/settlement-plan"):
            headers = {"X-Telegram-Init-Data": init_data}
            response = system.http.get(f"/api/miniapp{path}", headers=headers)
            assert response.status_code == 401, (name, path)
            assert "Lan" not in response.text and "balances" not in response.text
    page = ui.open(minh, init_data=sessions["expired"])
    expect(page.locator("#error-card")).to_be_visible()
    expect(page.locator("#balances li")).to_have_count(0)
    outside = ui.open(minh, init_data="")
    expect(outside.locator("#warning")).to_be_visible()


@scenario("UC11-S07", "error", "S9.2")
def test_other_rooms_are_private(system, ui):
    """Bình from room 305 cannot open room 203, its expense or its settlement plan."""

    room = system.room()
    expense, _ = confirmed_debts(room)
    outsider = system.room("Bình", "Chi", title="Phòng 305")["Bình"]
    target = f"room_{room.chat_id}"
    for path in ("/balance", "/expenses", "/ledger", "/settlement-plan"):
        response = outsider.api("GET", path, start_param=target)
        assert response.status_code in (403, 404), path
        assert "Minh" not in response.text
    assert expense.review(outsider, "refresh").status_code == 403
    page = ui.open(outsider, target)
    expect(page.locator("#error-card")).to_be_visible()
    expect(page.locator("#balances li")).to_have_count(0)


@scenario("UC11-S08", "alternative", "S11.1", "S10.1")
def test_refresh_updates_balance(system, ui):
    """The open dashboard and the /balance message show a new confirmation after a refresh."""

    room = system.room()
    reply = room["Lan"].ask("/balance")
    page = ui.open(room["Lan"])
    page.click("[data-tab=balance]")
    expect(page.locator("#hero-amount")).to_have_text("0đ")
    room["Huy"].log("Mua đồ chợ 300k cho Lan và tôi").agree("Lan")
    page.click("#recheck")
    expect(page.locator("#hero-amount")).to_contain_text("150.000đ")
    assert "Đã cập nhật số dư" in room["Lan"].tap(reply, "Làm mới").text
    system.telegram.wait(
        lambda: "150,000đ" in room.messages("150,000đ")[0].text
        if any(m.message_id == reply.message_id for m in room.messages("150,000đ"))
        else None,
        "the refreshed /balance message",
    )

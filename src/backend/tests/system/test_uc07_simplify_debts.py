"""UC07 Simplify Group Debts."""

from __future__ import annotations

from playwright.sync_api import expect

from tests.system.features import scenario
from tests.system.harness import confirmed_debts


@scenario("UC07-S01", "normal", "R5.1", "S2.1", baseline="UC07-TC01, UC07-TC02")
def test_settlement_plan(system, ui):
    """/debts, /balance, the API and the Mini App agree on the balances and transfers."""

    room = system.room()
    confirmed_debts(room)
    balances = {"Lan": 200_000, "Huy": 100_000, "An": -100_000, "Minh": -200_000}
    transfers = {("Minh", "Lan", 200_000), ("An", "Huy", 100_000)}
    assert room.balances() == balances
    assert set(room.transfers()) == transfers

    minh = room["Minh"]
    plan = minh.api("GET", "/settlement-plan").json()
    assert {b["name"]: b["amount"] for b in plan["balances"]} == balances
    assert {(t["from_name"], t["to_name"], t["amount"]) for t in plan["transfers"]} == transfers
    for command in ("/debts", "/balance"):
        reply = minh.ask(command).text
        assert "Minh → Lan: 200,000đ" in reply and "An → Huy: 100,000đ" in reply

    room["An"].log("Mua trà 50k cho Lan")
    lan = ui.open(room["Lan"])
    expect(lan.locator("#todo-card")).to_contain_text("1 khoản chi cần bạn duyệt")
    page = ui.open(minh)
    expect(page.locator("#todo-card")).not_to_contain_text("cần bạn duyệt")
    # The home tab says what Minh has to do, and leads there. An's expense waits for Lan only.
    page.locator("#todo-card").get_by_role("button", name="Bạn cần trả Lan 200.000đ").click()
    expect(page.locator("#hero-amount")).to_contain_text("200.000đ")
    expect(page.locator("#stat-pay")).to_have_text("200.000đ")
    own = page.locator(".transfer-row").filter(has_text="Bạn chuyển")
    expect(own).to_contain_text("Minh → Lan")
    expect(own).to_contain_text("200.000đ")
    expect(own).to_have_class("transfer-row mine")


@scenario("UC07-S02", "boundary", "R5.2")
def test_minimum_transfers(system):
    """Balances where matching the largest debts first needs four transfers settle in three."""

    room = system.room("C1", "C2", "C3", "D1", "D2")
    for payer, amount, debtor in (
        ("C1", 600, "D2"), ("C2", 500, "D1"), ("C3", 400, "D1"),
    ):  # fmt: skip
        room[payer].log(f"Mua đồ chợ {amount}k cho {debtor}").agree(debtor)
    assert room.balances() == {
        "C1": 600_000, "C2": 500_000, "C3": 400_000, "D1": -900_000, "D2": -600_000,
    }  # fmt: skip
    assert set(room.transfers()) == {
        ("D2", "C1", 600_000), ("D1", "C2", 500_000), ("D1", "C3", 400_000),
    }  # fmt: skip


@scenario("UC07-S03", "boundary", "R5.3", baseline="UC07-TC03")
def test_circular_debts_cancel_out(system):
    """Minh, Lan and Huy each paid 100,000 for the next one, so nobody owes anything."""

    room = system.room()
    for payer, debtor in (("Minh", "Lan"), ("Lan", "Huy"), ("Huy", "Minh")):
        room[payer].log(f"Mua đồ chợ 100k cho {debtor}").agree(debtor)
    assert set(room.balances().values()) == {0}
    assert room.transfers() == []
    assert "Mọi người đã cân bằng" in room["Huy"].ask("/debts").text
    assert room["Huy"].api("GET", "/settlement-plan").json()["settled"]


@scenario("UC07-S04", "alternative", "S2.1", baseline="UC07-TC04")
def test_member_who_owes_nothing(system, ui):
    """Lan has nothing to pay and sees what she will receive."""

    room = system.room()
    confirmed_debts(room)
    page = ui.open(room["Lan"])
    page.click("[data-tab=balance]")
    expect(page.locator("#hero-chip-wrap")).to_contain_text("Bạn cần thu về")
    expect(page.locator("#stat-receive")).to_have_text("200.000đ")
    expect(page.locator("#stat-pay")).to_have_text("0đ")
    expect(page.locator("#transfers")).not_to_contain_text("Bạn chuyển")


@scenario("UC07-S05", "alternative", "R5.4", baseline="UC07-TC06")
def test_unconfirmed_expense_is_left_out(system):
    """A Pending expense does not change the plan, which says that one is missing."""

    room = system.room()
    confirmed_debts(room)
    before = room.transfers()
    room["An"].log("Mua nồi 800k cho cả phòng")
    assert room.transfers() == before
    assert room["Minh"].api("GET", "/settlement-plan").json()["unconfirmed_expense_count"] == 1
    assert "còn 1 khoản chi chưa xác nhận" in room["Minh"].ask("/debts").text


@scenario("UC07-S06", "alternative", "S2.3", baseline="UC07-TC05, UC07-TC07")
def test_plan_after_settlement(system):
    """A reported payment is listed as waiting; once confirmed only the other debt is left."""

    room = system.room()
    confirmed_debts(room)
    minh, lan = room["Minh"], room["Lan"]
    lan.add_bank()
    lan.start_private_chat()
    body = {"recipient_member_id": lan.member_id, "amount": 200_000}
    payment = minh.api("POST", "/payments", json=body).json()["payment"]
    minh.api("POST", f"/payments/{payment['id']}/paid")
    waiting = minh.ask("/debts").text
    assert "Giao dịch đang chờ xử lý" in waiting and "Đã chuyển (chờ xác nhận)" in waiting
    [pending] = minh.api("GET", "/settlement-plan").json()["pending_payments"]
    assert (pending["id"], pending["status"]) == (payment["id"], "PAID")

    lan.api("POST", f"/payments/{payment['id']}/confirm")
    assert room.balances() == {"Huy": 100_000, "Lan": 0, "Minh": 0, "An": -100_000}
    assert room.transfers() == [("An", "Huy", 100_000)]


@scenario("UC07-S07", "alternative", "S2.2")
def test_open_debt_from_link(system, ui):
    """The payment link opens the balance tab with the chosen transfer marked."""

    room = system.room()
    confirmed_debts(room)
    recipient = room["Lan"].member_id.replace("-", "")
    page = ui.open(room["Minh"], f"pay_{recipient}_{room.chat_id}")
    expect(page.locator("#tab-balance")).to_be_visible()
    expect(page.locator("[data-pay-target=true]")).to_have_count(1)
    expect(page.locator("[data-pay-target=true]")).to_contain_text("Minh → Lan")

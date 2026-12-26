"""UC06 Auto-Confirm Expense.

Scenarios move the stored deadline instead of waiting for days; the running scheduler acts on it.
"""

from __future__ import annotations

from datetime import timedelta

from tests.system.features import known_defect, scenario, specified
from tests.system.harness import DAY
from tests.system.test_uc05_review import GROCERIES, edit

HOUR = 3600


@scenario("UC06-S01", "normal", "R4.1", "R4.2", "R4.7", baseline="UC06-TC01, UC06-TC02")
def test_confirms_at_deadline(system):
    """The overdue expense is confirmed and posted once; one that is due later stays Pending."""

    room = system.room()
    due = room["Huy"].log(GROCERIES)
    later = room["Huy"].log("Mua rau 90k cho Lan, Minh và tôi")
    later.move_deadline(60)
    due.move_deadline(-1)
    notice = room.wait_message("Khoản chi đã tự động xác nhận")
    assert "Mua đồ chợ" in notice.text and "300,000đ" in notice.text
    due.wait_card("Đã xác nhận", "Số dư sau xác nhận")
    system.scheduler_pass()

    row = due.row
    assert row["auto_resolved"] and row["review_window_minutes"] == 2 * DAY
    assert later.row["status"] == "PENDING"
    assert room.balances() == {"Huy": 200_000, "Lan": -100_000, "Minh": -100_000, "An": 0}
    assert len(room.messages("Khoản chi đã tự động xác nhận")) == 1


@scenario("UC06-S02", "alternative", "R4.2", baseline="UC06-TC03, UC06-TC04, UC06-TC06")
def test_closed_expenses_are_skipped(system):
    """Disputed, cancelled and already confirmed expenses are not auto-confirmed."""

    room = system.room()
    disputed, cancelled, confirmed = (
        room["Huy"].log(f"Mua đồ chợ {amount}k cho Lan và tôi") for amount in (100, 200, 300)
    )
    disputed.review(room["Lan"], "reject", reason="NOT_MY_EXPENSE")
    cancelled.review(room["Huy"], "cancel")
    confirmed.agree("Lan")
    assert {e.row["review_deadline"] for e in (disputed, cancelled, confirmed)} == {None}
    system.scheduler_pass()
    states = [e.row["status"] for e in (disputed, cancelled, confirmed)]
    assert states == ["DISPUTED", "CANCELLED", "CONFIRMED"]
    assert room.messages("Khoản chi đã tự động xác nhận") == []
    assert room.balances() == {"Huy": 150_000, "Lan": -150_000, "Minh": 0, "An": 0}


@scenario("UC06-S03", "alternative", "R4.3", baseline="UC06-TC11")
def test_manual_approval_never_expires(system):
    """A utility expense and one with auto-confirmation off stay Pending after two months."""

    room = system.room()
    bill = room["Minh"].log("Tiền điện 650k cho cả phòng")
    draft = room["Huy"].ask(f"/new {GROCERIES}")
    room["Huy"].tap(draft, "Tắt tự động xác nhận")
    manual = room["Huy"].share(draft)
    system.db.value(
        "UPDATE expenses SET created_at = now() - interval '60 days' WHERE room_id = $1",
        room.row["id"],
    )
    system.scheduler_pass()
    for expense in (bill, manual):
        row = expense.row
        assert (row["status"], row["review_deadline"]) == ("PENDING", None)
    assert set(room.balances().values()) == {0}


@scenario("UC06-S04", "alternative", "R4.4", baseline="UC06-TC05, UC06-TC12, UC05-TC17")
def test_edit_restarts_deadline(system):
    """An edit gives a full new deadline with the window of sharing, not the room's new one."""

    room = system.room()
    expense = room["Huy"].log(GROCERIES)
    expense.move_deadline(HOUR)
    room.set_window(20 * DAY)
    edit(expense, room, total=330_000)
    left = expense.row["review_deadline"] - system.db.value("SELECT now()")
    assert timedelta(days=1, hours=23) < left <= timedelta(days=2)
    room.wait_message("330,000đ", "Phiên bản 2")
    expense.move_deadline(-1)
    room.wait_message("Khoản chi đã tự động xác nhận", "330,000đ")
    assert room.balances()["Huy"] == 220_000


@scenario("UC06-S05", "normal", "R4.5", baseline="UC06-TC09")
def test_deadline_reminder(system):
    """One day before the deadline only Minh, who has not responded, is reminded, once."""

    room = system.room()
    expense = room["Huy"].log(GROCERIES)
    expense.agree("Lan")
    system.scheduler_pass()
    assert room.messages("Nhắc xác nhận khoản chi") == []
    expense.move_deadline(23 * HOUR)
    reminder = room.wait_message("Nhắc xác nhận khoản chi", "Mua đồ chợ")
    assert reminder.mentions(room["Minh"].id)
    assert not reminder.mentions(room["Lan"].id) and not reminder.mentions(room["Huy"].id)
    system.scheduler_pass()
    assert len(room.messages("Nhắc xác nhận khoản chi")) == 1
    assert expense.row["status"] == "PENDING"


@scenario("UC06-S06", "boundary", "R4.5", baseline="UC06-TC10")
def test_no_reminder_for_shortest_window(system):
    """With the minimum window of one day no reminder is sent before the deadline."""

    room = system.room(window=DAY)
    expense = room["Huy"].log(GROCERIES)
    expense.move_deadline(HOUR)
    system.scheduler_pass()
    assert room.messages("Nhắc xác nhận khoản chi") == []
    assert expense.row["status"] == "PENDING"


@scenario("UC06-S07", "error", "R4.1", "R3.7")
def test_deadline_passes_while_offline(system):
    """The app is down at the deadline; after a restart the expense counts from the deadline and
    a late vote is refused."""

    room = system.room()
    expense = room["Huy"].log(GROCERIES)
    version = expense.row["version"]
    expense.wait_deliveries()
    system.server.stop()
    expense.move_deadline(-2 * HOUR)
    deadline = expense.row["review_deadline"]
    system.server.start()
    late = expense.review(room["Lan"], "agree", version=version)
    assert late.status_code == 409
    system.until(lambda: expense.row["status"] == "CONFIRMED", "the confirmation")
    assert expense.row["confirmed_at"] == deadline
    effective = system.db.rows(
        "SELECT DISTINCT effective_at FROM ledger_entries WHERE expense_id = $1", expense.id
    )
    assert [row["effective_at"] for row in effective] == [deadline]
    assert room.balances()["Huy"] == 200_000


@scenario("UC06-S08", "alternative", "R4.6")
def test_interaction_confirms_overdue_expense(system):
    """With the scheduler held, Lan's visit alone confirms the overdue expense, exactly once."""

    with system.idle_scheduler():
        room = system.room()
        expense = room["Huy"].log(GROCERIES)
        expense.move_deadline(-1)
        assert expense.row["status"] == "PENDING"
        assert room["Lan"].api("GET", "/balance").status_code == 200
        row = expense.row
        assert (row["status"], row["auto_resolved"]) == ("CONFIRMED", True)
        balances = {"Huy": 200_000, "Lan": -100_000, "Minh": -100_000, "An": 0}
        assert room.balances() == balances
        expense.wait_card("Đã xác nhận", "Số dư sau xác nhận")
    system.scheduler_pass()
    assert room.balances() == balances


@scenario("UC06-S09", "alternative", "R4.7")
@known_defect("SYS-DEF-03", "No notice is posted when a member's action confirms the expense")
def test_notice_after_interaction(system):
    """The expense confirmed by Lan's visit still gets the group notice (UC06 step 5)."""

    with system.idle_scheduler():
        room = system.room()
        expense = room["Huy"].log(GROCERIES)
        expense.move_deadline(-1)
        room["Lan"].api("GET", "/balance")
        expense.wait_card("Đã xác nhận")
    with specified():
        room.wait_message("Khoản chi đã tự động xác nhận")

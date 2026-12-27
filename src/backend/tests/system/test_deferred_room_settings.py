"""Room administration that ships in the backend although its use cases are deferred.

UC12 (categories), UC13 and UC15 (auto-confirmation window votes) and membership changes (BR12)
are rows D1, D2 and D4 of the scope matrix, so these scenarios cover no release feature. They
exist because the code runs in the released application and its coverage is measured.
"""

from __future__ import annotations

import time
from typing import Any

from tests.system.features import known_defect, scenario, specified
from tests.system.harness import DAY, Member, Room, confirmed_debts


def overview(member: Member) -> dict[str, Any]:
    return member.api("GET", "/rooms/current").json()


def propose(member: Member, days: int) -> Any:
    return member.api("POST", "/window-vote/proposals", json={"proposed_minutes": days * DAY})


def open_vote(room: Room) -> dict[str, Any]:
    response = room["Minh"].api("POST", "/window-vote/open", json={"voting_period_hours": 24})
    assert response.status_code == 200, response.text
    return response.json()["vote"]


def leave_group(member: Member) -> None:
    """Telegram reports that the member left the group."""

    room = member.room
    room.system.post_update(
        chat_member={
            "chat": {"id": room.chat_id, "type": "supergroup", "title": room.title},
            "from": member.user,
            "date": int(time.time()),
            "old_chat_member": {"status": "member", "user": member.user},
            "new_chat_member": {"status": "left", "user": member.user},
        }
    )


@scenario("UC12-S01", "normal", baseline="UC12-TC01, UC12-TC05, UC12-TC06")
def test_custom_category(system):
    """Minh adds, renames and archives a category; expenses can use it while it is active."""

    minh = system.room()["Minh"]
    created = minh.api("POST", "/categories", json={"name": "Gửi xe"}).json()["category"]
    path = f"/categories/{created['id']}"
    renamed = minh.api("PATCH", path, json={"name": "Phí gửi xe"}).json()["category"]
    assert renamed["name"] == "Phí gửi xe"

    def names(query: str = "") -> set[str]:
        listed = minh.api("GET", f"/categories{query}").json()["categories"]
        return {category["name"] for category in listed}

    assert "Phí gửi xe" in names()
    assert minh.api("DELETE", path).json()["category"]["is_archived"]
    assert "Phí gửi xe" not in names()
    assert "Phí gửi xe" in names("?include_archived=true")


@scenario("UC12-S02", "error", baseline="UC12-TC02, UC12-TC03, UC12-TC08, UC12-TC09")
def test_refused_categories(system):
    """A duplicate, a too short name, a default category and a normal member are refused."""

    room = system.room()
    minh = room["Minh"]
    minh.api("POST", "/categories", json={"name": "Gửi xe"})
    assert minh.api("POST", "/categories", json={"name": "GỬI XE"}).status_code == 409
    assert minh.api("POST", "/categories", json={"name": "x"}).status_code == 422
    categories = minh.api("GET", "/categories").json()["categories"]
    default = next(c for c in categories if c["is_default"])
    path = f"/categories/{default['id']}"
    assert minh.api("PATCH", path, json={"name": "Tên mới"}).status_code == 422
    assert minh.api("DELETE", path).status_code == 422
    assert room["Lan"].api("POST", "/categories", json={"name": "Thú cưng"}).status_code == 403


@scenario("UC13-S01", "normal", baseline="UC13-TC01, UC13-TC08, UC13-TC10")
def test_first_window_vote(system):
    """Everyone votes on the first window; the vote closes early and expenses then use it."""

    room = system.room(window=None)
    minh, lan, huy, an = room.members.values()
    assert "Chưa thiết lập" in lan.ask("/window").text
    open_vote(room)
    three = propose(lan, 3).json()["proposal"]
    five = propose(huy, 5).json()["proposal"]
    assert propose(an, 3).json()["already_exists"]
    ballot = f"/window-vote/ballots/{five['id']}"
    minh.api("POST", ballot)
    minh.api("DELETE", ballot)
    minh.api("POST", f"/window-vote/ballots/{three['id']}")
    assert "Đang có cuộc bình chọn" in lan.ask("/window").text
    assert "3/4" in lan.ask("/window").text
    assert room.row["review_timeout_minutes"] is None

    closed = an.api("POST", f"/window-vote/ballots/{three['id']}").json()["vote"]
    assert (closed["status"], closed["adopted_window_minutes"]) == ("ADOPTED", 3 * DAY)
    assert "3 ngày" in lan.ask("/window").text
    assert huy.log("Mua rau 90k cho Lan và tôi").row["review_window_minutes"] == 3 * DAY


@scenario("UC13-S02", "error", baseline="UC13-TC04, UC13-TC05, UC13-TC06, UC13-TC07")
def test_refused_votes(system):
    """Only the Room Rep opens one vote at a time, and proposals stay within 1 to 30 days."""

    room = system.room(window=None)
    period = {"voting_period_hours": 24}
    assert room["Lan"].api("POST", "/window-vote/open", json=period).status_code == 403
    odd = room["Minh"].api("POST", "/window-vote/open", json={"voting_period_hours": 5})
    assert odd.status_code == 422
    assert propose(room["Lan"], 3).status_code == 404
    open_vote(room)
    assert room["Minh"].api("POST", "/window-vote/open", json=period).status_code == 409
    for days, status in ((0.5, 422), (31, 422), (1, 200), (30, 200)):
        assert propose(room["Lan"], days).status_code == status, days
    adopted = system.room()
    assert adopted["Minh"].api("POST", "/window-vote/open", json=period).status_code == 409


@scenario("UC13-S03", "boundary", baseline="UC13-TC12")
def test_vote_ends_with_tie(system):
    """Non-voters are reminded two hours before the end; a three-way tie adopts the median."""

    room = system.room(window=None)
    vote = open_vote(room)
    for name, days in (("Lan", 2), ("Huy", 9), ("An", 4)):
        propose(room[name], days)

    def ends_in(minutes: int) -> None:
        system.db.value(
            "UPDATE window_votes SET ends_at = now() + make_interval(mins => $2) WHERE id = $1",
            vote["id"], minutes,
        )  # fmt: skip

    ends_in(119)
    reminder = room.wait_message("Nhắc bình chọn thời gian tự xác nhận")
    assert reminder.mentions(room["Minh"].id) and not reminder.mentions(room["Lan"].id)
    ends_in(-1)
    room.wait_message("Kết quả bình chọn", "4 ngày")
    assert room.row["review_timeout_minutes"] == 4 * DAY


@scenario("UC13-S04", "alternative", baseline="UC13-TC14")
def test_vote_without_ballots(system):
    """A vote nobody took part in fails and leaves the room without a window."""

    room = system.room(window=None)
    vote = open_vote(room)
    system.db.value("UPDATE window_votes SET ends_at = now() WHERE id = $1", vote["id"])
    room.wait_message("Kết quả bình chọn", "chưa đạt đồng thuận")
    assert room.row["review_timeout_minutes"] is None


@scenario("UC13-S05", "boundary", baseline="UC13-TC13")
@known_defect("SYS-DEF-05", "The scheduler adopts the larger of two tied windows, not the mean")
def test_even_tie(system):
    """2 and 6 days tie when the time runs out, so the room gets their mean of 4 days (BR10)."""

    room = system.room(window=None)
    vote = open_vote(room)
    propose(room["Lan"], 2)
    propose(room["Huy"], 6)
    system.db.value("UPDATE window_votes SET ends_at = now() WHERE id = $1", vote["id"])
    room.wait_message("Kết quả bình chọn")
    with specified():
        assert room.row["review_timeout_minutes"] == 4 * DAY


@scenario("UC15-S01", "normal", baseline="UC15-TC01, UC15-TC03, UC15-TC05, UC13-TC03")
def test_change_request_opens_vote(system):
    """Three of four members support a change, which opens a vote; a cooldown follows it."""

    room = system.room()
    lan = room["Lan"]
    path = "/window-change-request"
    request = lan.api("POST", path, json={"reason": "Cần thêm thời gian"}).json()["request"]
    assert (request["agreement_count"], request["required_count"]) == (1, 3)
    assert room["Huy"].api("POST", path).status_code == 409
    assert "Đang có đề xuất đổi thời gian" in lan.ask("/window").text
    assert room["Huy"].api("POST", f"{path}/{request['id']}/agree").json()["opened_vote"] is None
    approved = room["An"].api("POST", f"{path}/{request['id']}/agree").json()
    assert approved["request"]["status"] == "APPROVED" and approved["opened_vote"]
    assert room.row["review_timeout_minutes"] == 2 * DAY

    proposal = propose(lan, 7).json()["proposal"]
    for name in ("Minh", "Huy", "An"):
        room[name].api("POST", f"/window-vote/ballots/{proposal['id']}")
    assert room.row["review_timeout_minutes"] == 7 * DAY
    assert lan.api("POST", path).status_code == 409
    assert overview(lan)["cooldown_until"]
    assert "Thời gian chờ đề xuất mới" in lan.ask("/window").text


@scenario("UC15-S02", "alternative", baseline="UC15-TC02, UC15-TC06")
def test_change_request_expires(system):
    """A request without a majority expires; a room without a window accepts none."""

    room = system.room()
    request = room["Lan"].api("POST", "/window-change-request").json()["request"]
    system.db.value(
        "UPDATE window_change_requests SET ends_at = now() WHERE id = $1", request["id"]
    )
    room.wait_message("Đề xuất đổi thời gian xác nhận đã hết hạn")
    assert room.row["review_timeout_minutes"] == 2 * DAY
    without = system.room(window=None)
    assert without["Lan"].api("POST", "/window-change-request").status_code == 409


@scenario("BR12-S01", "normal")
def test_transfer_and_leave(system):
    """Minh hands the Room Rep role to Lan and leaves; a member with a debt cannot."""

    room = system.room()
    minh, lan = room["Minh"], room["Lan"]
    [listed] = minh.api("GET", "/rooms").json()["rooms"]
    assert (listed["name"], listed["role"]) == ("Phòng 203", "ROOM_REP")
    body = {"new_rep_member_id": lan.member_id}
    assert lan.api("POST", "/room/transfer-rep", json=body).status_code == 403
    assert minh.api("POST", "/room/transfer-rep", json=body).status_code == 200
    assert overview(lan)["viewer_role"] == "ROOM_REP"
    assert minh.api("POST", "/room/leave").json()["result"]["status"] == "LEFT"
    assert minh.api("GET", "/rooms").json()["rooms"] == []

    indebted = system.room()
    confirmed_debts(indebted)
    refused = indebted["An"].api("POST", "/room/leave")
    assert refused.status_code == 422
    assert "số dư chưa về 0 (-100,000đ)" in refused.json()["detail"]["message"]


@scenario("BR12-S02", "alternative", baseline="UC13-TC11")
def test_member_leaves_group(system):
    """Members leave the Telegram group: with a debt they stay listed, the role passes on, and a
    vote they had not joined can close."""

    room = system.room()
    confirmed_debts(room)
    leave_group(room["An"])
    room.wait_message("An đã rời nhóm nhưng vẫn còn công nợ", "Chờ tất toán")
    assert room["Huy"].api("GET", "/balance").json()["transfers"]
    assert "An: " not in room["Huy"].ask("/new Mua rau 90k cho cả phòng").text

    voting = system.room(window=None)
    open_vote(voting)
    propose(voting["Lan"], 3)
    propose(voting["Huy"], 3)
    voting["Huy"].api("GET", "/rooms/current")
    leave_group(voting["Minh"])
    voting.wait_message("Minh đã rời phòng trọ", "Quyền Trưởng phòng đã được tự động chuyển")
    leave_group(voting["An"])
    voting.wait_message("An đã rời phòng trọ")
    assert overview(voting["Lan"])["active_vote"]["voted_member_count"] == 1


@scenario("BR12-S03", "normal")
def test_new_member_and_commands(system):
    """A newcomer is greeted and registered; /start, /help and /app answer in both chats."""

    room = system.room()
    newcomer = Member(room, "Phúc")
    room.members["Phúc"] = newcomer
    for _ in range(2):  # Telegram reports a join twice in groups; the bot greets once
        newcomer._message("[tham gia nhóm]", False, {"new_chat_members": [newcomer.user]})
    room.wait_message("Xin chào Phúc vừa tham gia phòng")
    assert room["Minh"].ask("/help").text
    assert len(room.messages("Xin chào Phúc")) == 1
    assert newcomer.api("GET", "/balance").status_code == 200
    assert newcomer.ask("/start").buttons
    assert newcomer.ask("/app").buttons
    for command in ("/start", "/app", "/window", "/debts"):
        newcomer.start_private_chat()
        before = len(newcomer.private_messages())
        newcomer.say(command, private=True)
        system.until(lambda n=before: len(newcomer.private_messages()) > n, f"a reply to {command}")

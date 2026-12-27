"""UC14 Operator console API: deferred (row D3), but shipped and running in the backend.

See ``test_deferred_room_settings.py`` for why deferred code has scenarios.
"""

from __future__ import annotations

import csv
import io
import secrets
import uuid

import httpx
import pytest

from app.core.operator_auth import generate_totp_code, generate_totp_secret, hash_password
from tests.system.features import scenario
from tests.system.harness import System, confirmed_debts


class Operator:
    """An operator account, inserted directly because the release has no sign-up."""

    def __init__(self, system: System) -> None:
        self._system = system
        self.name = f"op-{secrets.token_hex(4)}"
        self.password = secrets.token_urlsafe(12)
        self.secret = generate_totp_secret()
        self.id = uuid.uuid4()
        system.db.value(
            "INSERT INTO operator_accounts (id, username, password_hash, totp_secret, is_active) "
            "VALUES ($1, $2, $3, $4, true)",
            self.id, self.name, hash_password(self.password), self.secret,
        )  # fmt: skip
        self.headers: dict[str, str] = {}

    def login(self, **changes: str) -> httpx.Response:
        body = {
            "username": self.name,
            "password": self.password,
            "totp_code": generate_totp_code(self.secret),
        }
        response = self._system.http.post("/api/operator/login", json=body | changes)
        if response.is_success:
            self.headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
        return response

    def call(self, method: str, path: str, **request: object) -> httpx.Response:
        url = f"/api/operator{path}"
        return self._system.http.request(method, url, headers=self.headers, **request)

    def audit(self) -> list[str]:
        rows = self._system.db.rows(
            "SELECT action FROM operator_audit_logs WHERE operator_id = $1 ORDER BY created_at",
            self.id,
        )
        return [row["action"] for row in rows]


@pytest.fixture
def operator(system) -> Operator:
    return Operator(system)


@scenario("UC14-S01", "normal", baseline="UC14-TC01, UC14-TC06, UC14-TC08")
def test_usage_report(system, operator):
    """The report counts this room's activity, names nobody, and each view is logged."""

    assert operator.login().status_code == 200
    before = operator.call("GET", "/stats").json()
    room = system.room()
    confirmed_debts(room)
    for grouping in ("day", "week", "month"):
        response = operator.call("GET", f"/stats?grouping={grouping}&compare=true")
        report = response.json()
        assert report["period"]["days"] == 30 and report["series"]
        assert report["kpis"]["total_expenses"] == before["kpis"]["total_expenses"] + 2
        assert report["kpis"]["new_rooms"] == before["kpis"]["new_rooms"] + 1
        manual = before["expense_confirmations"]["manual"] + 2
        assert report["expense_confirmations"]["manual"] == manual
        assert report["compare"]["previous_period"]["days"] == 30
        assert not any(str(m.id) in response.text for m in room.members.values())
        assert room.title not in response.text and str(room.chat_id) not in response.text
    assert operator.audit() == ["LOGIN"] + ["VIEW_STATS"] * 4


@scenario("UC14-S02", "error", baseline="UC14-TC02")
def test_refused_sign_in(system, operator):
    """Wrong details and a reused code are refused alike, and five failures lock the account."""

    for headers in ({}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer a.b.c"}):
        assert system.http.get("/api/operator/stats", headers=headers).status_code == 401
    code = generate_totp_code(operator.secret)
    assert operator.login(totp_code=code).status_code == 200
    failures = [
        operator.login(totp_code=code),
        operator.login(password="wrong"),
        operator.login(totp_code="abcdef"),
        operator.login(password="wrong"),
        operator.login(password="wrong"),
    ]
    assert {r.status_code for r in failures} == {401}
    assert len({r.text for r in failures}) == 1
    assert operator.login().status_code == 401
    assert Operator(system).login(username="nobody").status_code == 401
    system.db.value("UPDATE operator_accounts SET is_active = false WHERE id = $1", operator.id)
    assert operator.call("GET", "/stats").status_code == 401


@scenario("UC14-S03", "alternative", baseline="UC14-TC04, UC14-TC05, UC14-TC07")
def test_export_and_periods(operator):
    """The CSV holds the totals of the report; an empty period says so; a reversed one fails."""

    operator.login()
    response = operator.call("GET", "/stats/export.csv?grouping=week")
    assert response.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(response.text)))
    report = operator.call("GET", "/stats?grouping=week").json()
    exported = {r["metric"]: r["value"] for r in rows if r["section"] == "summary"}
    assert exported["total_rooms"] == str(report["kpis"]["total_rooms"])
    quiet = operator.call("GET", "/stats?start_date=2020-01-01&end_date=2020-01-31").json()
    assert quiet["no_activity"] and quiet["kpis"]["total_expenses"] == 0
    for period in ("start_date=2026-02-01&end_date=2026-01-01", "start_date=2000-01-01"):
        assert operator.call("GET", f"/stats?{period}").status_code == 422
    assert "EXPORT_CSV" in operator.audit()


@scenario("UC14-S04", "normal")
def test_change_plan(system, operator):
    """The operator moves a room to Pro and back; its scan allowance follows the plan."""

    room = system.room()
    operator.login()
    path = f"/rooms/{room.row['id']}/plan"
    assert operator.call("PATCH", path, json={"plan_type": "PRO"}).json()["plan_type"] == "PRO"
    assert room.row["plan_type"] == "PRO"
    operator.call("PATCH", path, json={"plan_type": "FREE"})
    assert (room.row["plan_type"], room.row["scans_remaining"]) == ("FREE", 10)
    assert operator.call("PATCH", path, json={"plan_type": "GOLD"}).status_code == 422
    unknown = f"/rooms/{uuid.uuid4()}/plan"
    assert operator.call("PATCH", unknown, json={"plan_type": "PRO"}).status_code == 404

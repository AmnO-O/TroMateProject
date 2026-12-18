from __future__ import annotations

import base64
import csv
import io
import uuid
from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api import operator as operator_api
from app.core.operator_auth import (
    OperatorTokenError,
    build_totp_uri,
    create_operator_token,
    generate_totp_code,
    generate_totp_secret,
    hash_password,
    verify_operator_token,
    verify_password,
    verify_totp_code,
)
from app.db.enums import PlanType
from app.db.models import OperatorAccount
from app.services.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.services.operator_service import FREE_SCANS_QUOTA, PRO_SCANS_QUOTA, OperatorService
from scripts import create_operator as create_operator_script

JWT_SECRET = "test-operator-jwt-secret-at-least-32-chars"


class FakeUsageRepository:
    """In-memory stand-in for ``UsageRepository`` for unit and router tests."""

    def __init__(self, state: dict[str, Any]) -> None:
        self._state = state

    async def get_operator_by_username(self, username: str) -> OperatorAccount | None:
        for acc in self._state["operators"].values():
            if acc.username == username:
                return acc
        return None

    async def get_operator_by_id(self, op_id: uuid.UUID) -> OperatorAccount | None:
        return self._state["operators"].get(op_id)

    async def add_operator(self, account: OperatorAccount) -> OperatorAccount:
        if account.id is None:
            account.id = uuid.uuid4()
        self._state["operators"][account.id] = account
        return account

    async def add_audit_log(
        self,
        operator_id: uuid.UUID,
        action: str,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        entry = {
            "id": uuid.uuid4(),
            "operator_id": operator_id,
            "action": action,
            "details": details or {},
        }
        self._state["audit_logs"].append(entry)
        return entry

    async def set_room_plan(
        self,
        room_id: uuid.UUID,
        plan_type: PlanType,
        *,
        scans_remaining: int,
        reset_at: datetime,
    ) -> dict[str, Any] | None:
        room = self._state["rooms"].get(room_id)
        if room is None:
            return None
        room["plan_type"] = plan_type
        room["scans_remaining"] = scans_remaining
        room["scans_reset_at"] = reset_at
        return {
            "room_id": room_id,
            "plan_type": plan_type,
            "scans_remaining": scans_remaining,
            "updated_at": reset_at,
        }

    def _window_stats(self, start_dt: datetime, end_dt: datetime) -> dict[str, Any]:
        for window in self._state["period_windows"]:
            if window["start_dt"] == start_dt and window["end_dt"] == end_dt:
                return window
        return {}

    async def count_distinct_active_users(self, start_dt: datetime, end_dt: datetime) -> int:
        # Check exact trailing windows first (DAU/WAU/MAU) or period window
        days = round((end_dt - start_dt).total_seconds() / 86400)
        win = self._window_stats(start_dt, end_dt)
        if "active_users" in win:
            return win["active_users"]
        if self._state.get("zero_mode"):
            return 0
        if days == 1:
            return self._state["kpis"].get("dau", 0)
        if days == 7:
            return self._state["kpis"].get("wau", 0)
        if days == 30:
            return self._state["kpis"].get("mau", 0)
        return self._state["kpis"].get("period_active_users", 0)

    async def count_new_rooms(self, start_dt: datetime, end_dt: datetime) -> int:
        win = self._window_stats(start_dt, end_dt)
        if "new_rooms" in win:
            return win["new_rooms"]
        return 0 if self._state.get("zero_mode") else self._state["kpis"].get("new_rooms", 0)

    async def count_active_rooms(self, start_dt: datetime, end_dt: datetime) -> int:
        win = self._window_stats(start_dt, end_dt)
        if "active_rooms" in win:
            return win["active_rooms"]
        return 0 if self._state.get("zero_mode") else self._state["kpis"].get("active_rooms", 0)

    async def count_rooms_by_plan(self) -> dict[str, int]:
        free_cnt = sum(1 for r in self._state["rooms"].values() if r["plan_type"] == PlanType.FREE)
        pro_cnt = sum(1 for r in self._state["rooms"].values() if r["plan_type"] == PlanType.PRO)
        return {"FREE": free_cnt, "PRO": pro_cnt}

    async def get_peak_hours_heatmap(self, start_dt: datetime, end_dt: datetime) -> list[list[int]]:
        matrix = [[0 for _ in range(24)] for _ in range(7)]
        if not self._state.get("zero_mode"):
            matrix[0][14] = 5
            matrix[4][20] = 9
        return matrix

    async def get_peak_months(self, end_dt: datetime, *, months: int = 12) -> list[dict[str, Any]]:
        return [
            {"month": f"2026-{m:02d}", "count": 0 if self._state.get("zero_mode") else m}
            for m in range(1, months + 1)
        ]

    async def get_expense_source_breakdown(
        self, start_dt: datetime, end_dt: datetime
    ) -> dict[str, int]:
        win = self._window_stats(start_dt, end_dt)
        if "sources" in win:
            return dict(win["sources"])
        if self._state.get("zero_mode"):
            return {"TEXT": 0, "PHOTO": 0, "METER": 0}
        return dict(self._state["sources"])

    async def get_expense_confirmation_breakdown(
        self, start_dt: datetime, end_dt: datetime
    ) -> dict[str, int]:
        win = self._window_stats(start_dt, end_dt)
        if "confirmations" in win:
            return dict(win["confirmations"])
        if self._state.get("zero_mode"):
            return {"manual": 0, "auto": 0}
        return dict(self._state["confirmations"])

    async def count_image_scans_used(self, start_dt: datetime, end_dt: datetime) -> int:
        win = self._window_stats(start_dt, end_dt)
        if "image_scans" in win:
            return win["image_scans"]
        return 0 if self._state.get("zero_mode") else self._state["kpis"].get("image_scans_used", 0)

    async def get_activity_series(
        self, start_dt: datetime, end_dt: datetime, grouping: str = "day"
    ) -> list[dict[str, Any]]:
        if self._state.get("zero_mode"):
            return [
                {
                    "period": start_dt.date().isoformat(),
                    "active_users": 0,
                    "new_rooms": 0,
                    "expenses_count": 0,
                    "image_scans": 0,
                }
            ]
        return [
            {
                "period": start_dt.date().isoformat(),
                "active_users": 4,
                "new_rooms": 2,
                "expenses_count": 6,
                "image_scans": 3,
            }
        ]


class FakeUoW:
    def __init__(self, state: dict[str, Any]) -> None:
        self.usage = FakeUsageRepository(state)
        self.committed = False

    async def __aenter__(self) -> FakeUoW:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True


def _make_state(*, zero_mode: bool = False) -> dict[str, Any]:
    return {
        "operators": {},
        "audit_logs": [],
        "rooms": {
            uuid.UUID("11111111-1111-1111-1111-111111111111"): {
                "plan_type": PlanType.FREE,
                "scans_remaining": 4,
                "scans_reset_at": None,
                # PII fields that MUST never appear in operator responses
                "name": "Phòng 203 Secret Name",
                "member_names": ["Minh Secret", "Lan Secret"],
            }
        },
        "zero_mode": zero_mode,
        "kpis": {
            "dau": 5,
            "wau": 12,
            "mau": 25,
            "period_active_users": 15,
            "new_rooms": 3,
            "active_rooms": 7,
            "image_scans_used": 9,
        },
        "sources": {"TEXT": 10, "PHOTO": 6, "METER": 3},
        "confirmations": {"manual": 14, "auto": 5},
        "period_windows": [],
    }


# ---------------------------------------------------------------------------
# Password hashing & verification
# ---------------------------------------------------------------------------


def test_password_hash_and_verify() -> None:
    h1 = hash_password("S3cur3-Op-Pass!")
    h2 = hash_password("S3cur3-Op-Pass!")
    assert h1.startswith("scrypt$")
    assert h1 != h2  # unique random 16-byte salt
    assert verify_password("S3cur3-Op-Pass!", h1) is True
    assert verify_password("S3cur3-Op-Pass!", h2) is True
    assert verify_password("wrong-password", h1) is False
    assert verify_password("", h1) is False
    assert verify_password("S3cur3-Op-Pass!", "invalid-hash") is False
    assert verify_password("S3cur3-Op-Pass!", "pbkdf2$1$2$3$aa$bb") is False
    with pytest.raises(ValueError):
        hash_password("")


# ---------------------------------------------------------------------------
# TOTP (RFC 6238)
# ---------------------------------------------------------------------------


def test_totp_rfc6238_test_vectors_and_drift() -> None:
    # RFC 6238 Appendix B SHA1 secret = b"12345678901234567890"
    secret = base64.b32encode(b"12345678901234567890").decode("ascii")
    assert generate_totp_code(secret, for_time=59) == "287082"
    assert generate_totp_code(secret, for_time=1111111109) == "081804"
    assert generate_totp_code(secret, for_time=1234567890) == "005924"

    # Drift window=1 accepts +/- 30s, rejects +/- 60s
    t0 = 1_700_000_010
    code_prev = generate_totp_code(secret, for_time=t0 - 30)
    code_curr = generate_totp_code(secret, for_time=t0)
    code_next = generate_totp_code(secret, for_time=t0 + 30)
    code_far_old = generate_totp_code(secret, for_time=t0 - 60)
    code_far_new = generate_totp_code(secret, for_time=t0 + 60)

    assert verify_totp_code(secret, code_curr, window=1, for_time=t0) is True
    assert verify_totp_code(secret, code_prev, window=1, for_time=t0) is True
    assert verify_totp_code(secret, code_next, window=1, for_time=t0) is True
    assert verify_totp_code(secret, code_far_old, window=1, for_time=t0) is False
    assert verify_totp_code(secret, code_far_new, window=1, for_time=t0) is False
    assert verify_totp_code(secret, "abcdef", window=1, for_time=t0) is False
    assert verify_totp_code(secret, "12345", window=1, for_time=t0) is False


def test_totp_secret_and_uri() -> None:
    secret = generate_totp_secret()
    assert len(secret) == 32
    assert len(base64.b32decode(secret)) == 20
    uri = build_totp_uri("admin", secret)
    assert uri.startswith("otpauth://totp/TroMate%20Operator:admin?")
    assert f"secret={secret}" in uri
    assert "algorithm=SHA1" in uri
    assert "digits=6" in uri
    assert "period=30" in uri


# ---------------------------------------------------------------------------
# Operator bearer tokens
# ---------------------------------------------------------------------------


def test_operator_token_create_verify_tamper_and_expiry() -> None:
    op_id = str(uuid.uuid4())
    token = create_operator_token(op_id, "admin", JWT_SECRET, ttl_minutes=60, now=1_000_000)
    payload = verify_operator_token(token, JWT_SECRET, now=1_000_100)
    assert payload.operator_id == op_id
    assert payload.username == "admin"
    assert payload.iat == 1_000_000
    assert payload.exp == 1_003_600

    # Tampered signature / wrong secret
    with pytest.raises(OperatorTokenError) as exc_sig:
        verify_operator_token(token, "wrong-secret", now=1_000_100)
    assert exc_sig.value.code == "INVALID_SIGNATURE"

    header, body, sig = token.split(".")
    tampered = f"{header}.{body}x.{sig}"
    with pytest.raises(OperatorTokenError):
        verify_operator_token(tampered, JWT_SECRET, now=1_000_100)

    # Expired token
    with pytest.raises(OperatorTokenError) as exc_exp:
        verify_operator_token(token, JWT_SECRET, now=1_003_600)
    assert exc_exp.value.code == "TOKEN_EXPIRED"


# ---------------------------------------------------------------------------
# OperatorService tests
# ---------------------------------------------------------------------------


async def test_service_create_and_login_af01() -> None:
    state = _make_state()
    service = OperatorService(uow_factory=lambda: FakeUoW(state), jwt_secret=JWT_SECRET)

    op_id, totp_secret, uri = await service.create_operator("ops_admin", "StrongPass!99")
    assert op_id in state["operators"]
    assert uri.startswith("otpauth://totp/")

    with pytest.raises(ConflictError):
        await service.create_operator("ops_admin", "AnotherPass!99")

    # Valid login
    code = generate_totp_code(totp_secret)
    login_res = await service.login("ops_admin", "StrongPass!99", code)
    assert login_res.token_type == "bearer"
    assert login_res.operator_id == op_id
    assert state["operators"][op_id].last_login_at is not None
    assert state["audit_logs"][-1]["action"] == "LOGIN"

    # UC14-AF01: wrong username, wrong password, wrong TOTP -> identical 401 error
    failures = [
        ("unknown_user", "StrongPass!99", code),
        ("ops_admin", "WrongPass!", code),
        ("ops_admin", "StrongPass!99", "000000" if code != "000000" else "999999"),
    ]
    messages: set[str] = set()
    for user, pw, totp in failures:
        with pytest.raises(PermissionDeniedError) as exc_info:
            await service.login(user, pw, totp)
        assert exc_info.value.http_status == 401
        messages.add(exc_info.value.message)
    assert len(messages) == 1

    # Deactivated operator
    state["operators"][op_id].is_active = False
    with pytest.raises(PermissionDeniedError) as exc_inactive:
        await service.login("ops_admin", "StrongPass!99", code)
    assert exc_inactive.value.http_status == 401
    assert exc_inactive.value.message in messages


async def test_service_stats_af02_af03_af04_af05_and_br09() -> None:
    state = _make_state()
    service = OperatorService(uow_factory=lambda: FakeUoW(state), jwt_secret=JWT_SECRET)
    op_id, _, _ = await service.create_operator("ops", "StrongPass!99")

    # UC14-AF02: invalid date range
    with pytest.raises(ValidationError) as exc_range:
        await service.get_usage_stats(op_id, date(2026, 12, 10), date(2026, 12, 1))
    assert exc_range.value.http_status == 422

    # UC14-AF04: period comparison
    curr_start, curr_end = date(2026, 12, 8), date(2026, 12, 14)
    prev_start, prev_end = date(2026, 12, 1), date(2026, 12, 7)
    state["period_windows"] = [
        {
            "start_dt": datetime(2026, 12, 8, tzinfo=UTC),
            "end_dt": datetime(2026, 12, 15, tzinfo=UTC),
            "active_users": 20,
            "new_rooms": 4,
            "active_rooms": 10,
            "sources": {"TEXT": 12, "PHOTO": 6, "METER": 2},
            "confirmations": {"manual": 15, "auto": 5},
            "image_scans": 8,
        },
        {
            "start_dt": datetime(2026, 12, 1, tzinfo=UTC),
            "end_dt": datetime(2026, 12, 8, tzinfo=UTC),
            "active_users": 10,
            "new_rooms": 2,
            "active_rooms": 5,
            "sources": {"TEXT": 5, "PHOTO": 3, "METER": 2},
            "confirmations": {"manual": 8, "auto": 2},
            "image_scans": 4,
        },
    ]

    stats = await service.get_usage_stats(
        op_id, curr_start, curr_end, grouping="day", compare=True
    )
    assert stats["no_activity"] is False
    assert stats["kpis"]["period_active_users"] == 20
    assert stats["kpis"]["free_rooms"] == 1
    assert stats["kpis"]["pro_rooms"] == 0
    assert len(stats["peak_hours_heatmap"]) == 7
    assert all(len(row) == 24 for row in stats["peak_hours_heatmap"])
    assert len(stats["peak_months"]) == 12
    assert stats["compare"] is not None
    assert stats["compare"]["previous_period"]["start_date"] == prev_start.isoformat()
    assert stats["compare"]["previous_period"]["end_date"] == prev_end.isoformat()
    assert stats["compare"]["deltas"]["period_active_users"]["delta"] == 10
    assert stats["compare"]["deltas"]["period_active_users"]["pct_change"] == 100.0
    assert state["audit_logs"][-1]["action"] == "VIEW_STATS"

    # BR09 zero PII check
    serialized = str(stats)
    assert "Secret" not in serialized
    assert "Phòng 203" not in serialized

    # UC14-AF05: CSV export + audit log
    csv_text = await service.export_stats_csv(op_id, curr_start, curr_end, grouping="day")
    rows = list(csv.reader(io.StringIO(csv_text)))
    assert rows[0] == ["section", "period", "metric", "value"]
    assert any(r[0] == "summary" and r[2] == "period_active_users" and r[3] == "20" for r in rows)
    assert any(r[0] == "expenses_by_source_type" and r[2] == "PHOTO" and r[3] == "6" for r in rows)
    assert "Secret" not in csv_text
    assert state["audit_logs"][-1]["action"] == "EXPORT_CSV"

    # UC14-AF03: zero-activity period
    zero_state = _make_state(zero_mode=True)
    zero_service = OperatorService(uow_factory=lambda: FakeUoW(zero_state), jwt_secret=JWT_SECRET)
    z_id, _, _ = await zero_service.create_operator("ops2", "StrongPass!99")
    zero_stats = await zero_service.get_usage_stats(
        z_id, date(2025, 1, 1), date(2025, 1, 7), grouping="day", compare=False
    )
    assert zero_stats["no_activity"] is True
    assert zero_stats["kpis"]["dau"] == 0
    assert zero_stats["kpis"]["total_expenses"] == 0
    assert zero_stats["kpis"]["image_scans_used"] == 0


async def test_service_set_room_plan() -> None:
    state = _make_state()
    service = OperatorService(uow_factory=lambda: FakeUoW(state), jwt_secret=JWT_SECRET)
    op_id, _, _ = await service.create_operator("ops", "StrongPass!99")
    room_id = uuid.UUID("11111111-1111-1111-1111-111111111111")

    res_pro = await service.set_room_plan(op_id, room_id, "PRO")
    assert res_pro.plan_type == PlanType.PRO
    assert res_pro.scans_remaining == PRO_SCANS_QUOTA
    assert state["audit_logs"][-1]["action"] == "SET_ROOM_PLAN"

    res_free = await service.set_room_plan(op_id, room_id, PlanType.FREE)
    assert res_free.plan_type == PlanType.FREE
    assert res_free.scans_remaining == FREE_SCANS_QUOTA

    with pytest.raises(NotFoundError):
        await service.set_room_plan(op_id, uuid.uuid4(), "PRO")

    with pytest.raises(ValidationError):
        await service.set_room_plan(op_id, room_id, "ENTERPRISE")


# ---------------------------------------------------------------------------
# FastAPI router tests
# ---------------------------------------------------------------------------


@pytest.fixture
def operator_app_state() -> dict[str, Any]:
    return _make_state()


@pytest.fixture
async def operator_client(operator_app_state: dict[str, Any]):
    app = FastAPI()
    app.state.operator_service = OperatorService(
        uow_factory=lambda: FakeUoW(operator_app_state),
        jwt_secret=JWT_SECRET,
        session_ttl_minutes=60,
    )
    app.include_router(operator_api.router, prefix="/api/operator")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client, app.state.operator_service, operator_app_state


async def test_operator_api_end_to_end(operator_client) -> None:
    client, service, state = operator_client
    op_id, totp_secret, _ = await service.create_operator("console_admin", "TopSecret!2026")
    room_id = "11111111-1111-1111-1111-111111111111"

    # Unauthenticated requests rejected with 401
    assert (await client.get("/api/operator/stats")).status_code == 401
    assert (await client.get("/api/operator/stats/export.csv")).status_code == 401
    assert (
        await client.patch(f"/api/operator/rooms/{room_id}/plan", json={"plan_type": "PRO"})
    ).status_code == 401

    # Invalid login -> 401
    bad_login = await client.post(
        "/api/operator/login",
        json={"username": "console_admin", "password": "wrong", "totp_code": "123456"},
    )
    assert bad_login.status_code == 401

    # Valid login -> 200 with Bearer token
    code = generate_totp_code(totp_secret)
    good_login = await client.post(
        "/api/operator/login",
        json={"username": "console_admin", "password": "TopSecret!2026", "totp_code": code},
    )
    assert good_login.status_code == 200
    token = good_login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Expired token -> 401
    expired_token = create_operator_token(
        str(op_id), "console_admin", JWT_SECRET, ttl_minutes=1, now=1_000_000
    )
    assert (
        await client.get(
            "/api/operator/stats",
            headers={"Authorization": f"Bearer {expired_token}"},
        )
    ).status_code == 401

    # Invalid date range -> 422
    bad_range = await client.get(
        "/api/operator/stats?start_date=2026-12-14&end_date=2026-12-01",
        headers=headers,
    )
    assert bad_range.status_code == 422

    # Valid stats with compare=true
    stats_resp = await client.get(
        "/api/operator/stats?start_date=2026-12-08&end_date=2026-12-14&grouping=day&compare=true",
        headers=headers,
    )
    assert stats_resp.status_code == 200
    body = stats_resp.json()
    assert body["ok"] is True
    assert body["compare"] is not None
    assert "Secret" not in stats_resp.text

    # CSV export
    csv_resp = await client.get(
        "/api/operator/stats/export.csv?start_date=2026-12-08&end_date=2026-12-14&grouping=day",
        headers=headers,
    )
    assert csv_resp.status_code == 200
    assert csv_resp.headers["content-type"].startswith("text/csv")
    assert "attachment;" in csv_resp.headers["content-disposition"]
    assert "section,period,metric,value" in csv_resp.text
    assert "Secret" not in csv_resp.text

    # Toggle room plan to PRO and back to FREE
    plan_resp = await client.patch(
        f"/api/operator/rooms/{room_id}/plan",
        json={"plan_type": "PRO"},
        headers=headers,
    )
    assert plan_resp.status_code == 200
    plan_json = plan_resp.json()
    assert plan_json["room_id"] == room_id
    assert plan_json["plan_type"] == "PRO"
    assert plan_json["scans_remaining"] == PRO_SCANS_QUOTA
    assert "Secret" not in plan_resp.text

    # Unknown room -> 404
    missing_resp = await client.patch(
        f"/api/operator/rooms/{uuid.uuid4()}/plan",
        json={"plan_type": "FREE"},
        headers=headers,
    )
    assert missing_resp.status_code == 404

    # Audit trail recorded all actions
    actions = [entry["action"] for entry in state["audit_logs"]]
    assert actions == ["LOGIN_FAILED", "LOGIN", "VIEW_STATS", "EXPORT_CSV", "SET_ROOM_PLAN"]


# ---------------------------------------------------------------------------
# CLI script smoke test
# ---------------------------------------------------------------------------


def test_create_operator_cli(capsys) -> None:
    fake_id = uuid.uuid4()
    with (
        patch.object(
            OperatorService,
            "create_operator",
            new=AsyncMock(return_value=(fake_id, "JBSWY3DPEHPK3PXP", "otpauth://totp/demo")),
        ),
        patch.object(create_operator_script, "dispose_engine", new=AsyncMock()),
    ):
        exit_code = create_operator_script.main(["--username", "cli_op", "--password", "CliPass!1"])
    assert exit_code == 0
    out = capsys.readouterr().out
    assert str(fake_id) in out
    assert "JBSWY3DPEHPK3PXP" in out
    assert "otpauth://totp/demo" in out

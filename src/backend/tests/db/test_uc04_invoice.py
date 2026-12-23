import asyncio
import json
from unittest.mock import AsyncMock, Mock
from uuid import UUID

import pytest

from app.db.enums import MemberStatus, UtilityType
from app.repositories.utility_repository import UtilityRepository
from app.services.bill_and_draft_service import (
    BillAndDraftService,
    BillExpenseItemInput,
    DuplicateUtilityBillError,
)
from app.services.expense_service import ExpenseService
from tests.db.helpers import CHAT_ID, make_room
from tests.helpers import base_fields, sign_fields

URL = "/api/miniapp/invoice"


def headers(user=1, token=None):
    fields = base_fields(
        user=json.dumps({"id": user, "first_name": "A"}), start_param=f"room_{CHAT_ID}"
    )
    result = {"X-Telegram-Init-Data": sign_fields(fields)}
    if token:
        result["X-Invoice-Review"] = token
    return result


async def test_review_share_and_ledger(client, fake_engine, uow_factory):
    room = await make_room(uow_factory)
    service = fake_engine.expense_service = ExpenseService(uow_factory=uow_factory)
    fake_engine.wake_delivery = Mock()
    assert (await client.post(URL, headers=headers(2))).status_code == 403
    options = await client.post(URL, headers=headers())
    assert len(options.json()["members"]) == 3
    rep, lan = str(room.rep.member_id), str(room.lan.member_id)
    data = dict(
        period="2026-10",
        rent=4000000,
        water=dict(previous=0, current=18),
        electricity=dict(amount=30000),
        surcharges={"Service": 200000},
        participants=[rep, lan],
        split_type="CUSTOM_RATIO",
        shares={rep: 6000, lan: 4000},
    )
    assert (await client.post(URL, headers=headers(), json=data)).status_code == 422
    data["water"]["unit_price"] = 15000
    preview = (await client.post(URL, headers=headers(), json=data)).json()
    assert preview["total"] == 4500000 and preview["category"] == "Rent"
    auth = headers(token=preview["token"])
    assert (await client.post(URL, headers=auth, json=dict(data, rent=1))).status_code == 409
    async with uow_factory() as uow:
        assert not await uow.expenses.list_by_room(room.room_id)
        assert not await UtilityRepository(uow._session).list_settings(room.room_id)
    results = await asyncio.gather(*(client.post(URL, headers=auth, json=data) for _ in range(2)))
    created, duplicate = sorted(results, key=lambda r: r.status_code)
    assert created.status_code == 200 and duplicate.status_code == 409
    fake_engine.wake_delivery.assert_called_once()
    eid = UUID(created.json()["expense_id"])
    assert str(eid) in duplicate.text
    async with uow_factory() as uow:
        expense = await uow.expenses.get(eid)
        assert expense.status == "PENDING" and expense.source_type == "PHOTO"
        assert expense.review_deadline is expense.review_window_minutes is None
        assert not await uow.ledger.list_by_expense(eid)
        assert {str(s.member_id): s.share_ratio for s in expense.splits} == {rep: 60, lan: 40}
        assert expense.invoice_details["water"]["amount"] == 270000
    deliver = AsyncMock(return_value=None)
    assert await service.deliver_next(deliver)
    job, _, card, chat, creator = deliver.await_args.args
    assert job.kind == "card" and chat == CHAT_ID and creator == 1
    assert {uid for uid, _ in card.mentions} == {1, 2}
    result = await service.review(
        expense_id=eid, telegram_chat_id=CHAT_ID, telegram_user_id=2, version=1, action="agree"
    )
    assert result.status == "CONFIRMED" and result.invoice_details["total"] == 4500000
    async with uow_factory() as uow:
        assert sorted(e.amount_delta for e in await uow.ledger.list_by_expense(eid)) == [
            -1800000,
            1800000,
        ]
    assert (await client.post(URL, headers=headers(), json=data)).status_code == 409
    data["period"] = "2026-11"
    del data["water"]["unit_price"]
    assert (await client.post(URL, headers=headers(), json=data)).json()["total"] == 4500000


async def test_cancel_releases_period(client, fake_engine, uow_factory):
    await make_room(uow_factory)
    service = fake_engine.expense_service = ExpenseService(uow_factory=uow_factory)
    fake_engine.wake_delivery = Mock()
    data = dict(period="2026-10", rent=4000000, surcharges={"Service": 200000})
    for attempt in range(2):
        preview = (await client.post(URL, headers=headers(), json=data)).json()
        assert [s["amount"] for s in preview["splits"]] == [1400000] * 3
        response = await client.post(URL, headers=headers(token=preview["token"]), json=data)
        assert response.status_code == 200
        if attempt == 0:
            cancelled = await service.review(
                expense_id=UUID(response.json()["expense_id"]),
                telegram_chat_id=CHAT_ID,
                telegram_user_id=1,
                version=1,
                action="cancel",
            )
            assert cancelled.status == "CANCELLED"


async def test_tc04_save_price_without_sharing(client, fake_engine, uow_factory):
    room = await make_room(uow_factory)
    fake_engine.expense_service = ExpenseService(uow_factory=uow_factory)
    url = URL + "/tariff"
    price = dict(utility="water", price=15000)
    assert (await client.put(url, headers=headers(2), json=price)).status_code == 403
    assert (await client.put(url, headers=headers(), json=price)).status_code == 200
    data = dict(period="2026-11", rent=0, water=dict(previous=10, current=28))
    preview = await client.post(URL, headers=headers(), json=data)
    assert preview.json()["total"] == 270000
    async with uow_factory() as uow:
        assert not await uow.expenses.list_by_room(room.room_id)


@pytest.mark.parametrize("status", [MemberStatus.LEFT, MemberStatus.LEFT_PENDING_SETTLEMENT])
async def test_departed_member_and_rep(client, fake_engine, uow_factory, status):
    room = await make_room(uow_factory)
    fake_engine.expense_service = ExpenseService(uow_factory=uow_factory)
    data = dict(period="2026-10", rent=300)
    preview = (await client.post(URL, headers=headers(), json=data)).json()
    async with uow_factory() as uow:
        (await uow.rooms.get_member(room.lan.member_id)).status = status
        await uow.commit()
    assert (
        await client.post(URL, headers=headers(token=preview["token"]), json=data)
    ).status_code == 409
    options = (await client.post(URL, headers=headers())).json()
    assert str(room.lan.member_id) not in options["members"]
    data["participants"] = [str(room.lan.member_id)]
    assert (await client.post(URL, headers=headers(), json=data)).status_code == 422
    async with uow_factory() as uow:
        (await uow.rooms.get_member(room.rep.member_id)).status = status
        await uow.commit()
    assert (await client.post(URL, headers=headers())).status_code == 403


@pytest.mark.parametrize("order", ["meter", "invoice", "concurrent"])
async def test_cross_flow_duplicate(client, fake_engine, uow_factory, order):
    await make_room(uow_factory)
    fake_engine.expense_service = ExpenseService(uow_factory=uow_factory)
    fake_engine.wake_delivery = Mock()
    bills = BillAndDraftService(uow_factory)
    data = dict(period="2026-10", rent=300, electricity={"amount": 100})
    token = (await client.post(URL, headers=headers(), json=data)).json()["token"]

    async def meter(kind=UtilityType.ELECTRICITY):
        try:
            await bills.commit_bill_expenses(
                CHAT_ID,
                2,
                data["period"],
                [BillExpenseItemInput(description="Meter", utility_type=kind, amount=100)],
            )
        except DuplicateUtilityBillError:
            return 409
        return 200

    async def invoice():
        return (await client.post(URL, headers=headers(token=token), json=data)).status_code

    if order == "concurrent":
        assert sorted(await asyncio.gather(meter(), invoice())) == [200, 409]
    else:
        first, second = (meter, invoice) if order == "meter" else (invoice, meter)
        assert await first() == 200
        assert await second() == 409
    assert await meter(UtilityType.WATER) == 200


async def test_confirm_advances_both_readings_only_once(client, fake_engine, uow_factory):
    room = await make_room(uow_factory)
    service = fake_engine.expense_service = ExpenseService(uow_factory=uow_factory)
    fake_engine.wake_delivery = Mock()
    bills = BillAndDraftService(uow_factory)
    await bills.upsert_utility_setting(
        CHAT_ID, 2, UtilityType.ELECTRICITY, unit_price=5000, last_reading=1250
    )

    async def share(period, current):
        data = dict(
            period=period,
            rent=300,
            electricity=dict(previous=1250, current=current),
            water=dict(previous=10, current=18, unit_price=15000),
            participants=[str(room.rep.member_id), str(room.lan.member_id)],
        )
        preview = (await client.post(URL, headers=headers(), json=data)).json()
        assert preview["electricity"]["unit_price"] == 5000
        result = await client.post(URL, headers=headers(token=preview["token"]), json=data)
        return UUID(result.json()["expense_id"])

    old = await share("2026-09", 1260)
    latest = await share("2026-10", 1380)
    async with uow_factory() as uow:
        repo = UtilityRepository(uow._session)
        assert (await repo.get_setting(room.room_id, UtilityType.ELECTRICITY)).last_reading == 1250
        assert (await repo.get_setting(room.room_id, UtilityType.WATER)).unit_price == 15000
    for eid in (latest, old):
        await service.review(
            expense_id=eid, version=1, action="agree", telegram_chat_id=CHAT_ID, telegram_user_id=2
        )
    async with uow_factory() as uow:
        settings = await UtilityRepository(uow._session).list_settings(room.room_id)
        assert {(s.last_reading, s.last_billing_period) for s in settings} == {
            (1380, "2026-10"),
            (18, "2026-10"),
        }

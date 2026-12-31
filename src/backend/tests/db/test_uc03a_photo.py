"""UC03a on PostgreSQL and through HTTP: partial scan, correction, share, unanimous approval."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.adapters.image_ocr import ImageOCRResult, InvoiceLineItem
from app.adapters.image_store import LocalImageStore
from app.core.config import Settings
from app.db.enums import ExpenseStatus
from app.db.models import LedgerEntry
from app.main import create_app
from app.services.bill_and_draft_service import BillAndDraftService
from app.services.expense_service import ExpenseService
from app.services.room_settings_service import RoomSettingsService
from tests.db.conftest import pytestmark  # noqa: F401
from tests.db.helpers import CHAT_ID, make_room
from tests.helpers import base_fields, sign_fields

TOKEN = "123456:TEST_TOKEN"


async def ledger_rows(uow_factory) -> int:
    async with uow_factory() as uow:
        return await uow._session.scalar(select(func.count()).select_from(LedgerEntry))


async def test_partial_receipt_to_confirmed_expense(uow_factory, tmp_path) -> None:
    await make_room(uow_factory)
    ocr = AsyncMock()
    ocr.extract.return_value = ImageOCRResult(
        status="PARTIAL",
        document_type="RECEIPT",
        engine_used="gemini:test",
        merchant="Bách Hóa Xanh",
        line_items=[InvoiceLineItem("Gạo", None, "Groceries")],
    )
    service = BillAndDraftService(
        uow_factory=uow_factory, ocr_adapter=ocr, image_store=LocalImageStore(tmp_path)
    )
    scan = await service.scan_receipt(
        CHAT_ID, 1, b"\xff\xd8\xff\xe0jpg", "image/jpeg", caption="Lan và tôi"
    )
    draft = await service.create_receipt_draft(CHAT_ID, 1, scan.attachment_id, reply="180k")
    await service.attach_draft_card(CHAT_ID, 1, draft.expense_id, 77)

    app = create_app(
        settings=Settings(
            app_env="test",
            public_base_url="http://testserver",
            auto_set_webhook=False,
            telegram_bot_token=TOKEN,
            telegram_webhook_secret="test-secret-0123456789abcdef",
        )
    )
    app.state.bill_and_draft_service = service
    app.state.room_settings_service = RoomSettingsService(uow_factory=uow_factory)
    app.state.bot_engine = SimpleNamespace(wake_delivery=lambda: None)

    def headers(user_id: int) -> dict[str, str]:
        fields = base_fields(
            user=f'{{"id":{user_id},"first_name":"U"}}',
            start_param=f"draft_{draft.expense_id.hex}_{CHAT_ID}",
        )
        fields.pop("chat", None)
        return {"X-Telegram-Init-Data": sign_fields(fields, TOKEN)}

    path = f"/api/miniapp/drafts/{draft.expense_id.hex}"
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        assert (await client.get(path, headers=headers(2))).status_code == 403
        body = (await client.get(path, headers=headers(1))).json()["draft"]
        assert body["receipt"]["merchant"] == "Bách Hóa Xanh" and body["receipt"]["total_entered"]
        room = (await client.get("/api/miniapp/rooms/current", headers=headers(1))).json()
        assert {m["display_name"] for m in room["members"]} == {"Hao", "Lan", "Minh"}
        edited = await client.patch(
            path,
            headers=headers(1),
            json={"total_amount": 200000, "line_items": [{"description": "Gạo", "amount": 200000}]},
        )
        assert edited.json()["draft"]["receipt"]["line_items"][0]["entered"] is True
        assert await ledger_rows(uow_factory) == 0
        shared = await client.post(path + "/share", headers=headers(1))
        assert shared.json()["expense"]["status"] == "PENDING"
        assert shared.json()["expense"]["review_deadline"] is None

    async with uow_factory() as uow:
        expense = await uow.expenses.get(draft.expense_id)
        assert expense.card_message_id == 77 and expense.total_amount == 200_000
        version = expense.version
    assert await ledger_rows(uow_factory) == 0

    review = await ExpenseService(uow_factory=uow_factory).review(
        expense_id=draft.expense_id,
        version=version,
        action="agree",
        telegram_chat_id=CHAT_ID,
        telegram_user_id=2,
    )
    assert review.status is ExpenseStatus.CONFIRMED
    assert await ledger_rows(uow_factory) == 2

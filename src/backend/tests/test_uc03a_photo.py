"""UC03a / UC01-AF01/AF02: receipt photo -> reviewed draft -> UC05, at service and bot level."""

from __future__ import annotations

import uuid
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from aiogram.types import Message, Update

from app.adapters.image_ocr import ImageOCRResult, InvoiceLineItem
from app.adapters.image_store import LocalImageStore
from app.adapters.vnd_parser import RawExtractionResult
from app.bots import aiogram_bot
from app.bots.aiogram_bot import AiogramEngine
from app.bots.expense_card import render_receipt_draft_html
from app.core.config import Settings
from app.db.enums import ExpenseStatus, SourceType, SplitType
from app.services.bill_and_draft_service import BillAndDraftService, ReceiptItemEdit
from app.services.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from tests.test_bills_drafts import (
    FakeUnitOfWork,
    _patch_utility_repo,  # noqa: F401  (autouse fixture)
    _seed_room,
)

CHAT, HAO, LAN = -1001, 123456789, 222
JPEG = b"\xff\xd8\xff\xe0receipt"


def reading(**values) -> ImageOCRResult:
    defaults = dict(
        status="OK",
        document_type="RECEIPT",
        engine_used="gemini:test",
        total_amount=240_000,
        merchant="Co.opmart",
        date_text="20/12/2026",
        line_items=[
            InvoiceLineItem("Thịt bò", 200_000, "Groceries"),
            InvoiceLineItem("Rau", 40_000, "Groceries"),
        ],
    )
    return ImageOCRResult(**defaults | values)


@pytest.fixture
def setup(tmp_path):
    store, room, members, _ = _seed_room()
    ocr = AsyncMock()
    ocr.extract.return_value = reading()
    service = BillAndDraftService(
        uow_factory=lambda: FakeUnitOfWork(store),
        ocr_adapter=ocr,
        image_store=LocalImageStore(tmp_path),
    )
    return SimpleNamespace(store=store, room=room, members=members, ocr=ocr, service=service)


async def scan_and_draft(setup, caption=""):
    scan = await setup.service.scan_receipt(CHAT, HAO, JPEG, "image/jpeg", caption=caption)
    return scan, await setup.service.create_receipt_draft(CHAT, HAO, scan.attachment_id)


def shares(draft):
    return {s.display_name: s.share_amount for s in draft.splits}


@pytest.mark.parametrize(
    ("caption", "description", "expected"),
    [
        ("", "Co.opmart", {"Hao": 80_000, "Lan": 80_000, "Minh": 80_000}),
        ("Đi chợ chia tao với Lan", "Đi chợ", {"Hao": 120_000, "Lan": 120_000}),
        ("Lan, Minh và tôi", "Co.opmart", {"Hao": 80_000, "Lan": 80_000, "Minh": 80_000}),
        ("Lan and me", "Co.opmart", {"Hao": 120_000, "Lan": 120_000}),
        ("Đi chợ 240k chia tao với Minh", "Đi chợ", {"Hao": 120_000, "Minh": 120_000}),
        ("Đi chợ", "Đi chợ", {"Hao": 80_000, "Lan": 80_000, "Minh": 80_000}),
    ],
)
async def test_caption_sets_people_and_receipt_sets_total(setup, caption, description, expected):
    _, draft = await scan_and_draft(setup, caption)
    assert draft.total_amount == 240_000
    assert draft.description == description
    assert draft.category_name == "Groceries"
    assert shares(draft) == expected
    assert (draft.status, draft.source_type) == (ExpenseStatus.DRAFT, SourceType.PHOTO)
    assert draft.auto_confirm_disabled
    # Nothing reaches the room or the balances before the member shares the draft.
    assert not setup.store.ledger_entries and not setup.store.deliveries


async def test_caption_exact_amounts(setup):
    _, draft = await scan_and_draft(setup, "Đi chợ chia Lan 100k Minh 140k")
    assert draft.split_type == SplitType.CUSTOM_AMOUNT
    assert shares(draft) == {"Lan": 100_000, "Minh": 140_000}


async def test_receipt_total_wins_over_the_extractor(setup):
    setup.service._caption_extractor = AsyncMock()
    setup.service._caption_extractor.extract.return_value = RawExtractionResult(
        raw_amount="999k", description="Lẩu", participant_hints=["Lan"]
    )
    _, draft = await scan_and_draft(setup, "Lẩu với Lan nhé cả nhà")
    assert draft.total_amount == 240_000 and shares(draft) == {"Lan": 240_000}


async def test_partial_scan_is_completed_by_reply_without_another_scan(setup):
    setup.ocr.extract.return_value = reading(
        status="PARTIAL", total_amount=None, missing_fields=["total_amount"]
    )
    scan = await setup.service.scan_receipt(
        CHAT, HAO, JPEG, "image/jpeg", caption="Đi chợ chia tao với Lan"
    )
    create = setup.service.create_receipt_draft
    for reply in (None, "không rõ", "240"):
        with pytest.raises(ValidationError) as exc:
            await create(CHAT, HAO, scan.attachment_id, reply=reply)
        assert exc.value.code == "RECEIPT_TOTAL_REQUIRED"
    assert not setup.store.expenses

    with pytest.raises(PermissionDeniedError):
        await create(CHAT, LAN, scan.attachment_id, reply="250k")

    draft = await create(CHAT, HAO, scan.attachment_id, reply="250k")
    assert draft.total_amount == 250_000 and draft.receipt["total_entered"]
    assert shares(draft) == {"Hao": 125_000, "Lan": 125_000}
    assert setup.room.scans_remaining == 9 and setup.ocr.extract.await_count == 1

    with pytest.raises(ConflictError):  # answering the same prompt twice
        await create(CHAT, HAO, scan.attachment_id, reply="250k")
    assert len(setup.store.expenses) == 1


async def test_caption_total_fills_a_missing_receipt_total(setup):
    setup.ocr.extract.return_value = reading(status="PARTIAL", total_amount=None)
    _, draft = await scan_and_draft(setup, "Đi chợ 150k chia tao với Lan")
    assert draft.total_amount == 150_000 and draft.receipt["total_entered"]


async def test_unknown_person_is_corrected_by_reply(setup):
    scan = await setup.service.scan_receipt(
        CHAT, HAO, JPEG, "image/jpeg", caption="Đi chợ chia tao với Tuấn"
    )
    with pytest.raises(ValidationError, match="Tuấn") as exc:
        await setup.service.create_receipt_draft(CHAT, HAO, scan.attachment_id)
    assert exc.value.code == "RECEIPT_CAPTION_INVALID" and not setup.store.expenses
    draft = await setup.service.create_receipt_draft(
        CHAT, HAO, scan.attachment_id, reply="Đi chợ chia tao với Minh"
    )
    assert shares(draft) == {"Hao": 120_000, "Minh": 120_000}
    assert setup.room.scans_remaining == 9


async def test_caption_naming_another_payer_is_refused(setup):
    scan = await setup.service.scan_receipt(
        CHAT, HAO, JPEG, "image/jpeg", caption="Đi chợ Lan trả chia đều"
    )
    with pytest.raises(ValidationError) as exc:
        await setup.service.create_receipt_draft(CHAT, HAO, scan.attachment_id)
    assert exc.value.code == "BR01_PAYER_MUST_BE_CREATOR" and not setup.store.expenses


@pytest.mark.parametrize("status", ["UNREADABLE", "NOT_EXPENSE_DOC"])
async def test_failed_scan_cannot_become_a_draft(setup, status):
    setup.ocr.extract.return_value = reading(status=status, total_amount=None, line_items=[])
    scan = await setup.service.scan_receipt(CHAT, HAO, JPEG, "image/jpeg")
    with pytest.raises(NotFoundError):
        await setup.service.create_receipt_draft(CHAT, HAO, scan.attachment_id, reply="100k")
    assert not setup.store.expenses and setup.room.scans_remaining == 10


async def test_corrections_are_marked_as_entered_then_shared_for_manual_approval(setup):
    _, draft = await scan_and_draft(setup)
    edited = await setup.service.update_draft(
        CHAT,
        HAO,
        draft.expense_id,
        total_amount=250_000,
        line_items=[ReceiptItemEdit("Thịt bò", 210_000), ReceiptItemEdit("Rau", 40_000)],
    )
    assert edited.receipt["total_entered"]
    assert [i["entered"] for i in edited.receipt["line_items"]] == [True, False]
    reopened = await setup.service.get_draft(CHAT, HAO, draft.expense_id)
    assert reopened.receipt == edited.receipt

    shared = await setup.service.share_draft(CHAT, HAO, draft.expense_id)
    assert shared.status is ExpenseStatus.PENDING and shared.total_amount == 250_000
    # BR02: the room has a window, yet a receipt expense never gets a deadline.
    assert setup.room.review_timeout_minutes and shared.review_deadline is None
    assert not setup.store.ledger_entries


async def test_card_shows_the_reading_escaped_and_bounded(setup):
    setup.ocr.extract.return_value = reading(
        merchant="<b>Shop</b>",
        line_items=[InvoiceLineItem("Món " + "x" * 300, 1_000, "Other") for _ in range(40)],
        warnings=["Bị cắt <góc>"],
    )
    _, draft = await scan_and_draft(setup)
    html = render_receipt_draft_html(draft, 9)
    assert "&lt;b&gt;Shop" in html and "&lt;góc&gt;" in html
    assert "20/12/2026" in html and "240,000đ" in html and "Còn 9 lượt" in html
    assert "và 25 món khác" in html and "cộng lại là 40,000đ" in html
    assert len(html) < 4096


# --- Bot handlers ------------------------------------------------------------


@pytest.fixture
async def bot(setup):
    engine = AiogramEngine(
        Settings(
            app_env="test",
            public_base_url="http://testserver",
            auto_set_webhook=False,
            bot_library="aiogram",
            telegram_bot_token="123456:TEST_TOKEN",
            telegram_webhook_secret="test-secret-0123456789abcdef",
        ),
        room_service=SimpleNamespace(register_member=AsyncMock()),
        bill_service=setup.service,
    )
    engine.username = "tromate_bot"
    sent = []

    async def answer(self, text, **kwargs):
        sent.append(SimpleNamespace(text=text, message_id=500 + len(sent), **kwargs))
        return sent[-1]

    async def download(file_path, destination):
        destination.write(JPEG)

    async def feed(user=HAO, **message):
        base = {
            "message_id": 20,
            "date": 1700000010,
            "chat": {"id": CHAT, "type": "supergroup", "title": "P302"},
            "from": {"id": user, "is_bot": False, "first_name": "Hao"},
        }
        update = {"update_id": 1, "message": base | message}
        await engine.dp.feed_update(
            engine.bot, Update.model_validate(update, context={"bot": engine.bot})
        )
        return sent[-1] if sent else None

    async def photo(caption):
        size = {"file_id": "f", "file_unique_id": "u", "width": 800, "height": 600}
        return await feed(caption=caption, photo=[size])

    async def reply(prompt, text, author=123456):
        original = {
            "message_id": prompt.message_id,
            "date": 1700000011,
            "chat": {"id": CHAT, "type": "supergroup", "title": "P302"},
            "from": {"id": author, "is_bot": True, "first_name": "TroMate"},
            "text": prompt.text,
        }
        return await feed(text=text, reply_to_message=original)

    get_file = AsyncMock(return_value=SimpleNamespace(file_path="p.jpg"))
    with (
        patch.object(engine.bot, "get_file", new=get_file),
        patch.object(engine.bot, "download_file", side_effect=download),
        patch.object(Message, "answer", answer),
        patch.object(aiogram_bot.ChatActionSender, "typing", lambda **_: nullcontext()),
        patch.object(engine, "_record_usage_event", new=AsyncMock()),
    ):
        yield SimpleNamespace(photo=photo, reply=reply, sent=sent, engine=engine)
    await engine._http_client.aclose()
    await engine.bot.session.close()


@pytest.mark.parametrize("command", ["/new ", "/new\n", "/new@tromate_bot "])
async def test_bot_photo_shows_reading_and_links_the_card(setup, bot, command):
    card = await bot.photo(command + "Đi chợ chia tao với Lan")
    (expense,) = setup.store.expenses.values()
    assert expense.status is ExpenseStatus.DRAFT
    for text in ("Co.opmart", "Thịt bò: 200,000đ", "240,000đ", "Lan: 120,000đ", "Còn 9 lượt"):
        assert text in card.text
    assert "Minh:" not in card.text
    assert card.reply_parameters.message_id == 20  # shown next to the photo
    share, edit, cancel = [b for row in card.reply_markup.inline_keyboard for b in row]
    assert share.callback_data == f"dbdraft:share:{expense.id}"
    assert edit.url.endswith(f"startapp=draft_{expense.id.hex}_{CHAT}")
    assert cancel.callback_data == f"dbdraft:cancel:{expense.id}"
    assert expense.card_message_id == card.message_id


async def test_bot_asks_for_missing_total_then_accepts_the_reply(setup, bot):
    setup.ocr.extract.return_value = reading(status="PARTIAL", total_amount=None)
    prompt = await bot.photo("/new Đi chợ")
    assert prompt.text.startswith("UC03a ") and prompt.reply_markup.force_reply
    assert not setup.store.expenses

    count = len(bot.sent)
    await bot.reply(prompt, "250k", author=999)  # a forged prompt is ignored
    assert len(bot.sent) == count and not setup.store.expenses

    again = await bot.reply(prompt, "chịu")
    assert again.text.startswith("UC03a ")
    card = await bot.reply(again, "250k")
    assert "250,000đ</b> (bạn nhập)" in card.text and len(setup.store.expenses) == 1


@pytest.mark.parametrize(
    ("result", "text"),
    [
        (dict(status="UNREADABLE", total_amount=None), "tổng tiền"),
        (dict(status="NOT_EXPENSE_DOC", total_amount=None), "Không tìm thấy hóa đơn"),
        (
            dict(document_type="WATER_METER", total_amount=None, meter_reading=12),
            "đồng hồ điện/nước",
        ),
    ],
)
async def test_bot_failure_replies_write_nothing(setup, bot, result, text):
    setup.ocr.extract.return_value = reading(line_items=[], **result)
    answer = await bot.photo("/new")
    assert text in answer.text and not setup.store.expenses


async def test_bot_quota_exhausted_shows_reset_date_and_text_entry(setup, bot):
    setup.room.scans_remaining = 0
    answer = await bot.photo("/new Đi chợ")
    reset = setup.room.scans_reset_at.strftime("%d/%m/%Y")
    assert "hết lượt quét" in answer.text and reset in answer.text and "/new" in answer.text
    setup.ocr.extract.assert_not_awaited()


async def test_bot_ignores_photos_without_the_command(setup, bot):
    assert await bot.photo("ảnh đẹp quá") is None
    setup.ocr.extract.assert_not_awaited()


async def test_reply_to_unknown_scan(setup, bot):
    prompt = SimpleNamespace(message_id=1, text=f"UC03a {uuid.uuid4()}\nx")
    assert "Không tìm thấy ảnh" in (await bot.reply(prompt, "250k")).text

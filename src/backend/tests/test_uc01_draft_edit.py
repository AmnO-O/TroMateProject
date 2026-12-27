"""Unit tests for SCRUM-169 (DEF-04): inline edit menu for UC01 text expense drafts."""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import patch

import pytest

pytest.importorskip("aiogram")

from aiogram.types import CallbackQuery, ForceReply, Message, Update  # noqa: E402

from app.bots.aiogram_bot import AiogramEngine  # noqa: E402
from app.bots.expense_card import (  # noqa: E402
    build_draft_category_keyboard,
    build_draft_edit_menu_keyboard,
    build_draft_members_keyboard,
    render_draft_edit_menu_html,
)
from app.bots.interface import (  # noqa: E402
    build_draft_back_callback,
    build_draft_cat_callback,
    build_draft_mem_callback,
    build_draft_menu_callback,
    build_draft_select_category_callback,
    build_draft_select_member_callback,
    build_draft_text_callback,
)
from app.core.config import Settings  # noqa: E402
from tests.test_uc01_new_command import (  # noqa: E402
    _build_fake_service,
    _callback_update,
    _group_command_update,
)


async def _create_draft(
    settings: Settings,
    cmd: str = "/new Đi chợ 100k chia tao với Nam",
    *,
    review_timeout_minutes: int | None = 1440,
) -> tuple[AiogramEngine, uuid.UUID, list[tuple[str, dict[str, Any]]]]:
    service, _, _ = _build_fake_service(api_key="", review_timeout_minutes=review_timeout_minutes)
    engine = AiogramEngine(settings, expense_service=service)
    engine.username = "tromate_bot"
    answered: list[tuple[str, dict[str, Any]]] = []

    async def fake_answer(self: Message, text: str, **kwargs: Any) -> None:
        answered.append((text, kwargs))

    with patch.object(Message, "answer", fake_answer):
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(_group_command_update(cmd), context={"bot": engine.bot}),
        )
    draft_id = next(iter(engine._drafts))
    return engine, draft_id, answered


def test_draft_edit_callbacks_fit_telegram_64_byte_limit() -> None:
    draft_id = uuid.uuid4()
    callbacks = [
        build_draft_menu_callback(draft_id),
        build_draft_back_callback(draft_id),
        build_draft_text_callback(draft_id),
        build_draft_cat_callback(draft_id),
        build_draft_select_category_callback(draft_id, 99),
        build_draft_mem_callback(draft_id),
        build_draft_select_member_callback(draft_id, 99),
    ]
    for cb in callbacks:
        assert len(cb.encode("utf-8")) <= 64, f"Callback too long: {cb}"

    menu_kb = build_draft_edit_menu_keyboard(draft_id)
    for row in menu_kb.inline_keyboard:
        for btn in row:
            assert btn.callback_data is not None
            assert len(btn.callback_data.encode("utf-8")) <= 64

    cat_kb = build_draft_category_keyboard(
        draft_id,
        [(uuid.uuid4(), "Rent", True), (uuid.uuid4(), "Food & Drinks", False)],
        uuid.uuid4(),
    )
    for row in cat_kb.inline_keyboard:
        for btn in row:
            assert btn.callback_data is not None
            assert len(btn.callback_data.encode("utf-8")) <= 64

    mem_id = uuid.uuid4()
    mem_kb = build_draft_members_keyboard(
        draft_id, [(mem_id, "Trần Minh", 9001)], {mem_id: 100_000}
    )
    for row in mem_kb.inline_keyboard:
        for btn in row:
            assert btn.callback_data is not None
            assert len(btn.callback_data.encode("utf-8")) <= 64


async def test_draft_edit_menu_shows_values_and_back_restores_summary(settings: Settings) -> None:
    engine, draft_id, _ = await _create_draft(settings)
    edited: list[tuple[str, dict[str, Any]]] = []
    cb_answers: list[tuple[str | None, dict[str, Any]]] = []

    async def fake_edit_text(self: Message, text: str, **kwargs: Any) -> None:
        edited.append((text, kwargs))

    async def fake_cb_answer(self: CallbackQuery, text: str | None = None, **kwargs: Any) -> None:
        cb_answers.append((text, kwargs))

    with (
        patch.object(Message, "edit_text", fake_edit_text),
        patch.object(CallbackQuery, "answer", fake_cb_answer),
    ):
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(f"draft:edit:{draft_id}"), context={"bot": engine.bot}
            ),
        )
        menu_html, menu_kwargs = edited[-1]
        assert "Đi chợ" in menu_html
        assert "100,000đ" in menu_html
        assert "Groceries" in menu_html
        assert "Trần Minh" in menu_html
        assert "Nguyễn Văn Nam" in menu_html
        assert [b.text for r in menu_kwargs["reply_markup"].inline_keyboard for b in r] == [
            "✏️ Sửa nội dung / tiền",
            "🏷️ Đổi danh mục",
            "👥 Đổi người tham gia",
            "↩️ Quay lại bản nháp",
        ]

        # Direct renderer check
        assert render_draft_edit_menu_html(engine._draft_to_summary(engine._drafts[draft_id])) == (
            menu_html
        )

        # Back restores draft summary card
        back_cb = menu_kwargs["reply_markup"].inline_keyboard[2][0].callback_data
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(back_cb, update_id=200), context={"bot": engine.bot}
            ),
        )
        summary_html, summary_kwargs = edited[-1]
        assert "Xem lại khoản chi (bản nháp)" in summary_html
        assert [b.text for b in summary_kwargs["reply_markup"].inline_keyboard[0]] == [
            "✓ Chia sẻ",
            "✎ Chỉnh sửa",
            "✕ Hủy",
        ]

    await engine.bot.session.close()


async def test_draft_edit_category_picker_recalculates_br02_state(settings: Settings) -> None:
    engine, draft_id, _ = await _create_draft(settings)
    edited: list[tuple[str, dict[str, Any]]] = []
    cb_answers: list[tuple[str | None, dict[str, Any]]] = []

    async def fake_edit_text(self: Message, text: str, **kwargs: Any) -> None:
        edited.append((text, kwargs))

    async def fake_cb_answer(self: CallbackQuery, text: str | None = None, **kwargs: Any) -> None:
        cb_answers.append((text, kwargs))

    with (
        patch.object(Message, "edit_text", fake_edit_text),
        patch.object(CallbackQuery, "answer", fake_cb_answer),
    ):
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(build_draft_cat_callback(draft_id), update_id=201),
                context={"bot": engine.bot},
            ),
        )
        cat_rows = edited[-1][1]["reply_markup"].inline_keyboard
        rent_cb = next(b.callback_data for r in cat_rows for b in r if "Rent" in b.text)
        food_cb = next(b.callback_data for r in cat_rows for b in r if "Food & Drinks" in b.text)
        other_cb = next(
            b.callback_data for r in cat_rows for b in r if b.text.lstrip("✓ ") == "Other"
        )

        # Switch to manual-only category (Rent) -> BR02 MANUAL_CATEGORY
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(rent_cb, update_id=202), context={"bot": engine.bot}
            ),
        )
        rent_draft = engine._drafts[draft_id]
        assert rent_draft.category_name == "Rent"
        assert rent_draft.auto_confirm_eligible is False
        assert rent_draft.auto_confirm_enabled is False
        assert rent_draft.manual_reason == "MANUAL_CATEGORY"

        # Switch back to auto-confirmable category (Food & Drinks) -> re-enabled
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(food_cb, update_id=203), context={"bot": engine.bot}
            ),
        )
        food_draft = engine._drafts[draft_id]
        assert food_draft.category_name == "Food & Drinks"
        assert food_draft.auto_confirm_eligible is True
        assert food_draft.auto_confirm_enabled is True
        assert food_draft.manual_reason is None

        # Creator disables auto-confirm, then switches between auto categories -> stays disabled
        engine._store_draft(food_draft.with_auto_confirm_disabled())
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(other_cb, update_id=204), context={"bot": engine.bot}
            ),
        )
        other_draft = engine._drafts[draft_id]
        assert other_draft.category_name == "Other"
        assert other_draft.auto_confirm_eligible is True
        assert other_draft.auto_confirm_enabled is False
        assert other_draft.manual_reason == "CREATOR_DISABLED"

        # Round-trip through manual-only category (Rent) keeps creator opt-out
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(rent_cb, update_id=205), context={"bot": engine.bot}
            ),
        )
        assert engine._drafts[draft_id].manual_reason == "MANUAL_CATEGORY"
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(food_cb, update_id=206), context={"bot": engine.bot}
            ),
        )
        roundtrip_draft = engine._drafts[draft_id]
        assert roundtrip_draft.category_name == "Food & Drinks"
        assert roundtrip_draft.auto_confirm_eligible is True
        assert roundtrip_draft.auto_confirm_enabled is False
        assert roundtrip_draft.manual_reason == "CREATOR_DISABLED"

    await engine.bot.session.close()


async def test_draft_edit_participants_toggle_vnd_remainder_and_last_guard(
    settings: Settings,
) -> None:
    engine, draft_id, _ = await _create_draft(settings, cmd="/new Đi chợ 100k chia tao với Nam")
    edited: list[tuple[str, dict[str, Any]]] = []
    cb_answers: list[tuple[str | None, dict[str, Any]]] = []

    async def fake_edit_text(self: Message, text: str, **kwargs: Any) -> None:
        edited.append((text, kwargs))

    async def fake_cb_answer(self: CallbackQuery, text: str | None = None, **kwargs: Any) -> None:
        cb_answers.append((text, kwargs))

    with (
        patch.object(Message, "edit_text", fake_edit_text),
        patch.object(CallbackQuery, "answer", fake_cb_answer),
    ):
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(build_draft_mem_callback(draft_id), update_id=301),
                context={"bot": engine.bot},
            ),
        )
        mem_rows = edited[-1][1]["reply_markup"].inline_keyboard
        minh_cb = next(b.callback_data for r in mem_rows for b in r if "Trần Minh" in b.text)
        nam_cb = next(b.callback_data for r in mem_rows for b in r if "Nguyễn Văn Nam" in b.text)
        an_cb = next(b.callback_data for r in mem_rows for b in r if "Trần Bình An" in b.text)

        # Add 3rd participant (An): 100,000 / 3 -> payer (Minh) absorbs +1đ remainder
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(an_cb, update_id=302), context={"bot": engine.bot}
            ),
        )
        d3 = engine._drafts[draft_id]
        amounts_by_name = {s.display_name: s.share_amount for s in d3.splits}
        assert amounts_by_name == {
            "Trần Minh": 33_334,
            "Nguyễn Văn Nam": 33_333,
            "Trần Bình An": 33_333,
        }
        assert sum(amounts_by_name.values()) == 100_000
        # Keyboard refreshed with new split amounts
        refreshed_labels = [
            b.text for r in edited[-1][1]["reply_markup"].inline_keyboard for b in r
        ]
        assert any("33,334đ" in lbl for lbl in refreshed_labels)

        # Remove Nam and An -> only Minh remains
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(nam_cb, update_id=303), context={"bot": engine.bot}
            ),
        )
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(an_cb, update_id=304), context={"bot": engine.bot}
            ),
        )
        assert [s.display_name for s in engine._drafts[draft_id].splits] == ["Trần Minh"]
        assert engine._drafts[draft_id].splits[0].share_amount == 100_000

        # Removing the last remaining participant must be blocked with show_alert=True
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(minh_cb, update_id=305), context={"bot": engine.bot}
            ),
        )
        assert len(engine._drafts[draft_id].splits) == 1
        assert cb_answers[-1][1].get("show_alert") is True

    await engine.bot.session.close()


async def test_draft_text_sends_force_reply_with_uc01_header_and_current_values(
    settings: Settings,
) -> None:
    engine, draft_id, _ = await _create_draft(settings)
    answered: list[tuple[str, dict[str, Any]]] = []

    async def fake_answer(self: Message, text: str, **kwargs: Any) -> None:
        answered.append((text, kwargs))

    async def fake_cb_answer(self: CallbackQuery, text: str | None = None, **kwargs: Any) -> None:
        return None

    with (
        patch.object(Message, "answer", fake_answer),
        patch.object(CallbackQuery, "answer", fake_cb_answer),
    ):
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(build_draft_text_callback(draft_id), update_id=401),
                context={"bot": engine.bot},
            ),
        )
    await engine.bot.session.close()

    assert len(answered) == 1
    prompt_text, prompt_kwargs = answered[0]
    assert prompt_text.startswith(f"UC01 {draft_id}\n")
    assert isinstance(prompt_kwargs["reply_markup"], ForceReply)
    assert prompt_kwargs["reply_markup"].force_reply is True
    assert "Đi chợ" in prompt_text
    assert "100,000đ" in prompt_text
    assert "Groceries" in prompt_text
    assert "Trần Minh" in prompt_text
    assert "Nguyễn Văn Nam" in prompt_text


@pytest.mark.parametrize(
    "cb_fn",
    [
        lambda d: f"draft:edit:{d}",
        build_draft_menu_callback,
        build_draft_back_callback,
        build_draft_text_callback,
        build_draft_cat_callback,
        lambda d: build_draft_select_category_callback(d, 0),
        build_draft_mem_callback,
        lambda d: build_draft_select_member_callback(d, 0),
    ],
)
async def test_draft_edit_callbacks_reject_non_creator(settings: Settings, cb_fn: Any) -> None:
    engine, draft_id, _ = await _create_draft(settings)
    cb_answers: list[tuple[str | None, dict[str, Any]]] = []

    async def fake_cb_answer(self: CallbackQuery, text: str | None = None, **kwargs: Any) -> None:
        cb_answers.append((text, kwargs))

    with patch.object(CallbackQuery, "answer", fake_cb_answer):
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(cb_fn(draft_id), user_id=9002, update_id=501),
                context={"bot": engine.bot},
            ),
        )
    await engine.bot.session.close()

    assert len(cb_answers) == 1
    assert cb_answers[0][1].get("show_alert") is True
    assert "Chỉ người tạo" in (cb_answers[0][0] or "")


async def test_draft_edit_callback_handles_missing_draft_gracefully(settings: Settings) -> None:
    engine, _, _ = await _create_draft(settings)
    cb_answers: list[tuple[str | None, dict[str, Any]]] = []

    async def fake_cb_answer(self: CallbackQuery, text: str | None = None, **kwargs: Any) -> None:
        cb_answers.append((text, kwargs))

    with patch.object(CallbackQuery, "answer", fake_cb_answer):
        await engine.dp.feed_update(
            engine.bot,
            Update.model_validate(
                _callback_update(build_draft_menu_callback(uuid.uuid4()), update_id=601),
                context={"bot": engine.bot},
            ),
        )
    await engine.bot.session.close()

    assert len(cb_answers) == 1
    assert cb_answers[0][1].get("show_alert") is True
    assert "hết hạn" in (cb_answers[0][0] or "")

from __future__ import annotations

import asyncio
import io
import logging
import time
import uuid
from contextlib import suppress
from dataclasses import replace
from html import escape
from typing import Any

import httpx
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    CallbackQuery,
    ChatMemberUpdated,
    ForceReply,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    Message,
    Update,
    WebAppInfo,
)
from aiogram.utils.chat_action import ChatActionSender

from app.adapters.ai_extraction import AIExtractionAdapter
from app.adapters.image_ocr import ImageOCRAdapter
from app.adapters.image_store import create_image_store
from app.adapters.vietqr import VietQRAdapter
from app.bots.base import BotEngine, TaskTracker
from app.bots.common import (
    GROUP_CHAT_TYPES,
    VIETNAM_TZ,
    format_vnd,
    group_start_text,
    help_text,
    live_balance_text,
    miniapp_direct_link,
    start_text,
)
from app.bots.expense_card import (
    build_confirmation_keyboard,
    build_draft_category_keyboard,
    build_draft_edit_menu_keyboard,
    build_draft_members_keyboard,
    build_draft_summary_keyboard,
    build_receipt_draft_keyboard,
    render_confirmation_card_html,
    render_draft_edit_menu_html,
    render_draft_summary_html,
    render_receipt_draft_html,
)
from app.bots.interface import (
    CALLBACK_PREFIX_ROOM_JOIN,
    TROMATE_BOT_COMMANDS,
    ConfirmationCardDTO,
    DraftSummaryDTO,
    SplitLineDTO,
)
from app.core.config import Settings
from app.db.enums import MemberStatus
from app.db.unit_of_work import UnitOfWork, UnitOfWorkFactory
from app.repositories.usage_repository import UsageRepository
from app.services.balance_service import BalanceService
from app.services.bill_and_draft_service import BillAndDraftService
from app.services.errors import ConflictError, ServiceError
from app.services.expense_service import ExpenseDraft, ExpenseReview, ExpenseService
from app.services.room_service import RoomService
from app.services.room_settings_service import RoomSettingsService
from app.services.settlement_service import SettlementService

logger = logging.getLogger(__name__)


class AiogramEngine(BotEngine):
    name = "aiogram"

    def __init__(
        self,
        settings: Settings,
        *,
        expense_service: ExpenseService | None = None,
        balance_service: BalanceService | None = None,
        room_service: RoomService | None = None,
        room_settings_service: RoomSettingsService | None = None,
        settlement_service: SettlementService | None = None,
        bill_service: BillAndDraftService | None = None,
        uow_factory: UnitOfWorkFactory = UnitOfWork,
    ) -> None:
        self.settings = settings
        self.bot = Bot(
            token=settings.telegram_bot_token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        self.dp = Dispatcher()
        self.router = Router()
        self._delivery_event = asyncio.Event()
        self._delivery_task = None
        self._tasks = TaskTracker("app.bots.aiogram_bot")
        self._http_client = httpx.AsyncClient(timeout=10.0)
        self._uow_factory = uow_factory
        # shortcut: in-memory draft store is lost on restart and not shared across workers; upgrade
        # to Redis/DB when running multiple replicas
        self._drafts: dict[uuid.UUID, ExpenseDraft] = {}
        self._recent_welcomed: dict[tuple[int, int], float] = {}
        extractor = AIExtractionAdapter(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            client=self._http_client,
        )
        self._expense_service = expense_service or ExpenseService(extractor=extractor)
        self._balance_service = balance_service or BalanceService()
        self._room_service = room_service or RoomService(uow_factory=uow_factory)
        self._room_settings_service = room_settings_service or RoomSettingsService(
            uow_factory=uow_factory,
            durations=settings,
        )
        self._settlement_service = settlement_service or SettlementService(
            uow_factory=uow_factory,
            qr_generator=VietQRAdapter(),
        )
        self._bill_service = bill_service or BillAndDraftService(
            uow_factory=uow_factory,
            ocr_adapter=ImageOCRAdapter(
                api_key=settings.gemini_api_key,
                receipt_model=settings.gemini_model,
                meter_model=settings.gemini_meter_model,
            ),
            image_store=create_image_store(
                backend=settings.image_storage_backend,
                local_root=settings.local_storage_dir,
                r2_endpoint_url=settings.r2_endpoint_url,
                r2_access_key_id=settings.r2_access_key_id,
                r2_secret_access_key=settings.r2_secret_access_key,
                r2_bucket_name=settings.r2_bucket_name,
            ),
            caption_extractor=extractor,
        )

        self.router.my_chat_member.register(self._on_my_chat_member)
        self.router.chat_member.register(self._on_chat_member)
        self.router.message.register(self._on_new_chat_members, F.new_chat_members)
        self.router.message.register(self._on_left_chat_member, F.left_chat_member)
        self.router.message.register(self._on_new_photo_expense, F.photo)
        self.router.message.register(self._on_start, CommandStart())
        self.router.message.register(self._on_new_expense, Command("new"))
        self.router.message.register(self._on_balance, Command("balance"))
        self.router.message.register(self._on_debts, Command("debts"))
        self.router.message.register(self._on_window, Command("window"))
        self.router.message.register(self._on_app, Command("app"))
        self.router.message.register(self._on_help, Command("help"))
        self.router.message.register(self._on_slow, Command("slow"))
        self.router.message.register(
            self._on_draft_edit_reply,
            F.text,
            F.reply_to_message.text.startswith("UC01 "),
        )
        self.router.message.register(
            self._on_receipt_reply,
            F.text,
            F.reply_to_message.text.startswith("UC03a "),
        )
        self.router.callback_query.register(
            self._on_room_join,
            F.data == CALLBACK_PREFIX_ROOM_JOIN,
        )
        self.router.callback_query.register(
            self._on_db_draft_action,
            F.data.startswith("dbdraft:"),
        )
        self.router.callback_query.register(
            self._on_draft_action,
            F.data.startswith("draft:"),
        )
        self.router.callback_query.register(
            self._on_callback,
            F.data == "balance:refresh",
        )
        self.router.callback_query.register(self._on_review, F.data.startswith("expense:"))
        self.dp.include_router(self.router)

    async def startup(self) -> None:
        me = await self.bot.get_me()
        self.username = me.username or ""

        try:
            private_commands = [
                BotCommand(command=spec.command, description=spec.description)
                for spec in TROMATE_BOT_COMMANDS
                if spec.scope in {"all", "private"}
            ]
            group_commands = [
                BotCommand(command=spec.command, description=spec.description)
                for spec in TROMATE_BOT_COMMANDS
                if spec.scope in {"all", "group"}
            ]
            await self.bot.set_my_commands(
                private_commands,
                scope=BotCommandScopeAllPrivateChats(),
            )
            await self.bot.set_my_commands(
                group_commands,
                scope=BotCommandScopeAllGroupChats(),
            )
        except Exception:
            logger.exception("aiogram: failed to set commands")

        try:
            await self.bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="TroMate",
                    web_app=WebAppInfo(url=self.settings.miniapp_url),
                )
            )
        except Exception:
            logger.exception("aiogram: failed to set the menu button")

        if self.settings.auto_set_webhook:
            try:
                await self.bot.set_webhook(
                    url=self.settings.webhook_url,
                    secret_token=self.settings.telegram_webhook_secret,
                    allowed_updates=["message", "callback_query", "my_chat_member", "chat_member"],
                    drop_pending_updates=True,
                    max_connections=10,
                )
                info = await self.bot.get_webhook_info()
                logger.info(
                    "aiogram webhook configured: url=%s pending=%s",
                    info.url,
                    info.pending_update_count,
                )
            except Exception:
                logger.exception("aiogram: failed to configure the webhook")

        self._delivery_task = asyncio.create_task(self._delivery_loop())
        logger.info("aiogram engine ready as @%s", self.username)

    async def shutdown(self) -> None:
        if self._delivery_task:
            self._delivery_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._delivery_task
        await self._tasks.shutdown()
        await self._http_client.aclose()
        await self.bot.session.close()

    @property
    def expense_service(self):
        return self._expense_service

    async def resolve_room(self, chat_id, *, user_id=None):
        if await self.expense_service.resolve_room(chat_id, user_id=user_id):
            self.wake_delivery()

    def wake_delivery(self):
        self._delivery_event.set()

    async def _delivery_loop(self):
        while True:
            self._delivery_event.clear()
            try:
                if await self.expense_service.deliver_next(self._deliver):
                    continue
            except Exception:
                logger.exception("Expense delivery worker will retry")
            with suppress(TimeoutError):
                await asyncio.wait_for(self._delivery_event.wait(), timeout=5)

    async def _deliver(self, job, expense, review, chat_id, creator):
        if job.kind == "retire":
            try:
                await self.bot.edit_message_text(
                    "Phiên bản cũ · "
                    + escape(review.description)
                    + "\n"
                    + escape(review.last_change),
                    chat_id=chat_id,
                    message_id=job.recipient,
                    reply_markup=None,
                )
            except TelegramBadRequest as exc:
                if not any(
                    t in exc.message.lower() for t in ("not modified", "message to edit not found")
                ):
                    raise
            return
        if job.kind in {"reminder", "notice"}:
            recipient = job.recipient or creator
            text = (
                escape(job.body)
                if job.kind == "notice"
                else ("Nhắc xử lý khoản chi đang tranh chấp: " + escape(review.description))
            )
            try:
                await self.bot.send_message(recipient, text)
            except (TelegramForbiddenError, TelegramBadRequest) as exc:
                if (
                    isinstance(exc, TelegramBadRequest)
                    and "chat not found" not in exc.message.lower()
                ):
                    raise
                await self.bot.send_message(
                    chat_id, f'<a href="tg://user?id={recipient}">Thông báo</a> · ' + text
                )
            return
        card = self._review_card(chat_id, review)
        if card.rejection and len(card.rejection) > 1200:
            card = replace(card, rejection=card.rejection[:1200] + "… Xem đủ lý do trong Mini App.")
        text = render_confirmation_card_html(card)
        if review.last_change:
            text += "\n<b>" + escape(review.last_change) + "</b>"
        if (
            review.status == "DISPUTED"
            or expense.card_revision != review.content_revision
            or (review.invoice_details and not expense.card_message_id)
        ):
            text += "\n" + " ".join(
                f'<a href="tg://user?id={uid}">{escape(name)}</a>' for uid, name in review.mentions
            )
        keyboard = (
            build_confirmation_keyboard(card) if review.status in {"PENDING", "DISPUTED"} else None
        )
        previous = expense.card_message_id
        if previous and expense.card_revision == review.content_revision:
            try:
                await self.bot.edit_message_text(
                    text, chat_id=chat_id, message_id=previous, reply_markup=keyboard
                )
                return
            except TelegramBadRequest as exc:
                if "not modified" in exc.message.lower():
                    return
                if "message to edit not found" not in exc.message.lower():
                    raise
                previous = None
        sent = await self.bot.send_message(chat_id, text, reply_markup=keyboard)
        expense.card_message_id = sent.message_id
        expense.card_revision = review.content_revision
        return previous

    async def handle_update(self, payload: dict[str, Any]) -> None:
        update = Update.model_validate(payload, context={"bot": self.bot})

        async def dispatch():
            message = update.message or (
                update.callback_query.message if update.callback_query else None
            )
            if message and message.chat.type in {"group", "supergroup"}:
                await self.resolve_room(message.chat.id)
            await self.dp.feed_update(self.bot, update)

        self._tasks.spawn(dispatch())

    def _private_miniapp_keyboard(self) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Open TroMate Mini App",
                        web_app=WebAppInfo(url=self.settings.miniapp_url),
                    )
                ]
            ]
        )

    def _group_miniapp_keyboard(self, chat_id: int) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Open TroMate Mini App",
                        url=miniapp_direct_link(self.username, chat_id),
                    )
                ]
            ]
        )

    def _balance_keyboard(self, chat_id: int, chat_type: str) -> InlineKeyboardMarkup:
        rows = [[InlineKeyboardButton(text="🔄 Làm mới", callback_data="balance:refresh")]]
        if chat_type != "private":
            rows.append(
                [
                    InlineKeyboardButton(
                        text="Xem chi tiết trong Mini App",
                        url=miniapp_direct_link(self.username, chat_id),
                    )
                ]
            )
        return InlineKeyboardMarkup(inline_keyboard=rows)

    async def _balance_reply(self, chat_id: int, chat_type: str) -> dict[str, Any]:
        # Plain text: member names are user-controlled and must not be parsed as HTML.
        return {
            "text": await live_balance_text(self._balance_service, chat_id, chat_type),
            "parse_mode": None,
            "reply_markup": self._balance_keyboard(chat_id, chat_type),
        }

    async def _ensure_group_member(self, message: Message) -> None:
        if (
            message.chat.type in GROUP_CHAT_TYPES
            and message.from_user is not None
            and not message.from_user.is_bot
        ):
            await self._room_service.register_member(
                telegram_chat_id=message.chat.id,
                chat_title=message.chat.title or f"Room {message.chat.id}",
                telegram_user_id=message.from_user.id,
                display_name=message.from_user.full_name,
                username=message.from_user.username,
            )

    async def _record_usage_event(
        self,
        event_type: str,
        *,
        telegram_chat_id: int | None = None,
        telegram_user_id: int | None = None,
    ) -> None:
        try:
            async with self._uow_factory() as uow:
                room_id = None
                user_id = None
                if telegram_chat_id is not None:
                    room = await uow.rooms.get_room_by_chat_id(telegram_chat_id)
                    if room is not None:
                        room_id = room.id
                if telegram_user_id is not None:
                    user = await uow.rooms.get_user_by_telegram_id(telegram_user_id)
                    if user is not None:
                        user_id = user.id
                session = getattr(uow, "_session", None) or getattr(uow, "session", None)
                if session is not None:
                    await UsageRepository(session).record_event(
                        event_type, user_id=user_id, room_id=room_id
                    )
                    await uow.commit()
        except Exception:
            logger.debug("Best-effort usage event %s skipped", event_type, exc_info=True)

    def _welcome_card_keyboard(self, chat_id: int) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="👋 Điểm danh tham gia phòng",
                        callback_data=CALLBACK_PREFIX_ROOM_JOIN,
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="📱 Mở TroMate Mini App",
                        url=miniapp_direct_link(self.username, chat_id),
                    )
                ],
            ]
        )

    async def _collect_initial_member_summary(
        self, event: ChatMemberUpdated
    ) -> tuple[int, dict[int, str]]:
        members_by_tg_id: dict[int, str] = {}
        if event.from_user is not None and not event.from_user.is_bot:
            members_by_tg_id[event.from_user.id] = event.from_user.full_name

        if event.from_user is not None and hasattr(
            self._room_settings_service, "get_room_settings"
        ):
            with suppress(Exception):
                overview = await self._room_settings_service.get_room_settings(
                    event.chat.id, event.from_user.id
                )
                for member in getattr(overview, "members", ()):
                    if getattr(member, "status", None) == MemberStatus.ACTIVE:
                        members_by_tg_id[member.telegram_user_id] = member.display_name

        with suppress(Exception):
            admins = await self.bot.get_chat_administrators(event.chat.id)
            if isinstance(admins, (list, tuple)):
                for admin in admins:
                    user = getattr(admin, "user", None)
                    if user is not None and not user.is_bot:
                        members_by_tg_id.setdefault(user.id, user.full_name)

        member_count = len(members_by_tg_id)
        with suppress(Exception):
            raw_count = await self.bot.get_chat_member_count(event.chat.id)
            if isinstance(raw_count, int) and raw_count > 0:
                member_count = max(raw_count - 1, len(members_by_tg_id))

        return member_count, members_by_tg_id

    async def _greet_new_members(
        self, chat_id: int, chat_title: str, users: list[Any]
    ) -> None:
        now = time.monotonic()
        cutoff = now - 30.0
        self._recent_welcomed = {
            key: ts for key, ts in self._recent_welcomed.items() if ts >= cutoff
        }
        mentions: list[str] = []
        for user in users:
            if user is None or user.is_bot:
                continue
            key = (chat_id, user.id)
            if key in self._recent_welcomed:
                continue
            self._recent_welcomed[key] = now
            mentions.append(f'<a href="tg://user?id={user.id}">{escape(user.full_name)}</a>')
        if not mentions:
            return
        await self.bot.send_message(
            chat_id,
            f"👋 Xin chào {', '.join(mentions)} vừa tham gia phòng <b>{escape(chat_title)}</b>!",
        )

    async def _on_my_chat_member(self, event: ChatMemberUpdated) -> None:
        if event.chat.type not in GROUP_CHAT_TYPES:
            return
        old_status = getattr(event.old_chat_member, "status", None)
        new_status = getattr(event.new_chat_member, "status", None)
        if new_status not in {"member", "administrator"}:
            return
        if old_status in {"member", "administrator"}:
            return

        chat_title = event.chat.title or f"Room {event.chat.id}"
        if event.from_user is not None and not event.from_user.is_bot:
            await self._room_service.register_member(
                telegram_chat_id=event.chat.id,
                chat_title=chat_title,
                telegram_user_id=event.from_user.id,
                display_name=event.from_user.full_name,
                username=event.from_user.username,
            )

        member_count, members_by_tg_id = await self._collect_initial_member_summary(event)
        if member_count >= 10:
            members_line = f"• Hiện nhóm đang có <b>{member_count} thành viên</b>."
        elif members_by_tg_id:
            names = ", ".join(escape(name) for name in members_by_tg_id.values())
            if member_count > len(members_by_tg_id):
                members_line = (
                    f"• Hiện nhóm có <b>{member_count} thành viên</b> "
                    f"(đã nhận diện: {names}; các bạn còn lại bấm "
                    "<b>Điểm danh tham gia phòng</b> bên dưới nhé)."
                )
            else:
                members_line = f"• Thành viên hiện có ({len(members_by_tg_id)}): {names}."
        else:
            members_line = f"• Hiện nhóm đang có <b>{member_count} thành viên</b>."

        welcome_text = (
            f"👋 <b>Chào mừng đến với TroMate!</b>\n"
            f"Phòng <b>{escape(chat_title)}</b> đã được kích hoạt để chia tiền "
            "& theo dõi công nợ minh bạch.\n"
            f"{members_line}\n\n"
            "• Các thành viên hãy nhấn <b>Điểm danh tham gia phòng</b> bên dưới "
            "để bot ghi nhận.\n"
            "• Dùng <code>/new Đi chợ 150k</code> hoặc gửi ảnh hóa đơn kèm chú thích "
            "<code>/new</code> để ghi chi tiêu."
        )
        await self.bot.send_message(
            event.chat.id,
            welcome_text,
            reply_markup=self._welcome_card_keyboard(event.chat.id),
        )

    async def _on_room_join(self, callback: CallbackQuery) -> None:
        message = callback.message
        if (
            not isinstance(message, Message)
            or message.chat.type not in GROUP_CHAT_TYPES
            or callback.from_user is None
            or callback.from_user.is_bot
        ):
            await callback.answer("Chỉ dùng được trong nhóm phòng trọ.", show_alert=True)
            return

        await self._room_service.register_member(
            telegram_chat_id=message.chat.id,
            chat_title=message.chat.title or f"Room {message.chat.id}",
            telegram_user_id=callback.from_user.id,
            display_name=callback.from_user.full_name,
            username=callback.from_user.username,
        )
        await callback.answer(
            f"Đã điểm danh {callback.from_user.full_name} vào phòng!",
            show_alert=False,
        )

    async def _on_chat_member(self, event: ChatMemberUpdated) -> None:
        if event.chat.type not in GROUP_CHAT_TYPES:
            return
        user = getattr(event.new_chat_member, "user", None)
        if user is None or user.is_bot:
            return
        old_status = getattr(event.old_chat_member, "status", None)
        new_status = getattr(event.new_chat_member, "status", None)
        if new_status in {"member", "administrator", "creator"} and old_status in {
            "left",
            "kicked",
        }:
            chat_title = event.chat.title or f"Room {event.chat.id}"
            await self._room_service.register_member(
                telegram_chat_id=event.chat.id,
                chat_title=chat_title,
                telegram_user_id=user.id,
                display_name=user.full_name,
                username=user.username,
            )
            await self._greet_new_members(event.chat.id, chat_title, [user])
        elif new_status in {"left", "kicked"} and old_status not in {"left", "kicked"}:
            await self._handle_member_left(event.chat.id, user.id, user.full_name)

    async def _on_new_chat_members(self, message: Message) -> None:
        if message.chat.type not in GROUP_CHAT_TYPES or not message.new_chat_members:
            return
        chat_title = message.chat.title or f"Room {message.chat.id}"
        human_users = [user for user in message.new_chat_members if not user.is_bot]
        for user in human_users:
            await self._room_service.register_member(
                telegram_chat_id=message.chat.id,
                chat_title=chat_title,
                telegram_user_id=user.id,
                display_name=user.full_name,
                username=user.username,
            )
        await self._greet_new_members(message.chat.id, chat_title, human_users)

    async def _on_left_chat_member(self, message: Message) -> None:
        if message.chat.type not in GROUP_CHAT_TYPES or message.left_chat_member is None:
            return
        user = message.left_chat_member
        if user.is_bot:
            return
        await self._handle_member_left(message.chat.id, user.id, user.full_name)

    async def _handle_member_left(
        self, chat_id: int, telegram_user_id: int, display_name: str
    ) -> None:
        result = await self._room_settings_service.handle_telegram_member_left(
            chat_id, telegram_user_id
        )
        if result is None:
            return
        safe_name = escape(display_name or "Thành viên")
        if result.status == MemberStatus.LEFT_PENDING_SETTLEMENT:
            lines = [
                f"👋 <b>{safe_name}</b> đã rời nhóm nhưng vẫn còn công nợ "
                "hoặc khoản chi chưa chốt.",
                "Thành viên này được đánh dấu <i>Chờ tất toán</i> và sẽ không bị chia "
                "vào các khoản chi mới.",
            ]
        else:
            lines = [f"👋 <b>{safe_name}</b> đã rời phòng trọ."]
        if result.new_rep_member_id is not None:
            lines.append("👑 Quyền Trưởng phòng đã được tự động chuyển cho thành viên kế tiếp.")
        await self.bot.send_message(chat_id, "\n".join(lines))

    async def _on_start(self, message: Message) -> None:
        if message.chat.type == "private":
            await message.answer(
                start_text(self.name, self.username),
                reply_markup=self._private_miniapp_keyboard(),
            )
        else:
            await self._ensure_group_member(message)
            await message.answer(
                group_start_text(self.name, self.username, message.chat.id),
                reply_markup=self._group_miniapp_keyboard(message.chat.id),
            )

    def _store_draft(self, draft: ExpenseDraft) -> None:
        if draft.draft_id not in self._drafts and len(self._drafts) >= 1000:
            oldest_id = next(iter(self._drafts))
            del self._drafts[oldest_id]
        self._drafts[draft.draft_id] = draft

    @staticmethod
    def _draft_to_summary(draft: ExpenseDraft) -> DraftSummaryDTO:
        return DraftSummaryDTO(
            draft_id=draft.draft_id,
            description=draft.description,
            total_amount=draft.total_amount,
            payer_name=draft.payer_name,
            category_name=draft.category_name,
            splits=tuple(
                SplitLineDTO(display_name=s.display_name, share_amount=s.share_amount)
                for s in draft.splits
            ),
            room_window_minutes=draft.room_window_minutes,
            auto_confirm_enabled=draft.auto_confirm_enabled,
            manual_reason=draft.manual_reason,
            extraction_source=draft.extraction_source,
        )

    async def _on_new_expense(self, message: Message, command: CommandObject) -> None:
        if message.chat.type not in {"group", "supergroup"}:
            await message.answer(
                "Lệnh /new chỉ dùng trong nhóm chat phòng trọ.\n"
                "Ví dụ: <code>/new Đi chợ 150k chia tao với Nam</code>"
            )
            return

        if message.from_user is None:
            return

        raw_text = (command.args or "").strip()
        if not raw_text:
            await message.answer(
                "Vui lòng nhập nội dung chi tiêu sau lệnh /new.\n"
                "Ví dụ: <code>/new Đi chợ 150k chia tao với Nam</code>"
            )
            return

        try:
            draft = await self._expense_service.prepare_expense_draft(
                telegram_chat_id=message.chat.id,
                chat_title=message.chat.title or f"Room {message.chat.id}",
                telegram_user_id=message.from_user.id,
                sender_display_name=message.from_user.full_name,
                sender_username=message.from_user.username,
                text=raw_text,
            )
        except ServiceError as exc:
            await message.answer(f"⚠️ Không thể ghi nhận chi tiêu: {escape(exc.message)}")
            return

        if draft is None:
            await message.answer(
                "⚠️ Không nhận diện được số tiền hợp lệ.\n"
                "Ví dụ: <code>/new Tiền điện 650k chia đều cả phòng</code>"
            )
            return

        self._store_draft(draft)
        summary = self._draft_to_summary(draft)
        await message.answer(
            render_draft_summary_html(summary),
            reply_markup=build_draft_summary_keyboard(summary),
        )
        await self._record_usage_event(
            "BOT_EXPENSE_LOG",
            telegram_chat_id=message.chat.id,
            telegram_user_id=message.from_user.id,
        )

    async def _on_new_photo_expense(self, message: Message) -> None:
        caption = (message.caption or "").strip()
        if not caption:
            return
        cmd_token, *rest = caption.split(maxsplit=1)
        cmd_token = cmd_token.lower()
        if cmd_token != "/new" and not cmd_token.startswith("/new@"):
            return
        if "@" in cmd_token and self.username:
            target_bot = cmd_token.split("@", 1)[1]
            if target_bot != self.username.lower():
                return

        if message.chat.type not in GROUP_CHAT_TYPES:
            await message.answer(
                "Lệnh /new kèm ảnh hóa đơn chỉ dùng trong nhóm chat phòng trọ."
            )
            return
        if message.from_user is None or not message.photo:
            return

        await self._ensure_group_member(message)
        photo = message.photo[-1]
        try:
            file_info = await self.bot.get_file(photo.file_id)
            buf = io.BytesIO()
            await self.bot.download_file(file_info.file_path, destination=buf)
            image_bytes = buf.getvalue()
        except Exception:
            logger.exception("Failed to download receipt photo from Telegram")
            await message.answer("⚠️ Không thể tải ảnh hóa đơn từ Telegram. Vui lòng thử lại.")
            return

        try:
            # Reading a photo can take half a minute, so keep "typing…" visible meanwhile.
            async with ChatActionSender.typing(bot=self.bot, chat_id=message.chat.id):
                scan = await self._bill_service.scan_receipt(
                    message.chat.id,
                    message.from_user.id,
                    image_bytes,
                    "image/jpeg",
                    caption=rest[0] if rest else "",
                )
        except ServiceError as exc:
            # The quota message carries the reset date (UC01-AF02).
            await message.answer(
                f"⚠️ {escape(exc.message)}\n"
                "Bạn vẫn có thể ghi bằng chữ: <code>/new Đi chợ 150k chia tao với Nam</code>"
            )
            return

        await self._record_usage_event(
            "IMAGE_SCAN",
            telegram_chat_id=message.chat.id,
            telegram_user_id=message.from_user.id,
        )

        retry = "hoặc nhập bằng chữ: <code>/new Nội dung Số_tiền</code>"
        if scan.status == "UNREADABLE":
            reason = scan.warnings[0] if scan.warnings else "Ảnh bị mờ, tối hoặc bị cắt."
            await message.answer(
                f"⚠️ Không đọc được hóa đơn. {escape(reason)}\n"
                "Cần nhìn rõ <b>tổng tiền</b>, tên cửa hàng và các món. Hãy gửi lại ảnh rõ hơn "
                f"của hóa đơn này kèm <code>/new</code>, {retry}"
            )
            return
        if scan.status == "NOT_EXPENSE_DOC":
            await message.answer(
                "⚠️ Không tìm thấy hóa đơn trong ảnh này. Chưa có khoản chi nào được ghi.\n"
                f"Hãy gửi ảnh hóa đơn kèm <code>/new</code>, {retry}"
            )
            return
        if scan.document_type in {"ELECTRICITY_METER", "WATER_METER"}:
            await message.answer(
                "⚠️ Đây là ảnh đồng hồ điện/nước, không phải hóa đơn. "
                "Chưa có khoản chi nào được ghi.\n"
                "Trưởng phòng có thể nhập chỉ số ở mục <b>Ghi hóa đơn chủ trọ</b> trong Mini App."
            )
            return

        await self._propose_receipt_draft(
            message, scan.attachment_id, scans_remaining=scan.scans_remaining
        )

    async def _propose_receipt_draft(
        self,
        message: Message,
        attachment_id: uuid.UUID,
        *,
        reply: str | None = None,
        scans_remaining: int | None = None,
    ) -> None:
        """Show the receipt draft for review, or ask for the value that is still missing."""

        try:
            draft = await self._bill_service.create_receipt_draft(
                message.chat.id, message.from_user.id, attachment_id, reply=reply
            )
        except ServiceError as exc:
            if exc.code == "RECEIPT_TOTAL_REQUIRED":
                question = "Trả lời tin nhắn này bằng tổng tiền (VND), ví dụ: 240k"
            elif exc.code == "RECEIPT_CAPTION_INVALID":
                question = (
                    "Trả lời tin nhắn này bằng nội dung và người cùng chia, "
                    "ví dụ: Đi chợ chia tao với Nam"
                )
            else:
                await message.answer(f"⚠️ Không thể tạo bản nháp từ hóa đơn: {escape(exc.message)}")
                return
            # The attachment id lets the answer reuse this scan (UC03a-AF02).
            await message.answer(
                f"UC03a {attachment_id}\n⚠️ {escape(exc.message)}\n{question}",
                reply_markup=ForceReply(force_reply=True, selective=True),
                reply_parameters=message.as_reply_parameters(),
            )
            return

        edit_url = (
            f"https://t.me/{self.username or 'your_bot'}?startapp="
            f"draft_{draft.expense_id.hex}_{message.chat.id}"
        )
        sent = await message.answer(
            render_receipt_draft_html(draft, scans_remaining),
            reply_markup=build_receipt_draft_keyboard(draft.expense_id, edit_url),
            reply_parameters=message.as_reply_parameters(),
        )
        try:
            await self._bill_service.attach_draft_card(
                message.chat.id, message.from_user.id, draft.expense_id, sent.message_id
            )
        except ServiceError:
            # The creator can already have shared or cancelled the draft.
            logger.info("Draft %s changed before its card was linked", draft.expense_id)
        await self._record_usage_event(
            "BOT_EXPENSE_LOG",
            telegram_chat_id=message.chat.id,
            telegram_user_id=message.from_user.id,
        )

    async def _on_receipt_reply(self, message: Message) -> None:
        prompt = message.reply_to_message
        if message.from_user is None or prompt.from_user is None:
            return
        if prompt.from_user.id != self.bot.id:
            return
        try:
            attachment_id = uuid.UUID(prompt.text.split()[1])
        except (IndexError, ValueError):
            return
        await self._propose_receipt_draft(message, attachment_id, reply=message.text)

    async def _on_db_draft_action(self, callback: CallbackQuery) -> None:
        parts = (callback.data or "").split(":")
        if len(parts) != 3 or parts[0] != "dbdraft":
            return
        _, action, raw_id = parts
        try:
            draft_id = uuid.UUID(raw_id)
        except ValueError:
            await callback.answer("Yêu cầu không hợp lệ.", show_alert=True)
            return

        message = callback.message
        if not isinstance(message, Message) or callback.from_user is None:
            return

        if action == "cancel":
            try:
                await self._bill_service.discard_draft(
                    message.chat.id, callback.from_user.id, draft_id
                )
            except ServiceError as exc:
                await callback.answer(exc.message[:200], show_alert=True)
                return
            await message.edit_text(
                "🗑️ Đã hủy bản nháp hóa đơn. Không có khoản chi nào được lưu.",
                reply_markup=None,
            )
            await callback.answer("Đã hủy.")
            return

        if action == "share":
            try:
                await self._bill_service.share_draft(
                    message.chat.id, callback.from_user.id, draft_id
                )
            except ServiceError as exc:
                await callback.answer(exc.message[:200], show_alert=True)
                return
            await callback.answer("Đã chia sẻ khoản chi.")
            await self.publish_expense(
                draft_id,
                message.chat.id,
                callback.from_user.id,
                fallback=message.message_id,
            )
            return

        await callback.answer("Thao tác không hợp lệ.", show_alert=True)

    async def _edit_draft_message(
        self, message: Message, text: str, reply_markup: InlineKeyboardMarkup
    ) -> None:
        try:
            await message.edit_text(text, reply_markup=reply_markup)
        except TelegramBadRequest as exc:
            if "not modified" not in exc.message.lower():
                raise

    async def _on_draft_action(self, callback: CallbackQuery) -> None:
        parts = (callback.data or "").split(":")
        if len(parts) not in {3, 4} or parts[0] != "draft":
            return
        action = parts[1]
        raw_id = parts[2]
        raw_idx = parts[3] if len(parts) == 4 else None
        try:
            draft_id = uuid.UUID(raw_id)
        except ValueError:
            await callback.answer("Yêu cầu không hợp lệ.", show_alert=True)
            return

        if not isinstance(callback.message, Message) or callback.from_user is None:
            return

        draft = self._drafts.get(draft_id)
        if draft is None:
            await callback.answer("Bản nháp đã hết hạn hoặc đã xử lý.", show_alert=True)
            return

        if callback.from_user.id != draft.creator_telegram_user_id:
            await callback.answer(
                "Chỉ người tạo khoản chi mới được thao tác trên bản nháp này.",
                show_alert=True,
            )
            return

        if action == "off":
            updated = draft.with_auto_confirm_disabled()
            self._store_draft(updated)
            summary = self._draft_to_summary(updated)
            await self._edit_draft_message(
                callback.message,
                render_draft_summary_html(summary),
                build_draft_summary_keyboard(summary),
            )
            await callback.answer("Đã tắt tự động xác nhận.")
            return

        if action == "cancel":
            self._drafts.pop(draft_id, None)
            await callback.message.edit_text(
                "🗑️ Đã hủy ghi nhận khoản chi. Không có dữ liệu nào được lưu.",
                reply_markup=None,
            )
            await callback.answer("Đã hủy.")
            return

        if action in {"edit", "menu"}:
            summary = self._draft_to_summary(draft)
            await self._edit_draft_message(
                callback.message,
                render_draft_edit_menu_html(summary),
                build_draft_edit_menu_keyboard(draft_id),
            )
            await callback.answer()
            return

        if action == "back":
            summary = self._draft_to_summary(draft)
            await self._edit_draft_message(
                callback.message,
                render_draft_summary_html(summary),
                build_draft_summary_keyboard(summary),
            )
            await callback.answer()
            return

        if action == "text":
            participants = ", ".join(s.display_name for s in draft.splits)
            await callback.answer()
            await callback.message.answer(
                f"UC01 {draft_id}\n"
                "Nhập lại nội dung khoản chi để cập nhật bản nháp:\n"
                f"• Nội dung: {escape(draft.description)}\n"
                f"• Số tiền: {draft.total_amount:,}đ\n"
                f"• Danh mục: {escape(draft.category_name)}\n"
                f"• Người tham gia: {escape(participants)}",
                reply_markup=ForceReply(force_reply=True),
            )
            return

        if action == "cat":
            categories = await self._expense_service.list_room_categories(draft.room_id)
            await self._edit_draft_message(
                callback.message,
                "🏷️ <b>Chọn danh mục mới cho bản nháp:</b>",
                build_draft_category_keyboard(draft_id, categories, draft.category_id),
            )
            await callback.answer()
            return

        if action == "sc":
            if raw_idx is None:
                await callback.answer("Yêu cầu không hợp lệ.", show_alert=True)
                return
            try:
                idx = int(raw_idx)
            except ValueError:
                await callback.answer("Yêu cầu không hợp lệ.", show_alert=True)
                return
            categories = await self._expense_service.list_room_categories(draft.room_id)
            if idx < 0 or idx >= len(categories):
                await callback.answer("Danh mục không hợp lệ.", show_alert=True)
                return
            cat_id, cat_name, _ = categories[idx]
            updated = draft.with_category(cat_id, cat_name)
            self._store_draft(updated)
            summary = self._draft_to_summary(updated)
            await self._edit_draft_message(
                callback.message,
                render_draft_edit_menu_html(summary),
                build_draft_edit_menu_keyboard(draft_id),
            )
            await callback.answer(f"Đã đổi danh mục: {cat_name}")
            return

        if action == "mem":
            members = await self._expense_service.list_room_active_members(draft.room_id)
            selected_amounts = {s.member_id: s.share_amount for s in draft.splits}
            await self._edit_draft_message(
                callback.message,
                f"👥 <b>Chọn người tham gia (chia đều {draft.total_amount:,}đ):</b>",
                build_draft_members_keyboard(draft_id, members, selected_amounts),
            )
            await callback.answer()
            return

        if action == "sm":
            if raw_idx is None:
                await callback.answer("Yêu cầu không hợp lệ.", show_alert=True)
                return
            try:
                idx = int(raw_idx)
            except ValueError:
                await callback.answer("Yêu cầu không hợp lệ.", show_alert=True)
                return
            members = await self._expense_service.list_room_active_members(draft.room_id)
            if idx < 0 or idx >= len(members):
                await callback.answer("Thành viên không hợp lệ.", show_alert=True)
                return
            member_id, member_name, _ = members[idx]
            try:
                updated = draft.with_toggled_participant(member_id, member_name)
            except ServiceError as exc:
                await callback.answer(exc.message[:200], show_alert=True)
                return
            self._store_draft(updated)
            selected_amounts = {s.member_id: s.share_amount for s in updated.splits}
            await self._edit_draft_message(
                callback.message,
                f"👥 <b>Chọn người tham gia (chia đều {updated.total_amount:,}đ):</b>",
                build_draft_members_keyboard(draft_id, members, selected_amounts),
            )
            await callback.answer("Đã cập nhật người tham gia.")
            return

        if action == "share":
            self._drafts.pop(draft_id, None)
            try:
                await self._expense_service.share_expense_draft(
                    draft, card_message_id=callback.message.message_id
                )
            except ServiceError as exc:
                self._store_draft(draft)
                await callback.answer(
                    f"⚠️ Không thể chia sẻ khoản chi: {exc.message}"[:200],
                    show_alert=True,
                )
                return
            except Exception:
                self._store_draft(draft)
                raise

            self.wake_delivery()
            await callback.answer("Đã chia sẻ khoản chi.")
            return

        await callback.answer("Thao tác không hợp lệ.", show_alert=True)

    async def _on_draft_edit_reply(self, message: Message) -> None:
        prompt = message.reply_to_message
        if prompt is None or not prompt.text:
            return
        if prompt.from_user is not None and prompt.from_user.id != self.bot.id:
            return

        first_line = prompt.text.splitlines()[0]
        tokens = first_line.split()
        if len(tokens) < 2:
            return
        try:
            draft_id = uuid.UUID(tokens[1])
        except ValueError:
            return

        existing = self._drafts.get(draft_id)
        if existing is None:
            await message.answer("Bản nháp đã hết hạn hoặc đã xử lý.")
            return
        if message.from_user is None or message.from_user.id != existing.creator_telegram_user_id:
            await message.answer("Chỉ người tạo khoản chi mới được chỉnh sửa bản nháp này.")
            return

        raw_text = (message.text or "").strip()
        if not raw_text:
            await message.answer(
                "⚠️ Vui lòng nhập nội dung chi tiêu hợp lệ.\n"
                "Ví dụ: <code>Đi chợ 200k chia tao với Nam</code>"
            )
            return

        try:
            new_draft = await self._expense_service.prepare_expense_draft(
                telegram_chat_id=existing.telegram_chat_id,
                chat_title=existing.chat_title,
                telegram_user_id=existing.creator_telegram_user_id,
                sender_display_name=existing.creator_display_name,
                sender_username=existing.creator_username,
                text=raw_text,
                source_type=existing.source_type,
            )
        except ServiceError as exc:
            await message.answer(f"⚠️ Không thể cập nhật bản nháp: {escape(exc.message)}")
            return

        if new_draft is None:
            await message.answer(
                "⚠️ Không nhận diện được số tiền hợp lệ.\n"
                "Ví dụ: <code>Tiền điện 650k chia đều cả phòng</code>"
            )
            return

        updated = replace(new_draft, draft_id=draft_id)
        if not existing.auto_confirm_enabled and existing.manual_reason == "CREATOR_DISABLED":
            updated = updated.with_auto_confirm_disabled()
        self._store_draft(updated)
        summary = self._draft_to_summary(updated)
        await message.answer(
            render_draft_summary_html(summary),
            reply_markup=build_draft_summary_keyboard(summary),
        )

    async def _on_balance(self, message: Message) -> None:
        await self._ensure_group_member(message)
        await message.answer(**await self._balance_reply(message.chat.id, message.chat.type))

    async def _on_debts(self, message: Message) -> None:
        if message.chat.type not in GROUP_CHAT_TYPES:
            await message.answer("Dùng /debts trong nhóm phòng trọ để xem chi tiết thanh toán.")
            return
        if message.from_user is None:
            return
        await self._ensure_group_member(message)
        try:
            plan = await self._settlement_service.get_settlement_plan(
                message.chat.id, message.from_user.id
            )
        except ServiceError as exc:
            await message.answer(f"⚠️ Chưa tải được kế hoạch thanh toán: {escape(exc.message)}")
            return

        lines = [f"💳 <b>Tình hình công nợ phòng {escape(plan.room_name)}</b>"]
        if plan.is_settled and not plan.pending_payments:
            lines.append("Mọi người đã cân bằng, không ai nợ ai. ✅")
        else:
            if plan.suggested_transfers:
                lines.append("<b>Gợi ý thanh toán tối ưu:</b>")
                for t in plan.suggested_transfers:
                    lines.append(
                        f"• {escape(t.from_name)} → {escape(t.to_name)}: "
                        f"<b>{format_vnd(t.amount)}</b>"
                    )
            if plan.pending_payments:
                lines.append("")
                lines.append("<b>Giao dịch đang chờ xử lý:</b>")
                for p in plan.pending_payments:
                    status_label = (
                        "Đã chuyển (chờ xác nhận)"
                        if p.status == "PAID"
                        else "Chờ chuyển khoản"
                    )
                    lines.append(
                        f"• {escape(p.payer_name)} → {escape(p.recipient_name)}: "
                        f"{format_vnd(p.amount)} ({status_label})"
                    )
        if plan.unconfirmed_expense_count > 0:
            lines.append(
                f"\n<i>Lưu ý: còn {plan.unconfirmed_expense_count} khoản chi chưa xác nhận.</i>"
            )

        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="💳 Thanh toán VietQR trong Mini App",
                        url=miniapp_direct_link(self.username, message.chat.id),
                    )
                ]
            ]
        )
        await message.answer("\n".join(lines), reply_markup=keyboard)

    async def _on_window(self, message: Message) -> None:
        if message.chat.type not in GROUP_CHAT_TYPES:
            await message.answer("Dùng /window trong nhóm phòng trọ để xem cài đặt xác nhận.")
            return
        if message.from_user is None:
            return
        await self._ensure_group_member(message)
        try:
            overview = await self._room_settings_service.get_room_settings(
                message.chat.id, message.from_user.id
            )
        except ServiceError as exc:
            await message.answer(f"⚠️ Chưa tải được cài đặt phòng: {escape(exc.message)}")
            return

        if overview.review_timeout_minutes is None:
            window_label = "Chưa thiết lập (xác nhận thủ công)"
        elif overview.review_timeout_minutes % (24 * 60) == 0:
            window_label = f"{overview.review_timeout_minutes // (24 * 60)} ngày"
        elif overview.review_timeout_minutes % 60 == 0:
            window_label = f"{overview.review_timeout_minutes // 60} giờ"
        else:
            window_label = f"{overview.review_timeout_minutes} phút"

        lines = [
            f"⚙️ <b>Cài đặt phòng {escape(overview.name)}</b>",
            f"• Thời gian tự động xác nhận: <b>{window_label}</b>",
        ]
        if overview.active_vote is not None:
            ends_str = overview.active_vote.ends_at.astimezone(VIETNAM_TZ).strftime("%d/%m %H:%M")
            voted_cnt = overview.active_vote.voted_member_count
            total_cnt = overview.active_vote.active_member_count
            lines.append(
                f"• 🗳️ Đang có cuộc bình chọn mở đến {ends_str} "
                f"({voted_cnt}/{total_cnt} đã bỏ phiếu)."
            )
        elif overview.active_change_request is not None:
            ends_str = overview.active_change_request.ends_at.astimezone(
                VIETNAM_TZ
            ).strftime("%d/%m %H:%M")
            lines.append(
                f"• 📝 Đang có đề xuất đổi thời gian (đến {ends_str}): "
                f"{overview.active_change_request.agreement_count}/"
                f"{overview.active_change_request.required_count} ủng hộ."
            )
        elif overview.cooldown_until is not None:
            cd_str = overview.cooldown_until.astimezone(VIETNAM_TZ).strftime("%d/%m/%Y %H:%M")
            lines.append(f"• ⏳ Thời gian chờ đề xuất mới đến {cd_str}.")

        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="⚙️ Quản lý trong Mini App",
                        url=miniapp_direct_link(self.username, message.chat.id),
                    )
                ]
            ]
        )
        await message.answer("\n".join(lines), reply_markup=keyboard)

    async def _on_app(self, message: Message) -> None:
        if message.chat.type == "private":
            await message.answer(
                "Mở TroMate Mini App bằng nút bên dưới.",
                reply_markup=self._private_miniapp_keyboard(),
            )
        else:
            await self._ensure_group_member(message)
            await self._record_usage_event(
                "MINIAPP_OPEN",
                telegram_chat_id=message.chat.id,
                telegram_user_id=message.from_user.id if message.from_user else None,
            )
            await message.answer(
                f"Mở TroMate Mini App: {miniapp_direct_link(self.username, message.chat.id)}",
                reply_markup=self._group_miniapp_keyboard(message.chat.id),
            )

    async def _on_help(self, message: Message) -> None:
        await message.answer(help_text(self.name))

    async def _on_slow(self, message: Message) -> None:
        await asyncio.sleep(2)
        await message.answer("Slow handler finished after 2 seconds.")

    async def _on_callback(self, callback: CallbackQuery) -> None:
        message = callback.message
        if not isinstance(message, Message):
            await callback.answer()
            return
        # handle_update already confirmed overdue expenses of this group before dispatching.
        reply = await self._balance_reply(message.chat.id, message.chat.type)
        try:
            await message.edit_text(**reply)
        except TelegramBadRequest as exc:
            if "not modified" not in exc.message.lower():
                raise
        await callback.answer("Đã cập nhật số dư")

    async def _on_review(self, callback: CallbackQuery) -> None:
        message = callback.message
        if not isinstance(message, Message):
            await callback.answer("Expense card unavailable.", show_alert=True)
            return
        try:
            _, action, raw_id, revision = (callback.data or "").split(":")
            expense_id, version = uuid.UUID(raw_id), int(revision)
            if action not in {"agree", "share"}:
                raise ConflictError("Hãy dùng thẻ mới nhất để thực hiện thao tác này.")
            await self._expense_service.review(
                expense_id=expense_id,
                version=version,
                action=action,
                telegram_chat_id=message.chat.id,
                telegram_user_id=callback.from_user.id,
            )
        except ConflictError as exc:
            await callback.answer(exc.message, show_alert=True)
            await self.publish_expense(
                uuid.UUID(raw_id),
                message.chat.id,
                callback.from_user.id,
                fallback=message.message_id,
            )
            return
        except (ValueError, ServiceError) as exc:
            await callback.answer(
                exc.message if isinstance(exc, ServiceError) else "Nút này đã cũ.", show_alert=True
            )
            return
        await callback.answer()
        self.wake_delivery()

    def _expense_url(self, expense_id, chat_id, version):
        return f"https://t.me/{self.username}?startapp=expense_{expense_id.hex}_{chat_id}_{version}"

    async def publish_expense(self, expense_id, chat_id, user_id, *, fallback=None):
        await self._expense_service.queue_refresh(expense_id, chat_id, user_id, fallback)
        self.wake_delivery()

    def _review_card(self, chat_id: int, review: ExpenseReview) -> ConfirmationCardDTO:
        return ConfirmationCardDTO(
            miniapp_edit_url=self._expense_url(review.expense_id, chat_id, review.version),
            split_method=review.split_type.value,
            balances=review.balances,
            rejection=review.rejection,
            expense_id=review.expense_id,
            version=review.version,
            description=review.description,
            total_amount=review.total_amount,
            payer_name=review.payer_name,
            category_name=review.category_name,
            status=review.status.value,
            splits=tuple(
                SplitLineDTO(
                    s.display_name,
                    s.share_amount,
                    s.decision.value if s.decision else "PENDING",
                    s.telegram_user_id,
                )
                for s in review.splits
            ),
            review_deadline=review.review_deadline,
            agreed_count=review.agreed_count,
            voter_count=review.voter_count,
            payer_decision=review.payer_decision.value if review.payer_decision else "PENDING",
        )

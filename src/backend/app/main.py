from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse

from app.adapters.image_ocr import ImageOCRAdapter
from app.adapters.image_store import create_image_store
from app.adapters.vietqr import VietQRAdapter
from app.api import bills, health, mini_app, operator, rooms, settlement
from app.api.webhook import create_router as create_webhook_router
from app.bots.base import BotEngine
from app.bots.factory import create_engine
from app.bots.telegram_notifier import TelegramSchedulerNotifier
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import dispose_engine, warmup_engine
from app.services.balance_service import BalanceService
from app.services.bill_and_draft_service import BillAndDraftService
from app.services.operator_service import OperatorService
from app.services.room_settings_service import RoomSettingsService
from app.services.scheduler_service import SchedulerService
from app.services.settlement_service import SettlementService

WEB_DIR = Path(__file__).resolve().parent / "web"

logger = logging.getLogger(__name__)


def log_duration_settings(settings: Settings) -> None:
    """Log the active time durations (SCRUM-138), flagging any non-production value."""

    values = " ".join(f"{name}={value}" for name, value in settings.duration_values().items())
    logger.info("Duration settings (minutes, APP_ENV=%s): %s", settings.app_env, values)
    changed = settings.non_production_durations()
    if changed:
        logger.warning(
            "Non-production durations in effect: %s", ", ".join(name.upper() for name in changed)
        )


async def miniapp_page() -> FileResponse:
    return FileResponse(WEB_DIR / "miniapp.html", media_type="text/html")


async def operator_page() -> FileResponse:
    return FileResponse(WEB_DIR / "operator.html", media_type="text/html")


async def root() -> RedirectResponse:
    return RedirectResponse(url="/docs")


def create_app(
    settings: Settings | None = None,
    engine: BotEngine | None = None,
    balance_service: BalanceService | None = None,
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging(settings.log_level)
        log_duration_settings(settings)
        if settings.app_env != "test":
            await warmup_engine()
        bot_engine = engine or create_engine(settings)
        await bot_engine.startup()
        app.state.bot_engine = bot_engine
        if settings.app_env != "test":
            app.state.scheduler_service.start_background_loop(
                settings.scheduler_poll_interval_seconds
            )
        try:
            yield
        finally:
            await app.state.scheduler_service.stop_background_loop()
            await bot_engine.shutdown()
            await dispose_engine()

    app = FastAPI(
        title="TroMate Backend",
        version="0.3.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.balance_service = balance_service or BalanceService()

    image_store = create_image_store(
        backend=settings.image_storage_backend,
        local_root=settings.local_storage_dir,
        r2_endpoint_url=settings.r2_endpoint_url,
        r2_access_key_id=settings.r2_access_key_id,
        r2_secret_access_key=settings.r2_secret_access_key,
        r2_bucket_name=settings.r2_bucket_name,
    )
    image_ocr = ImageOCRAdapter(
        api_key=settings.gemini_api_key,
        receipt_model=settings.gemini_model,
        meter_model=settings.gemini_meter_model,
    )
    vietqr_adapter = VietQRAdapter()
    notifier = TelegramSchedulerNotifier(
        bot_provider=lambda: getattr(app.state, "bot_engine", None)
    )
    settlement_service = SettlementService(
        qr_generator=vietqr_adapter,
        image_store=image_store,
        notifier=notifier,
    )
    room_settings_service = RoomSettingsService(durations=settings)
    bill_and_draft_service = BillAndDraftService(
        ocr_adapter=image_ocr,
        image_store=image_store,
    )
    operator_service = OperatorService(
        jwt_secret=settings.operator_jwt_secret,
        session_ttl_minutes=settings.operator_session_ttl_minutes,
    )
    scheduler_service = SchedulerService(
        durations=settings,
        notifier=notifier,
    )

    app.state.image_store = image_store
    app.state.image_ocr = image_ocr
    app.state.vietqr_adapter = vietqr_adapter
    app.state.settlement_service = settlement_service
    app.state.room_settings_service = room_settings_service
    app.state.bill_and_draft_service = bill_and_draft_service
    app.state.operator_service = operator_service
    app.state.scheduler_service = scheduler_service

    app.include_router(health.router)
    app.include_router(mini_app.router, prefix="/api/miniapp")
    app.include_router(settlement.router, prefix="/api/miniapp")
    app.include_router(rooms.router, prefix="/api/miniapp")
    app.include_router(bills.router, prefix="/api/miniapp")
    app.include_router(operator.router, prefix="/api/operator")
    app.include_router(create_webhook_router(settings))
    app.add_api_route("/miniapp", miniapp_page, methods=["GET"], include_in_schema=False)
    app.add_api_route("/operator", operator_page, methods=["GET"], include_in_schema=False)
    app.add_api_route("/", root, methods=["GET"], include_in_schema=False)
    return app


app = create_app()

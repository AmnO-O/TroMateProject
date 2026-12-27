# ruff: noqa: E402
from __future__ import annotations

import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123456:TEST_TOKEN")
os.environ.setdefault("TELEGRAM_WEBHOOK_SECRET", "test-secret-0123456789abcdef")
os.environ.setdefault("PUBLIC_BASE_URL", "http://testserver")
os.environ.setdefault("BOT_LIBRARY", "ptb")
os.environ.setdefault("AUTO_SET_WEBHOOK", "false")

import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.bots.base import BotEngine
from app.core import config
from app.core.config import Settings
from app.db import session as db_session
from app.main import create_app
from tests.helpers import TEST_BOT_TOKEN, TEST_WEBHOOK_SECRET

TESTS_DIR = Path(__file__).resolve().parent
# These suites talk to PostgreSQL or to the running application on purpose.
CONNECTED_SUITES = (TESTS_DIR / "db", TESTS_DIR / "system")


def _clear_settings_caches() -> None:
    config.get_settings.cache_clear()
    config.get_duration_settings.cache_clear()
    config.get_database_settings.cache_clear()


@pytest.fixture(autouse=True)
def isolate_unit_test(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Keep unit tests away from the developer's ``.env``, the database and the network.

    ``.env`` holds real credentials and shortened test durations. A connection attempt is recorded
    and fails the test at the end, because the code under test may catch the error itself.
    """

    if any(suite in request.path.parents for suite in CONNECTED_SUITES):
        yield
        return

    for cls in (config.DatabaseSettings, config.DurationSettings, config.Settings):
        monkeypatch.setitem(cls.model_config, "env_file", None)
    for name in ("DATABASE_URL", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for name in config.DurationSettings.duration_field_names():
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setattr(db_session, "_engine", None)
    monkeypatch.setattr(db_session, "_session_factory", None)
    _clear_settings_caches()

    attempts: list[str] = []
    if request.node.get_closest_marker("live_network") is None:
        original_connect = socket.socket.connect
        original_getaddrinfo = socket.getaddrinfo
        original_socketpair = socket.socketpair

        def socketpair(*args: Any, **kwargs: Any) -> Any:
            # Windows implements socketpair with an internal loopback connection.
            # Let asyncio create its wakeup pair without allowing application I/O.
            with monkeypatch.context() as internal:
                internal.setattr(socket.socket, "connect", original_connect)
                return original_socketpair(*args, **kwargs)

        def connect(self: socket.socket, address: Any) -> None:
            if self.family in (socket.AF_INET, socket.AF_INET6):
                attempts.append(f"connect to port {address[1]}")
                raise ConnectionRefusedError("Unit tests must not open network connections")
            original_connect(self, address)

        def getaddrinfo(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
            if host not in (None, "localhost", "127.0.0.1", "::1"):
                attempts.append(f"look up a host for port {port}")
                raise socket.gaierror("Unit tests must not look up hosts")
            return original_getaddrinfo(host, port, *args, **kwargs)

        monkeypatch.setattr(socket.socket, "connect", connect)
        monkeypatch.setattr(socket.socket, "connect_ex", connect)
        monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
        monkeypatch.setattr(socket, "socketpair", socketpair)

    yield
    _clear_settings_caches()
    if attempts:
        pytest.fail(f"The unit test tried to use the network: {', '.join(attempts)}")


def pytest_addoption(parser):
    parser.addoption(
        "--run-db-tests",
        action="store_true",
        default=False,
        help="Allow integration tests to erase the disposable TEST_DATABASE_URL public schema.",
    )


class FakeEngine(BotEngine):
    name = "fake"

    def __init__(self) -> None:
        self.username = "fake_bot"
        self.started = False
        self.stopped = False
        self.updates: list[dict[str, Any]] = []

    async def startup(self) -> None:
        self.started = True

    async def shutdown(self) -> None:
        self.stopped = True

    async def handle_update(self, payload: dict[str, Any]) -> None:
        self.updates.append(payload)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        app_env="test",
        public_base_url="http://testserver",
        auto_set_webhook=False,
        bot_library="ptb",
        telegram_bot_token=TEST_BOT_TOKEN,
        telegram_webhook_secret=TEST_WEBHOOK_SECRET,
    )


@pytest.fixture
def fake_engine() -> FakeEngine:
    return FakeEngine()


@pytest.fixture
def app(settings: Settings, fake_engine: FakeEngine):
    return create_app(settings=settings, engine=fake_engine)


@pytest.fixture
async def client(app):
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as http_client:
            yield http_client


@pytest.fixture
def webhook_headers(settings: Settings) -> dict[str, str]:
    return {
        "X-Telegram-Bot-Api-Secret-Token": settings.telegram_webhook_secret,
        "Content-Type": "application/json",
    }

"""Run the unmodified TroMate app against the local stand-ins of the system tests.

    python tests/system/app_server.py migrate    # alembic upgrade head
    python tests/system/app_server.py serve      # uvicorn app.main:app

Only the network edge is redirected: ``api.telegram.org`` and Gemini go to
``SYSTEM_TEST_UPSTREAM``, and any other outgoing HTTP request fails. Everything inside ``app/`` is
the release code. The parent process stops the server by closing its stdin, so uvicorn shuts down
normally and coverage data is written.
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
GEMINI_HOST = "generativelanguage.googleapis.com"


def _ignore_dotenv() -> None:
    """The developer's ``.env`` holds real credentials, so the app under test never reads it."""

    from app.core import config

    for cls in (config.DatabaseSettings, config.DurationSettings, config.Settings):
        cls.model_config["env_file"] = None


def _redirect_network(upstream: str) -> None:
    import httpx
    from aiogram.client.session.base import BaseSession
    from aiogram.client.telegram import TelegramAPIServer

    telegram = TelegramAPIServer.from_base(upstream)
    original_init = BaseSession.__init__

    def init(self, api=telegram, *args, **kwargs):
        original_init(self, api, *args, **kwargs)

    BaseSession.__init__ = init

    original_send = httpx.AsyncHTTPTransport.handle_async_request
    base = httpx.URL(upstream)

    async def send(self, request):
        if request.url.host != GEMINI_HOST:
            raise httpx.ConnectError(f"System tests block requests to {request.url.host}")
        request.url = request.url.copy_with(scheme=base.scheme, host=base.host, port=base.port)
        return await original_send(self, request)

    httpx.AsyncHTTPTransport.handle_async_request = send


def _migrate() -> None:
    from alembic.config import Config

    from alembic import command

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(config, "head")


def _serve() -> None:
    import uvicorn

    _redirect_network(os.environ["SYSTEM_TEST_UPSTREAM"])
    server = uvicorn.Server(
        uvicorn.Config(
            "app.main:app",
            host="127.0.0.1",
            port=int(os.environ["PORT"]),
            timeout_graceful_shutdown=5,
        )
    )

    def stop_with_parent() -> None:
        sys.stdin.read()  # returns when the test process closes the pipe or dies
        server.should_exit = True

    threading.Thread(target=stop_with_parent, daemon=True).start()
    server.run()


if __name__ == "__main__":
    sys.path[0] = str(BACKEND_DIR)  # instead of tests/system, whose names must not shadow modules
    _ignore_dotenv()
    {"migrate": _migrate, "serve": _serve}[sys.argv[1]]()

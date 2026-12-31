"""Fixtures of the system tests. Run them with ``python -m tests.system`` (see README)."""

from __future__ import annotations

import contextlib
import html
import json
import os
import re
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright", reason="uv sync --extra all --group system")

from playwright.sync_api import Browser, Page, Route, expect, sync_playwright  # noqa: E402

from tests.system.fakes import FakeUpstream  # noqa: E402
from tests.system.features import FEATURES, RELEASE_USE_CASES  # noqa: E402
from tests.system.harness import (  # noqa: E402
    BACKEND_DIR,
    AppServer,
    Database,
    Member,
    Postgres,
    System,
)

OUTPUT = Path(os.environ.get("SYSTEM_TEST_OUTPUT", BACKEND_DIR / "system-test-results")).resolve()
_results: dict[str, dict[str, Any]] = {}
_js_functions: dict[str, int] = {}

_TELEGRAM_SDK = """
window.openedLinks = [];
window.Telegram = {WebApp: {
  initData: %s, ready() {}, expand() {},
  openTelegramLink(url) { window.openedLinks.push(url); },
}};
"""

_CHAT_STYLE = """
body{font:15px/1.4 sans-serif;background:#dfe8e4;margin:0;padding:16px;width:560px}
h1{font-size:17px;margin:0}small{color:#567}
.m{background:#fff;border-radius:12px;padding:8px 12px;margin:10px 60px 0 0;white-space:pre-wrap}
.u{background:#d9f7be;margin:10px 0 0 60px}.b{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.b span{background:#e8eef6;border-radius:8px;padding:4px 10px;font-size:13px}
.a{font-size:12px;color:#357;font-weight:700;display:block}
"""


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "scenario(id, path, features, baseline): PA5 scenario")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    seen: set[str] = set()
    for item in items:
        mark = item.get_closest_marker("scenario")
        if mark is None:
            continue
        unknown = set(mark.kwargs["features"]) - FEATURES.keys()
        if unknown or mark.kwargs["id"] in seen:
            raise pytest.UsageError(f"{item.nodeid}: duplicate ID or unknown features {unknown}")
        seen.add(mark.kwargs["id"])


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Any:
    report = yield
    mark = item.get_closest_marker("scenario")
    if mark is None:
        return report
    record = _results.setdefault(
        mark.kwargs["id"],
        {
            **mark.kwargs,
            "title": " ".join((item.function.__doc__ or "").split()),
            "test": item.nodeid.rsplit("/", 1)[-1],
            "outcome": "passed",
            "seconds": 0.0,
            "note": "",
            "screenshots": [],
        },
    )
    record["seconds"] = round(record["seconds"] + report.duration, 2)
    if hasattr(report, "wasxfail"):
        record["outcome"] = "known defect"
        record["note"] = report.wasxfail
    elif not report.passed:
        record["outcome"] = report.outcome
        record["note"] = str(call.excinfo.value).splitlines()[0] if call.excinfo else ""
    return report


def pytest_sessionfinish() -> None:
    if _results:
        OUTPUT.mkdir(parents=True, exist_ok=True)
        payload = {
            "scenarios": sorted(_results.values(), key=lambda r: r["id"]),
            "miniapp_js_functions": _js_functions,
        }
        (OUTPUT / "scenarios.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


@pytest.fixture(scope="session")
def _browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture(scope="session")
def _system() -> Iterator[System]:
    with tempfile.TemporaryDirectory(prefix="tromate-system-") as name:
        # Coverage data must outlive the run; the database and stored images must not.
        directory = Path(os.environ.get("SYSTEM_TEST_WORKDIR", name))
        postgres = Postgres(Path(name))
        upstream = FakeUpstream()
        server = AppServer(directory, postgres.url, upstream)
        db = None
        try:
            db = Database(postgres.url)
            if db.value(
                "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')"
            ):
                pytest.exit("SYSTEM_TEST_DATABASE_URL must point at an empty database", 2)
            server.migrate()
            system = System(server, upstream, db)
            yield system
            system.http.close()
        finally:
            try:
                server.stop()
            finally:
                if db is not None:
                    db.close()
                upstream.close()
                postgres.close()


@pytest.fixture
def system(_system: System, _browser: Browser, request: pytest.FixtureRequest) -> Iterator[System]:
    _system.rooms.clear()
    use_case = request.node.get_closest_marker("scenario").kwargs["id"].split("-")[0]
    group = "release" if use_case in RELEASE_USE_CASES else "deferred"
    if not _system.server.running or _system.server.group != group:
        _system.server.stop()
        _system.server.start(group)
    yield _system
    _save_chats(_system, _browser, request)
    unused = _system.telegram.reset_scripts()
    assert not unused, f"The app never asked Gemini for {unused}"


class MiniApp:
    """Opens the real Mini App page in Chromium with a signed Telegram session."""

    def __init__(self, browser: Browser, system: System) -> None:
        self._context = browser.new_context(
            viewport={"width": 412, "height": 915},
            locale="vi-VN",
            timezone_id="Asia/Ho_Chi_Minh",
        )
        self._context.set_default_timeout(15_000)
        self._system = system
        self._sessions: list[Any] = []
        self.pages: list[tuple[str, Page]] = []
        self.errors: list[str] = []

    def open(
        self, member: Member, start_param: str | None = None, *, init_data: str | None = None
    ) -> Page:
        if init_data is None:
            init_data = member.init_data(start_param)
        page = self._context.new_page()
        sdk = _TELEGRAM_SDK % json.dumps(init_data)

        def route(route: Route) -> None:
            url = route.request.url
            if url.startswith((self._system.server.url, "blob:", "data:")):
                route.continue_()
            elif "telegram-web-app.js" in url:
                route.fulfill(content_type="text/javascript", body=sdk)
            else:
                route.abort()

        page.route("**/*", route)
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        session = self._context.new_cdp_session(page)
        session.send("Profiler.enable")
        session.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": False})
        self._sessions.append(session)
        self.pages.append((member.name, page))
        page.goto(f"{self._system.server.url}/miniapp")
        return page

    def close(self) -> None:
        for session in self._sessions:
            for script in session.send("Profiler.takePreciseCoverage")["result"]:
                if not script["url"].endswith("/miniapp"):
                    continue
                for function in script["functions"]:
                    span = function["ranges"][0]
                    if span["startOffset"] == 0:
                        continue  # the script body itself
                    key = f"{function['functionName'] or 'anonymous'}@{span['startOffset']}"
                    _js_functions[key] = max(_js_functions.get(key, 0), span["count"])
        self._context.close()


@pytest.fixture
def ui(_browser: Browser, system: System, request: pytest.FixtureRequest) -> Iterator[MiniApp]:
    app = MiniApp(_browser, system)
    yield app
    for index, (name, page) in enumerate(app.pages, 1):
        _shot(request, page, f"app-{index}-{name}")
    app.close()
    assert not app.errors, f"JavaScript errors in the Mini App: {app.errors}"


def _shot(request: pytest.FixtureRequest, page: Page, label: str) -> None:
    mark = request.node.get_closest_marker("scenario")
    if mark is None:
        return
    folder = OUTPUT / "screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{mark.kwargs['id']}_{re.sub(r'[^\w-]', '', label)}.jpg"
    if page.locator("#loading-view").count():
        with contextlib.suppress(AssertionError):  # a failing scenario may leave it loading
            expect(page.locator("#loading-view")).to_be_hidden()
    page.screenshot(path=folder / name, full_page=True, type="jpeg", quality=70)
    _results[mark.kwargs["id"]]["screenshots"].append(name)


def _save_chats(system: System, browser: Browser, request: pytest.FixtureRequest) -> None:
    """Render what the bot sent, as recorded by the Bot API stand-in."""

    for index, room in enumerate(system.rooms, 1):
        chats = [(room.chat_id, room.title)]
        chats += [(m.id, f"Tin nhắn riêng với {m.name}") for m in room.members.values()]
        body = ""
        for chat_id, title in chats:
            messages = [m for m in system.telegram.messages if m.chat_id == chat_id]
            if not messages:
                continue
            body += f"<h1>{html.escape(title)}</h1><small>Bot API stand-in transcript</small>"
            for message in messages:
                buttons = "".join(f"<span>{html.escape(b)}</span>" for b in message.buttons)
                text = message.html if message.is_bot else html.escape(message.html)
                body += (
                    f'<div class="m{"" if message.is_bot else " u"}">'
                    f'<b class="a">{html.escape(message.author)}</b>{text}'
                    f'<div class="b">{buttons}</div></div>'
                )
        page = browser.new_page(viewport={"width": 600, "height": 400})
        page.set_content(f"<style>{_CHAT_STYLE}</style>{body}")
        _shot(request, page, f"chat-{index}")
        page.close()

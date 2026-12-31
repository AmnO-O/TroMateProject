"""Processes and actors of the system tests: PostgreSQL, the app server, rooms and members."""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import count
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import asyncpg
import httpx

from tests.helpers import sign_fields
from tests.system.fakes import BOT_ID, BOT_TOKEN, BotMessage, FakeUpstream

SYSTEM_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SYSTEM_DIR.parents[1]
DATA_DIR = SYSTEM_DIR / "data"
WEBHOOK_SECRET = "system-test-webhook-secret"
DAY = 24 * 60

_BASE_ENV = ("PATH", "HOME", "LANG", "TMPDIR", "SYSTEMROOT")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# --- PostgreSQL ------------------------------------------------------------------


class Postgres:
    """A throwaway cluster, or the empty database named by ``SYSTEM_TEST_DATABASE_URL``."""

    def __init__(self, directory: Path) -> None:
        self._pg_ctl: list[str] | None = None
        external = os.environ.get("SYSTEM_TEST_DATABASE_URL", "").strip()
        if external:
            self.url = external
            return
        bin_dir = _postgres_bin()
        data = directory / "postgres"
        port = free_port()
        subprocess.run(
            [bin_dir / "initdb", "-D", data, "-U", "postgres", "-A", "trust", "-E", "UTF8",
             "--no-locale", "--no-sync"],
            check=True, capture_output=True,
        )  # fmt: skip
        self._pg_ctl = [str(bin_dir / "pg_ctl"), "-D", str(data), "-w"]
        options = f"-p {port} -c listen_addresses=127.0.0.1 -c unix_socket_directories= -F"
        subprocess.run(
            [*self._pg_ctl, "-l", str(directory / "postgres.txt"), "-o", options, "start"],
            check=True, stdout=subprocess.DEVNULL,
        )  # fmt: skip
        self.url = f"postgresql://postgres@127.0.0.1:{port}/postgres"

    def close(self) -> None:
        if self._pg_ctl:
            subprocess.run([*self._pg_ctl, "-m", "immediate", "stop"], capture_output=True)


def _postgres_bin() -> Path:
    found = shutil.which("initdb")
    candidates = [Path(found).resolve().parent] if found else []
    candidates += sorted(Path("/usr/lib/postgresql").glob("*/bin"), reverse=True)
    for directory in candidates:
        if (directory / "initdb").exists() and (directory / "pg_ctl").exists():
            return directory
    raise RuntimeError(
        "The system tests need PostgreSQL server binaries (initdb, pg_ctl), or "
        "SYSTEM_TEST_DATABASE_URL pointing at an empty disposable database."
    )


class Database:
    """Synchronous queries for arranging time-based state and checking what was stored."""

    def __init__(self, url: str) -> None:
        self.url = url
        # Playwright's sync API occupies this thread's event loop, so asyncpg gets its own.
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True).start()
        self._connection = self._run(asyncpg.connect(url))

    def _run(self, coroutine: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop).result(30)

    def rows(self, query: str, *args: Any) -> list[dict[str, Any]]:
        return [dict(row) for row in self._run(self._connection.fetch(query, *args))]

    def value(self, query: str, *args: Any) -> Any:
        return self._run(self._connection.fetchval(query, *args))

    def close(self) -> None:
        self._run(self._connection.close())
        self._loop.call_soon_threadsafe(self._loop.stop)


# --- application process ---------------------------------------------------------


class AppServer:
    """The real application in its own process, measured by coverage.py."""

    def __init__(self, directory: Path, database_url: str, upstream: FakeUpstream) -> None:
        self._directory = directory
        self._port = free_port()
        self.url = f"http://127.0.0.1:{self._port}"
        self.log = directory / "app.txt"
        self.group = "release"
        self._process: subprocess.Popen[bytes] | None = None
        self._env = {key: os.environ[key] for key in _BASE_ENV if key in os.environ} | {
            "APP_ENV": "local",
            "PORT": str(self._port),
            "SYSTEM_TEST_UPSTREAM": upstream.url,
            "DATABASE_URL": database_url,
            "PUBLIC_BASE_URL": "https://tromate.test",
            "BOT_LIBRARY": "aiogram",
            "TELEGRAM_BOT_TOKEN": BOT_TOKEN,
            "TELEGRAM_WEBHOOK_SECRET": WEBHOOK_SECRET,
            "GEMINI_API_KEY": "system-test-gemini-key",
            "LOCAL_STORAGE_DIR": str(directory / "storage"),
            "OPERATOR_JWT_SECRET": "system-test-operator-secret-0123456789",
            "SCHEDULER_POLL_INTERVAL_SECONDS": "1",
            "PYTHONUNBUFFERED": "1",
        }

    def migrate(self) -> None:
        subprocess.run(
            [sys.executable, str(SYSTEM_DIR / "app_server.py"), "migrate"],
            cwd=BACKEND_DIR, env=self._env, check=True, capture_output=True,
        )  # fmt: skip

    def start(self, group: str = "") -> None:
        """Start the app. Its coverage data file is named after the scenario group it serves."""

        self.group = group or self.group
        env = self._env | {"COVERAGE_FILE": str(self._directory / f".coverage.{self.group}")}
        command = [
            sys.executable, "-m", "coverage", "run", f"--rcfile={SYSTEM_DIR / 'coveragerc'}",
            str(SYSTEM_DIR / "app_server.py"), "serve",
        ]  # fmt: skip
        with self.log.open("ab") as log:
            self._process = subprocess.Popen(
                command, cwd=BACKEND_DIR, env=env,
                stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
            )  # fmt: skip
        deadline = time.monotonic() + 240  # importing the app under coverage is slow
        while time.monotonic() < deadline and self._process.poll() is None:
            try:
                if httpx.get(f"{self.url}/health", timeout=2, trust_env=False).is_success:
                    return
            except httpx.TransportError:
                time.sleep(0.2)
        state = "exited" if self._process.poll() is not None else "timed out"
        raise RuntimeError(f"The app {state} while starting:\n{self.log.read_text()[-4000:]}")

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def stop(self) -> None:
        if self._process is None:
            return
        self._process.stdin.close()
        try:
            exit_code = self._process.wait(30)
        except subprocess.TimeoutExpired:
            self._process.kill()
            raise RuntimeError("The app did not shut down, so its coverage was lost") from None
        self._process = None
        if exit_code:
            raise RuntimeError(f"The app exited with {exit_code}:\n{self.log.read_text()[-4000:]}")


# --- actors ----------------------------------------------------------------------

_ids = count(1)


class System:
    """Everything a scenario can reach."""

    def __init__(self, server: AppServer, upstream: FakeUpstream, db: Database) -> None:
        self.server = server
        self.telegram = upstream
        self.db = db
        self.http = httpx.Client(base_url=server.url, timeout=60, trust_env=False)
        self.rooms: list[Room] = []

    def post_update(self, **update: Any) -> None:
        response = self.http.post(
            "/webhook/telegram",
            json={"update_id": next(_ids), **update},
            headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
        )
        assert response.json() == {"ok": True}

    def room(
        self,
        *names: str,
        title: str = "Phòng 203",
        window: int | None = 2 * DAY,
    ) -> Room:
        """Add the bot to a new group as the first name (the Room Rep); the others join."""

        room = Room(self, title, names or ("Minh", "Lan", "Huy", "An"))
        self.rooms.append(room)
        if window is not None:
            # The vote that adopts a window (UC13) is deferred, so scope row D2 preconfigures it.
            room.set_window(window)
        return room

    def until(self, probe: Any, what: str, timeout: float = 20) -> Any:
        """Poll state that no Telegram message announces."""

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if result := probe():
                return result
            time.sleep(0.1)
        raise AssertionError(f"Timed out waiting for {what}")

    @contextmanager
    def idle_scheduler(self) -> Iterator[None]:
        """Hold the scheduler at the end of a sweep by locking the table it reads last."""

        blocker = Database(self.db.url)
        try:
            blocker.value("BEGIN")
            blocker.value("LOCK TABLE scheduled_jobs IN ACCESS EXCLUSIVE MODE")
            self.until(
                lambda: self.db.value(
                    "SELECT count(*) > 0 FROM pg_locks "
                    "WHERE relation = 'scheduled_jobs'::regclass AND NOT granted"
                ),
                "the scheduler to stop at the lock",
            )
            yield
        finally:
            blocker.value("ROLLBACK")
            blocker.close()

    def scheduler_pass(self) -> None:
        """Wait for one full scheduler sweep, so "nothing was sent" is a real observation.

        Each no-op job is picked up at the end of a tick. The tick that takes the second one
        started after the first was done, hence after this call.
        """

        for _ in range(2):
            job = self.db.value(
                "INSERT INTO scheduled_jobs (id, job_type, status, target_id, run_at) VALUES "
                "(gen_random_uuid(), 'EXPENSE_AUTO_CONFIRM', 'PENDING', gen_random_uuid(), now())"
                " RETURNING id"
            )
            self.until(
                lambda job=job: self.db.value(
                    "SELECT status = 'DONE' FROM scheduled_jobs WHERE id = $1", job
                ),
                "the scheduler",
            )


class Room:
    def __init__(self, system: System, title: str, names: tuple[str, ...]) -> None:
        self.system = system
        self.title = title
        number = next(_ids)
        self.chat_id = -1_002_000_000_000 - number
        self.start_param = f"room_{self.chat_id}"
        system.telegram.titles[self.chat_id] = title
        self.members = {name: Member(self, name) for name in names}
        rep, *others = self.members.values()
        chat = {"id": self.chat_id, "type": "supergroup", "title": title}
        bot = {"id": BOT_ID, "is_bot": True, "first_name": "TroMate"}
        system.post_update(
            my_chat_member={
                "chat": chat,
                "from": rep.user,
                "date": int(time.time()),
                "old_chat_member": {"status": "left", "user": bot},
                "new_chat_member": {"status": "member", "user": bot},
            }
        )
        self.welcome = self.wait_message("Chào mừng đến với TroMate")
        for member in others:
            toast = member.tap(self.welcome, "Điểm danh")
            assert member.name in toast.text

    def __getitem__(self, name: str) -> Member:
        return self.members[name]

    @property
    def row(self) -> dict[str, Any]:
        return self.system.db.rows(
            "SELECT * FROM rooms WHERE telegram_chat_id = $1", self.chat_id
        )[0]

    def set_window(self, minutes: int | None) -> None:
        self.system.db.value(
            "UPDATE rooms SET review_timeout_minutes = $2 WHERE telegram_chat_id = $1",
            self.chat_id, minutes,
        )  # fmt: skip

    def wait_message(self, *parts: str, after: int = 0) -> BotMessage:
        return self.system.telegram.wait_message(self.chat_id, *parts, after=after)

    def messages(self, *parts: str, after: int = 0) -> list[BotMessage]:
        return [
            m
            for m in self.system.telegram.in_chat(self.chat_id, after=after)
            if all(part in m.text for part in parts)
        ]

    @property
    def marker(self) -> int:
        return self.system.telegram.next_id()

    def expenses(self) -> list[dict[str, Any]]:
        return self.system.db.rows(
            "SELECT e.*, c.name AS category FROM expenses e JOIN categories c "
            "ON c.id = e.category_id WHERE e.room_id = $1 ORDER BY e.created_at",
            self.row["id"],
        )

    def balances(self) -> dict[str, int]:
        """Net balances as the Mini App reports them to the Room Rep."""

        viewer = next(iter(self.members.values()))
        payload = viewer.api("GET", "/balance").json()
        return {item["name"]: item["amount"] for item in payload["balances"]}

    def transfers(self) -> list[tuple[str, str, int]]:
        viewer = next(iter(self.members.values()))
        payload = viewer.api("GET", "/balance").json()
        return [(t["from_name"], t["to_name"], t["amount"]) for t in payload["transfers"]]

    def age_debts(self, minutes: int) -> None:
        """Pretend the current debts first appeared this many minutes ago."""

        self.system.db.value(
            "UPDATE room_members SET debt_since = now() - make_interval(mins => $2) "
            "WHERE room_id = $1 AND debt_since IS NOT NULL",
            self.row["id"], minutes,
        )  # fmt: skip


@dataclass(frozen=True)
class Toast:
    text: str
    alert: bool


class Member:
    """A roommate acting through Telegram updates and signed Mini App sessions."""

    def __init__(self, room: Room, name: str) -> None:
        self.room = room
        self.name = name
        self.id = 810_000_000 + next(_ids)
        self.user = {
            "id": self.id,
            "is_bot": False,
            "first_name": name,
            "username": f"user{self.id}",
        }

    def __repr__(self) -> str:
        return self.name

    # --- Telegram --------------------------------------------------------------

    def _message(self, text: str, private: bool, extra: dict[str, Any]) -> int:
        telegram = self.room.system.telegram
        chat_id = self.id if private else self.room.chat_id
        message_id = telegram.record_user_message(chat_id, self.name, text)
        chat = (
            {"id": chat_id, "type": "private", "first_name": self.name}
            if private
            else {"id": chat_id, "type": "supergroup", "title": self.room.title}
        )
        message = {
            "message_id": message_id,
            "date": int(time.time()),
            "chat": chat,
            "from": self.user,
            **extra,
        }
        self.room.system.post_update(message=message)
        return message_id

    def say(self, text: str, *, reply_to: BotMessage | None = None, private: bool = False) -> int:
        extra: dict[str, Any] = {"text": text}
        if text.startswith("/"):
            length = len(text.split()[0])
            extra["entities"] = [{"type": "bot_command", "offset": 0, "length": length}]
        if reply_to is not None:
            extra["reply_to_message"] = self.room.system.telegram.as_telegram(reply_to)
        return self._message(text, private, extra)

    def ask(self, text: str, *, reply_to: BotMessage | None = None) -> BotMessage:
        """Send a group message and return the bot's next message."""

        return self.room.wait_message(after=self.say(text, reply_to=reply_to))

    def send_photo(self, image: str, caption: str = "/new") -> int:
        telegram = self.room.system.telegram
        file_id = f"photo-{next(_ids)}"
        telegram.files[file_id] = (DATA_DIR / image).read_bytes()
        photo = {"file_id": file_id, "file_unique_id": file_id, "width": 720, "height": 960}
        return self._message(
            f"[ảnh: {image}] {caption}", False, {"photo": [photo], "caption": caption}
        )

    def start_private_chat(self) -> None:
        self.room.system.telegram.started_users.add(self.id)

    def private_messages(self, *parts: str) -> list[BotMessage]:
        return [
            m
            for m in self.room.system.telegram.in_chat(self.id)
            if all(part in m.text for part in parts)
        ]

    def wait_private(self, *parts: str) -> BotMessage:
        return self.room.system.telegram.wait_message(self.id, *parts)

    def tap(self, message: BotMessage, label: str) -> Toast:
        """Press an inline callback button and return the answer Telegram would show."""

        return self.press(message, message.button(label)["callback_data"])

    def press(self, message: BotMessage, callback_data: str) -> Toast:
        """Press by callback data, for a button on a card another device still shows."""

        telegram = self.room.system.telegram
        query_id = f"callback-{next(_ids)}"
        self.room.system.post_update(
            callback_query={
                "id": query_id,
                "from": self.user,
                "chat_instance": "1",
                "data": callback_data,
                "message": telegram.as_telegram(message),
            }
        )
        answer = telegram.wait(
            lambda: telegram.callback_answers.get(query_id), f"an answer to {callback_data}"
        )
        return Toast(answer.get("text", ""), answer.get("show_alert") == "true")

    # --- expenses --------------------------------------------------------------

    def log(self, text: str) -> SharedExpense:
        """Send ``/new``, share the draft and return the posted expense."""

        draft = self.ask(f"/new {text}")
        return self.share(draft)

    def share(self, draft: BotMessage, label: str = "Chia sẻ") -> SharedExpense:
        toast = self.tap(draft, label)
        assert toast.text == "Đã chia sẻ khoản chi.", toast
        self.room.system.telegram.wait(lambda: "Trạng thái" in draft.text, "the shared card")
        return SharedExpense(self.room, draft)

    # --- Mini App --------------------------------------------------------------

    def init_data(self, start_param: str | None = None, *, issued: float | None = None) -> str:
        user = {"id": self.id, "first_name": self.name, "language_code": "vi"}
        fields = {
            "auth_date": str(int(issued or time.time())),
            "query_id": secrets.token_hex(8),
            "user": json.dumps(user, ensure_ascii=False),
            "chat_type": "supergroup",
            "chat_instance": "1",
            "start_param": start_param or self.room.start_param,
        }
        return sign_fields(fields, BOT_TOKEN)

    def api(
        self,
        method: str,
        path: str,
        *,
        start_param: str | None = None,
        headers: dict[str, str] | None = None,
        **request: Any,
    ) -> httpx.Response:
        """Call the Mini App API the way the page does."""

        signed = {"X-Telegram-Init-Data": self.init_data(start_param)}
        return self.room.system.http.request(
            method, f"/api/miniapp{path}", headers=signed | (headers or {}), **request
        )

    @property
    def member_id(self) -> str:
        return str(
            self.room.system.db.value(
                "SELECT m.id FROM room_members m JOIN users u ON u.id = m.user_id "
                "JOIN rooms r ON r.id = m.room_id "
                "WHERE u.telegram_user_id = $1 AND r.telegram_chat_id = $2",
                self.id, self.room.chat_id,
            )  # fmt: skip
        )

    def add_bank(
        self, number: str = "0123456789", owner: str = "NGUYEN THI LAN", bank: str = "970436"
    ) -> dict[str, Any]:
        body = {"bank_bin": bank, "account_number": number, "account_name": owner}
        response = self.api("POST", "/bank-accounts", json=body)
        assert response.status_code == 200, response.text
        return response.json()["bank_account"]


class SharedExpense:
    """An expense card in the group, and the expense behind it."""

    def __init__(self, room: Room, card: BotMessage) -> None:
        self.room = room
        self.card = card
        self.id = re.search(r"expense_([0-9a-f]{32})_", self.card.button("Xem")["url"])[1]

    @property
    def row(self) -> dict[str, Any]:
        return self.room.system.db.rows("SELECT * FROM expenses WHERE id = $1", self.id)[0]

    @property
    def shares(self) -> dict[str, int]:
        rows = self.room.system.db.rows(
            "SELECT u.display_name, s.share_amount FROM expense_splits s "
            "JOIN room_members m ON m.id = s.member_id JOIN users u ON u.id = m.user_id "
            "WHERE s.expense_id = $1",
            self.id,
        )
        return {row["display_name"]: row["share_amount"] for row in rows}

    def link(self, intent: str = "review", version: int | None = None) -> str:
        version = version or self.row["version"]
        return f"expense_{self.id}_{self.room.chat_id}_{version}_{intent}"

    def review(self, member: Member, action: str, **fields: Any) -> httpx.Response:
        """Submit a review action the way the Mini App page does."""

        version = fields.pop("version", None) or self.row["version"]
        return member.api(
            "POST",
            "/expense",
            start_param=self.link("review", version),
            json={"action": action, "version": version, **fields},
        )

    def agree(self, *names: str) -> None:
        for name in names:
            response = self.review(self.room[name], "agree")
            assert response.status_code == 200, response.text

    def wait_card(self, *parts: str) -> BotMessage:
        self.room.system.telegram.wait(
            lambda: all(part in self.card.text for part in parts), f"{parts} on the card"
        )
        return self.card

    def move_deadline(self, seconds: int) -> None:
        """Put the auto-confirmation deadline this many seconds from now.

        Production durations stay in effect, so scenarios move timestamps instead of waiting.
        Queued Telegram messages go first because sending one also resolves an overdue expense.
        """

        self.wait_deliveries()
        self.room.system.db.value(
            "UPDATE expenses SET review_deadline = now() + make_interval(secs => $2) "
            "WHERE id = $1",
            self.id, seconds,
        )  # fmt: skip

    def wait_deliveries(self) -> None:
        self.room.system.until(
            lambda: self.room.system.db.value(
                "SELECT count(*) = 0 FROM expense_deliveries "
                "WHERE expense_id = $1 AND available_at <= now()",
                self.id,
            ),
            "queued Telegram messages",
        )


def start_param_of(url: str) -> str:
    return parse_qs(urlsplit(url).query)["startapp"][0]


def confirmed_debts(room: Room) -> tuple[SharedExpense, SharedExpense]:
    """Baseline fixture of UC07-UC10: Minh owes Lan 200,000 and An owes Huy 100,000."""

    groceries = room["Huy"].log("Mua đồ chợ 300k cho Lan, Minh và tôi")
    groceries.agree("Lan", "Minh")
    dinner = room["Lan"].log("Ăn tối 400k cho cả phòng")
    dinner.agree("Minh", "Huy", "An")
    return groceries, dinner

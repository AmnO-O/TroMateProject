"""Local HTTP stand-ins for the Telegram Bot API and Gemini.

They keep the parts of the real contract the app relies on: message ids, edits, inline keyboards,
``message is not modified``, 403 for members who never started the bot, file downloads, and
Gemini's ``generateContent`` envelope.
"""

from __future__ import annotations

import email.parser
import email.policy
import html
import json
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
from typing import Any
from urllib.parse import parse_qs

BOT_ID = 700000001
BOT_TOKEN = f"{BOT_ID}:system-test-token"
BOT_USERNAME = "tromate_system_bot"

_TAG = re.compile(r"</?([a-zA-Z]+)[^>]*>")
_ALLOWED_TAGS = {"b", "i", "u", "s", "a", "code", "pre"}


def plain_text(markup: str) -> str:
    return html.unescape(_TAG.sub("", markup))


@dataclass
class BotMessage:
    chat_id: int
    message_id: int
    html: str
    markup: dict[str, Any] | None
    date: int = field(default_factory=lambda: int(time.time()))
    edits: int = 0
    is_bot: bool = True
    author: str = "TroMate"
    has_photo: bool = False

    @property
    def text(self) -> str:
        return plain_text(self.html) if self.is_bot else self.html

    @property
    def buttons(self) -> dict[str, dict[str, Any]]:
        rows = (self.markup or {}).get("inline_keyboard", [])
        return {button["text"]: button for row in rows for button in row}

    def button(self, label: str) -> dict[str, Any]:
        for text, button in self.buttons.items():
            if label in text:
                return button
        raise AssertionError(f"No button {label!r} on message with {list(self.buttons)}")

    def mentions(self, user_id: int) -> bool:
        return f"tg://user?id={user_id}" in self.html


class TelegramError(Exception):
    def __init__(self, code: int, description: str) -> None:
        self.code = code
        self.description = description


class FakeUpstream:
    """One HTTP server that answers for both Telegram and Gemini."""

    def __init__(self) -> None:
        self.changed = threading.Condition()
        self.messages: list[BotMessage] = []
        self.callback_answers: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.files: dict[str, bytes] = {}
        self.titles: dict[int, str] = {}
        # Telegram forbids a bot from writing to a user who never pressed Start.
        self.started_users: set[int] = set()
        self._ids = count(1000)
        self._texts: dict[str, dict[str, Any]] = {}
        self._images: deque[dict[str, Any]] = deque()
        self.gemini_requests: list[dict[str, Any]] = []
        upstream = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:
                name = self.path.rsplit("/", 1)[-1]
                self._reply(200, upstream.files.get(name, b""), "application/octet-stream")

            def do_POST(self) -> None:
                body = self._body()
                if ":generateContent" in self.path:
                    status, payload = upstream._gemini(json.loads(body))
                else:
                    method = self.path.rsplit("/", 1)[-1]
                    params = _form(body, self.headers.get("Content-Type", ""))
                    status, payload = upstream._telegram(self.path, method, params)
                self._reply(status, json.dumps(payload).encode(), "application/json")

            def _body(self) -> bytes:
                if self.headers.get("Transfer-Encoding", "").lower() != "chunked":
                    return self.rfile.read(int(self.headers.get("Content-Length", 0)))
                body = b""  # aiogram streams uploads such as sendPhoto
                while size := int(self.rfile.readline(), 16):
                    body += self.rfile.read(size)
                    self.rfile.readline()
                self.rfile.readline()
                return body

            def _reply(self, status: int, body: bytes, content_type: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    # --- scripting -------------------------------------------------------------

    def next_id(self) -> int:
        return next(self._ids)

    def script_text(self, text: str, extraction: dict[str, Any]) -> None:
        """Gemini's reading of an expense message. Unscripted messages get HTTP 503."""

        self._texts[text] = extraction

    def script_image(self, reading: dict[str, Any]) -> None:
        """Gemini's reading of the next image. Without one the photo request gets HTTP 503."""

        self._images.append(reading)

    def reset_scripts(self) -> list[str]:
        unused = [*self._texts, *(f"image {i}" for i, _ in enumerate(self._images))]
        self._texts.clear()
        self._images.clear()
        return unused

    # --- observation -----------------------------------------------------------

    def record_user_message(self, chat_id: int, author: str, text: str) -> int:
        message = BotMessage(chat_id, self.next_id(), text, None, is_bot=False, author=author)
        with self.changed:
            self.messages.append(message)
        return message.message_id

    def in_chat(self, chat_id: int, *, after: int = 0) -> list[BotMessage]:
        return [
            m
            for m in self.messages
            if m.chat_id == chat_id and m.is_bot and m.message_id > after
        ]

    def wait[T](self, probe: Callable[[], T | None], what: str, timeout: float = 20) -> T:
        deadline = time.monotonic() + timeout
        with self.changed:
            while True:
                if result := probe():
                    return result
                left = deadline - time.monotonic()
                if left <= 0:
                    recent = "\n---\n".join(m.text for m in self.messages[-6:])
                    raise AssertionError(
                        f"Timed out waiting for {what}. Last messages:\n{recent}"
                    )
                self.changed.wait(left)

    def wait_message(self, chat_id: int, *parts: str, after: int = 0) -> BotMessage:
        """The first bot message of a chat, newer than ``after``, that contains every part."""

        def probe() -> BotMessage | None:
            for message in self.in_chat(chat_id, after=after):
                if all(part in message.text for part in parts):
                    return message
            return None

        return self.wait(probe, f"a message with {parts} in chat {chat_id}")

    # --- protocol --------------------------------------------------------------

    def _gemini(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        parts = body["contents"][0]["parts"]
        is_image = any("inline_data" in part for part in parts)
        self.gemini_requests.append(body)
        if is_image:
            answer = self._images.popleft() if self._images else None
        else:
            answer = self._texts.pop(parts[0]["text"], None)
        if answer is None:
            return 503, {"error": {"code": 503, "status": "UNAVAILABLE"}}
        text = json.dumps(answer, ensure_ascii=False)
        return 200, {"candidates": [{"content": {"parts": [{"text": text}]}}]}

    def _telegram(
        self, path: str, method: str, params: dict[str, Any]
    ) -> tuple[int, dict[str, Any]]:
        if f"/bot{BOT_TOKEN}/" not in path:
            return 401, {"ok": False, "error_code": 401, "description": "Unauthorized"}
        try:
            with self.changed:
                self.calls.append((method, params))
                result = self._call(method, params)
                self.changed.notify_all()
        except TelegramError as exc:
            return exc.code, {"ok": False, "error_code": exc.code, "description": exc.description}
        return 200, {"ok": True, "result": result}

    def _call(self, method: str, params: dict[str, Any]) -> Any:
        match method:
            case "getMe":
                return {
                    "id": BOT_ID,
                    "is_bot": True,
                    "first_name": "TroMate",
                    "username": BOT_USERNAME,
                }
            case "getWebhookInfo":
                return {
                    "url": "https://tromate.test/webhook/telegram",
                    "has_custom_certificate": False,
                    "pending_update_count": 0,
                }
            case "sendMessage" | "sendPhoto":
                return self._send(params)
            case "editMessageText":
                return self._edit(params)
            case "answerCallbackQuery":
                self.callback_answers[params["callback_query_id"]] = params
                return True
            case "getFile":
                file_id = params["file_id"]
                if file_id not in self.files:
                    raise TelegramError(400, "Bad Request: invalid file_id")
                return {
                    "file_id": file_id,
                    "file_unique_id": file_id,
                    "file_path": f"photos/{file_id}",
                }
            case "getChatAdministrators":
                return []
            case "getChatMemberCount":
                return 5
            case _:
                return True

    def _send(self, params: dict[str, Any]) -> dict[str, Any]:
        chat_id = int(params["chat_id"])
        if chat_id > 0 and chat_id not in self.started_users:
            raise TelegramError(403, "Forbidden: bot can't initiate conversation with a user")
        message = BotMessage(
            chat_id, self.next_id(), _body(params), _json(params.get("reply_markup")),
            has_photo="photo" in params,
        )  # fmt: skip
        self.messages.append(message)
        return self.as_telegram(message)

    def _edit(self, params: dict[str, Any]) -> dict[str, Any]:
        for message in self.messages:
            if message.is_bot and message.message_id == int(params["message_id"]):
                text, markup = _body(params), _json(params.get("reply_markup"))
                if (message.html, message.markup) == (text, markup):
                    raise TelegramError(400, "Bad Request: message is not modified")
                message.html, message.markup = text, markup
                message.edits += 1
                return self.as_telegram(message)
        raise TelegramError(400, "Bad Request: message to edit not found")

    def as_telegram(self, message: BotMessage) -> dict[str, Any]:
        private = message.chat_id > 0
        chat = {"id": message.chat_id, "type": "private" if private else "supergroup"}
        if not private:
            chat["title"] = self.titles.get(message.chat_id, "")
        payload = {
            "message_id": message.message_id,
            "date": message.date,
            "chat": chat,
            "from": {"id": BOT_ID, "is_bot": True, "first_name": "TroMate"},
            "text": message.text,
        }
        if message.buttons:
            payload["reply_markup"] = message.markup
        return payload


def _body(params: dict[str, Any]) -> str:
    """Message HTML; Telegram rejects unknown or unescaped tags."""

    text = params["caption"] if "photo" in params else params["text"]
    if params.get("parse_mode") != "HTML":
        return html.escape(text, quote=False)
    leftover = _TAG.sub(lambda m: "" if m[1].lower() in _ALLOWED_TAGS else m[0], text)
    if "<" in leftover:
        raise TelegramError(400, "Bad Request: can't parse entities")
    return text


def _json(raw: str | None) -> dict[str, Any] | None:
    return json.loads(raw) if raw else None


def _form(body: bytes, content_type: str) -> dict[str, Any]:
    if content_type.startswith("multipart/form-data"):
        head = f"Content-Type: {content_type}\r\n\r\n".encode()
        message = email.parser.BytesParser(policy=email.policy.default).parsebytes(head + body)
        return {
            part.get_param("name", header="content-disposition"): part.get_payload(
                decode=True
            ).decode(errors="replace")
            for part in message.iter_parts()
        }
    return {key: values[-1] for key, values in parse_qs(body.decode()).items()}

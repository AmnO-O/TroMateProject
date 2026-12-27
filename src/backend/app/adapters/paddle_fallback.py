"""Self-hosted local OCR fallback adapter using RapidOCR or Node PaddleOCR."""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import json
import logging
import os
import re
import shutil
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any

logger = logging.getLogger(__name__)

_DEFAULT_NODE_SCRIPT = Path(__file__).resolve().parents[3] / "ocr-spike" / "paddle_ocr.js"

# Highest priority first. Matched on accent-stripped lowercase text.
TOTAL_KEYS: tuple[str, ...] = (
    "tong cong",
    "tong thanh toan",
    "can thanh toan",
    "tong phai tra",
    "phai tra",
    "thanh tien",
    "tong tien",
    "total",
    "tong",
)
SKIP_KEYS: tuple[str, ...] = (
    "tien hang",
    "tien khach dua",
    "khach dua",
    "tien thoi",
    "thoi lai",
    "tien tra lai",
    "giam gia",
    "khach tra",
    "chiet khau",
    "tien coc",
)

_AMOUNT_RE = re.compile(
    r"(\d{1,3}(?:[.,\s]\d{3})+|\d+(?:[.,]\d+)?)\s*(k|tr|củ|cu|đ|d|vnd)?(?![\d])",
    re.IGNORECASE,
)
_DATE_RE = re.compile(r"(\d{1,2})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(20\d{2})")
_METER_SERIAL_RE = re.compile(r"\bno\b|serial|so\s*seri|so\s*sx")
_METER_SPEC_RE = re.compile(
    r"\d+\s*(?:imp|v\b|a\b|hz|vong|m3/h|m³/h)|\d+\(\d+\)|(?:dn|r|q\d?)\s*=?\s*[\d,]+"
)


@dataclass(slots=True)
class PaddleOCRResult:
    """Structured fields extracted from local PaddleOCR/RapidOCR text output."""

    text: str
    total_amount: int | None = None
    date_text: str | None = None
    meter_reading: int | None = None
    confidence: float = 0.0
    backend_used: str = "none"
    lines: list[str] = field(default_factory=list)


def strip_accents(text: str) -> str:
    """Normalize Vietnamese text by stripping diacritics and lowercasing."""

    normalized = text.replace("đ", "d").replace("Đ", "D")
    return "".join(
        ch for ch in unicodedata.normalize("NFD", normalized) if unicodedata.category(ch) != "Mn"
    ).lower()


def parse_amount(token: str, unit: str | None = None) -> int | None:
    """Parse Vietnamese VND amount tokens such as ``123.000``, ``100k``, or ``1,5tr``."""

    normalized_unit = (unit or "").lower()
    try:
        if normalized_unit == "k":
            return int(round(float(token.replace(",", ".")) * 1000))
        if normalized_unit in {"tr", "củ", "cu"}:
            return int(round(float(token.replace(",", ".")) * 1_000_000))
    except ValueError:
        return None
    digits = re.sub(r"[.,\s]", "", token)
    return int(digits) if digits.isdigit() else None


def amounts_in_line(line: str) -> list[int]:
    """Return candidate VND amounts (>= 1,000) found in a single line."""

    found: list[int] = []
    for match in _AMOUNT_RE.finditer(line):
        value = parse_amount(match.group(1), match.group(2))
        if value is not None and value >= 1000:
            found.append(value)
    return found


def find_total(text: str) -> int | None:
    """Extract the final payable total from OCR lines while skipping cash/change traps."""

    lines = [line for line in text.splitlines() if line.strip()]
    plain = [strip_accents(line) for line in lines]
    for key in TOTAL_KEYS:
        for idx, plain_line in enumerate(plain):
            if key in plain_line and not any(skip in plain_line for skip in SKIP_KEYS):
                candidates = [lines[idx]]
                if idx + 1 < len(lines) and not any(skip in plain[idx + 1] for skip in SKIP_KEYS):
                    candidates.append(lines[idx + 1])
                for candidate in candidates:
                    values = amounts_in_line(candidate)
                    if values:
                        return values[-1]
    return None


def find_date(text: str) -> str | None:
    """Extract the first valid ``DD/MM/YYYY`` date from OCR text."""

    match = _DATE_RE.search(text)
    if not match:
        return None
    day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
    if 1 <= day <= 31 and 1 <= month <= 12:
        return f"{day:02d}/{month:02d}/{year}"
    return None


def find_meter_reading(text: str) -> int | None:
    """Extract whole-unit utility meter reading (4-6 digits), skipping serials and specs."""

    best: str | None = None
    long_run: str | None = None
    for line in text.splitlines():
        plain = strip_accents(line)
        if _METER_SERIAL_RE.search(plain):
            continue
        cleaned = _METER_SPEC_RE.sub(" ", plain)
        collapsed = re.sub(r"(?<=\d)[ \t](?=\d)", "", cleaned)
        for run in re.findall(r"\d+", collapsed):
            if 4 <= len(run) <= 6 and (best is None or len(run) > len(best)):
                best = run
            elif 7 <= len(run) <= 9 and long_run is None:
                long_run = run
    if best is None and long_run:
        best = long_run[:5]
    return int(best) if best else None


def rebuild_lines(boxes: list[dict[str, Any]]) -> str:
    """Group OCR word/line boxes into reading-order text lines, correcting page tilt."""

    if not boxes:
        return ""
    slopes = [float(b["slope"]) for b in boxes if b.get("slope") is not None]
    slope = median(slopes) if slopes else 0.0

    normalized: list[dict[str, Any]] = []
    for box in boxes:
        cx = float(box["cx"])
        cy = float(box["cy"])
        normalized.append(
            {
                "text": str(box["text"]),
                "cx": cx,
                "h": max(float(box["h"]), 1.0),
                "row_y": cy - slope * cx,
            }
        )

    rows: list[dict[str, Any]] = []
    for box in sorted(normalized, key=lambda item: item["row_y"]):
        last = rows[-1] if rows else None
        if last and abs(last["y"] - box["row_y"]) < 0.55 * max(box["h"], last["h"]):
            last["items"].append(box)
            last["y"] = sum(item["row_y"] for item in last["items"]) / len(last["items"])
        else:
            rows.append({"y": box["row_y"], "h": box["h"], "items": [box]})

    return "\n".join(
        " ".join(item["text"] for item in sorted(row["items"], key=lambda item: item["cx"]))
        for row in rows
    )


def _boxes_from_polygon_entries(
    entries: list[tuple[list[list[float]], str, float]],
) -> tuple[list[dict[str, Any]], float]:
    boxes: list[dict[str, Any]] = []
    scores: list[float] = []
    for box_points, text, score in entries:
        if not text or not str(text).strip() or len(box_points) < 4:
            continue
        (x0, y0), (x1, y1), (x2, y2), (x3, y3) = box_points[:4]
        dx = float(x1) - float(x0)
        slope = (float(y1) - float(y0)) / dx if dx > 40 else None
        boxes.append(
            {
                "text": str(text).strip(),
                "cx": (float(x0) + float(x1) + float(x2) + float(x3)) / 4.0,
                "cy": (float(y0) + float(y1) + float(y2) + float(y3)) / 4.0,
                "h": ((float(y3) - float(y0)) + (float(y2) - float(y1))) / 2.0,
                "slope": slope,
            }
        )
        scores.append(float(score))
    confidence = sum(scores) / len(scores) if scores else 0.0
    return boxes, confidence


def parse_ocr_text(
    text: str,
    *,
    kind: str = "receipt",
    confidence: float = 0.0,
    backend_used: str = "rapidocr",
) -> PaddleOCRResult:
    """Convert reconstructed OCR text into structured Vietnamese receipt/meter fields."""

    cleaned_lines = [line.strip() for line in text.splitlines() if line.strip()]
    normalized_text = "\n".join(cleaned_lines)
    is_meter = kind.lower() in {"meter", "electricity_meter", "water_meter"}
    return PaddleOCRResult(
        text=normalized_text,
        total_amount=None if is_meter else find_total(normalized_text),
        date_text=None if is_meter else find_date(normalized_text),
        meter_reading=find_meter_reading(normalized_text) if is_meter else None,
        confidence=max(0.0, min(1.0, float(confidence))),
        backend_used=backend_used,
        lines=cleaned_lines,
    )


class PaddleOCRFallback:
    """Local PaddleOCR fallback via RapidOCR (pure Python ONNX) or Node ``paddle_ocr.js``."""

    def __init__(
        self,
        *,
        rapidocr_engine: Any | None = None,
        node_script_path: Path | str | None = None,
        node_executable: str | None = None,
        timeout_s: float = 20.0,
    ) -> None:
        self._rapidocr_engine = rapidocr_engine
        self._node_script_path = (
            Path(node_script_path) if node_script_path is not None else _DEFAULT_NODE_SCRIPT
        )
        self._node_executable = (
            node_executable if node_executable is not None else shutil.which("node")
        )
        self.timeout_s = timeout_s

    @property
    def has_rapidocr(self) -> bool:
        if self._rapidocr_engine is not None:
            return True
        return importlib.util.find_spec("rapidocr_onnxruntime") is not None

    @property
    def has_node_paddle(self) -> bool:
        return bool(self._node_executable) and self._node_script_path.is_file()

    @property
    def available(self) -> bool:
        """Whether at least one local OCR runtime is available."""

        return self.has_rapidocr or self.has_node_paddle

    def _get_or_init_rapidocr(self) -> Any:
        if self._rapidocr_engine is None:
            module = importlib.import_module("rapidocr_onnxruntime")
            self._rapidocr_engine = module.RapidOCR()
        return self._rapidocr_engine

    def _run_rapidocr_sync(self, image_bytes: bytes) -> tuple[str, float]:
        engine = self._get_or_init_rapidocr()
        output = engine(image_bytes)
        raw_items = output[0] if isinstance(output, tuple) else output
        if not raw_items:
            return "", 0.0

        entries: list[tuple[list[list[float]], str, float]] = []
        for item in raw_items:
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                continue
            box_points, text, score = item[0], item[1], item[2]
            entries.append((box_points, str(text), float(score)))
        boxes, confidence = _boxes_from_polygon_entries(entries)
        return rebuild_lines(boxes), confidence

    async def _run_node_paddle(self, image_bytes: bytes) -> tuple[str, float]:
        if not self._node_executable:
            raise RuntimeError("Node executable is not available")
        tmp_path: Path | None = None
        proc: asyncio.subprocess.Process | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(image_bytes)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())

            proc = await asyncio.create_subprocess_exec(
                self._node_executable,
                str(self._node_script_path),
                str(tmp_path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(),
                timeout=self.timeout_s,
            )
            if proc.returncode != 0:
                stderr_preview = stderr_bytes.decode("utf-8", errors="replace").strip()[:200]
                raise RuntimeError(
                    f"paddle_ocr.js exited with code {proc.returncode}: {stderr_preview}"
                )

            stdout_text = stdout_bytes.decode("utf-8", errors="replace").strip()
            if not stdout_text:
                return "", 0.0
            payload = json.loads(stdout_text.splitlines()[0])
            entries = [
                (b["box_points"], b["text"], float(b.get("score", 0.0)))
                for b in payload.get("boxes", [])
                if "box_points" in b and "text" in b
            ]
            boxes, confidence = _boxes_from_polygon_entries(entries)
            return rebuild_lines(boxes), confidence
        except TimeoutError:
            if proc is not None and proc.returncode is None:
                proc.kill()
                await proc.communicate()
            raise
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

    async def extract(
        self,
        image_bytes: bytes,
        *,
        kind: str = "receipt",
    ) -> PaddleOCRResult | None:
        """Run local OCR extraction and return structured fields, or ``None`` if unavailable."""

        if not image_bytes or not self.available:
            return None

        if self.has_rapidocr:
            try:
                text, confidence = await asyncio.to_thread(self._run_rapidocr_sync, image_bytes)
                return parse_ocr_text(
                    text,
                    kind=kind,
                    confidence=confidence,
                    backend_used="rapidocr",
                )
            except Exception as exc:
                logger.warning("RapidOCR fallback failed (%s)", type(exc).__name__)

        if self.has_node_paddle:
            try:
                text, confidence = await self._run_node_paddle(image_bytes)
                return parse_ocr_text(
                    text,
                    kind=kind,
                    confidence=confidence,
                    backend_used="paddle_node",
                )
            except Exception as exc:
                logger.warning("Node PaddleOCR fallback failed (%s)", type(exc).__name__)

        return None

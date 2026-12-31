"""Multimodal image OCR adapter using Gemini with automatic PaddleOCR fallback."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from app.adapters.paddle_fallback import PaddleOCRFallback, PaddleOCRResult

logger = logging.getLogger(__name__)

# SCRUM-99 measured p95 of up to 28.6 s per photo with Flash-Lite.
GEMINI_OCR_TIMEOUT_S = 35.0
_BUSY_STATUSES = frozenset({429, 500, 503})
_BUSY_RETRY_DELAY_S = 2.0

OCRDocumentType = Literal[
    "RECEIPT",
    "LANDLORD_INVOICE",
    "ELECTRICITY_METER",
    "WATER_METER",
]
OCRStatus = Literal["OK", "PARTIAL", "UNREADABLE", "NOT_EXPENSE_DOC"]

_VALID_DOCUMENT_TYPES: frozenset[str] = frozenset(
    {"RECEIPT", "LANDLORD_INVOICE", "ELECTRICITY_METER", "WATER_METER"}
)
_VALID_STATUSES: frozenset[str] = frozenset(
    {"OK", "PARTIAL", "UNREADABLE", "NOT_EXPENSE_DOC"}
)
_VALID_CATEGORIES: frozenset[str] = frozenset(
    {
        "Rent",
        "Utilities",
        "Internet",
        "Food & Drinks",
        "Groceries",
        "Household Supplies",
        "Other",
    }
)
_VALID_UTILITY_TYPES: frozenset[str] = frozenset({"ELECTRICITY", "WATER"})

_DOC_TYPE_ALIASES: dict[str, OCRDocumentType] = {
    "receipt": "RECEIPT",
    "landlord_invoice": "LANDLORD_INVOICE",
    "invoice": "LANDLORD_INVOICE",
    "bill": "LANDLORD_INVOICE",
    "electricity_meter": "ELECTRICITY_METER",
    "water_meter": "WATER_METER",
    "meter": "ELECTRICITY_METER",
}

_RECEIPT_SYSTEM_PROMPT = """You read photos sent to a Vietnamese roommate expense app (TroMate).
Classify the photo and extract Vietnamese expense fields into strict JSON.

Classification (`status` & `document_type`):
- `NOT_EXPENSE_DOC`: photo is a selfie, meme, scenery, chat screenshot, or otherwise NOT a shop
  receipt, handwritten/printed landlord bill, or utility meter.
- `UNREADABLE`: photo looks like a receipt, bill, or meter, but is too blurred, dark,
  overexposed, or cropped to extract any reliable amount/reading.
- `PARTIAL`: some fields are readable, but required fields (e.g. `total_amount`) are missing,
  cut off, or illegible; list missing field names in `missing_fields`.
- `OK`: all required fields are clearly read.

Rules for `RECEIPT` and `LANDLORD_INVOICE`:
- `total_amount`: final amount actually owed in VND as an integer (after discounts). Usually
  labelled Tổng cộng, Tổng tiền, Thành tiền, Cần thanh toán, Phải trả, or Tiền mặt when it is
  the only total. NEVER use cash handed over (Tiền khách đưa, Khách trả), change (Tiền thối,
  Tiền trả lại), subtotal before discount, phone numbers, or invoice IDs. Dots/commas are
  thousands separators; "100k" = 100000, "1tr2" = 1200000. null if missing/cut off.
- `merchant`: shop/merchant name or landlord/room-bill issuer if visible, else null.
- `date_text`: document date as DD/MM/YYYY if written, else null.
- `line_items`: for itemized receipts and especially combined `LANDLORD_INVOICE` bills, split
  into line items using `category_hint` in {"Rent", "Utilities", "Internet", "Food & Drinks",
  "Groceries", "Household Supplies", "Other"}. For electricity/water lines set `utility_type` to
  "ELECTRICITY" or "WATER" and include `prev_reading`, `curr_reading`, `unit_price` if shown.
  If only a single total is shown without breakdown, return `[]` or a single item.
- `warnings`: short Vietnamese notes if anything is uncertain or partially cropped.
"""

_METER_SYSTEM_PROMPT = """You read utility meter photos sent to a Vietnamese roommate expense app.
The photo may be tilted, rotated, or sideways. Follow the schema and fill fields in order.

Classification (`status`):
- `NOT_EXPENSE_DOC`: photo is NOT an electricity or water meter.
- `UNREADABLE`: photo is a meter, but the counter window is too blurry, dark, glared, or
  cropped to read whole-unit digits.
- `PARTIAL`: counter is partially obscured or only some digits are readable.
- `OK`: whole-unit reading is clearly read.

Meter reading rules:
- `document_type`: "ELECTRICITY_METER" or "WATER_METER".
- `meter_type`: "electricity_drum", "electricity_lcd", or "water".
- `whole_digits`: every whole-unit digit of the counter window, left to right, including
  leading zeros, as a string. Whole-unit drums show black digits on white or white digits
  on black. Stop at the first decimal drum.
- `decimal_digits`: the decimal drums you skipped, as a string ("" if none). Decimal drums
  are red drums, drums on a red background, a last drum set apart in its own box/frame, any
  drum marked 1/10 or x0.1, small round red pointer dials (x0.1, x0.01, x0.001, x0.0001) on
  water meters, or digits after the decimal point on LCD meters.
- A drum caught between two digits counts as the lower one (between 9 and 0, use 9).
- NEVER read serial numbers (Số SX, No.), years, ratings (220V, 5(20)A, 50Hz, rev/kWh,
  imp/kWh), "ISO 4064", model codes, inspection stickers, or LCD register codes (e.g. 1.8.0).
- On a rotated photo, read in the counter's own order: the unit label (kWh, m³) is to the
  right of the last digit.
- `meter_reading`: integer value of `whole_digits`, or null if unreadable.
"""

_RECEIPT_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "status": {"type": "STRING", "enum": ["OK", "PARTIAL", "UNREADABLE", "NOT_EXPENSE_DOC"]},
        "document_type": {
            "type": "STRING",
            "enum": ["RECEIPT", "LANDLORD_INVOICE", "ELECTRICITY_METER", "WATER_METER"],
        },
        "total_amount": {"type": "INTEGER", "nullable": True},
        "merchant": {"type": "STRING", "nullable": True},
        "date_text": {"type": "STRING", "nullable": True},
        "line_items": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "description": {"type": "STRING"},
                    "amount": {"type": "INTEGER", "nullable": True},
                    "category_hint": {"type": "STRING"},
                    "utility_type": {"type": "STRING", "nullable": True},
                    "prev_reading": {"type": "INTEGER", "nullable": True},
                    "curr_reading": {"type": "INTEGER", "nullable": True},
                    "unit_price": {"type": "INTEGER", "nullable": True},
                },
                "required": ["description", "amount", "category_hint"],
            },
        },
        "meter_reading": {"type": "INTEGER", "nullable": True},
        "missing_fields": {"type": "ARRAY", "items": {"type": "STRING"}},
        "confidence": {"type": "NUMBER"},
        "warnings": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": [
        "status",
        "document_type",
        "total_amount",
        "merchant",
        "date_text",
        "line_items",
        "missing_fields",
        "confidence",
    ],
}

_METER_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "status": {"type": "STRING", "enum": ["OK", "PARTIAL", "UNREADABLE", "NOT_EXPENSE_DOC"]},
        "document_type": {
            "type": "STRING",
            "enum": ["ELECTRICITY_METER", "WATER_METER", "RECEIPT", "LANDLORD_INVOICE"],
        },
        "meter_type": {"type": "STRING", "nullable": True},
        "whole_digits": {"type": "STRING", "nullable": True},
        "decimal_digits": {"type": "STRING", "nullable": True},
        "meter_reading": {"type": "INTEGER", "nullable": True},
        "missing_fields": {"type": "ARRAY", "items": {"type": "STRING"}},
        "confidence": {"type": "NUMBER"},
        "warnings": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": [
        "status",
        "document_type",
        "meter_type",
        "whole_digits",
        "decimal_digits",
        "meter_reading",
        "missing_fields",
        "confidence",
    ],
    "propertyOrdering": [
        "status",
        "document_type",
        "meter_type",
        "whole_digits",
        "decimal_digits",
        "meter_reading",
        "missing_fields",
        "confidence",
        "warnings",
    ],
}


@dataclass(slots=True)
class InvoiceLineItem:
    """Single extracted line item from a receipt or combined landlord invoice."""

    description: str
    amount: int | None
    category_hint: str
    utility_type: str | None = None
    prev_reading: int | None = None
    curr_reading: int | None = None
    unit_price: int | None = None


@dataclass(slots=True)
class ImageOCRResult:
    """Structured OCR output matching UC03a and UC04 requirements."""

    status: OCRStatus
    document_type: OCRDocumentType
    engine_used: str
    total_amount: int | None = None
    merchant: str | None = None
    date_text: str | None = None
    line_items: list[InvoiceLineItem] = field(default_factory=list)
    meter_reading: int | None = None
    missing_fields: list[str] = field(default_factory=list)
    confidence: float = 0.0
    raw_text: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def counts_towards_quota(self) -> bool:
        """Per UC03a, only ``OK`` and ``PARTIAL`` count towards daily scan limits."""

        return self.status in {"OK", "PARTIAL"}


def _normalize_document_type(
    value: str | None,
    *,
    default: OCRDocumentType = "RECEIPT",
) -> OCRDocumentType:
    if not value:
        return default
    upper = value.strip().upper()
    if upper in _VALID_DOCUMENT_TYPES:
        return upper  # type: ignore[return-value]
    return _DOC_TYPE_ALIASES.get(value.strip().lower(), default)


def _coerce_optional_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        int_val = int(round(value))
        return int_val if int_val >= 0 else None
    if isinstance(value, str):
        cleaned = value.strip().replace(".", "").replace(",", "")
        if cleaned.isdigit():
            return int(cleaned)
    return None


def _coerce_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_category(value: Any) -> str:
    candidate = str(value or "").strip()
    if candidate in _VALID_CATEGORIES:
        return candidate
    lowered = candidate.lower()
    for valid in _VALID_CATEGORIES:
        if valid.lower() == lowered:
            return valid
    return "Other"


def _normalize_utility_type(value: Any) -> str | None:
    if value is None:
        return None
    upper = str(value).strip().upper()
    if upper in _VALID_UTILITY_TYPES:
        return upper
    if upper in {"ELEC", "POWER", "ĐIỆN", "DIEN"}:
        return "ELECTRICITY"
    if upper in {"NƯỚC", "NUOC"}:
        return "WATER"
    return None


class ImageOCRAdapter:
    """Multimodal Gemini OCR adapter with automatic local PaddleOCR fallback."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        receipt_model: str = "gemini-3.5-flash-lite",
        meter_model: str = "gemini-3.5-flash",
        timeout_s: float = GEMINI_OCR_TIMEOUT_S,
        max_image_dim: int = 1280,
        client: httpx.AsyncClient | None = None,
        paddle_fallback: PaddleOCRFallback | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.receipt_model = receipt_model
        self.meter_model = meter_model
        self.timeout_s = timeout_s
        self.max_image_dim = max_image_dim
        self._client = client
        self._paddle_fallback = paddle_fallback or PaddleOCRFallback()

    def _downscale_sync(self, image_bytes: bytes, mime_type: str) -> tuple[bytes, str]:
        if self.max_image_dim <= 0 or not image_bytes:
            return image_bytes, mime_type
        try:
            from PIL import Image, ImageOps
        except ImportError:
            return image_bytes, mime_type

        try:
            with Image.open(io.BytesIO(image_bytes)) as img:
                transposed = ImageOps.exif_transpose(img)
                width, height = transposed.size
                if max(width, height) <= self.max_image_dim:
                    return image_bytes, mime_type

                resized = transposed.copy()
                resized.thumbnail(
                    (self.max_image_dim, self.max_image_dim),
                    Image.Resampling.LANCZOS,
                )
                fmt_map = {
                    "image/jpeg": ("JPEG", "image/jpeg"),
                    "image/png": ("PNG", "image/png"),
                    "image/webp": ("WEBP", "image/webp"),
                }
                pil_format, out_mime = fmt_map.get(mime_type.lower(), ("JPEG", "image/jpeg"))
                if pil_format == "JPEG" and resized.mode not in {"RGB", "L"}:
                    resized = resized.convert("RGB")
                buffer = io.BytesIO()
                save_kwargs: dict[str, Any] = {"quality": 90} if pil_format == "JPEG" else {}
                resized.save(buffer, format=pil_format, **save_kwargs)
                return buffer.getvalue(), out_mime
        except Exception:
            # Non-image test payloads or corrupt headers pass through untouched.
            return image_bytes, mime_type

    async def extract(
        self,
        image_bytes: bytes,
        *,
        mime_type: str = "image/jpeg",
        expected_type: OCRDocumentType | str | None = None,
    ) -> ImageOCRResult:
        """Extract structured expense or meter reading data from an image."""

        default_doc_type = _normalize_document_type(
            str(expected_type) if expected_type is not None else None,
            default="RECEIPT",
        )
        is_meter = default_doc_type in {"ELECTRICITY_METER", "WATER_METER"}

        if not image_bytes:
            return ImageOCRResult(
                status="UNREADABLE",
                document_type=default_doc_type,
                engine_used="none",
                missing_fields=["meter_reading" if is_meter else "total_amount"],
                warnings=["Ảnh trống hoặc không đọc được. Vui lòng chụp lại hoặc nhập thủ công."],
            )

        prepared_bytes, prepared_mime = await asyncio.to_thread(
            self._downscale_sync,
            image_bytes,
            mime_type,
        )

        if self.api_key:
            try:
                return await self._extract_with_gemini(
                    prepared_bytes,
                    mime_type=prepared_mime,
                    default_doc_type=default_doc_type,
                    is_meter=is_meter,
                    has_explicit_hint=expected_type is not None,
                )
            except Exception as exc:
                response = getattr(exc, "response", None)
                logger.warning(
                    "Gemini image OCR failed (%s, HTTP %s, model %s); falling back to PaddleOCR",
                    type(exc).__name__,
                    response.status_code if response is not None else "-",
                    self.meter_model if is_meter else self.receipt_model,
                )

        return await self._extract_with_paddle_fallback(
            prepared_bytes,
            default_doc_type=default_doc_type,
            is_meter=is_meter,
        )

    async def _extract_with_gemini(
        self,
        image_bytes: bytes,
        *,
        mime_type: str,
        default_doc_type: OCRDocumentType,
        is_meter: bool,
        has_explicit_hint: bool,
    ) -> ImageOCRResult:
        model = self.meter_model if is_meter else self.receipt_model
        system_prompt = _METER_SYSTEM_PROMPT if is_meter else _RECEIPT_SYSTEM_PROMPT
        schema = _METER_SCHEMA if is_meter else _RECEIPT_SCHEMA
        hint_text = (
            f"Expected document type hint: {default_doc_type}."
            if has_explicit_hint
            else "Classify the document and extract all relevant fields."
        )

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        headers = {"x-goog-api-key": self.api_key}
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": hint_text},
                        {
                            "inline_data": {
                                "mime_type": mime_type,
                                "data": base64.b64encode(image_bytes).decode("ascii"),
                            }
                        },
                    ],
                }
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": schema,
                "temperature": 0.0,
            },
        }

        response = await self._post(url, headers, body)
        if response.status_code in _BUSY_STATUSES:
            await asyncio.sleep(_BUSY_RETRY_DELAY_S)
            response = await self._post(url, headers, body)
        response.raise_for_status()
        payload = response.json()
        raw_text = payload["candidates"][0]["content"]["parts"][0]["text"]
        data = json.loads(raw_text)
        if not isinstance(data, dict):
            raise ValueError("Gemini OCR response JSON must be an object")

        return self._build_gemini_result(
            data,
            raw_text=raw_text,
            model=model,
            default_doc_type=default_doc_type,
        )

    async def _post(
        self, url: str, headers: dict[str, str], body: dict[str, Any]
    ) -> httpx.Response:
        if self._client is not None:
            return await self._client.post(url, headers=headers, json=body, timeout=self.timeout_s)
        async with httpx.AsyncClient(timeout=self.timeout_s) as client:
            return await client.post(url, headers=headers, json=body)

    def _build_gemini_result(
        self,
        data: dict[str, Any],
        *,
        raw_text: str,
        model: str,
        default_doc_type: OCRDocumentType,
    ) -> ImageOCRResult:
        raw_status = str(data.get("status") or "").strip().upper()
        status: OCRStatus = (
            raw_status  # type: ignore[assignment]
            if raw_status in _VALID_STATUSES
            else "PARTIAL"
        )
        document_type = _normalize_document_type(
            _coerce_optional_str(data.get("document_type")),
            default=default_doc_type,
        )

        missing_fields = [
            str(item).strip()
            for item in (data.get("missing_fields") or [])
            if str(item).strip()
        ]
        warnings = [
            str(item).strip()
            for item in (data.get("warnings") or [])
            if str(item).strip()
        ]
        try:
            confidence = max(0.0, min(1.0, float(data.get("confidence", 0.0))))
        except (TypeError, ValueError):
            confidence = 0.0

        if status == "NOT_EXPENSE_DOC":
            if not warnings:
                warnings.append(
                    "Ảnh không phải hóa đơn, biên lai hay đồng hồ điện/nước. "
                    "Vui lòng gửi ảnh chứng từ hợp lệ."
                )
            return ImageOCRResult(
                status="NOT_EXPENSE_DOC",
                document_type=document_type,
                engine_used=f"gemini:{model}",
                confidence=confidence,
                raw_text=raw_text,
                warnings=warnings,
            )

        if status == "UNREADABLE":
            if not warnings:
                warnings.append(
                    "Ảnh quá mờ, tối hoặc bị che khuất. "
                    "Vui lòng chụp lại rõ hơn hoặc nhập thủ công."
                )
            return ImageOCRResult(
                status="UNREADABLE",
                document_type=document_type,
                engine_used=f"gemini:{model}",
                missing_fields=missing_fields,
                confidence=confidence,
                raw_text=raw_text,
                warnings=warnings,
            )

        line_items: list[InvoiceLineItem] = []
        raw_items = data.get("line_items")
        if isinstance(raw_items, list):
            for entry in raw_items:
                if not isinstance(entry, dict):
                    continue
                desc = _coerce_optional_str(entry.get("description")) or "Khoản chi"
                line_items.append(
                    InvoiceLineItem(
                        description=desc,
                        amount=_coerce_optional_int(entry.get("amount")),
                        category_hint=_normalize_category(entry.get("category_hint")),
                        utility_type=_normalize_utility_type(entry.get("utility_type")),
                        prev_reading=_coerce_optional_int(entry.get("prev_reading")),
                        curr_reading=_coerce_optional_int(entry.get("curr_reading")),
                        unit_price=_coerce_optional_int(entry.get("unit_price")),
                    )
                )

        total_amount = _coerce_optional_int(data.get("total_amount"))
        merchant = _coerce_optional_str(data.get("merchant"))
        date_text = _coerce_optional_str(data.get("date_text"))

        whole_digits = str(data.get("whole_digits") or "").strip()
        meter_reading = (
            int(whole_digits)
            if whole_digits.isdigit()
            else _coerce_optional_int(data.get("meter_reading"))
        )

        is_meter_result = document_type in {"ELECTRICITY_METER", "WATER_METER"}
        if is_meter_result and meter_reading is None:
            status = "PARTIAL"
            if "meter_reading" not in missing_fields:
                missing_fields.append("meter_reading")
        elif not is_meter_result and total_amount is None:
            status = "PARTIAL"
            if "total_amount" not in missing_fields:
                missing_fields.append("total_amount")

        if status == "PARTIAL" and not warnings:
            warnings.append(
                "Không đọc được đầy đủ thông tin trên ảnh. "
                "Vui lòng kiểm tra và bổ sung các trường còn thiếu."
            )

        return ImageOCRResult(
            status=status,
            document_type=document_type,
            engine_used=f"gemini:{model}",
            total_amount=total_amount,
            merchant=merchant,
            date_text=date_text,
            line_items=line_items,
            meter_reading=meter_reading,
            missing_fields=missing_fields,
            confidence=confidence,
            raw_text=raw_text,
            warnings=warnings,
        )

    async def _extract_with_paddle_fallback(
        self,
        image_bytes: bytes,
        *,
        default_doc_type: OCRDocumentType,
        is_meter: bool,
    ) -> ImageOCRResult:
        paddle_kind = "meter" if is_meter else "receipt"
        paddle_res: PaddleOCRResult | None = await self._paddle_fallback.extract(
            image_bytes,
            kind=paddle_kind,
        )

        if paddle_res is None:
            missing = ["meter_reading"] if is_meter else ["total_amount"]
            manual_target = "chỉ số đồng hồ" if is_meter else "số tiền"
            return ImageOCRResult(
                status="UNREADABLE",
                document_type=default_doc_type,
                engine_used="none",
                missing_fields=missing,
                confidence=0.0,
                raw_text="",
                warnings=[
                    f"Không thể đọc ảnh tự động (dịch vụ OCR tạm thời không khả dụng). "
                    f"Vui lòng nhập {manual_target} thủ công hoặc chụp lại ảnh rõ hơn."
                ],
            )

        if is_meter:
            if paddle_res.meter_reading is not None:
                return ImageOCRResult(
                    status="OK",
                    document_type=default_doc_type,
                    engine_used=paddle_res.backend_used,
                    meter_reading=paddle_res.meter_reading,
                    confidence=paddle_res.confidence,
                    raw_text=paddle_res.text,
                    warnings=[
                        "Đã dùng OCR nội bộ (PaddleOCR) do dịch vụ Gemini tạm thời không khả dụng."
                    ],
                )
            status: OCRStatus = "PARTIAL" if paddle_res.text.strip() else "UNREADABLE"
            return ImageOCRResult(
                status=status,
                document_type=default_doc_type,
                engine_used=paddle_res.backend_used,
                missing_fields=["meter_reading"],
                confidence=paddle_res.confidence,
                raw_text=paddle_res.text,
                warnings=[
                    "OCR nội bộ chưa đọc được chỉ số công tơ. "
                    "Vui lòng nhập chỉ số thủ công hoặc chụp lại ảnh rõ hơn."
                ],
            )

        if paddle_res.total_amount is not None:
            return ImageOCRResult(
                status="OK",
                document_type=default_doc_type,
                engine_used=paddle_res.backend_used,
                total_amount=paddle_res.total_amount,
                date_text=paddle_res.date_text,
                confidence=paddle_res.confidence,
                raw_text=paddle_res.text,
                warnings=[
                    "Đã dùng OCR nội bộ (PaddleOCR) do dịch vụ Gemini tạm thời không khả dụng."
                ],
            )

        receipt_status: OCRStatus = "PARTIAL" if paddle_res.text.strip() else "UNREADABLE"
        return ImageOCRResult(
            status=receipt_status,
            document_type=default_doc_type,
            engine_used=paddle_res.backend_used,
            date_text=paddle_res.date_text,
            missing_fields=["total_amount"],
            confidence=paddle_res.confidence,
            raw_text=paddle_res.text,
            warnings=[
                "OCR nội bộ chưa xác định được tổng tiền trên hóa đơn. "
                "Vui lòng nhập số tiền thủ công hoặc chụp lại ảnh rõ hơn."
            ],
        )

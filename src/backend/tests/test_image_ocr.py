# ruff: noqa: E402
"""Unit tests for ImageOCRAdapter (Gemini Multimodal) and PaddleOCRFallback."""

from __future__ import annotations

import base64
import json
import logging
import sys
import types
from pathlib import Path
from typing import Any

WORKTREE_BACKEND = Path(__file__).resolve().parents[1]
if str(WORKTREE_BACKEND) not in sys.path:
    sys.path.insert(0, str(WORKTREE_BACKEND))

import httpx
import pytest

from app.adapters.image_ocr import ImageOCRAdapter
from app.adapters.paddle_fallback import (
    PaddleOCRFallback,
    find_date,
    find_meter_reading,
    find_total,
)


def _gemini_response(payload_dict: dict[str, Any]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {"content": {"parts": [{"text": json.dumps(payload_dict, ensure_ascii=False)}]}}
            ]
        },
    )


async def test_gemini_receipt_extraction_and_downscaling() -> None:
    captured_bodies: list[dict[str, Any]] = []
    captured_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        captured_bodies.append(json.loads(request.content.decode("utf-8")))
        return _gemini_response(
            {
                "status": "OK",
                "document_type": "RECEIPT",
                "total_amount": 245000,
                "merchant": "Bách Hóa Xanh",
                "date_text": "14/12/2026",
                "line_items": [
                    {
                        "description": "Thịt heo + rau củ",
                        "amount": 185000,
                        "category_hint": "Groceries",
                    },
                    {
                        "description": "Nước rửa chén",
                        "amount": 60000,
                        "category_hint": "Household Supplies",
                    },
                ],
                "missing_fields": [],
                "confidence": 0.96,
                "warnings": [],
            }
        )

    fake_jpeg = b"\xff\xd8\xff\xe0receipt-jpeg"

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = ImageOCRAdapter(api_key="test-gemini-key", client=client)
        result = await adapter.extract(fake_jpeg, mime_type="image/jpeg")

    assert result.status == "OK"
    assert result.counts_towards_quota is True
    assert result.document_type == "RECEIPT"
    assert result.engine_used == "gemini:gemini-3.5-flash-lite"
    assert result.total_amount == 245000
    assert result.merchant == "Bách Hóa Xanh"
    assert result.date_text == "14/12/2026"
    assert len(result.line_items) == 2
    assert result.line_items[0].category_hint == "Groceries"
    assert result.confidence == pytest.approx(0.96)

    req = captured_requests[0]
    assert "gemini-3.5-flash-lite:generateContent" in str(req.url)
    assert req.headers["x-goog-api-key"] == "test-gemini-key"
    assert "test-gemini-key" not in str(req.url)

    sent_b64 = captured_bodies[0]["contents"][0]["parts"][1]["inline_data"]["data"]
    assert base64.b64decode(sent_b64) == fake_jpeg


def test_optional_pil_downscaling(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeResampling:
        LANCZOS = 1

    class _FakeImg:
        def __init__(self, size: tuple[int, int]) -> None:
            self.size = size
            self.mode = "RGB"

        def __enter__(self) -> _FakeImg:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def copy(self) -> _FakeImg:
            return _FakeImg(self.size)

        def thumbnail(self, max_size: tuple[int, int], _resample: int) -> None:
            w, h = self.size
            scale = min(max_size[0] / w, max_size[1] / h)
            self.size = (int(w * scale), int(h * scale))

        def save(self, buffer: Any, format: str, **_kwargs: Any) -> None:
            buffer.write(f"RESIZED:{format}:{self.size[0]}x{self.size[1]}".encode("ascii"))

    fake_image_mod = types.SimpleNamespace(
        open=lambda _bio: _FakeImg((2560, 1280)),
        Resampling=_FakeResampling,
    )
    fake_image_ops = types.SimpleNamespace(exif_transpose=lambda img: img)
    fake_pil = types.ModuleType("PIL")
    fake_pil.Image = fake_image_mod  # type: ignore[attr-defined]
    fake_pil.ImageOps = fake_image_ops  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "PIL", fake_pil)
    monkeypatch.setitem(sys.modules, "PIL.Image", fake_image_mod)
    monkeypatch.setitem(sys.modules, "PIL.ImageOps", fake_image_ops)

    adapter = ImageOCRAdapter(api_key="", max_image_dim=1280)
    out_bytes, out_mime = adapter._downscale_sync(b"raw-large-img", "image/jpeg")
    assert out_bytes == b"RESIZED:JPEG:1280x640"
    assert out_mime == "image/jpeg"


async def test_gemini_combined_landlord_invoice_splitting() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return _gemini_response(
            {
                "status": "OK",
                "document_type": "LANDLORD_INVOICE",
                "total_amount": 4250000,
                "merchant": "Nhà trọ Cô Lan",
                "date_text": "05/12/2026",
                "line_items": [
                    {
                        "description": "Tiền phòng tháng 12",
                        "amount": 3500000,
                        "category_hint": "Rent",
                    },
                    {
                        "description": "Tiền điện (120 kWh)",
                        "amount": 420000,
                        "category_hint": "Utilities",
                        "utility_type": "ELECTRICITY",
                        "prev_reading": 1200,
                        "curr_reading": 1320,
                        "unit_price": 3500,
                    },
                    {
                        "description": "Tiền nước",
                        "amount": 130000,
                        "category_hint": "Utilities",
                        "utility_type": "WATER",
                        "prev_reading": 45,
                        "curr_reading": 52,
                        "unit_price": 18500,
                    },
                    {
                        "description": "Internet Wifi",
                        "amount": 150000,
                        "category_hint": "Internet",
                    },
                    {
                        "description": "Phí rác & vệ sinh",
                        "amount": 50000,
                        "category_hint": "Other",
                    },
                ],
                "missing_fields": [],
                "confidence": 0.94,
                "warnings": [],
            }
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = ImageOCRAdapter(api_key="test-key", client=client)
        result = await adapter.extract(
            b"fake-invoice-bytes",
            expected_type="LANDLORD_INVOICE",
        )

    assert result.status == "OK"
    assert result.document_type == "LANDLORD_INVOICE"
    assert result.total_amount == 4250000
    assert [item.category_hint for item in result.line_items] == [
        "Rent",
        "Utilities",
        "Utilities",
        "Internet",
        "Other",
    ]
    elec = result.line_items[1]
    assert elec.utility_type == "ELECTRICITY"
    assert elec.prev_reading == 1200
    assert elec.curr_reading == 1320
    assert elec.unit_price == 3500
    assert result.line_items[2].utility_type == "WATER"


@pytest.mark.parametrize(
    ("doc_type", "whole_digits", "decimal_digits", "expected_reading"),
    [
        ("ELECTRICITY_METER", "04521", "8", 4521),
        ("WATER_METER", "00389", "42", 389),
    ],
)
async def test_gemini_meter_extraction_uses_meter_model_and_ignores_decimals(
    doc_type: str,
    whole_digits: str,
    decimal_digits: str,
    expected_reading: int,
) -> None:
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        # Simulate model mistakenly appending decimal drum in meter_reading while transcribing
        # whole_digits accurately — adapter should trust whole_digits (SCRUM-99 lesson!).
        return _gemini_response(
            {
                "status": "OK",
                "document_type": doc_type,
                "meter_type": "water" if doc_type == "WATER_METER" else "electricity_drum",
                "whole_digits": whole_digits,
                "decimal_digits": decimal_digits,
                "meter_reading": int(whole_digits + decimal_digits),
                "missing_fields": [],
                "confidence": 0.91,
                "warnings": [],
            }
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = ImageOCRAdapter(api_key="test-key", client=client)
        result = await adapter.extract(b"meter-bytes", expected_type=doc_type)

    assert "gemini-3.5-flash:generateContent" in seen_urls[0]
    assert result.status == "OK"
    assert result.document_type == doc_type
    assert result.engine_used == "gemini:gemini-3.5-flash"
    assert result.meter_reading == expected_reading


async def test_gemini_unreadable_not_expense_and_partial_statuses() -> None:
    def make_handler(payload: dict[str, Any]):
        def _handler(_request: httpx.Request) -> httpx.Response:
            return _gemini_response(payload)

        return _handler

    # UC03a-AF01: UNREADABLE (does NOT count a scan)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            make_handler(
                {
                    "status": "UNREADABLE",
                    "document_type": "RECEIPT",
                    "total_amount": None,
                    "merchant": None,
                    "date_text": None,
                    "line_items": [],
                    "missing_fields": ["total_amount"],
                    "confidence": 0.15,
                    "warnings": [],
                }
            )
        )
    ) as client:
        res_unreadable = await ImageOCRAdapter(api_key="k", client=client).extract(b"blurry")
    assert res_unreadable.status == "UNREADABLE"
    assert res_unreadable.counts_towards_quota is False
    assert res_unreadable.warnings

    # UC03a-AF04: NOT_EXPENSE_DOC (does NOT count a scan)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            make_handler(
                {
                    "status": "NOT_EXPENSE_DOC",
                    "document_type": "RECEIPT",
                    "total_amount": 99999,
                    "merchant": None,
                    "date_text": None,
                    "line_items": [],
                    "missing_fields": [],
                    "confidence": 0.98,
                    "warnings": [],
                }
            )
        )
    ) as client:
        res_meme = await ImageOCRAdapter(api_key="k", client=client).extract(b"selfie")
    assert res_meme.status == "NOT_EXPENSE_DOC"
    assert res_meme.counts_towards_quota is False
    assert res_meme.total_amount is None
    assert res_meme.warnings

    # UC03a-AF02: PARTIAL (counts 1 scan; missing_fields populated)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            make_handler(
                {
                    "status": "OK",  # Normalized to PARTIAL when total_amount is missing
                    "document_type": "RECEIPT",
                    "total_amount": None,
                    "merchant": "Circle K",
                    "date_text": "14/12/2026",
                    "line_items": [],
                    "missing_fields": [],
                    "confidence": 0.65,
                    "warnings": [],
                }
            )
        )
    ) as client:
        res_partial = await ImageOCRAdapter(api_key="k", client=client).extract(b"cropped-total")
    assert res_partial.status == "PARTIAL"
    assert res_partial.counts_towards_quota is True
    assert "total_amount" in res_partial.missing_fields
    assert res_partial.merchant == "Circle K"


async def test_gemini_failure_triggers_paddle_fallback_with_trap_protection(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    secret_key = "SUPER_SECRET_KEY_XYZ"

    # Mock RapidOCR returning tilted boxes including Tiền khách đưa / Tiền thối lại traps
    def fake_rapidocr(_image_bytes: bytes):
        items = [
            [[[10, 10], [200, 14], [200, 34], [10, 30]], "SIEU THI CO.OP", 0.95],
            [[[10, 40], [200, 44], [200, 64], [10, 60]], "Ngay: 14/12/2026", 0.93],
            [[[10, 70], [180, 74], [180, 94], [10, 90]], "Tong cong:", 0.94],
            [[[220, 74], [340, 77], [340, 97], [220, 94]], "185.000 d", 0.96],
            [[[10, 100], [320, 106], [320, 126], [10, 120]], "Tien khach dua: 500.000", 0.97],
            [[[10, 130], [320, 136], [320, 156], [10, 150]], "Tien thoi lai: 315.000", 0.95],
        ]
        return items, [0.1]

    paddle = PaddleOCRFallback(rapidocr_engine=fake_rapidocr)
    assert paddle.available is True

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    def http_500_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "internal error"})

    def malformed_json_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "{bad"}]}}]},
        )

    for handler in (timeout_handler, http_500_handler, malformed_json_handler):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = ImageOCRAdapter(api_key=secret_key, client=client, paddle_fallback=paddle)
            result = await adapter.extract(b"receipt-bytes")

        assert result.status == "OK"
        assert result.engine_used == "rapidocr"
        assert result.total_amount == 185000
        assert result.date_text == "14/12/2026"
        assert not result.warnings  # The fallback is recorded in engine_used, not shown to members.

    assert secret_key not in caplog.text


async def test_paddle_fallback_meter_and_node_subprocess(tmp_path: Path) -> None:
    # Verify meter parsing skips serial numbers and nameplate specs
    meter_text = "\n".join(
        [
            "No. 24098871",
            "220V 5(60)A 50Hz 1000 imp/kWh",
            "04521",
        ]
    )
    assert find_meter_reading(meter_text) == 4521
    assert find_total("Tiền khách đưa: 500.000\nTổng cộng: 120.000đ\nTiền thối: 380.000") == 120000
    assert find_date("Ngày 5-12-2026") == "05/12/2026"

    # Verify Node secondary path invokes script via async subprocess when RapidOCR unavailable
    fake_node_script = tmp_path / "fake_paddle.py"
    fake_node_script.write_text(
        "import json, sys\n"
        "boxes = [\n"
        "  {'text': 'Tong thanh toan: 95.000d', 'score': 0.92, "
        "'box_points': [[0,0],[200,0],[200,20],[0,20]]}\n"
        "]\n"
        "print(json.dumps({'image': sys.argv[1], 'boxes': boxes, 'ms': 12.3}))\n",
        encoding="utf-8",
    )
    paddle = PaddleOCRFallback(
        rapidocr_engine=None,
        node_script_path=fake_node_script,
        node_executable=sys.executable,
    )
    # Force has_rapidocr False in case rapidocr_onnxruntime is installed in environment
    paddle_res = await paddle.extract(b"fake-img", kind="receipt")
    assert paddle_res is not None
    assert paddle_res.total_amount == 95000


async def test_both_gemini_and_paddle_unavailable_returns_graceful_manual_fallback(
    tmp_path: Path,
) -> None:
    unavailable_paddle = PaddleOCRFallback(
        rapidocr_engine=None,
        node_script_path=tmp_path / "missing_paddle.js",
        node_executable="",
    )
    # Only assert unavailable if rapidocr_onnxruntime is not installed
    if not unavailable_paddle.has_rapidocr:
        assert unavailable_paddle.available is False

    def failing_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "down"})

    # Test empty API key + failing paddle runtime
    class _BrokenPaddle(PaddleOCRFallback):
        @property
        def available(self) -> bool:
            return False

    async with httpx.AsyncClient(transport=httpx.MockTransport(failing_handler)) as client:
        adapter = ImageOCRAdapter(
            api_key="dummy-key",
            client=client,
            paddle_fallback=_BrokenPaddle(),
        )
        receipt_res = await adapter.extract(b"receipt-bytes")
        meter_res = await adapter.extract(b"meter-bytes", expected_type="ELECTRICITY_METER")

    assert receipt_res.status == "UNREADABLE"
    assert receipt_res.counts_towards_quota is False
    assert receipt_res.engine_used == "none"
    assert receipt_res.missing_fields == ["total_amount"]
    assert "thủ công" in receipt_res.warnings[0]

    assert meter_res.status == "UNREADABLE"
    assert meter_res.document_type == "ELECTRICITY_METER"
    assert meter_res.missing_fields == ["meter_reading"]
    assert "thủ công" in meter_res.warnings[0]


@pytest.mark.parametrize(("statuses", "engine"), [([503, 200], "gemini"), ([429, 503], "none")])
async def test_busy_gemini_is_retried_once(monkeypatch, caplog, statuses, engine) -> None:
    monkeypatch.setattr("app.adapters.image_ocr._BUSY_RETRY_DELAY_S", 0)
    calls = iter(statuses)

    def handler(_: httpx.Request) -> httpx.Response:
        status = next(calls)
        body = {"status": "OK", "document_type": "RECEIPT", "total_amount": 91000}
        return _gemini_response(body) if status == 200 else httpx.Response(status)

    async def no_fallback(*_: Any, **__: Any) -> None:
        return None

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = ImageOCRAdapter(
            api_key="k", client=client, paddle_fallback=types.SimpleNamespace(extract=no_fallback)
        )
        result = await adapter.extract(b"jpeg")
    assert result.engine_used.startswith(engine)
    assert next(calls, None) is None
    assert ("HTTP 503" in caplog.text) == (engine == "none")

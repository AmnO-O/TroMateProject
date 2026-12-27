"""Regenerate the synthetic photos in ``tests/system/data``: ``python -m tests.system.make_images``.

They are JPEG files because Telegram delivers every photo as JPEG. No real receipt, account or
person appears in them.
"""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

DATA_DIR = Path(__file__).resolve().parent / "data"
_PAGE = "<body style='margin:0;background:#777'><div style='{style}'>{body}</div>"
_PAPER = "background:#fff;margin:30px;padding:36px;font:26px/1.7 sans-serif;color:#111"
_METER = (
    "background:#eee;margin:40px;padding:50px;font:28px sans-serif;text-align:center;"
    "border-radius:40px"
)


def _rows(*rows: tuple[str, str]) -> str:
    cell = "<div style='display:flex;justify-content:space-between'><span>{}</span><b>{}</b></div>"
    return "".join(cell.format(*row) for row in rows)


_RECEIPT = "<h2 style='text-align:center'>BACH HOA XANH</h2><p>Ngày: 20/12/2026</p>" + _rows(
    ("Gạo ST25", "150.000"), ("Rau cải", "35.000"), ("Trứng gà", "60.000"),
    ("Tổng cộng", "245.000"),
)  # fmt: skip
_INVOICE = "<h2>HÓA ĐƠN TIỀN PHÒNG 11/2026</h2>" + _rows(
    ("Tiền phòng", "4.000.000"), ("Điện 1250 - 1380 x 5.000", "650.000"),
    ("Nước 52 - 70 x 15.000", "270.000"), ("Phí dịch vụ", "200.000"), ("Tổng cộng", "5.120.000"),
)  # fmt: skip
_DIGITS = "<p style='font:700 90px monospace;letter-spacing:14px;background:#111;color:#fff'>{}</p>"

IMAGES = {
    "receipt.jpg": (_PAPER, _RECEIPT),
    "receipt_blurred.jpg": (_PAPER + ";filter:blur(9px)", _RECEIPT),
    "landlord_invoice.jpg": (_PAPER, _INVOICE),
    "electricity_meter.jpg": (_METER, "CÔNG TƠ ĐIỆN<br>" + _DIGITS.format("01380") + "kWh"),
    "water_meter.jpg": (_METER, "ĐỒNG HỒ NƯỚC<br>" + _DIGITS.format("00070") + "m³"),
    "not_a_receipt.jpg": (
        "background:linear-gradient(#8ecae6 60%,#6a994e 60%);height:500px;margin:0", ""),
    "bank_transfer.jpg": (_PAPER, "<h2>Chuyển khoản thành công</h2>" + _rows(
        ("Số tiền", "200.000 VND"), ("Người nhận", "NGUYEN THI LAN"))),
}  # fmt: skip


def main() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 720, "height": 500})
        for name, (style, body) in IMAGES.items():
            page.set_content(_PAGE.format(style=style, body=body))
            page.screenshot(path=DATA_DIR / name, full_page=True, type="jpeg", quality=88)
        browser.close()


if __name__ == "__main__":
    main()

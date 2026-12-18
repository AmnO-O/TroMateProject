# ruff: noqa: E402
"""Unit tests for the pure-Python EMVCo / NAPAS 247 VietQR adapter."""

from __future__ import annotations

import base64
import sys
from pathlib import Path

# Ensure imports resolve to this worktree even when pytest uses another editable .venv.
WORKTREE_BACKEND = Path(__file__).resolve().parents[1]
if str(WORKTREE_BACKEND) not in sys.path:
    sys.path.insert(0, str(WORKTREE_BACKEND))

import pytest

from app.adapters import vietqr
from app.adapters.vietqr import (
    COUNTRY_VN,
    CURRENCY_VND,
    NAPAS_GUID,
    SERVICE_CODE_ACCOUNT,
    SERVICE_CODE_CARD,
    VIETNAM_BANKS,
    IQrGenerator,
    VietQRAdapter,
    build_vietqr_payload,
    crc16_ccitt,
    format_transfer_memo,
    lookup_bank,
    parse_tlv,
    render_vietqr_png_data_uri,
    render_vietqr_svg,
    sanitize_memo,
    strip_vietnamese_diacritics,
    validate_account_number,
    validate_bank_bin,
    verify_vietqr_crc,
)


def test_crc16_ccitt_standard_and_vietqr_vectors() -> None:
    # Standard CRC-16/CCITT-FALSE check value for "123456789"
    assert crc16_ccitt("123456789") == "29B1"

    # Static NAPAS VietQR vector (Techcombank 970407, account 19036475829011)
    static_expected = (
        "00020101021138580010A00000072701280006970407011419036475829011"
        "0208QRIBFTTA53037045802VN630437BD"
    )
    assert (
        build_vietqr_payload(bank_bin="970407", account_number="19036475829011")
        == static_expected
    )
    assert verify_vietqr_crc(static_expected) is True

    # Dynamic NAPAS VietQR vector (MBBank 970422, account 0123456789012, 100000 VND)
    dynamic_expected = (
        "00020101021238570010A0000007270127000697042201130123456789012"
        "0208QRIBFTTA530370454061000005802VN62150811CHUYEN TIEN6304902D"
    )
    assert (
        build_vietqr_payload(
            bank_bin="970422",
            account_number="0123456789012",
            amount=100_000,
            memo="CHUYEN TIEN",
        )
        == dynamic_expected
    )
    assert verify_vietqr_crc(dynamic_expected) is True


def test_emvco_tlv_structure_dynamic_and_static() -> None:
    dynamic_payload = build_vietqr_payload(
        bank_bin="970436",
        account_number="1023 4567 89",
        amount=250_000,
        memo="TROMATE P203 LINH TRA MINH A1B2C3",
    )
    assert verify_vietqr_crc(dynamic_payload) is True

    top = parse_tlv(dynamic_payload)
    assert list(top.keys()) == ["00", "01", "38", "53", "54", "58", "62", "63"]
    assert top["00"] == "01"
    assert top["01"] == "12"
    assert top["53"] == CURRENCY_VND
    assert top["54"] == "250000"
    assert top["58"] == COUNTRY_VN

    tag38 = parse_tlv(top["38"])
    assert list(tag38.keys()) == ["00", "01", "02"]
    assert tag38["00"] == NAPAS_GUID
    assert tag38["02"] == SERVICE_CODE_ACCOUNT

    beneficiary = parse_tlv(tag38["01"])
    assert beneficiary == {"00": "970436", "01": "1023456789"}

    tag62 = parse_tlv(top["62"])
    assert tag62 == {"08": "TROMATE P203 LINH TRA MINH A1B2C3"}

    # Static QR omits tag 54 and omits tag 62 when memo sanitizes to empty
    static_payload = build_vietqr_payload(
        bank_bin="970436",
        account_number="1023456789",
        amount=None,
        memo="   !!!   ",
        service_code=SERVICE_CODE_CARD,
    )
    assert verify_vietqr_crc(static_payload) is True
    static_top = parse_tlv(static_payload)
    assert list(static_top.keys()) == ["00", "01", "38", "53", "58", "63"]
    assert static_top["01"] == "11"
    assert parse_tlv(static_top["38"])["02"] == SERVICE_CODE_CARD


def test_verify_vietqr_crc_detects_tampering_and_malformed_inputs() -> None:
    payload = build_vietqr_payload("970436", "1023456789", amount=320_000, memo="TIEN PHONG")
    assert verify_vietqr_crc(payload) is True

    # Tamper amount digit
    tampered_amount = payload.replace("320000", "320001")
    assert verify_vietqr_crc(tampered_amount) is False

    # Tamper CRC char
    wrong_crc = payload[:-1] + ("0" if payload[-1] != "0" else "1")
    assert verify_vietqr_crc(wrong_crc) is False

    # Malformed / truncated / missing 6304
    assert verify_vietqr_crc("") is False
    assert verify_vietqr_crc("000201") is False
    assert verify_vietqr_crc(payload[:-8] + "6204ABCD") is False
    assert verify_vietqr_crc("0002016304ZZZZ") is False
    assert verify_vietqr_crc("0099016304ABCD") is False

    with pytest.raises(ValueError):
        parse_tlv("")
    with pytest.raises(ValueError):
        parse_tlv("001")
    with pytest.raises(ValueError):
        parse_tlv("XX0201")
    with pytest.raises(ValueError):
        parse_tlv("000501")


def test_vietnamese_diacritic_stripping_and_memo_formatting() -> None:
    # Includes đ/Đ and stacked Vietnamese accents (ặ, ổ, ữ, ệ, ừ, ắ, ồ, ử, ự, ở, ễ)
    assert strip_vietnamese_diacritics("điện nước Đặng Tổ Phượng") == "dien nuoc Dang To Phuong"
    assert strip_vietnamese_diacritics("Mặc Ổi Sữa Đậu Nành") == "Mac Oi Sua Dau Nanh"
    assert (
        strip_vietnamese_diacritics("ặ Ặ ổ Ổ ữ Ữ ệ ừ ắ ồ ử ự ở ễ")
        == "a A o O u U e u a o u u o e"
    )

    memo = format_transfer_memo("Phòng 203", "Linh", "Minh", "A1B2C3")
    assert memo == "TROMATE P203 LINH TRA MINH A1B2C3"

    memo_stacked = format_transfer_memo("203", "Đặng Mỹ Hạnh", "Đỗ Bảo Tổ", "9f8e7d")
    assert memo_stacked == "TROMATE P203 DANG MY HANH TRA DO BAO TO 9F8E7D"
    assert len(memo_stacked) <= 50

    # Long multi-word names compact gracefully to given names while preserving transfer_short_id
    long_memo = format_transfer_memo(
        "Phòng 203",
        "Nguyễn Hoàng Bảo Ngọc",
        "Trần Thị Minh Nguyệt",
        "AB12CD",
    )
    assert len(long_memo) <= 50
    assert long_memo == "TROMATE P203 NGOC TRA NGUYET AB12CD"

    # Extremely long single-word tokens still truncate safely <= 50 and preserve short ID
    extreme_memo = format_transfer_memo(
        "PHONGSIEUDAI123",
        "NGUYENVANAAAAAAAAAAAAA",
        "TRANTHIBBBBBBBBBBBBBBB",
        "XY99Z1",
    )
    assert len(extreme_memo) <= 50
    assert extreme_memo.endswith("XY99Z1")
    assert extreme_memo == extreme_memo.strip()
    assert extreme_memo.isascii()

    # sanitize_memo cleans special characters & truncates cleanly
    assert sanitize_memo("Tiền   điện/nước - T10!@#") == "TIEN DIEN NUOC T10"
    assert len(sanitize_memo("A " * 40)) <= 50
    assert not sanitize_memo("A " * 40).endswith(" ")


@pytest.mark.parametrize(
    ("expected_bin", "query"),
    [
        ("970436", "VCB"),
        ("970436", "Vietcombank"),
        ("970407", "tcb"),
        ("970422", "MB"),
        ("970422", "MBBank"),
        ("970418", "BIDV"),
        ("970415", "VietinBank"),
        ("970415", "970415"),
        ("970416", "ACB"),
        ("970423", "TPBank"),
        ("970432", "VPBank"),
        ("970403", "Sacombank"),
        ("970405", "Agribank"),
        ("970437", "HDBank"),
        ("970441", "VIB"),
        ("970443", "SHB"),
        ("970426", "MSB"),
        ("970448", "OCB"),
        ("970431", "Eximbank"),
        ("970449", "LPBank"),
        ("970440", "SeABank"),
        ("546034", "Cake"),
        ("546035", "Ubank"),
        ("970454", "Timo"),
        ("970454", "BVBank"),
    ],
)
def test_bank_bin_catalog_and_lookup(expected_bin: str, query: str) -> None:
    assert expected_bin in VIETNAM_BANKS
    bank = lookup_bank(query)
    assert bank is not None
    assert bank.bin == expected_bin


def test_validation_rejects_invalid_inputs() -> None:
    assert validate_bank_bin(" 970436 ") == "970436"
    assert validate_bank_bin("999999", require_known=False) == "999999"

    for bad_bin in ("", "97043", "9704361", "97043A", "VCB", "999999"):
        with pytest.raises(ValueError):
            validate_bank_bin(bad_bin)

    assert validate_account_number("1023 4567 89") == "1023456789"
    assert validate_account_number("0123-456-789") == "0123456789"

    for bad_account in ("", "12345", "1" * 20, "abc12345", "1023@4567"):
        with pytest.raises(ValueError):
            validate_account_number(bad_account)

    for bad_amount in (0, -50_000, True, 100.5, 10**13):
        with pytest.raises(ValueError):
            build_vietqr_payload("970436", "1023456789", amount=bad_amount)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        build_vietqr_payload("970436", "1023456789", service_code="INVALID")


def test_vietqr_adapter_and_qr_rendering() -> None:
    adapter = VietQRAdapter()
    assert isinstance(adapter, IQrGenerator)

    memo = format_transfer_memo("Phòng 203", "Linh", "Minh", "A1B2C3")
    result = adapter.generate(
        bank_bin="970436",
        account_number="1023 4567 89",
        amount=250_000,
        memo=memo,
        account_name="  NGUYEN HOANG MINH  ",
    )

    assert verify_vietqr_crc(result.payload) is True
    assert result.is_dynamic is True
    assert result.bank_bin == "970436"
    assert result.bank_code == "VCB"
    assert result.bank_name == "Vietcombank"
    assert result.account_number == "1023456789"
    assert result.account_name == "NGUYEN HOANG MINH"
    assert result.amount == 250_000
    assert result.memo == "TROMATE P203 LINH TRA MINH A1B2C3"

    assert result.svg.lstrip().startswith("<svg")
    assert "</svg>" in result.svg
    if vietqr._import_segno() is not None:
        assert "<path" in result.svg
        assert result.png_data_uri is not None
        assert result.png_data_uri.startswith("data:image/png;base64,")
        png_bytes = base64.b64decode(result.png_data_uri.split(",", 1)[1])
        assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")


def test_qr_renderer_graceful_fallback_without_segno(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vietqr, "_import_segno", lambda: None)

    payload = build_vietqr_payload("970436", "1023456789", amount=150_000, memo="TEST")
    svg = render_vietqr_svg(payload)
    assert svg.startswith("<svg")
    assert "VietQR" in svg
    assert render_vietqr_png_data_uri(payload) is None

    result = VietQRAdapter().generate(
        bank_bin="970436",
        account_number="1023456789",
        amount=150_000,
        memo="TEST",
    )
    assert verify_vietqr_crc(result.payload) is True
    assert result.svg.startswith("<svg")
    assert result.png_data_uri is None

    with pytest.raises(ValueError):
        render_vietqr_svg("   ")
    with pytest.raises(ValueError):
        render_vietqr_png_data_uri("")

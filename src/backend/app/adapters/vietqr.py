"""EMVCo / NAPAS 247 VietQR dynamic & static QR payload generator and renderer."""

from __future__ import annotations

import base64
import html
import io
import logging
import re
import unicodedata
from dataclasses import dataclass
from types import ModuleType
from typing import Protocol, runtime_checkable

logger = logging.getLogger(__name__)

NAPAS_GUID = "A000000727"
SERVICE_CODE_ACCOUNT = "QRIBFTTA"
SERVICE_CODE_CARD = "QRIBFTTC"
VALID_SERVICE_CODES = frozenset({SERVICE_CODE_ACCOUNT, SERVICE_CODE_CARD})

PAYLOAD_FORMAT_INDICATOR = "01"
INIT_METHOD_STATIC = "11"
INIT_METHOD_DYNAMIC = "12"
CURRENCY_VND = "704"
COUNTRY_VN = "VN"

DEFAULT_MEMO_MAX_LENGTH = 50
MAX_VND_AMOUNT_DIGITS = 13  # EMVCo tag 54 max length is 13 characters

_BIN_RE = re.compile(r"^\d{6}$")
_ACCOUNT_NUMBER_RE = re.compile(r"^[0-9]{6,19}$")
_HEX4_RE = re.compile(r"^[0-9A-Fa-f]{4}$")
_NON_MEMO_CHARS_RE = re.compile(r"[^A-Z0-9 ]+")
_MULTI_SPACE_RE = re.compile(r"\s+")
_PHONG_PREFIX_RE = re.compile(r"^PHONG\s+([A-Z0-9]+)$")
_ROOM_DIGITS_RE = re.compile(r"^\d+[A-Z]?$")


@dataclass(frozen=True, slots=True)
class BankInfo:
    """Metadata for a Vietnamese bank participating in NAPAS 247 / VietQR."""

    bin: str
    code: str
    short_name: str
    full_name: str
    aliases: tuple[str, ...] = ()


_BANK_LIST: tuple[BankInfo, ...] = (
    BankInfo(
        "970436",
        "VCB",
        "Vietcombank",
        "Ngân hàng TMCP Ngoại thương Việt Nam",
        ("VIETCOMBANK",),
    ),
    BankInfo(
        "970407",
        "TCB",
        "Techcombank",
        "Ngân hàng TMCP Kỹ thương Việt Nam",
        ("TECHCOMBANK",),
    ),
    BankInfo("970422", "MB", "MBBank", "Ngân hàng TMCP Quân đội", ("MBBANK", "MB BANK")),
    BankInfo(
        "970418",
        "BIDV",
        "BIDV",
        "Ngân hàng TMCP Đầu tư và Phát triển Việt Nam",
    ),
    BankInfo(
        "970415",
        "ICB",
        "VietinBank",
        "Ngân hàng TMCP Công thương Việt Nam",
        ("VIETINBANK", "VTB", "CTG"),
    ),
    BankInfo("970416", "ACB", "ACB", "Ngân hàng TMCP Á Châu"),
    BankInfo("970423", "TPB", "TPBank", "Ngân hàng TMCP Tiên Phong", ("TPBANK",)),
    BankInfo(
        "970432",
        "VPB",
        "VPBank",
        "Ngân hàng TMCP Việt Nam Thịnh Vượng",
        ("VPBANK",),
    ),
    BankInfo(
        "970403",
        "STB",
        "Sacombank",
        "Ngân hàng TMCP Sài Gòn Thương Tín",
        ("SACOMBANK",),
    ),
    BankInfo(
        "970405",
        "VBA",
        "Agribank",
        "Ngân hàng Nông nghiệp và Phát triển Nông thôn Việt Nam",
        ("AGRIBANK",),
    ),
    BankInfo(
        "970437",
        "HDB",
        "HDBank",
        "Ngân hàng TMCP Phát triển Thành phố Hồ Chí Minh",
        ("HDBANK",),
    ),
    BankInfo("970441", "VIB", "VIB", "Ngân hàng TMCP Quốc tế Việt Nam"),
    BankInfo("970443", "SHB", "SHB", "Ngân hàng TMCP Sài Gòn - Hà Nội"),
    BankInfo("970426", "MSB", "MSB", "Ngân hàng TMCP Hàng Hải Việt Nam"),
    BankInfo("970448", "OCB", "OCB", "Ngân hàng TMCP Phương Đông"),
    BankInfo(
        "970431",
        "EIB",
        "Eximbank",
        "Ngân hàng TMCP Xuất Nhập khẩu Việt Nam",
        ("EXIMBANK",),
    ),
    BankInfo(
        "970449",
        "LPB",
        "LPBank",
        "Ngân hàng TMCP Lộc Phát Việt Nam",
        ("LPBANK", "LIENVIETPOSTBANK"),
    ),
    BankInfo(
        "970440",
        "SEAB",
        "SeABank",
        "Ngân hàng TMCP Đông Nam Á",
        ("SEABANK",),
    ),
    BankInfo(
        "546034",
        "CAKE",
        "Cake",
        "Ngân hàng số CAKE by VPBank",
        ("CAKE BY VPBANK",),
    ),
    BankInfo(
        "546035",
        "UBANK",
        "Ubank",
        "Ngân hàng số Ubank by VPBank",
        ("UBANK BY VPBANK",),
    ),
    BankInfo(
        "970454",
        "VCCB",
        "BVBank",
        "Ngân hàng TMCP Bản Việt (BVBank / Timo)",
        ("TIMO", "BVBANK", "VIETCAPITALBANK", "TIMO BY BVBANK"),
    ),
    BankInfo("970425", "ABB", "ABBank", "Ngân hàng TMCP An Bình", ("ABBANK",)),
    BankInfo("970409", "BAB", "BacABank", "Ngân hàng TMCP Bắc Á", ("BACABANK",)),
    BankInfo("970438", "BVB", "BaoVietBank", "Ngân hàng TMCP Bảo Việt", ("BAOVIETBANK",)),
    BankInfo("422589", "CIMB", "CIMB", "Ngân hàng TNHH MTV CIMB Việt Nam"),
    BankInfo("970446", "COOPBANK", "CoopBank", "Ngân hàng Hợp tác xã Việt Nam"),
    BankInfo("970406", "DOB", "DongABank", "Ngân hàng TMCP Đông Á", ("DONGABANK",)),
    BankInfo("970452", "KLB", "KienLongBank", "Ngân hàng TMCP Kiên Long", ("KIENLONGBANK",)),
    BankInfo("970414", "MBV", "MBV", "Ngân hàng TNHH MTV Việt Nam Hiện Đại", ("OCEANBANK",)),
    BankInfo("970428", "NAB", "NamABank", "Ngân hàng TMCP Nam Á", ("NAMABANK",)),
    BankInfo("970419", "NCB", "NCB", "Ngân hàng TMCP Quốc Dân"),
    BankInfo("970430", "PGB", "PGBank", "Ngân hàng TMCP Thịnh vượng và Phát triển", ("PGBANK",)),
    BankInfo("970439", "PBVN", "PublicBank", "Ngân hàng TNHH MTV Public Việt Nam", ("PUBLICBANK",)),
    BankInfo("970412", "PVCB", "PVcomBank", "Ngân hàng TMCP Đại Chúng Việt Nam", ("PVCOMBANK",)),
    BankInfo("970429", "SCB", "SCB", "Ngân hàng TMCP Sài Gòn"),
    BankInfo("970400", "SGB", "SaigonBank", "Ngân hàng TMCP Sài Gòn Công Thương", ("SAIGONBANK",)),
    BankInfo("970424", "SHBVN", "ShinhanBank", "Ngân hàng TNHH MTV Shinhan Việt Nam", ("SHINHAN",)),
    BankInfo("970410", "SCVN", "StandardChartered", "Ngân hàng Standard Chartered Việt Nam"),
    BankInfo("970458", "UOB", "UOB", "Ngân hàng TNHH MTV United Overseas Bank Việt Nam"),
    BankInfo("970427", "VAB", "VietABank", "Ngân hàng TMCP Việt Á", ("VIETABANK",)),
    BankInfo("970433", "VIETBANK", "VietBank", "Ngân hàng TMCP Việt Nam Thương Tín"),
    BankInfo("970457", "WVN", "Woori", "Ngân hàng TNHH MTV Woori Việt Nam", ("WOORIBANK",)),
    BankInfo("971005", "VTLMONEY", "ViettelMoney", "Viettel Money", ("VIETTELPAY",)),
    BankInfo("971011", "VNPTMONEY", "VNPTMoney", "VNPT Money"),
)

VIETNAM_BANKS: dict[str, BankInfo] = {bank.bin: bank for bank in _BANK_LIST}

_BANK_LOOKUP_INDEX: dict[str, BankInfo] = {}
for _bank in _BANK_LIST:
    _keys = {
        _bank.bin,
        _bank.code.upper(),
        _bank.short_name.upper(),
        *(_a.upper() for _a in _bank.aliases),
    }
    for _key in _keys:
        _BANK_LOOKUP_INDEX[_key] = _bank


@dataclass(frozen=True, slots=True)
class VietQRResult:
    """Generated VietQR payload and rendered representations."""

    payload: str
    bank_bin: str
    bank_code: str
    bank_name: str
    account_number: str
    account_name: str | None
    amount: int | None
    memo: str
    svg: str
    png_data_uri: str | None
    is_dynamic: bool


@runtime_checkable
class IQrGenerator(Protocol):
    """Protocol for VietQR generators used by settlement services."""

    def generate(
        self,
        *,
        bank_bin: str,
        account_number: str,
        amount: int | None = None,
        memo: str = "",
        account_name: str | None = None,
    ) -> VietQRResult:
        """Generate a VietQR payload and rendered QR image(s)."""
        ...


def strip_vietnamese_diacritics(text: str) -> str:
    """Strip Vietnamese diacritics and map ``đ``/``Đ`` to ASCII ``d``/``D``."""

    replaced = text.replace("đ", "d").replace("Đ", "D")
    normalized = unicodedata.normalize("NFKD", replaced)
    without_marks = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    return without_marks.encode("ascii", "ignore").decode("ascii")


def sanitize_memo(memo: str, max_length: int = DEFAULT_MEMO_MAX_LENGTH) -> str:
    """Normalize a transfer memo to uppercase ASCII within ``max_length`` characters."""

    if max_length <= 0:
        raise ValueError("max_length must be positive")
    ascii_upper = strip_vietnamese_diacritics(memo).upper()
    cleaned = _NON_MEMO_CHARS_RE.sub(" ", ascii_upper)
    collapsed = _MULTI_SPACE_RE.sub(" ", cleaned).strip()
    if len(collapsed) <= max_length:
        return collapsed
    return collapsed[:max_length].rstrip()


def _format_room_token(room_name: str) -> str:
    cleaned = sanitize_memo(room_name, max_length=20)
    if not cleaned:
        return "ROOM"
    match = _PHONG_PREFIX_RE.match(cleaned)
    if match:
        return f"P{match.group(1)}"
    if _ROOM_DIGITS_RE.match(cleaned):
        return f"P{cleaned}"
    return cleaned


def format_transfer_memo(
    room_name: str,
    payer_name: str,
    recipient_name: str,
    transfer_short_id: str,
    *,
    max_length: int = DEFAULT_MEMO_MAX_LENGTH,
) -> str:
    """Format a TroMate bank transfer memo matching ``TroMate_UI_Design_System.md`` & ``UC09``.

    Example: ``TROMATE P203 LINH TRA MINH A1B2C3``.
    """

    if max_length <= 0:
        raise ValueError("max_length must be positive")

    room_token = _format_room_token(room_name)
    payer_token = sanitize_memo(payer_name, max_length=max_length) or "MEMBER"
    recipient_token = sanitize_memo(recipient_name, max_length=max_length) or "MEMBER"
    id_token = sanitize_memo(transfer_short_id, max_length=max_length)

    def _assemble(room: str, payer: str, recipient: str, short_id: str) -> str:
        parts = ["TROMATE", room, payer, "TRA", recipient]
        if short_id:
            parts.append(short_id)
        return " ".join(part for part in parts if part)

    full = _assemble(room_token, payer_token, recipient_token, id_token)
    if len(full) <= max_length:
        return full

    # Prefer keeping Vietnamese given names (last word) over dropping the trailing transfer ID.
    short_payer = payer_token.split()[-1]
    short_recipient = recipient_token.split()[-1]
    compact = _assemble(room_token, short_payer, short_recipient, id_token)
    if len(compact) <= max_length:
        return compact

    if id_token and len(id_token) + 2 <= max_length:
        prefix_budget = max_length - len(id_token) - 1
        prefix = _assemble(room_token, short_payer, short_recipient, "")
        trimmed_prefix = prefix[:prefix_budget].rstrip()
        if trimmed_prefix:
            return f"{trimmed_prefix} {id_token}"

    return compact[:max_length].rstrip()


def lookup_bank(identifier: str) -> BankInfo | None:
    """Look up a Vietnamese bank by 6-digit BIN, short code, short name, or alias."""

    if not isinstance(identifier, str):
        return None
    normalized = _MULTI_SPACE_RE.sub(" ", strip_vietnamese_diacritics(identifier).strip().upper())
    if not normalized:
        return None
    return _BANK_LOOKUP_INDEX.get(normalized)


def validate_bank_bin(bank_bin: str, *, require_known: bool = True) -> str:
    """Validate a 6-digit NAPAS bank BIN and optionally require it to be in ``VIETNAM_BANKS``."""

    if not isinstance(bank_bin, str):
        raise ValueError("Bank BIN must be a string")
    cleaned = bank_bin.strip()
    if not _BIN_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid bank BIN '{bank_bin}': expected exactly 6 digits")
    if require_known and cleaned not in VIETNAM_BANKS:
        raise ValueError(f"Unsupported or unknown Vietnamese bank BIN: '{cleaned}'")
    return cleaned


def validate_account_number(account_number: str) -> str:
    """Normalize and validate a Vietnamese bank account number (6-19 digits)."""

    if not isinstance(account_number, str):
        raise ValueError("Account number must be a string")
    cleaned = re.sub(r"[\s-]+", "", account_number.strip())
    if not _ACCOUNT_NUMBER_RE.fullmatch(cleaned):
        raise ValueError(
            "Invalid account number: expected 6 to 19 digits (spaces/hyphens allowed)"
        )
    return cleaned


def _encode_tlv(tag: str, value: str) -> str:
    if not re.fullmatch(r"\d{2}", tag):
        raise ValueError(f"Invalid TLV tag: '{tag}'")
    byte_len = len(value.encode("utf-8"))
    if byte_len == 0 or byte_len > 99:
        raise ValueError(f"TLV tag '{tag}' value length must be 1..99, got {byte_len}")
    return f"{tag}{byte_len:02d}{value}"


def crc16_ccitt(data: str) -> str:
    """Compute EMVCo CRC-16/CCITT-FALSE (poly ``0x1021``, init ``0xFFFF``) as 4 uppercase hex."""

    crc = 0xFFFF
    for byte in data.encode("utf-8"):
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return f"{crc:04X}"


def parse_tlv(payload: str) -> dict[str, str]:
    """Parse an EMVCo TLV string into ``{tag: value}``."""

    if not isinstance(payload, str) or not payload:
        raise ValueError("TLV payload must be a non-empty string")

    parsed: dict[str, str] = {}
    idx = 0
    total = len(payload)
    while idx < total:
        if idx + 4 > total:
            raise ValueError(f"Truncated TLV header at index {idx}")
        tag = payload[idx : idx + 2]
        length_str = payload[idx + 2 : idx + 4]
        if not tag.isdigit() or not length_str.isdigit():
            raise ValueError(f"Malformed TLV tag/length '{payload[idx : idx + 4]}' at index {idx}")
        length = int(length_str)
        start = idx + 4
        end = start + length
        if end > total:
            raise ValueError(
                f"TLV tag '{tag}' declares length {length}, exceeding payload bounds at index {idx}"
            )
        parsed[tag] = payload[start:end]
        idx = end
    return parsed


def verify_vietqr_crc(payload: str) -> bool:
    """Verify EMVCo TLV structure and trailing CRC-16/CCITT-FALSE tag ``63``."""

    if not isinstance(payload, str) or len(payload) < 12:
        return False
    if payload[-8:-4] != "6304":
        return False
    crc_hex = payload[-4:]
    if not _HEX4_RE.fullmatch(crc_hex):
        return False
    try:
        parsed = parse_tlv(payload)
    except ValueError:
        return False
    if parsed.get("63") != crc_hex:
        return False
    return crc16_ccitt(payload[:-4]) == crc_hex.upper()


def build_vietqr_payload(
    bank_bin: str,
    account_number: str,
    amount: int | None = None,
    memo: str = "",
    *,
    service_code: str = SERVICE_CODE_ACCOUNT,
    require_known_bank: bool = True,
) -> str:
    """Build an EMVCo / NAPAS 247 VietQR payload string.

    - Dynamic QR (``01=12``) when ``amount`` is provided (positive integer VND).
    - Static QR (``01=11``) when ``amount is None``.
    """

    validated_bin = validate_bank_bin(bank_bin, require_known=require_known_bank)
    validated_account = validate_account_number(account_number)

    if service_code not in VALID_SERVICE_CODES:
        raise ValueError(f"Unsupported NAPAS service code: '{service_code}'")

    if amount is not None:
        if isinstance(amount, bool) or not isinstance(amount, int):
            raise ValueError("Amount must be a positive integer in VND")
        if amount <= 0:
            raise ValueError("Amount must be greater than zero VND")
        amount_str = str(amount)
        if len(amount_str) > MAX_VND_AMOUNT_DIGITS:
            raise ValueError(f"Amount exceeds maximum {MAX_VND_AMOUNT_DIGITS} digits")
        init_method = INIT_METHOD_DYNAMIC
    else:
        amount_str = None
        init_method = INIT_METHOD_STATIC

    beneficiary_org = _encode_tlv("00", validated_bin) + _encode_tlv("01", validated_account)
    napas_account_info = (
        _encode_tlv("00", NAPAS_GUID)
        + _encode_tlv("01", beneficiary_org)
        + _encode_tlv("02", service_code)
    )

    chunks = [
        _encode_tlv("00", PAYLOAD_FORMAT_INDICATOR),
        _encode_tlv("01", init_method),
        _encode_tlv("38", napas_account_info),
        _encode_tlv("53", CURRENCY_VND),
    ]
    if amount_str is not None:
        chunks.append(_encode_tlv("54", amount_str))
    chunks.append(_encode_tlv("58", COUNTRY_VN))

    sanitized_memo = sanitize_memo(memo) if memo else ""
    if sanitized_memo:
        chunks.append(_encode_tlv("62", _encode_tlv("08", sanitized_memo)))

    body_for_crc = "".join(chunks) + "6304"
    return body_for_crc + crc16_ccitt(body_for_crc)


def _import_segno() -> ModuleType | None:
    try:
        import segno
    except ImportError:
        return None
    return segno


def render_vietqr_svg(payload: str, *, scale: int = 4, border: int = 2) -> str:
    """Render a VietQR payload as an SVG string using ``segno``, with a safe SVG fallback."""

    if not isinstance(payload, str) or not payload.strip():
        raise ValueError("QR payload must be a non-empty string")

    segno_mod = _import_segno()
    if segno_mod is not None:
        try:
            qr = segno_mod.make(payload, error="m")
            buf = io.BytesIO()
            qr.save(buf, kind="svg", scale=scale, border=border, xmldecl=False)
            return buf.getvalue().decode("utf-8")
        except Exception as exc:
            logger.warning(
                "segno SVG render failed (%s); returning fallback SVG", type(exc).__name__
            )

    escaped = html.escape(payload, quote=True)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200" '
        'width="200" height="200" role="img" aria-label="VietQR fallback">'
        f"<title>VietQR Payload: {escaped}</title>"
        '<rect width="200" height="200" fill="#FFFFFF" stroke="#ECE5DA" rx="12"/>'
        '<text x="100" y="96" text-anchor="middle" font-family="sans-serif" '
        'font-size="13" fill="#1E2B2A">VietQR</text>'
        '<text x="100" y="116" text-anchor="middle" font-family="sans-serif" '
        'font-size="11" fill="#6E716D">QR renderer unavailable</text>'
        "</svg>"
    )


def render_vietqr_png_data_uri(
    payload: str, *, scale: int = 6, border: int = 2
) -> str | None:
    """Render a VietQR payload as a PNG data URI, or ``None`` if unavailable."""

    if not isinstance(payload, str) or not payload.strip():
        raise ValueError("QR payload must be a non-empty string")

    segno_mod = _import_segno()
    if segno_mod is None:
        return None

    try:
        qr = segno_mod.make(payload, error="m")
        buf = io.BytesIO()
        qr.save(buf, kind="png", scale=scale, border=border)
        encoded = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{encoded}"
    except Exception as exc:
        logger.warning("segno PNG render failed (%s); returning None", type(exc).__name__)
        return None


class VietQRAdapter:
    """Default ``IQrGenerator`` producing EMVCo VietQR payloads plus SVG and PNG data URIs."""

    def __init__(self, *, require_known_bank: bool = True) -> None:
        self.require_known_bank = require_known_bank

    def generate(
        self,
        *,
        bank_bin: str,
        account_number: str,
        amount: int | None = None,
        memo: str = "",
        account_name: str | None = None,
    ) -> VietQRResult:
        """Validate inputs, build EMVCo VietQR payload, and render SVG + PNG data URI."""

        validated_bin = validate_bank_bin(bank_bin, require_known=self.require_known_bank)
        validated_account = validate_account_number(account_number)
        sanitized_memo = sanitize_memo(memo) if memo else ""

        payload = build_vietqr_payload(
            validated_bin,
            validated_account,
            amount=amount,
            memo=sanitized_memo,
            require_known_bank=self.require_known_bank,
        )
        bank = VIETNAM_BANKS.get(validated_bin)
        bank_code = bank.code if bank is not None else validated_bin
        bank_name = bank.short_name if bank is not None else validated_bin

        return VietQRResult(
            payload=payload,
            bank_bin=validated_bin,
            bank_code=bank_code,
            bank_name=bank_name,
            account_number=validated_account,
            account_name=account_name.strip() if account_name else None,
            amount=amount,
            memo=sanitized_memo,
            svg=render_vietqr_svg(payload),
            png_data_uri=render_vietqr_png_data_uri(payload),
            is_dynamic=amount is not None,
        )

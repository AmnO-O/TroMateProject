"""Pure-Python authentication helpers for the App Operator Console (UC14).

Covers:
* Password hashing and verification using ``hashlib.scrypt`` + 16-byte random salt.
* RFC 6238 TOTP (HMAC-SHA1, 30-second step, 6 digits) + ``otpauth://`` URI builder.
* Signed operator bearer tokens (base64url JSON + HMAC-SHA256 + ``exp`` check).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import struct
import time
from dataclasses import dataclass
from urllib.parse import quote, urlencode

_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SCRYPT_SALT_BYTES = 16

_TOTP_STEP_SECONDS = 30
_TOTP_DIGITS = 6
_TOTP_SECRET_BYTES = 20
_TOTP_CODE_RE = re.compile(r"^\d{6}$")


class OperatorTokenError(ValueError):
    """Structured error raised when an operator bearer token is invalid or expired."""

    def __init__(self, code: str, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class OperatorTokenPayload:
    """Verified claims extracted from an operator bearer token."""

    operator_id: str
    username: str
    iat: int
    exp: int


def hash_password(password: str) -> str:
    """Hash a plaintext password using ``scrypt`` and a random 16-byte salt."""

    if not isinstance(password, str) or not password:
        raise ValueError("Password must not be empty")
    salt = secrets.token_bytes(_SCRYPT_SALT_BYTES)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored ``scrypt`` hash in constant time."""

    if not isinstance(password, str) or not password or not isinstance(stored_hash, str):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
    except ValueError:
        return False
    if n <= 1 or r <= 0 or p <= 0 or not salt or not expected:
        return False
    try:
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
    except ValueError:
        return False
    return hmac.compare_digest(derived, expected)


def generate_totp_secret() -> str:
    """Generate a random 160-bit (20-byte) base32-encoded TOTP secret."""

    return base64.b32encode(secrets.token_bytes(_TOTP_SECRET_BYTES)).decode("ascii")


def _decode_totp_secret(secret: str) -> bytes:
    if not isinstance(secret, str):
        raise ValueError("TOTP secret must be a string")
    normalized = secret.strip().replace(" ", "").upper()
    if not normalized:
        raise ValueError("TOTP secret must not be empty")
    padding = "=" * ((-len(normalized)) % 8)
    try:
        return base64.b32decode(normalized + padding, casefold=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid base32 TOTP secret") from exc


def generate_totp_code(secret: str, for_time: int | None = None) -> str:
    """Compute a 6-digit RFC 6238 TOTP code (HMAC-SHA1, 30-second step)."""

    key = _decode_totp_secret(secret)
    timestamp = int(time.time()) if for_time is None else int(for_time)
    if timestamp < 0:
        raise ValueError("Timestamp must be non-negative")
    counter = timestamp // _TOTP_STEP_SECONDS
    counter_bytes = struct.pack(">Q", counter)
    digest = hmac.new(key, counter_bytes, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = int.from_bytes(digest[offset : offset + 4], "big") & 0x7FFFFFFF
    code_int = binary % (10**_TOTP_DIGITS)
    return f"{code_int:0{_TOTP_DIGITS}d}"


def verify_totp_code_step(
    secret: str,
    code: str,
    *,
    window: int = 1,
    for_time: int | None = None,
) -> int | None:
    """Verify a 6-digit TOTP code and return the matched time step, or ``None``."""

    if not isinstance(code, str):
        return None
    normalized = code.strip()
    if not _TOTP_CODE_RE.fullmatch(normalized):
        return None
    if window < 0:
        raise ValueError("window must be non-negative")
    try:
        _decode_totp_secret(secret)
    except ValueError:
        return None

    timestamp = int(time.time()) if for_time is None else int(for_time)
    if timestamp < 0:
        return None

    matched_step: int | None = None
    for delta in range(-window, window + 1):
        step_time = timestamp + delta * _TOTP_STEP_SECONDS
        if step_time < 0:
            continue
        candidate = generate_totp_code(secret, for_time=step_time)
        if hmac.compare_digest(candidate, normalized):
            matched_step = step_time // _TOTP_STEP_SECONDS
    return matched_step


def verify_totp_code(
    secret: str,
    code: str,
    *,
    window: int = 1,
    for_time: int | None = None,
) -> bool:
    """Verify a 6-digit TOTP code allowing ``+-window`` 30-second time steps."""

    return (
        verify_totp_code_step(secret, code, window=window, for_time=for_time) is not None
    )


def build_totp_uri(username: str, secret: str, issuer: str = "TroMate Operator") -> str:
    """Build an ``otpauth://totp/...`` provisioning URI for authenticator apps."""

    clean_user = username.strip()
    clean_issuer = issuer.strip() or "TroMate Operator"
    clean_secret = secret.strip().replace(" ", "").upper()
    label = f"{quote(clean_issuer)}:{quote(clean_user)}"
    query = urlencode(
        {
            "secret": clean_secret,
            "issuer": clean_issuer,
            "algorithm": "SHA1",
            "digits": str(_TOTP_DIGITS),
            "period": str(_TOTP_STEP_SECONDS),
        }
    )
    return f"otpauth://totp/{label}?{query}"


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    if not segment:
        raise ValueError("Empty base64url segment")
    padded = segment + ("=" * ((-len(segment)) % 4))
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def create_operator_token(
    operator_id: str,
    username: str,
    secret: str,
    ttl_minutes: int = 480,
    *,
    now: int | None = None,
) -> str:
    """Create a signed HMAC-SHA256 bearer token for an authenticated operator."""

    if not secret:
        raise ValueError("Operator token secret must not be empty")
    if ttl_minutes <= 0:
        raise ValueError("ttl_minutes must be positive")
    issued_at = int(time.time()) if now is None else int(now)
    expires_at = issued_at + ttl_minutes * 60

    header_b64 = _b64url_encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
    )
    payload_b64 = _b64url_encode(
        json.dumps(
            {
                "sub": str(operator_id),
                "operator_id": str(operator_id),
                "username": username,
                "iat": issued_at,
                "exp": expires_at,
            },
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def verify_operator_token(
    token: str,
    secret: str,
    *,
    now: int | None = None,
) -> OperatorTokenPayload:
    """Verify signature, structure, and expiry of an operator bearer token."""

    if not isinstance(token, str) or not token.strip():
        raise OperatorTokenError("INVALID_TOKEN", "Operator token is missing")
    if not secret:
        raise OperatorTokenError("INVALID_TOKEN", "Operator token verification failed")

    parts = token.strip().split(".")
    if len(parts) != 3:
        raise OperatorTokenError("INVALID_TOKEN", "Malformed operator token")

    header_b64, payload_b64, sig_b64 = parts
    try:
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    except UnicodeEncodeError as exc:
        raise OperatorTokenError("INVALID_TOKEN", "Malformed operator token") from exc
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        provided_sig = _b64url_decode(sig_b64)
    except (binascii.Error, ValueError) as exc:
        raise OperatorTokenError("INVALID_TOKEN", "Malformed operator token signature") from exc

    if not hmac.compare_digest(expected_sig, provided_sig):
        raise OperatorTokenError("INVALID_SIGNATURE", "Invalid operator token signature")

    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise OperatorTokenError("INVALID_TOKEN", "Malformed operator token payload") from exc

    if not isinstance(header, dict) or header.get("alg") != "HS256" or header.get("typ") != "JWT":
        raise OperatorTokenError("INVALID_TOKEN", "Unsupported operator token header")
    if not isinstance(payload, dict):
        raise OperatorTokenError("INVALID_TOKEN", "Malformed operator token claims")

    operator_id = payload.get("operator_id") or payload.get("sub")
    username = payload.get("username")
    iat = payload.get("iat")
    exp = payload.get("exp")
    if (
        not isinstance(operator_id, str)
        or not operator_id
        or not isinstance(username, str)
        or not username
        or not isinstance(iat, int)
        or isinstance(iat, bool)
        or not isinstance(exp, int)
        or isinstance(exp, bool)
    ):
        raise OperatorTokenError("INVALID_TOKEN", "Invalid operator token claims")

    current_time = int(time.time()) if now is None else int(now)
    if current_time >= exp:
        raise OperatorTokenError("TOKEN_EXPIRED", "Operator session has expired")

    return OperatorTokenPayload(
        operator_id=operator_id,
        username=username,
        iat=iat,
        exp=exp,
    )

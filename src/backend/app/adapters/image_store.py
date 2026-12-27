"""Image storage abstraction with Local filesystem and Cloudflare R2 backends."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Protocol, runtime_checkable
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx

ALLOWED_IMAGE_MIME_TYPES: frozenset[str] = frozenset(
    {"image/jpeg", "image/png", "image/webp"}
)
ALLOWED_IMAGE_EXTENSIONS: frozenset[str] = frozenset({"jpg", "jpeg", "png", "webp"})
MAX_IMAGE_BYTES: int = 10 * 1024 * 1024  # 10 MB
_EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_SAFE_KEY_PART_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")


class ImageStoreError(Exception):
    """Base error for image storage operations."""


class ImageValidationError(ImageStoreError, ValueError):
    """Raised when an uploaded image fails MIME type or size validation."""


class InvalidObjectKeyError(ImageStoreError, ValueError):
    """Raised when an object key is empty, malformed, or attempts path traversal."""


class ObjectNotFoundError(ImageStoreError, FileNotFoundError):
    """Raised when an object does not exist in the image store."""


@dataclass(frozen=True, slots=True)
class StoredObject:
    """Metadata returned after storing an image object."""

    object_key: str
    content_type: str
    size_bytes: int
    sha256_hash: str


@runtime_checkable
class IImageStore(Protocol):
    """Async object storage protocol for receipt, invoice, meter, and proof images."""

    async def put(self, object_key: str, data: bytes, content_type: str) -> StoredObject: ...

    async def get(self, object_key: str) -> tuple[bytes, str]: ...

    async def delete(self, object_key: str) -> None: ...

    async def exists(self, object_key: str) -> bool: ...


def _has_valid_image_signature(data: bytes, mime_type: str) -> bool:
    if mime_type == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if mime_type == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if mime_type == "image/webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def validate_image_upload(
    data: bytes,
    content_type: str,
    *,
    max_bytes: int = MAX_IMAGE_BYTES,
) -> str:
    """Validate image payload size, MIME type, and magic-byte signature."""

    normalized_mime = content_type.split(";", 1)[0].strip().lower()
    if normalized_mime not in ALLOWED_IMAGE_MIME_TYPES:
        allowed = ", ".join(sorted(ALLOWED_IMAGE_MIME_TYPES))
        raise ImageValidationError(
            f"Unsupported image MIME type {content_type!r}; allowed: {allowed}"
        )
    if not data:
        raise ImageValidationError("Image payload must not be empty")
    if len(data) > max_bytes:
        raise ImageValidationError(
            f"Image payload size {len(data)} bytes exceeds maximum {max_bytes} bytes"
        )
    if not _has_valid_image_signature(data, normalized_mime):
        raise ImageValidationError(
            f"Image payload bytes do not match declared MIME type {normalized_mime!r}"
        )
    return normalized_mime


def validate_object_key(object_key: str) -> str:
    """Validate and normalize an object key, rejecting path traversal attempts."""

    if not isinstance(object_key, str):
        raise InvalidObjectKeyError("Object key must be a string")
    raw = object_key.strip()
    if not raw or "\x00" in raw or "\\" in raw or raw.startswith("/"):
        raise InvalidObjectKeyError(f"Invalid object key: {object_key!r}")
    if _WINDOWS_DRIVE_RE.match(raw):
        raise InvalidObjectKeyError(f"Invalid object key: {object_key!r}")

    posix_path = PurePosixPath(raw)
    parts = posix_path.parts
    if not parts:
        raise InvalidObjectKeyError(f"Invalid object key: {object_key!r}")

    for part in parts:
        if part in {"", ".", ".."} or not _SAFE_KEY_PART_RE.fullmatch(part):
            raise InvalidObjectKeyError(f"Unsafe object key segment {part!r} in {object_key!r}")

    normalized = "/".join(parts)
    if normalized.endswith(".meta.json"):
        raise InvalidObjectKeyError("Object key must not end with reserved .meta.json suffix")
    return normalized


def build_object_key(
    room_id: str | int,
    kind: str,
    extension: str,
    *,
    object_id: str | None = None,
) -> str:
    """Build a safe, collision-resistant object key for a room image upload."""

    room_str = str(room_id).strip()
    if not _SAFE_SEGMENT_RE.fullmatch(room_str):
        raise InvalidObjectKeyError(f"Invalid room_id for object key: {room_id!r}")

    kind_str = kind.strip().lower()
    if not _SAFE_SEGMENT_RE.fullmatch(kind_str):
        raise InvalidObjectKeyError(f"Invalid kind for object key: {kind!r}")

    ext_str = extension.strip().lstrip(".").lower()
    if ext_str not in ALLOWED_IMAGE_EXTENSIONS:
        raise ImageValidationError(
            f"Unsupported image extension {extension!r}; allowed: "
            f"{', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}"
        )

    uid = (object_id or uuid4().hex).strip()
    if not _SAFE_SEGMENT_RE.fullmatch(uid):
        raise InvalidObjectKeyError(f"Invalid object_id for object key: {object_id!r}")

    return f"rooms/{room_str}/{kind_str}/{uid}.{ext_str}"


def _atomic_write_bytes(target: Path, payload: bytes) -> None:
    """Write ``payload`` to ``target`` via a same-directory temporary file and atomic replace."""

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            tmp_file.write(payload)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise


class LocalImageStore:
    """Filesystem-backed image store with path traversal protection and atomic writes."""

    def __init__(self, root_dir: Path | str) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_paths(self, object_key: str) -> tuple[str, Path, Path]:
        normalized = validate_object_key(object_key)
        target = (self.root_dir / Path(*normalized.split("/"))).resolve()
        if target == self.root_dir or not target.is_relative_to(self.root_dir):
            raise InvalidObjectKeyError(f"Object key escapes storage root: {object_key!r}")

        meta_path = (target.parent / f"{target.name}.meta.json").resolve()
        if not meta_path.is_relative_to(self.root_dir):
            raise InvalidObjectKeyError(f"Metadata path escapes storage root: {object_key!r}")
        return normalized, target, meta_path

    def _put_sync(self, object_key: str, data: bytes, content_type: str) -> StoredObject:
        normalized_mime = validate_image_upload(data, content_type)
        normalized_key, target, meta_path = self._resolve_paths(object_key)
        sha256_hash = hashlib.sha256(data).hexdigest()
        meta_payload = json.dumps(
            {
                "object_key": normalized_key,
                "content_type": normalized_mime,
                "size_bytes": len(data),
                "sha256_hash": sha256_hash,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        _atomic_write_bytes(target, data)
        _atomic_write_bytes(meta_path, meta_payload)
        return StoredObject(
            object_key=normalized_key,
            content_type=normalized_mime,
            size_bytes=len(data),
            sha256_hash=sha256_hash,
        )

    def _get_sync(self, object_key: str) -> tuple[bytes, str]:
        _, target, meta_path = self._resolve_paths(object_key)
        if not target.is_file():
            raise ObjectNotFoundError(f"Object not found: {object_key!r}")
        data = target.read_bytes()
        content_type = "application/octet-stream"
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                raw_ct = meta.get("content_type")
                if isinstance(raw_ct, str) and raw_ct.strip():
                    content_type = raw_ct.strip()
            except (json.JSONDecodeError, OSError):
                pass
        return data, content_type

    def _delete_sync(self, object_key: str) -> None:
        _, target, meta_path = self._resolve_paths(object_key)
        target.unlink(missing_ok=True)
        meta_path.unlink(missing_ok=True)

    def _exists_sync(self, object_key: str) -> bool:
        _, target, _ = self._resolve_paths(object_key)
        return target.is_file()

    async def put(self, object_key: str, data: bytes, content_type: str) -> StoredObject:
        return await asyncio.to_thread(self._put_sync, object_key, data, content_type)

    async def get(self, object_key: str) -> tuple[bytes, str]:
        return await asyncio.to_thread(self._get_sync, object_key)

    async def delete(self, object_key: str) -> None:
        await asyncio.to_thread(self._delete_sync, object_key)

    async def exists(self, object_key: str) -> bool:
        return await asyncio.to_thread(self._exists_sync, object_key)


def _hmac_sha256(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


class R2ImageStore:
    """Cloudflare R2 (S3-compatible) image store using pure-Python AWS SigV4 over httpx."""

    def __init__(
        self,
        endpoint_url: str,
        access_key_id: str,
        secret_access_key: str,
        bucket_name: str,
        client: httpx.AsyncClient | None = None,
        *,
        region: str = "auto",
        timeout_s: float = 30.0,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        cleaned_endpoint = endpoint_url.strip().rstrip("/")
        parsed = urlsplit(cleaned_endpoint)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"Invalid R2 endpoint_url: {endpoint_url!r}")
        if not access_key_id.strip() or not secret_access_key.strip() or not bucket_name.strip():
            raise ValueError("R2 access_key_id, secret_access_key, and bucket_name are required")

        self.endpoint_url = cleaned_endpoint
        self._scheme = parsed.scheme
        self._host = parsed.netloc
        self._base_path = parsed.path.rstrip("/")
        self.access_key_id = access_key_id.strip()
        self.secret_access_key = secret_access_key.strip()
        self.bucket_name = bucket_name.strip().strip("/")
        self._client = client
        self.region = region.strip() or "auto"
        self.timeout_s = timeout_s
        self._now_fn = now_fn or (lambda: datetime.now(UTC))

    def _build_url_and_uri(self, object_key: str) -> tuple[str, str, str]:
        normalized_key = validate_object_key(object_key)
        raw_path = f"{self._base_path}/{self.bucket_name}/{normalized_key}"
        canonical_uri = quote(raw_path, safe="/-_.~")
        url = f"{self._scheme}://{self._host}{canonical_uri}"
        return normalized_key, url, canonical_uri

    def build_sigv4_headers(
        self,
        method: str,
        canonical_uri: str,
        payload: bytes = b"",
        *,
        content_type: str | None = None,
        query_string: str = "",
    ) -> dict[str, str]:
        """Construct AWS Signature Version 4 headers for an S3-compatible request."""

        now = self._now_fn().astimezone(UTC)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        payload_hash = hashlib.sha256(payload).hexdigest() if payload else _EMPTY_SHA256

        headers_to_sign: dict[str, str] = {
            "host": self._host,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
        }
        if content_type:
            headers_to_sign["content-type"] = content_type

        sorted_keys = sorted(headers_to_sign)
        canonical_headers = "".join(f"{k}:{headers_to_sign[k]}\n" for k in sorted_keys)
        signed_headers = ";".join(sorted_keys)

        canonical_request = "\n".join(
            [
                method.upper(),
                canonical_uri,
                query_string,
                canonical_headers,
                signed_headers,
                payload_hash,
            ]
        )
        credential_scope = f"{date_stamp}/{self.region}/s3/aws4_request"
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                credential_scope,
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )

        k_date = _hmac_sha256(f"AWS4{self.secret_access_key}".encode(), date_stamp)
        k_region = hmac.new(k_date, self.region.encode("utf-8"), hashlib.sha256).digest()
        k_service = hmac.new(k_region, b"s3", hashlib.sha256).digest()
        k_signing = hmac.new(k_service, b"aws4_request", hashlib.sha256).digest()
        signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

        authorization = (
            f"AWS4-HMAC-SHA256 Credential={self.access_key_id}/{credential_scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        )

        out_headers = {
            "Host": self._host,
            "x-amz-date": amz_date,
            "x-amz-content-sha256": payload_hash,
            "Authorization": authorization,
        }
        if content_type:
            out_headers["Content-Type"] = content_type
        return out_headers

    async def _send(
        self,
        method: str,
        object_key: str,
        *,
        payload: bytes = b"",
        content_type: str | None = None,
    ) -> tuple[str, httpx.Response]:
        normalized_key, url, canonical_uri = self._build_url_and_uri(object_key)
        headers = self.build_sigv4_headers(
            method,
            canonical_uri,
            payload=payload,
            content_type=content_type,
        )
        if self._client is not None:
            response = await self._client.request(
                method,
                url,
                headers=headers,
                content=payload if payload else None,
                timeout=self.timeout_s,
            )
        else:
            async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                response = await client.request(
                    method,
                    url,
                    headers=headers,
                    content=payload if payload else None,
                )
        return normalized_key, response

    async def put(self, object_key: str, data: bytes, content_type: str) -> StoredObject:
        normalized_mime = validate_image_upload(data, content_type)
        sha256_hash = hashlib.sha256(data).hexdigest()
        normalized_key, response = await self._send(
            "PUT",
            object_key,
            payload=data,
            content_type=normalized_mime,
        )
        response.raise_for_status()
        return StoredObject(
            object_key=normalized_key,
            content_type=normalized_mime,
            size_bytes=len(data),
            sha256_hash=sha256_hash,
        )

    async def get(self, object_key: str) -> tuple[bytes, str]:
        _, response = await self._send("GET", object_key)
        if response.status_code == 404:
            raise ObjectNotFoundError(f"Object not found in R2: {object_key!r}")
        response.raise_for_status()
        content_type = response.headers.get("content-type", "application/octet-stream")
        return response.content, content_type

    async def delete(self, object_key: str) -> None:
        _, response = await self._send("DELETE", object_key)
        if response.status_code == 404:
            return
        response.raise_for_status()

    async def exists(self, object_key: str) -> bool:
        _, response = await self._send("HEAD", object_key)
        if response.status_code == 404:
            return False
        response.raise_for_status()
        return True


def create_image_store(
    backend: str = "local",
    *,
    local_root: Path | str = Path("data/uploads"),
    r2_endpoint_url: str = "",
    r2_access_key_id: str = "",
    r2_secret_access_key: str = "",
    r2_bucket_name: str = "",
    r2_region: str = "auto",
    client: httpx.AsyncClient | None = None,
) -> IImageStore:
    """Create an image store backend, defaulting to ``LocalImageStore`` if R2 is unconfigured."""

    normalized_backend = (backend or "local").strip().lower()
    has_r2_credentials = all(
        value.strip()
        for value in (r2_endpoint_url, r2_access_key_id, r2_secret_access_key, r2_bucket_name)
    )
    if normalized_backend == "r2" and has_r2_credentials:
        return R2ImageStore(
            endpoint_url=r2_endpoint_url,
            access_key_id=r2_access_key_id,
            secret_access_key=r2_secret_access_key,
            bucket_name=r2_bucket_name,
            client=client,
            region=r2_region,
        )
    return LocalImageStore(root_dir=local_root)

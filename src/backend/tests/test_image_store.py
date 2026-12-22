# ruff: noqa: E402
"""Unit tests for LocalImageStore, R2ImageStore (SigV4), and image upload validation."""

from __future__ import annotations

import hashlib
import sys
from datetime import UTC, datetime
from pathlib import Path

WORKTREE_BACKEND = Path(__file__).resolve().parents[1]
if str(WORKTREE_BACKEND) not in sys.path:
    sys.path.insert(0, str(WORKTREE_BACKEND))

import httpx
import pytest

from app.adapters.image_store import (
    MAX_IMAGE_BYTES,
    IImageStore,
    ImageValidationError,
    InvalidObjectKeyError,
    LocalImageStore,
    ObjectNotFoundError,
    R2ImageStore,
    build_object_key,
    create_image_store,
    validate_image_upload,
)


async def test_local_image_store_crud_and_sidecar(tmp_path: Path) -> None:
    store = LocalImageStore(tmp_path / "uploads")
    assert isinstance(store, IImageStore)

    key = build_object_key(42, "receipt", ".jpg", object_id="abc123")
    assert key == "rooms/42/receipt/abc123.jpg"

    payload = b"\xff\xd8\xff\xe0fake-jpeg-data"
    stored = await store.put(key, payload, "image/jpeg")

    assert stored.object_key == key
    assert stored.content_type == "image/jpeg"
    assert stored.size_bytes == len(payload)
    assert stored.sha256_hash == hashlib.sha256(payload).hexdigest()
    assert await store.exists(key) is True

    fetched_bytes, fetched_ct = await store.get(key)
    assert fetched_bytes == payload
    assert fetched_ct == "image/jpeg"

    meta_file = tmp_path / "uploads" / "rooms" / "42" / "receipt" / "abc123.jpg.meta.json"
    assert meta_file.is_file()

    await store.delete(key)
    assert await store.exists(key) is False
    assert not meta_file.exists()

    # Delete is idempotent
    await store.delete(key)

    with pytest.raises(ObjectNotFoundError):
        await store.get(key)


@pytest.mark.parametrize(
    "bad_key",
    [
        "",
        "   ",
        "../secret.jpg",
        "rooms/42/../../etc/passwd",
        "/etc/passwd",
        "rooms\\42\\receipt.jpg",
        "C:\\temp\\receipt.jpg",
        "rooms/42/receipt.jpg\x00.png",
        "rooms/42/receipt.jpg.meta.json",
    ],
)
async def test_local_image_store_rejects_path_traversal(tmp_path: Path, bad_key: str) -> None:
    store = LocalImageStore(tmp_path)

    with pytest.raises(InvalidObjectKeyError):
        await store.put(bad_key, b"\xff\xd8\xffabc", "image/jpeg")

    with pytest.raises(InvalidObjectKeyError):
        await store.get(bad_key)

    with pytest.raises(InvalidObjectKeyError):
        await store.delete(bad_key)

    with pytest.raises(InvalidObjectKeyError):
        await store.exists(bad_key)


def test_mime_and_size_validation_and_build_object_key() -> None:
    assert validate_image_upload(b"\xff\xd8\xff\xe0jpeg", "image/jpeg") == "image/jpeg"
    assert (
        validate_image_upload(b"\x89PNG\r\n\x1a\npng", "IMAGE/PNG; charset=binary") == "image/png"
    )
    assert validate_image_upload(b"RIFF\x00\x00\x00\x00WEBP", "image/webp") == "image/webp"

    with pytest.raises(ImageValidationError, match="do not match declared MIME type"):
        validate_image_upload(b"not-a-jpeg", "image/jpeg")

    with pytest.raises(ImageValidationError, match="Unsupported image MIME type"):
        validate_image_upload(b"gif89a", "image/gif")

    with pytest.raises(ImageValidationError, match="Unsupported image MIME type"):
        validate_image_upload(b"%PDF-1.4", "application/pdf")

    with pytest.raises(ImageValidationError, match="empty"):
        validate_image_upload(b"", "image/jpeg")

    oversized = b"x" * (MAX_IMAGE_BYTES + 1)
    with pytest.raises(ImageValidationError, match="exceeds maximum"):
        validate_image_upload(oversized, "image/jpeg")

    with pytest.raises(ImageValidationError):
        build_object_key("room-1", "receipt", "gif")

    with pytest.raises(InvalidObjectKeyError):
        build_object_key("../room", "receipt", "jpg")


async def test_r2_image_store_sigv4_and_http_crud() -> None:
    objects: dict[str, tuple[bytes, str]] = {}
    recorded: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.append(request)
        path = request.url.path
        if request.method == "PUT":
            objects[path] = (request.content, request.headers["Content-Type"])
            return httpx.Response(200)
        if request.method == "GET":
            if path not in objects:
                return httpx.Response(404)
            data, ct = objects[path]
            return httpx.Response(200, content=data, headers={"Content-Type": ct})
        if request.method == "HEAD":
            return httpx.Response(200 if path in objects else 404)
        if request.method == "DELETE":
            objects.pop(path, None)
            return httpx.Response(204)
        return httpx.Response(405)

    fixed_now = datetime(2026, 12, 14, 12, 0, 0, tzinfo=UTC)
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        store = R2ImageStore(
            endpoint_url="https://acct123.r2.cloudflarestorage.com",
            access_key_id="AKIA_TEST_KEY",
            secret_access_key="SECRET_TEST_KEY",
            bucket_name="tromate-media",
            client=client,
            now_fn=lambda: fixed_now,
        )
        assert isinstance(store, IImageStore)

        key = "rooms/room-7/meter/m1.png"
        png_bytes = b"\x89PNG\r\n\x1a\nfake-png"
        stored = await store.put(key, png_bytes, "image/png")

        assert stored.object_key == key
        assert stored.size_bytes == len(png_bytes)
        assert stored.sha256_hash == hashlib.sha256(png_bytes).hexdigest()

        put_req = recorded[0]
        assert str(put_req.url) == "https://acct123.r2.cloudflarestorage.com/tromate-media/rooms/room-7/meter/m1.png"
        assert put_req.headers["x-amz-date"] == "20261214T120000Z"
        assert put_req.headers["x-amz-content-sha256"] == hashlib.sha256(png_bytes).hexdigest()
        auth = put_req.headers["Authorization"]
        expected_cred = "Credential=AKIA_TEST_KEY/20261214/auto/s3/aws4_request"
        assert auth.startswith(f"AWS4-HMAC-SHA256 {expected_cred}, ")
        assert "SignedHeaders=content-type;host;x-amz-content-sha256;x-amz-date" in auth
        assert "Signature=" in auth
        sig_hex = auth.split("Signature=")[-1]
        assert len(sig_hex) == 64

        assert await store.exists(key) is True
        got_bytes, got_ct = await store.get(key)
        assert got_bytes == png_bytes
        assert got_ct == "image/png"

        await store.delete(key)
        assert await store.exists(key) is False

        with pytest.raises(ObjectNotFoundError):
            await store.get(key)

        # Delete missing object does not error
        await store.delete(key)


def test_create_image_store_factory(tmp_path: Path) -> None:
    local_default = create_image_store("local", local_root=tmp_path / "a")
    assert isinstance(local_default, LocalImageStore)

    # Missing R2 credentials cleanly fall back to LocalImageStore
    missing_creds = create_image_store(
        "r2",
        local_root=tmp_path / "b",
        r2_endpoint_url="https://acct.r2.cloudflarestorage.com",
        r2_access_key_id="",
        r2_secret_access_key="secret",
        r2_bucket_name="bucket",
    )
    assert isinstance(missing_creds, LocalImageStore)

    r2_store = create_image_store(
        "r2",
        local_root=tmp_path / "c",
        r2_endpoint_url="https://acct.r2.cloudflarestorage.com",
        r2_access_key_id="key",
        r2_secret_access_key="secret",
        r2_bucket_name="bucket",
    )
    assert isinstance(r2_store, R2ImageStore)

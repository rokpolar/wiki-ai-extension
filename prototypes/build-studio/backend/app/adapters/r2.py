"""Immutable Studio objects in Cloudflare R2."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import re
import threading
import time
from typing import Any
from urllib.parse import urlsplit

from ..config import StudioSettings


# Seconds one publication may spend on all of its files, retries included.
UPLOAD_BUDGET_SEC = 30.0

_clients: dict[str, Any] = {}
_clients_lock = threading.Lock()
_uploads = ThreadPoolExecutor(max_workers=4, thread_name_prefix="r2-upload")


def _client(endpoint: str) -> Any:
    """One client per endpoint; clients are thread-safe, creating them is not."""
    import boto3
    from botocore.config import Config

    with _clients_lock:
        if endpoint not in _clients:
            _clients[endpoint] = boto3.client(
                "s3", endpoint_url=endpoint, region_name="auto",
                config=Config(connect_timeout=2, read_timeout=5, retries={"total_max_attempts": 2}),
            )
        return _clients[endpoint]


def r2_enabled(settings: StudioSettings) -> bool:
    try:
        public = urlsplit(settings.STUDIO_R2_PUBLIC_URL)
    except ValueError:
        return False
    return bool(
        re.fullmatch("[a-f0-9]{32}", settings.STUDIO_R2_ACCOUNT)
        and settings.STUDIO_R2_BUCKET and public.scheme == "https" and public.hostname
        and not (public.query or public.fragment or public.username or public.password)
    )


def upload(settings: StudioSettings, filename: str, data: bytes, *, deadline: float | None = None) -> str:
    """Store ``data`` and return its public URL; raises ConnectionError, also at ``deadline`` (monotonic).

    An upload given up on may still complete. That is harmless: names contain a hash of the content.
    """
    from botocore.exceptions import BotoCoreError, ClientError

    if not r2_enabled(settings):
        raise ConnectionError("Incomplete R2 configuration")
    public = settings.STUDIO_R2_PUBLIC_URL.rstrip("/")
    endpoint = settings.STUDIO_R2_ENDPOINT_URL or (
        f"https://{settings.STUDIO_R2_ACCOUNT}.r2.cloudflarestorage.com"
    )
    key = f"community/{filename}"
    types = {"glb": "model/gltf-binary", "webp": "image/webp", "jpg": "image/jpeg", "png": "image/png"}
    remaining = (time.monotonic() + UPLOAD_BUDGET_SEC if deadline is None else deadline) - time.monotonic()
    if remaining <= 0:
        raise ConnectionError("R2 upload timed out")
    try:
        call = _uploads.submit(
            _client(endpoint).put_object, Bucket=settings.STUDIO_R2_BUCKET, Key=key, Body=data,
            ContentType=types[filename.rsplit(".", 1)[1]], CacheControl="public, max-age=31536000, immutable")
        try:
            call.result(remaining)
        except FutureTimeout as exc:
            call.cancel()
            raise ConnectionError("R2 upload timed out") from exc
    except (BotoCoreError, ClientError) as exc:
        raise ConnectionError("R2 upload failed") from exc
    return f"{public}/{key}"

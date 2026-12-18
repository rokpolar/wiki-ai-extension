"""Immutable Studio objects in Cloudflare R2."""
import re
from urllib.parse import urlsplit

from ..config import StudioSettings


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


def upload(settings: StudioSettings, filename: str, data: bytes) -> str:
    import boto3
    from botocore.config import Config
    from botocore.exceptions import BotoCoreError, ClientError

    if not r2_enabled(settings):
        raise ConnectionError("Incomplete R2 configuration")
    public = settings.STUDIO_R2_PUBLIC_URL.rstrip("/")
    endpoint = settings.STUDIO_R2_ENDPOINT_URL or (
        f"https://{settings.STUDIO_R2_ACCOUNT}.r2.cloudflarestorage.com"
    )
    key = f"community/{filename}"
    types = {"glb": "model/gltf-binary", "webp": "image/webp", "jpg": "image/jpeg", "png": "image/png"}
    try:
        client = boto3.client(
            "s3", endpoint_url=endpoint,
            region_name="auto", config=Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 1}),
        )
        client.put_object(Bucket=settings.STUDIO_R2_BUCKET, Key=key, Body=data,
                          ContentType=types[filename.rsplit(".", 1)[1]],
                          CacheControl="public, max-age=31536000, immutable")
    except (BotoCoreError, ClientError) as exc:
        raise ConnectionError("R2 upload failed") from exc
    return f"{public}/{key}"

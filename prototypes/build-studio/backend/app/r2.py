"""Immutable Studio objects in Cloudflare R2."""
import hashlib
import re
from urllib.parse import urlsplit

from .config import StudioSettings


def upload(settings: StudioSettings, filename: str, data: bytes) -> str:
    import boto3
    from botocore.config import Config
    from botocore.exceptions import BotoCoreError, ClientError

    public = settings.STUDIO_R2_PUBLIC_URL.rstrip("/")
    if (not re.fullmatch("[a-f0-9]{32}", settings.STUDIO_R2_ACCOUNT)
            or not settings.STUDIO_R2_BUCKET or urlsplit(public).scheme != "https"):
        raise ConnectionError("Incomplete R2 configuration")
    key = f"community/{hashlib.sha256(data).hexdigest()}/{filename}"
    types = {"glb": "model/gltf-binary", "webp": "image/webp", "jpg": "image/jpeg", "png": "image/png"}
    try:
        client = boto3.client(
            "s3", endpoint_url=f"https://{settings.STUDIO_R2_ACCOUNT}.r2.cloudflarestorage.com",
            region_name="auto", config=Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 1}),
        )
        client.put_object(Bucket=settings.STUDIO_R2_BUCKET, Key=key, Body=data,
                          ContentType=types[filename.rsplit(".", 1)[1]],
                          CacheControl="public, max-age=31536000, immutable")
    except (BotoCoreError, ClientError) as exc:
        raise ConnectionError("R2 upload failed") from exc
    return f"{public}/{key}"

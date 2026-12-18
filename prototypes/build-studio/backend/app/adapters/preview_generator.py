"""Submit standalone GLB previews to the shared offline Blender queue."""

import logging
from pathlib import Path
import time
from tempfile import TemporaryDirectory

from ..config import StudioSettings
from .model_jobs import PREVIEW_QUEUE, WORKER_HEARTBEAT, wait_for_job
from .submissions import _atomic_write

log = logging.getLogger(__name__)
MAX_WEBP_BYTES = 512 * 1024


def generate_preview(settings: StudioSettings, glb: bytes) -> bytes | None:
    timeout = settings.STUDIO_APPROVAL_PREVIEW_TIMEOUT_SEC
    if not timeout:
        return None
    root = settings.STUDIO_JOBS_DIR
    try:
        if time.time() - (root / WORKER_HEARTBEAT).stat().st_mtime > 5:
            raise OSError("renderer heartbeat expired")
        queue = root / PREVIEW_QUEUE
        queue.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=queue) as directory:
            job = Path(directory)
            (job / "preview-input.glb").write_bytes(glb)
            deadline = time.time() + timeout
            _atomic_write(job / "preview.deadline", str(deadline).encode())
            result = wait_for_job(job, timeout)
            if result and result["status"] == "ready":
                with (job / "preview.webp").open("rb") as image:
                    data = image.read(MAX_WEBP_BYTES + 1)
                if len(data) <= MAX_WEBP_BYTES and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                    return data
            log.warning("Approval preview skipped because rendering failed or timed out")
    except (OSError, ValueError, KeyError) as exc:
        log.warning("Approval preview unavailable (%s)", type(exc).__name__)
    return None

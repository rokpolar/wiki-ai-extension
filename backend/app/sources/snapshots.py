"""What the server itself read from a public source, kept so a later validation can check a
caller's evidence against it. A snapshot is the text a fetch tool returned to the caller
(page text, tables, extracted specifications), never authenticated content.

Snapshots are private server records for verification; they are not published. They are
kept for RETENTION_DAYS and pruned, oldest first, beyond MAX_BYTES.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
import uuid
from urllib.parse import urlsplit, urlunsplit

from app.storage.db import connect, transaction

RETENTION_DAYS = 30
MAX_BYTES = 256 * 1024 * 1024
MAX_CONTENT_CHARS = 400_000
# Keys of a fetch result that describe the fetch rather than the page.
_META_KEYS = {
    "success",
    "requested_url",
    "final_url",
    "canonical_url",
    "source_url",
    "status",
    "checked_at",
    "read_method",
    "claim_verification",
    "limits",
    "truncations",
    "link_errors",
    "downloads",
    "downloads_truncated",
    "tables_truncated",
    "truncated",
    "retryable",
    "retry_after",
    "error_type",
    "message",
    "next_actions",
    "structured_extraction_status",
    "warnings",
    "image_urls",
    "images",
    "snapshot_id",
}

log = logging.getLogger(__name__)


def normal_url(url: str | None) -> str:
    """A URL compared loosely: no fragment, lower-case host, no trailing slash."""
    if not url:
        return ""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))


# Query parameters that make a URL a capability (presigned, tokenized): never kept.
_SECRET_PARAMS = re.compile(
    r"(?:^|&)(?:x-amz-[^=]*|x-goog-[^=]*|signature|sig|token|access_token|key-pair-id)=",
    re.IGNORECASE,
)


def _signed(url: str) -> bool:
    try:
        return bool(_SECRET_PARAMS.search(urlsplit(url).query))
    except ValueError:
        return True


def _strings(value, out: list[str]) -> None:
    if isinstance(value, str):
        if value.strip():
            out.append(value)
    elif isinstance(value, dict):
        for key, child in value.items():
            if key not in _META_KEYS:
                if isinstance(child, (str, int, float)) and not isinstance(child, bool):
                    out.append(f"{key}: {child}")
                else:
                    _strings(child, out)
    elif isinstance(value, list):
        if value and all(isinstance(v, str) for v in value):
            # A table row reads as its cells side by side.
            out.append(" | ".join(value))
        else:
            for child in value:
                _strings(child, out)


def content_of(result: dict) -> str:
    """Every text a fetch result carries about the page, in order."""
    out: list[str] = []
    _strings({k: v for k, v in result.items() if k not in _META_KEYS}, out)
    return "\n".join(out)


def save(result: dict, method: str) -> str | None:
    """Store one fetch result and return its snapshot_id. A storage failure never fails the
    fetch: the caller then simply gets no snapshot_id."""
    try:
        if any(
            _signed(result.get(key) or "")
            for key in ("requested_url", "source_url", "final_url", "canonical_url")
        ):
            return None
        content = content_of(result) if result.get("success") else ""
        truncated = len(content) > MAX_CONTENT_CHARS or bool(
            result.get("truncated") or result.get("truncations")
        )
        content = content[:MAX_CONTENT_CHARS]
        snapshot_id = uuid.uuid4().hex
        now = time.time()
        row = (
            snapshot_id,
            normal_url(result.get("requested_url") or result.get("source_url") or ""),
            normal_url(result.get("final_url")) or None,
            normal_url(result.get("canonical_url")) or None,
            now,
            result.get("status"),
            method,
            1 if result.get("success") else 0,
            result.get("error_type"),
            hashlib.sha256(content.encode()).hexdigest() if content else None,
            content,
            1 if truncated else 0,
            len(content.encode()),
        )
        with connect() as conn:
            with transaction(conn):
                conn.execute(
                    "INSERT INTO source_snapshots(snapshot_id,requested_url,final_url,canonical_url,"
                    "fetched_at,http_status,method,success,error_type,content_hash,content,"
                    "truncated,stored_bytes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    row,
                )
                _prune(conn, now)
        return snapshot_id
    except Exception:  # noqa: BLE001 - a snapshot is an aid, never a reason to fail a fetch
        log.exception("source snapshot not stored")
        return None


def _prune(conn, now: float) -> None:
    conn.execute("DELETE FROM source_snapshots WHERE fetched_at<?", (now - RETENTION_DAYS * 86400,))
    total = conn.execute("SELECT COALESCE(SUM(stored_bytes),0) FROM source_snapshots").fetchone()[0]
    while total > MAX_BYTES:
        oldest = conn.execute(
            "SELECT snapshot_id,stored_bytes FROM source_snapshots ORDER BY fetched_at LIMIT 1"
        ).fetchone()
        if oldest is None:
            break
        conn.execute("DELETE FROM source_snapshots WHERE snapshot_id=?", (oldest[0],))
        total -= oldest[1]


_COLUMNS = (
    "snapshot_id,requested_url,final_url,canonical_url,fetched_at,http_status,method,success,"
    "error_type,content_hash,content,truncated"
)


def _row(row) -> dict:
    keys = _COLUMNS.split(",")
    data = dict(zip(keys, row, strict=True))
    data["success"] = bool(data["success"])
    data["truncated"] = bool(data["truncated"])
    return data


def get(snapshot_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            f"SELECT {_COLUMNS} FROM source_snapshots WHERE snapshot_id=?", (snapshot_id,)
        ).fetchone()
    return _row(row) if row else None


def latest_for(url: str) -> dict | None:
    """The newest successful snapshot fetched from this URL (requested or redirected to),
    else the newest failed one. A canonical URL is never used: pages of different SKUs
    often share one."""
    key = normal_url(url)
    if not key:
        return None
    with connect() as conn:
        for success in (1, 0):
            rows = [
                conn.execute(
                    f"SELECT fetched_at,snapshot_id FROM source_snapshots WHERE {column}=? "
                    "AND success=? ORDER BY fetched_at DESC LIMIT 1",
                    (key, success),
                ).fetchone()
                for column in ("requested_url", "final_url")
            ]
            found = [tuple(row) for row in rows if row]
            if found:
                return get(max(found)[1])
    return None


def describe(snapshot: dict) -> dict:
    """The metadata a caller may see; the stored text stays on the server."""
    return {
        key: snapshot[key]
        for key in (
            "snapshot_id",
            "requested_url",
            "final_url",
            "canonical_url",
            "http_status",
            "method",
            "success",
            "error_type",
            "content_hash",
            "truncated",
        )
    } | {"fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(snapshot["fetched_at"]))}

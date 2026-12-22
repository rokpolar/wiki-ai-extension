"""SQLite review queue with immutable published files."""

from __future__ import annotations

import base64
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import logging
from pathlib import Path
import re
import secrets
import sqlite3
from tempfile import NamedTemporaryFile
import threading
from urllib.parse import urlsplit

from ..config import StudioSettings
from . import r2
from ..domain.models import ModelSubmission, SubmissionListResponse
from .sffwiki_parser import _norm

ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,24}$")
FILE_RE = re.compile(r"^[A-Za-z0-9._-]+\.glb$")
ASSET_FILE_RE = re.compile(r"^[A-Za-z0-9._-]+\.(?:glb|webp|png|jpg)$")
PUBLIC_PREFIX = "/api/studio/assets/community/"
_PREVIEW_DATA_RE = re.compile(r"^data:image/(webp|png|jpeg);base64,([A-Za-z0-9+/=\s]+)$")
_PREVIEW_EXT = {"webp": "webp", "png": "png", "jpeg": "jpg"}
_MAX_PREVIEW_BYTES = 512 * 1024


class SubmissionConflict(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _atomic_write(path, data, *, create_parent=True):
    if create_parent:
        path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


class SubmissionStore:
    _init_lock = threading.Lock()

    def __init__(self, settings: StudioSettings):
        self.settings = settings
        self.db = settings.db_path
        self.root = settings.submissions_dir
        self.review_lock = threading.Lock()
        self.lock = threading.Lock()
        self.ready = False

    @contextmanager
    def _connection(self, write=False):
        with self.lock:
            self.db.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.db, timeout=10)) as db, db:
                if not self.ready:
                    with self._init_lock:
                        db.executescript("""
                            PRAGMA journal_mode=WAL;
                            CREATE TABLE IF NOT EXISTS studio_objects (
                                filename TEXT PRIMARY KEY, url TEXT NOT NULL
                            );
                            CREATE TABLE IF NOT EXISTS studio_model_submissions (
                                id TEXT PRIMARY KEY, status TEXT NOT NULL, sha256 TEXT NOT NULL,
                                title_norm TEXT NOT NULL, category TEXT NOT NULL, search TEXT NOT NULL,
                                reviewed TEXT, payload TEXT NOT NULL
                            );
                            CREATE UNIQUE INDEX IF NOT EXISTS pending_model ON studio_model_submissions
                                (sha256,title_norm) WHERE status='pending';
                        """)
                    self.ready = True
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db

    def object_url(self, filename):
        with self._connection() as db:
            row = db.execute("SELECT url FROM studio_objects WHERE filename=?", (filename,)).fetchone()
            return row[0] if row else None

    def _publish(self, filename, data):
        _atomic_write(self._path("approved", filename), data)
        if self.settings.STUDIO_R2_ACCOUNT or self.settings.STUDIO_R2_BUCKET:
            return r2.upload(self.settings, filename, data)
        return None

    def _path(self, folder, filename):
        if not ASSET_FILE_RE.fullmatch(filename):
            raise ValueError("invalid filename")
        base = (self.root / folder).resolve()
        base.relative_to(self.root)
        path = (base / filename).resolve()
        path.relative_to(base)
        if path != self.root / folder / filename:
            raise ValueError("invalid asset path")
        return path

    @staticmethod
    def _decode_preview(data_uri: str | None) -> tuple[str, bytes] | None:
        if not data_uri:
            return None
        match = _PREVIEW_DATA_RE.fullmatch(data_uri.strip())
        if not match:
            return None
        try:
            raw = base64.b64decode(match[2], validate=True)
        except Exception:
            return None
        if not raw or len(raw) > _MAX_PREVIEW_BYTES:
            return None
        return _PREVIEW_EXT[match[1]], raw

    def create_submission(self, data: bytes, *, enforce_validation: bool = True, **fields) -> ModelSubmission:
        record = ModelSubmission(
            id=secrets.token_urlsafe(12),
            createdAt=_now(),
            sha256=hashlib.sha256(data).hexdigest(),
            fileSizeBytes=len(data),
            **fields,
        )
        if not FILE_RE.fullmatch(record.fileName):
            raise ValueError("invalid submission")
        if enforce_validation and not record.validation.eligibleForSubmission:
            raise ValueError("invalid submission")
        search = f"{record.id} {record.wikiTitle} {record.author} {record.note} {record.partId or ''}".lower()
        with self._connection(True) as db:
            try:
                db.execute(
                    "INSERT INTO studio_model_submissions VALUES (?,?,?,?,?,?,NULL,?)",
                    (
                        record.id,
                        record.status,
                        record.sha256,
                        _norm(record.wikiTitle) or record.wikiTitle.casefold(),
                        record.category,
                        search,
                        record.model_dump_json(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise SubmissionConflict("duplicate pending submission") from exc
            _atomic_write(self._path("pending", record.id + ".glb"), data)
        return record

    @staticmethod
    def _get(db, submission_id):
        if not ID_RE.fullmatch(submission_id):
            raise ValueError("invalid submission id")
        row = db.execute(
            "SELECT payload FROM studio_model_submissions WHERE id=?", (submission_id,)
        ).fetchone()
        return ModelSubmission.model_validate_json(row[0]) if row else None

    def get_submission(self, submission_id):
        with self._connection() as db:
            return self._get(db, submission_id)

    def list_submissions(self, status=None, category=None, q="", limit=20, offset=0):
        filters = []
        params = []
        for column, value in (("status", status), ("category", category)):
            if value:
                filters.append(column + "=?")
                params.append(value)
        if q:
            filters.append("instr(search,?)>0")
            params.append(q.strip().lower())
        clause = " FROM studio_model_submissions" + (
            " WHERE " + " AND ".join(filters) if filters else ""
        )
        with self._connection() as db:
            total = db.execute("SELECT count(*)" + clause, params).fetchone()[0]
            rows = db.execute(
                "SELECT payload" + clause + " ORDER BY rowid DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            )
            items = [ModelSubmission.model_validate_json(row[0]) for row in rows]
        return SubmissionListResponse(items=items, total=total, limit=limit, offset=offset)

    def list_approved_submissions(self):
        with self._connection() as db:
            rows = db.execute(
                "SELECT payload FROM studio_model_submissions WHERE status='approved' ORDER BY reviewed, rowid"
            )
            return [ModelSubmission.model_validate_json(row[0]) for row in rows]

    def latest_approved_for_titles(self, title_keys, glb_url=None):
        """Latest approved submission whose page matches; prefer the one that published glb_url."""
        keys = {k for k in title_keys if k}
        approved = self.list_approved_submissions()
        if glb_url:
            exact = [sub for sub in approved if sub.publishedGlbUrl == glb_url]
            if exact:
                return exact[-1]
        matches = [sub for sub in approved if _norm(sub.wikiTitle) in keys]
        return matches[-1] if matches else None

    def get_submission_file_path(self, submission_id):
        record = self.get_submission(submission_id)
        if not record or record.status == "rejected":
            return None
        if record.publishedGlbUrl:
            return self.get_approved_asset_path(Path(urlsplit(record.publishedGlbUrl).path).name)
        path = self._path("pending", submission_id + ".glb")
        return path if path.is_file() else None

    def get_approved_asset_path(self, filename):
        if not self._approved_asset(filename):
            return None
        path = self._path("approved", filename)
        return path if path.is_file() else None

    def _approved_asset(self, filename) -> ModelSubmission | None:
        match = re.fullmatch(r"([A-Za-z0-9_-]{8,24})_[a-f0-9]{12}\.(glb|webp|png|jpg)", filename)
        if not match:
            return None
        record = self.get_submission(match[1])
        if not record or record.status != "approved" or not record.publishedGlbUrl:
            return None
        glb_name = Path(urlsplit(record.publishedGlbUrl).path).name
        if filename == glb_name:
            return record
        if record.publishedPreviewUrl:
            return record if filename == Path(urlsplit(record.publishedPreviewUrl).path).name else None
        # Older records only stored the model URL.
        if match[2] != "glb" and Path(filename).stem == Path(glb_name).stem:
            return record
        return None

    def promoted_glb_size(self, url: str) -> int | None:
        record = self._approved_asset(Path(urlsplit(url).path).name)
        if record and record.publishedGlbUrl == url:
            return record.optimization.finalBytes if record.optimization else record.fileSizeBytes
        return None

    def promoted_asset_url(self, filename):
        if not r2.r2_enabled(self.settings):
            return None
        record = self._approved_asset(filename)
        if not record:
            return None
        for url in (record.publishedGlbUrl, record.publishedPreviewUrl):
            if url and url.startswith("https://") and Path(urlsplit(url).path).name == filename:
                return url
        return None

    def get_approved_preview_url(self, glb_filename: str) -> str | None:
        if not glb_filename.endswith(".glb"):
            return None
        stem = glb_filename[:-4]
        for ext in ("webp", "png", "jpg"):
            candidate = f"{stem}.{ext}"
            if self.get_approved_asset_path(candidate):
                return PUBLIC_PREFIX + candidate
        return None

    def _review(self, submission_id, approve, note):
        record = self.get_submission(submission_id)
        if not record:
            raise FileNotFoundError(submission_id)
        if record.status != "pending":
            raise SubmissionConflict("submission already reviewed")
        pending = self._path("pending", submission_id + ".glb")
        objects = []
        if approve:
            data = pending.read_bytes()
            if hashlib.sha256(data).hexdigest() != record.sha256:
                raise SubmissionConflict("pending file changed")
            from .glb_optimizer import optimize_glb
            from .preview_generator import generate_preview

            optimized, record.optimization = optimize_glb(data, record.category)
            if record.category == "case":
                from .case_motion import check_case_publication

                issue = check_case_publication(optimized, record.partId)
                if issue:
                    raise SubmissionConflict(issue)
            preview = self._decode_preview(record.previewThumbnail)
            if not preview:
                # Blender can render the source without needing a Meshopt decoder.
                generated = generate_preview(self.settings, data)
                if generated:
                    preview = ("webp", generated)

            # Include both artifacts in the filename version so retries cannot
            # replace an immutable object with different bytes.
            version = hashlib.sha256(optimized).digest()
            if preview:
                ext, raw_img = preview
                version = hashlib.sha256(version + ext.encode() + raw_img).digest()
            stem = f"{record.id}_{version.hex()[:12]}"
            files = {f"{stem}.glb": optimized}
            if preview:
                files[f"{stem}.{ext}"] = raw_img

            urls = {}
            try:
                for filename, content in files.items():
                    url = self._publish(filename, content)
                    urls[filename] = url or PUBLIC_PREFIX + filename
                    if url:
                        objects.append((filename, url))
            except ConnectionError:
                logging.warning("Retryable upload failure for %s after %d objects", submission_id, len(objects))
                raise
            record.publishedGlbUrl = urls[f"{stem}.glb"]
            if preview:
                record.publishedPreviewUrl = urls[f"{stem}.{ext}"]
        with self._connection(True) as db:
            if self._get(db, submission_id).status != "pending":
                raise SubmissionConflict("submission already reviewed")
            db.executemany("INSERT OR REPLACE INTO studio_objects VALUES (?,?)", objects)
            record.status = "approved" if approve else "rejected"
            record.reviewNote = note
            record.reviewedAt = _now()
            db.execute(
                "UPDATE studio_model_submissions SET status=?,reviewed=?,payload=? WHERE id=?",
                (record.status, record.reviewedAt, record.model_dump_json(), record.id),
            )
        if not approve:
            pending.unlink(missing_ok=True)
        return record

    def approve_submission(self, submission_id, review_note=""):
        with self.review_lock:
            return self._review(submission_id, True, review_note)

    def reject_submission(self, submission_id, review_note=""):
        with self.review_lock:
            return self._review(submission_id, False, review_note)

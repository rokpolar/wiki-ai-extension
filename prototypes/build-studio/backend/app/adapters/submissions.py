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
import time
from typing import Any, Iterator, Literal
from urllib.parse import urlsplit

from ..config import StudioSettings
from . import r2
from ..domain.models import ModelRevision, ModelSubmission, SubmissionListResponse
from .sffwiki_parser import _norm, slugify
from .tokens import _canonical_mw_username

log = logging.getLogger(__name__)

ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,24}$")
FILE_RE = re.compile(r"^[A-Za-z0-9._-]+\.glb$")
ASSET_FILE_RE = re.compile(r"^[A-Za-z0-9._-]+\.(?:glb|webp|png|jpg)$")
PUBLIC_PREFIX = "/api/studio/assets/community/"
_PREVIEW_DATA_RE = re.compile(r"^data:image/(webp|png|jpeg);base64,([A-Za-z0-9+/=\s]+)$")
_PREVIEW_EXT = {"webp": "webp", "png": "png", "jpeg": "jpg"}
_MAX_PREVIEW_BYTES = 512 * 1024


_REVISION_COLUMNS = (
    "part_id,revision,submission_id,wiki_title,category,author,wiki_user_id,published_glb_url,"
    "published_preview_url,sha256,created_at,active,rolled_back_from,note"
)


class SubmissionConflict(ValueError):
    pass


class AnonymousQueueFull(ValueError):
    """The review queue already holds the maximum number of submissions no wiki account vouches for."""


_COUNT_PENDING_ANONYMOUS = (
    "SELECT count(*) FROM studio_model_submissions WHERE status='pending'"
    " AND NOT coalesce(json_extract(payload,'$.verifiedAuthor'),0)"
    " AND json_extract(payload,'$.wikiUserId') IS NULL"
)


class ActiveRevisionChanged(SubmissionConflict):
    """The model was republished after the caller was authorized against its active revision."""


_SCHEMA = """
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
    CREATE TABLE IF NOT EXISTS studio_model_revisions (
        id TEXT PRIMARY KEY, part_id TEXT NOT NULL, revision INTEGER NOT NULL,
        submission_id TEXT NOT NULL, wiki_title TEXT NOT NULL, category TEXT NOT NULL,
        author TEXT NOT NULL, wiki_user_id INTEGER, published_glb_url TEXT NOT NULL,
        published_preview_url TEXT, sha256 TEXT NOT NULL, created_at TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 0, rolled_back_from INTEGER,
        note TEXT NOT NULL DEFAULT '', UNIQUE(part_id, revision)
    );
    CREATE UNIQUE INDEX IF NOT EXISTS active_revision ON studio_model_revisions
        (part_id) WHERE active=1;
"""


def _now():
    return datetime.now(timezone.utc).isoformat()


def _title_key(record: ModelSubmission) -> str:
    return _norm(record.wikiTitle) or record.wikiTitle.casefold()


def default_part_id(wiki_title: str, part_id: str | None, submission_id: str) -> str:
    """Id of a brand-new community model; the catalog overlay and the revision history share this rule."""
    return part_id or slugify(wiki_title) or _norm(wiki_title) or submission_id


def _submission(row: tuple) -> ModelSubmission:
    return ModelSubmission.model_validate_json(row[0])


def _revision(row: tuple) -> ModelRevision:
    (part_id, number, submission_id, title, category, author, user_id, glb_url, preview_url,
     sha256, created_at, active, rolled_back_from, note) = row
    return ModelRevision(
        partId=part_id, revision=number, submissionId=submission_id, wikiTitle=title, category=category,
        author=author, wikiUserId=user_id, publishedGlbUrl=glb_url, publishedPreviewUrl=preview_url,
        sha256=sha256, createdAt=created_at, active=bool(active), rolledBackFrom=rolled_back_from, note=note,
    )


def _search_text(record: ModelSubmission) -> str:
    return f"{record.id} {record.wikiTitle} {record.author} {record.note} {record.partId or ''}".lower()


def is_owned_by(record: ModelSubmission, username: str, user_id: int | None) -> bool:
    """Same ownership rule as TokenStore: account id when both are known, else the canonical wiki name.

    An unverified author name is only a claim (anyone logged out can type it), so it never grants ownership.
    """
    if record.wikiUserId is not None and user_id is not None:
        return record.wikiUserId == user_id
    name = _canonical_mw_username(username)
    return bool(name) and record.verifiedAuthor and _canonical_mw_username(record.author) == name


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


class _KeyedLocks:
    """One lock per key, kept only while somebody uses it."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._entries: dict[str, tuple[threading.Lock, int]] = {}

    @contextmanager
    def hold(self, key: str) -> Iterator[None]:
        with self._guard:
            lock, users = self._entries.get(key, (threading.Lock(), 0))
            self._entries[key] = (lock, users + 1)
        try:
            with lock:
                yield
        finally:
            with self._guard:
                lock, users = self._entries[key]
                if users == 1:
                    del self._entries[key]
                else:
                    self._entries[key] = (lock, users - 1)


class SubmissionStore:
    _init_lock = threading.Lock()

    def __init__(self, settings: StudioSettings):
        self.settings = settings
        self.db = settings.db_path
        self.root = settings.submissions_dir
        # Steps on one submission exclude each other; changes to one model are settled by the
        # database transaction and its ``expected_active`` check.
        self._submission_locks = _KeyedLocks()
        self._work_slots = threading.BoundedSemaphore(settings.STUDIO_REVIEW_WORK_SLOTS)
        self.lock = threading.Lock()
        self.ready = False

    @contextmanager
    def _connection(self, write=False):
        with self.lock:
            self.db.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.db, timeout=10)) as db, db:
                if not self.ready:
                    with self._init_lock:
                        db.executescript(_SCHEMA)
                    self.ready = True
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db

    def object_url(self, filename):
        with self._connection() as db:
            row = db.execute("SELECT url FROM studio_objects WHERE filename=?", (filename,)).fetchone()
            return row[0] if row else None

    def _publish(self, filename, data, deadline):
        _atomic_write(self._path("approved", filename), data)
        if self.settings.STUDIO_R2_ACCOUNT or self.settings.STUDIO_R2_BUCKET:
            return r2.upload(self.settings, filename, data, deadline=deadline)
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

    def create_submission(self, data: bytes, *, enforce_validation: bool = True,
                          initial_status: Literal["draft", "pending"] = "pending",
                          max_pending_anonymous: int | None = None, **fields) -> ModelSubmission:
        """Store a new submission; ``max_pending_anonymous`` caps unverified pending rows atomically."""
        sid = secrets.token_urlsafe(12)
        record = ModelSubmission(
            id=sid,
            status=initial_status,
            previewUrl=f"/build-studio/?preview={sid}",
            createdAt=_now(),
            sha256=hashlib.sha256(data).hexdigest(),
            fileSizeBytes=len(data),
            **fields,
        )
        if not FILE_RE.fullmatch(record.fileName):
            raise ValueError("invalid submission")
        if enforce_validation and not record.validation.eligibleForSubmission:
            raise ValueError("invalid submission")
        capped = (initial_status == "pending" and max_pending_anonymous is not None
                  and not record.verifiedAuthor and record.wikiUserId is None)
        with self._connection(True) as db:
            if capped and db.execute(_COUNT_PENDING_ANONYMOUS).fetchone()[0] >= max_pending_anonymous:
                raise AnonymousQueueFull("anonymous review queue is full")
            try:
                db.execute(
                    "INSERT INTO studio_model_submissions VALUES (?,?,?,?,?,?,NULL,?)",
                    (
                        record.id,
                        record.status,
                        record.sha256,
                        _title_key(record),
                        record.category,
                        _search_text(record),
                        record.model_dump_json(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise SubmissionConflict("duplicate pending submission") from exc
            folder = "drafts" if initial_status == "draft" else "pending"
            _atomic_write(self._path(folder, record.id + ".glb"), data)
        return record

    @staticmethod
    def _get(db, submission_id):
        if not ID_RE.fullmatch(submission_id):
            raise ValueError("invalid submission id")
        row = db.execute(
            "SELECT payload FROM studio_model_submissions WHERE id=?", (submission_id,)
        ).fetchone()
        return _submission(row) if row else None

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
        if not status:
            filters.append("status<>'draft'")  # drafts are private; list them only when asked explicitly
        if q:
            filters.append("instr(search,?)>0")
            params.append(q.strip().lower())
        return self._page(filters, params, limit, offset)

    def count_pending_anonymous(self) -> int:
        """Unreviewed submissions that no wiki account vouches for."""
        with self._connection() as db:
            return db.execute(_COUNT_PENDING_ANONYMOUS).fetchone()[0]

    def list_submissions_by_owner(self, username: str, user_id: int | None = None, status: str | None = None,
                                  limit: int = 20, offset: int = 0) -> SubmissionListResponse:
        """Everything the account submitted, drafts included; SQL form of :func:`is_owned_by`."""
        name = _canonical_mw_username(username)
        by_name = ("(?<>'' AND coalesce(json_extract(payload,'$.verifiedAuthor'),0)"
                   " AND mw_name(json_extract(payload,'$.author'))=?)")
        params: list[Any] = [name, name]
        if user_id is None:
            filters = [by_name]
        else:
            owner_id = "json_extract(payload,'$.wikiUserId')"
            filters = [f"({owner_id}=? OR ({owner_id} IS NULL AND {by_name}))"]
            params.insert(0, user_id)
        if status:
            filters.append("status=?")
            params.append(status)
        return self._page(filters, params, limit, offset)

    def _page(self, filters: list[str], params: list[Any], limit: int, offset: int) -> SubmissionListResponse:
        clause = " FROM studio_model_submissions" + (
            " WHERE " + " AND ".join(filters) if filters else ""
        )
        with self._connection() as db:
            db.create_function("mw_name", 1, lambda value: _canonical_mw_username(value or ""), deterministic=True)
            total = db.execute("SELECT count(*)" + clause, params).fetchone()[0]
            rows = db.execute(
                "SELECT payload" + clause + " ORDER BY rowid DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            )
            items = [_submission(row) for row in rows]
        return SubmissionListResponse(items=items, total=total, limit=limit, offset=offset)

    def list_approved_submissions(self):
        with self._connection() as db:
            rows = db.execute(
                "SELECT payload FROM studio_model_submissions WHERE status='approved' ORDER BY reviewed, rowid"
            )
            return [_submission(row) for row in rows]

    def list_approved_for_catalog(self) -> list[ModelSubmission]:
        """Approved submissions without their embedded thumbnails, which can be 350 KB each."""
        with self._connection() as db:
            rows = db.execute(
                "SELECT json_remove(payload,'$.previewThumbnail') FROM studio_model_submissions "
                "WHERE status='approved' ORDER BY reviewed, rowid"
            )
            return [_submission(row) for row in rows]

    def catalog_version(self) -> tuple:
        """Changes with every approval and rollback, whichever store instance made it."""
        with self._connection() as db:
            return db.execute(
                "SELECT (SELECT count(*) FROM studio_model_revisions), (SELECT max(rowid) FROM studio_model_revisions),"
                " count(*), max(reviewed) FROM studio_model_submissions WHERE status='approved'"
            ).fetchone()

    def approved_for_glb(self, glb_url: str) -> ModelSubmission | None:
        """The approved submission that published ``glb_url``; file names are unique per submission."""
        with self._connection() as db:
            row = db.execute(
                "SELECT json_remove(payload,'$.previewThumbnail') FROM studio_model_submissions "
                "WHERE status='approved' AND json_extract(payload,'$.publishedGlbUrl')=? "
                "ORDER BY reviewed DESC, rowid DESC LIMIT 1", (glb_url,)).fetchone()
            return _submission(row) if row else None

    def render_job_ids(self) -> set[str]:
        """Render jobs that any submission refers to, whatever its status."""
        with self._connection() as db:
            return {row[0] for row in db.execute(
                "SELECT DISTINCT json_extract(payload,'$.renderJobId') FROM studio_model_submissions") if row[0]}

    def get_submission_file_path(self, submission_id):
        record = self.get_submission(submission_id)
        if not record or record.status == "rejected":
            return None
        if record.publishedGlbUrl:
            return self.get_approved_asset_path(Path(urlsplit(record.publishedGlbUrl).path).name)
        path = self._path("drafts" if record.status == "draft" else "pending", submission_id + ".glb")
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

    def promote_draft_to_pending(self, submission_id: str, *, note: str | None = None,
                                 updates: dict[str, Any] | None = None) -> ModelSubmission | None:
        """Queue a draft for review; None if it does not exist.

        ``updates`` refreshes fields re-checked at publish time (wiki link, validation, ...).
        """
        with self._submission_locks.hold(submission_id):
            draft = self._path("drafts", submission_id + ".glb")
            pending = self._path("pending", submission_id + ".glb")
            copied = False
            try:
                with self._connection(True) as db:
                    record = self._get(db, submission_id)
                    if record is None:
                        return None
                    if record.status != "draft":
                        raise SubmissionConflict("submission is not a draft")
                    changes = {**(updates or {}), "status": "pending"}
                    if note is not None:
                        changes["note"] = note
                    record = ModelSubmission.model_validate({**record.model_dump(), **changes})
                    try:
                        db.execute(
                            "UPDATE studio_model_submissions SET status=?,title_norm=?,search=?,payload=? WHERE id=?",
                            (record.status, _title_key(record), _search_text(record),
                             record.model_dump_json(), record.id),
                        )
                    except sqlite3.IntegrityError as exc:
                        raise SubmissionConflict("duplicate pending submission") from exc
                    # Keep the draft file until the row is committed, so a failure loses nothing.
                    data = draft.read_bytes()
                    copied = True
                    _atomic_write(pending, data)
            except Exception:
                if copied:
                    pending.unlink(missing_ok=True)
                raise
            draft.unlink(missing_ok=True)
            return record

    def delete_draft(self, submission_id: str) -> bool:
        with self._submission_locks.hold(submission_id):
            with self._connection(True) as db:
                record = self._get(db, submission_id)
                if record is None:
                    return False
                if record.status != "draft":
                    raise SubmissionConflict("only draft submissions can be discarded")
                db.execute("DELETE FROM studio_model_submissions WHERE id=?", (submission_id,))
            self._path("drafts", submission_id + ".glb").unlink(missing_ok=True)
            return True

    # --- revisions ------------------------------------------------------------------------

    def _query_revisions(self, clause: str = "", params: tuple = ()) -> list[ModelRevision]:
        with self._connection() as db:
            rows = db.execute(
                f"SELECT {_REVISION_COLUMNS} FROM studio_model_revisions {clause}", params).fetchall()
        return [_revision(row) for row in rows]

    def list_revisions(self, part_id: str) -> list[ModelRevision]:
        """The model's whole history, newest first."""
        return self._query_revisions("WHERE part_id=? ORDER BY revision DESC", (part_id,))

    def list_all_revisions(self) -> list[ModelRevision]:
        return self._query_revisions("ORDER BY part_id, revision")

    def get_active_revision(self, part_id: str) -> ModelRevision | None:
        return next(iter(self._query_revisions("WHERE part_id=? AND active=1", (part_id,))), None)

    def list_active_revisions(self) -> dict[str, ModelRevision]:
        return {rev.partId: rev for rev in self._query_revisions("WHERE active=1")}

    @staticmethod
    def _active_number(db, part_id: str) -> int:
        """Number of the active revision, or 0 when the model has no history."""
        row = db.execute(
            "SELECT revision FROM studio_model_revisions WHERE part_id=? AND active=1", (part_id,)).fetchone()
        return row[0] if row else 0

    def _check_expected_active(self, db, part_id: str, expected: int | None) -> None:
        if expected is not None and self._active_number(db, part_id) != expected:
            raise ActiveRevisionChanged("the active revision changed; try again")

    @staticmethod
    def _append_revision(db, rev: ModelRevision) -> ModelRevision:
        """Number and activate ``rev`` inside the caller's write transaction."""
        last = db.execute(
            "SELECT max(revision) FROM studio_model_revisions WHERE part_id=?", (rev.partId,)).fetchone()[0]
        rev = rev.model_copy(update={"revision": (last or 0) + 1, "active": True})
        db.execute("UPDATE studio_model_revisions SET active=0 WHERE part_id=? AND active=1", (rev.partId,))
        db.execute(
            f"INSERT INTO studio_model_revisions (id,{_REVISION_COLUMNS}) VALUES (?{',?' * 14})",
            (secrets.token_urlsafe(12), rev.partId, rev.revision, rev.submissionId, rev.wikiTitle, rev.category,
             rev.author, rev.wikiUserId, rev.publishedGlbUrl, rev.publishedPreviewUrl, rev.sha256, rev.createdAt,
             1, rev.rolledBackFrom, rev.note),
        )
        return rev

    def _asset_available(self, url: str) -> bool:
        filename = Path(urlsplit(url).path).name
        return bool(self.promoted_asset_url(filename) or self.get_approved_asset_path(filename))

    def rollback_revision(self, part_id: str, target_revision: int, *, actor_name: str,
                          actor_user_id: int | None = None, note: str = "",
                          expected_active: int | None = None) -> ModelRevision | None:
        """Republish an older revision as a new one; None if the target does not exist.

        ``expected_active`` is the active revision the caller was authorized against.
        """
        target = next(iter(self._query_revisions(
            "WHERE part_id=? AND revision=?", (part_id, target_revision))), None)
        if target is None:
            return None
        # Rows never change apart from ``active``, so the asset can be checked before the transaction.
        available = self._asset_available(target.publishedGlbUrl)
        with self._connection(True) as db:
            self._check_expected_active(db, part_id, expected_active)
            active = db.execute(
                "SELECT revision,submission_id,published_glb_url FROM studio_model_revisions "
                "WHERE part_id=? AND active=1", (part_id,)).fetchone()
            if active and (active[0] == target.revision
                           or active[1:] == (target.submissionId, target.publishedGlbUrl)):
                raise SubmissionConflict("target revision is already active")
            if not available:
                raise SubmissionConflict("target revision asset missing")
            return self._append_revision(db, target.model_copy(update=dict(
                author=actor_name, wikiUserId=actor_user_id, createdAt=_now(),
                rolledBackFrom=target.revision, note=note,
            )))

    # --- review ---------------------------------------------------------------------------

    def _review(self, submission_id, approve, note, published, part_id=None, expected_active=None,
                wiki_page_id=None):
        record = self.get_submission(submission_id)
        if not record:
            raise FileNotFoundError(submission_id)
        if record.status == "draft":
            raise SubmissionConflict("draft submissions must be published before review")
        if record.status != "pending":
            raise SubmissionConflict("submission already reviewed")
        pending = self._path("pending", submission_id + ".glb")
        if approve:
            with self._connection() as db:
                # Fail before the slow work; checked again when the approval is recorded.
                self._check_expected_active(
                    db, part_id or default_part_id(record.wikiTitle, record.partId, record.id), expected_active)
            data = pending.read_bytes()
            if hashlib.sha256(data).hexdigest() != record.sha256:
                raise SubmissionConflict("pending file changed")
            with self._work_slots:
                self._publish_files(record, data, published)
        self._record_review(record, approve, note, part_id, expected_active, wiki_page_id, published)
        if not approve:
            pending.unlink(missing_ok=True)
        return record

    def _publish_files(self, record: ModelSubmission, data: bytes, published: dict[str, str | None]) -> None:
        """Optimize, preview and store a model, adding every stored file and its public URL to ``published``."""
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

        deadline = time.monotonic() + r2.UPLOAD_BUDGET_SEC
        for filename, content in files.items():
            published[filename] = None
            published[filename] = self._publish(filename, content, deadline)
        urls = [url or PUBLIC_PREFIX + filename for filename, url in published.items()]
        record.publishedGlbUrl = urls[0]
        if preview:
            record.publishedPreviewUrl = urls[1]

    def _record_review(self, record: ModelSubmission, approve: bool, note: str, part_id: str | None,
                       expected_active: int | None, wiki_page_id: int | None,
                       published: dict[str, str | None]) -> None:
        submission_id = record.id
        part_id = part_id or default_part_id(record.wikiTitle, record.partId, record.id)
        objects = [(filename, url) for filename, url in published.items() if url]
        with self._connection(True) as db:
            if self._get(db, submission_id).status != "pending":
                raise SubmissionConflict("submission already reviewed")
            if approve:
                self._check_expected_active(db, part_id, expected_active)
            db.executemany("INSERT OR REPLACE INTO studio_objects VALUES (?,?)", objects)
            if wiki_page_id is not None:
                record.wikiPageId = wiki_page_id
            record.status = "approved" if approve else "rejected"
            record.reviewNote = note
            record.reviewedAt = _now()
            db.execute(
                "UPDATE studio_model_submissions SET status=?,reviewed=?,payload=? WHERE id=?",
                (record.status, record.reviewedAt, record.model_dump_json(), record.id),
            )
            if approve:
                assert record.publishedGlbUrl  # set by _publish_files
                self._append_revision(db, ModelRevision(
                    partId=part_id, revision=1, submissionId=record.id, wikiTitle=record.wikiTitle,
                    category=record.category, author=record.author, wikiUserId=record.wikiUserId,
                    publishedGlbUrl=record.publishedGlbUrl, publishedPreviewUrl=record.publishedPreviewUrl,
                    sha256=record.sha256, createdAt=record.reviewedAt, active=True, note=record.note,
                ))

    def approve_submission(self, submission_id, review_note="", *, part_id=None, expected_active=None,
                           wiki_page_id=None):
        """Publish a pending submission as the next, active revision of ``part_id``.

        ``expected_active`` (0 for no history) refuses the approval if the model has been
        republished since the caller was authorized. ``wiki_page_id`` is the page the caller checked.
        Published files are never deleted.
        """
        published: dict[str, str | None] = {}
        with self._submission_locks.hold(submission_id):
            try:
                return self._review(submission_id, True, review_note, published, part_id, expected_active, wiki_page_id)
            except BaseException:
                if published:
                    # Files and the database cannot change together. Nothing refers to these, and a
                    # retry may still reuse them, so they are only reported.
                    log.warning("Unreferenced files kept after the failed approval of %s: %s", submission_id,
                                ", ".join(url or name for name, url in published.items()))
                raise

    def reject_submission(self, submission_id, review_note=""):
        with self._submission_locks.hold(submission_id):
            return self._review(submission_id, False, review_note, {})

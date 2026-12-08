"""Immutable index generations and an independent, fail-closed visibility registry."""

import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path

from requests import RequestException

from sffwiki_rag.index import SCHEMA, build, index_version

RECENT_OVERLAP_SECONDS = 30


class SourceUnavailable(RuntimeError):
    def __init__(self, code="source_unavailable"):
        self.code = code
        super().__init__(code)


def lock_generation(directory, mode=fcntl.LOCK_SH):
    """Hold the immutable manifest inode while its generation is in use."""
    if directory.is_symlink():
        raise SourceUnavailable()
    path = directory / "manifest.json"
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    lock = os.fdopen(fd, "rb")
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode):
            raise SourceUnavailable()
        fcntl.flock(fd, mode | fcntl.LOCK_NB)
        named = path.stat(follow_symlinks=False)
        if (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
            raise SourceUnavailable()
        return lock
    except BaseException:
        lock.close()
        raise


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def parser_fingerprint():
    root = Path(__file__).resolve().parents[1]
    paths = [
        Path(__file__).with_name("index.py"),
        Path(__file__).with_name("dense.py"),
        root / "app/audit/checks.py",
    ]
    paths += sorted((root / "app/products").glob("*.py"))
    paths += sorted((root.parent / "shared").glob("*.py"))
    return hashlib.sha256(
        canonical([(str(p.relative_to(root.parent)), digest(p)) for p in paths]).encode()
    ).hexdigest()


class GenerationStore:
    def __init__(self, root, max_age=300):
        self.root = Path(root).resolve()
        self.control = self.root / "control.sqlite"
        self.max_age = float(max_age)
        if not 0 < self.max_age <= 86400:
            raise ValueError("visibility freshness must be between 0 and 86400 seconds")

    def initialize(self):
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        (self.root / "generations").mkdir(exist_ok=True, mode=0o700)
        with self.writer() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                INSERT OR IGNORE INTO meta VALUES('epoch','0');
                INSERT OR IGNORE INTO meta VALUES('verified_at','0');
                INSERT OR IGNORE INTO meta VALUES('sequence','0');
                CREATE TABLE IF NOT EXISTS sources(pageid INTEGER PRIMARY KEY,payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS seen_changes(rcid INTEGER PRIMARY KEY, seen_at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS visibility(pageid INTEGER PRIMARY KEY,state TEXT NOT NULL,
                    revision INTEGER,title TEXT,reason TEXT NOT NULL,checked_at REAL NOT NULL,raw_hash TEXT);
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(visibility)")}
            if "raw_hash" not in columns:
                db.execute("ALTER TABLE visibility ADD COLUMN raw_hash TEXT")
        os.chmod(self.control, 0o600)

    @contextmanager
    def writer(self):
        with closing(sqlite3.connect(self.control, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA secure_delete=ON")
            if db.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
                raise SourceUnavailable("source_unavailable")
            with db:
                yield db

    @contextmanager
    def locked(self):
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (self.root / "sync.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                self.initialize()
                for stage in (self.root / "generations").glob(".building-*"):
                    if stage.is_symlink():
                        raise SourceUnavailable()
                    shutil.rmtree(stage)
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def reader(self):
        try:
            db = sqlite3.connect(
                self.control.as_uri() + "?mode=ro", uri=True, timeout=0.2, check_same_thread=False
            )
            db.row_factory = sqlite3.Row
            if db.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
                db.close()
                raise SourceUnavailable()
            return db
        except sqlite3.Error as exc:
            if "db" in locals():
                db.close()
            raise SourceUnavailable() from exc

    def seed(self, pages):
        """Import a public frozen snapshot without claiming a recent visibility check."""
        with self.locked(), self.writer() as db:
            if db.execute("SELECT count(*) FROM sources").fetchone()[0]:
                raise ValueError("source cache is not empty")
            for page in pages:
                revision = page["revisions"][0]
                revision["sha1"] = hashlib.sha1(
                    revision["slots"]["main"]["content"].encode()
                ).hexdigest()
                db.execute("INSERT INTO sources VALUES(?,?)", (page["pageid"], canonical(page)))
                db.execute(
                    "INSERT OR REPLACE INTO visibility(pageid,state,revision,title,reason,checked_at) VALUES(?,'pending',NULL,NULL,'unverified_seed',0)",
                    (page["pageid"],),
                )
            db.execute("UPDATE meta SET value=CAST(value AS INTEGER)+1 WHERE key='epoch'")

    def _quarantine(self, ids):
        if not ids:
            return
        with self.writer() as db:
            changed = False
            for pageid in ids:
                row = db.execute(
                    "SELECT state FROM visibility WHERE pageid=?", (pageid,)
                ).fetchone()
                if not row or row[0] == "public":
                    changed = True
                    db.execute(
                        "INSERT OR REPLACE INTO visibility(pageid,state,revision,title,reason,checked_at) VALUES(?,'pending',NULL,NULL,'refresh_required',?)",
                        (pageid, time.time()),
                    )
            if changed:
                db.execute("UPDATE meta SET value=CAST(value AS INTEGER)+1 WHERE key='epoch'")

    def _save(self, records, checked_at):
        with self.writer() as db:
            for pageid, page in records.items():
                if page is not None and page.get("pageid") != pageid:
                    raise ValueError("canonical page identity mismatch")
                if page is None:
                    db.execute("DELETE FROM sources WHERE pageid=?", (pageid,))
                    db.execute(
                        "INSERT OR REPLACE INTO visibility(pageid,state,revision,title,reason,checked_at) VALUES(?,'blocked',NULL,NULL,'not_public_main_content',?)",
                        (pageid, checked_at),
                    )
                else:
                    db.execute(
                        "INSERT OR REPLACE INTO sources VALUES(?,?)", (pageid, canonical(page))
                    )

    @staticmethod
    def _inventory_changes(metadata, cached):
        changed = set(cached) - set(metadata)
        for pageid, meta in metadata.items():
            old = cached.get(pageid)
            rev = old["revisions"][0] if old else {}
            if (
                not meta.get("public")
                or not old
                or old["title"] != meta["title"]
                or rev.get("revid") != meta["revision"]
                or rev.get("sha1") != meta["sha1"]
            ):
                changed.add(pageid)
        return changed

    def sync(self, source, *, vector_builder=None, full_interval=None):
        """Use recent changes as hints between complete visibility reconciliations."""
        if full_interval is not None and not 0 < full_interval < self.max_age:
            raise ValueError("full reconciliation interval must be positive and below visibility TTL")
        with self.locked():
            poll_started = time.time()
            with closing(self.reader()) as db:
                previous = dict(db.execute("SELECT key,value FROM meta"))
                pending = {row[0] for row in db.execute(
                    "SELECT pageid FROM visibility WHERE state='pending'"
                )}
                seen = dict(db.execute("SELECT rcid,seen_at FROM seen_changes"))
                cached_ids = {row[0] for row in db.execute("SELECT pageid FROM sources")}
            mode = "full"
            reason = "inventory_only" if full_interval is None else "full_due"
            previous_full = float(previous["verified_at"])
            cursor = float(previous.get("rc_cursor", 0))
            cutoff = int(poll_started)
            events = []
            changed = set(pending)
            if (
                full_interval is not None and previous.get("active")
                and 0 < previous_full <= cursor < cutoff
                and poll_started - previous_full < full_interval
                and cursor > RECENT_OVERLAP_SECONDS
            ):
                try:
                    events = source.recent_changes(cursor - RECENT_OVERLAP_SECONDS, cutoff)
                except (RequestException, ValueError, KeyError, TypeError):
                    reason = "recent_changes_unavailable"
                else:
                    hints = [event for event in events if seen.get(event.id) != event.observed_at]
                    changed.update(
                        event.pageid for event in hints
                        if event.pageid is not None
                        and (event.namespace == 0 or event.pageid in cached_ids)
                    )
                    if any(event.needs_full for event in hints):
                        self._quarantine(changed)
                        reason = "change_requires_full"
                    else:
                        mode, reason = "recent_changes", None
            if mode == "full":
                metadata, checked_at = source.inventory()
                if not 0 < checked_at <= time.time() + 60:
                    raise ValueError("invalid source timestamp")
                checked_at = min(checked_at, poll_started)
                with closing(self.reader()) as db:
                    cached = {
                        row[0]: json.loads(row[1])
                        for row in db.execute("SELECT pageid,payload FROM sources")
                    }
                changed = self._inventory_changes(metadata, cached)
            else:
                checked_at = cutoff
            self._quarantine(changed)
            if changed:
                records = source.pages(sorted(changed))
                if set(records) != changed:
                    raise ValueError("incomplete canonical page fetch")
                self._save(records, checked_at)
            with closing(self.reader()) as db:
                pages = [
                    json.loads(row[0])
                    for row in db.execute("SELECT payload FROM sources ORDER BY pageid")
                ]
            source_hash = hashlib.sha256(
                canonical([SCHEMA, parser_fingerprint(), pages, bool(vector_builder)]).encode()
            ).hexdigest()
            generation = source_hash
            directory = self.root / "generations" / generation
            built = not directory.exists()
            if built:
                stage = Path(tempfile.mkdtemp(prefix=".building-", dir=directory.parent))
                try:
                    raw = canonical({"query": {"pages": pages}}).encode()
                    (stage / "corpus.json").write_bytes(raw)
                    version = build(raw, stage / "index.sqlite", allow_empty=True)
                    if vector_builder:
                        vector_builder(stage / "index.sqlite", stage / "vectors.sqlite")
                        if not (stage / "vectors.sqlite").is_file():
                            raise ValueError("vector build did not produce a file")
                    manifest = {
                        "generation": generation,
                        "source_hash": source_hash,
                        "index_version": version,
                        "schema": SCHEMA,
                        "parser_fingerprint": parser_fingerprint(),
                        "built_at": time.time(),
                        "index_sha256": digest(stage / "index.sqlite"),
                        "corpus_sha256": digest(stage / "corpus.json"),
                        "vectors_sha256": digest(stage / "vectors.sqlite")
                        if (stage / "vectors.sqlite").exists()
                        else None,
                    }
                    (stage / "manifest.json").write_text(canonical(manifest))
                    validate_generation(stage, generation)
                    for path in stage.iterdir():
                        with path.open("rb") as file:
                            os.fsync(file.fileno())
                    self._fsync(stage)
                    os.rename(stage, directory)
                finally:
                    if stage.exists():
                        shutil.rmtree(stage)
            validate_generation(directory, generation)
            self._fsync(directory.parent)
            # Activation, canonical heads, freshness and checkpoint advance together.
            with self.writer() as db:
                db.execute("BEGIN IMMEDIATE")
                policy_changed = False
                for page in pages:
                    if mode == "recent_changes" and page["pageid"] not in changed:
                        continue
                    old = db.execute(
                        "SELECT state,revision,title,raw_hash FROM visibility WHERE pageid=?",
                        (page["pageid"],),
                    ).fetchone()
                    revision = page["revisions"][0]["revid"]
                    body = page["revisions"][0]["slots"]["main"]["content"]
                    raw_hash = hashlib.sha256(body.encode()).hexdigest()
                    if not old or tuple(old) != ("public", revision, page["title"], raw_hash):
                        policy_changed = True
                    db.execute(
                        "INSERT OR REPLACE INTO visibility(pageid,state,revision,title,reason,checked_at,raw_hash) VALUES(?,'public',?,?,'verified_public',?,?)",
                        (page["pageid"], revision, page["title"], checked_at, raw_hash),
                    )
                updates = [
                    ("active", generation),
                    ("rc_cursor", str(checked_at)),
                    ("sequence", str(int(previous.get("sequence", 0)) + 1)),
                ]
                if mode == "full":
                    updates.append(("verified_at", str(checked_at)))
                db.executemany("INSERT OR REPLACE INTO meta VALUES(?,?)", updates)
                window_start = checked_at - RECENT_OVERLAP_SECONDS
                db.execute("DELETE FROM seen_changes WHERE seen_at < ?", (window_start,))
                db.executemany(
                    "INSERT OR REPLACE INTO seen_changes VALUES(?,?)",
                    [(event.id, event.observed_at) for event in events
                     if window_start <= event.observed_at <= checked_at],
                )
                if policy_changed:
                    db.execute("UPDATE meta SET value=CAST(value AS INTEGER)+1 WHERE key='epoch'")
            return {
                "generation": generation,
                "index_version": json.loads((directory / "manifest.json").read_text())[
                    "index_version"
                ],
                "fetched_pages": len(changed),
                "source_pages": len(pages),
                "built": built,
                "verified_at": checked_at if mode == "full" else previous_full,
                "reconcile_mode": mode,
                "full_reconcile_reason": reason,
                "rc_cursor": checked_at,
            }

    @staticmethod
    def _fsync(directory):
        descriptor = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def pin(self, generation=None):
        try:
            with closing(self.reader()) as db:
                meta = dict(db.execute("SELECT key,value FROM meta"))
            self.check_meta(meta)
            generation = generation or meta["active"]
            if not re.fullmatch(r"[a-f0-9]{64}", generation):
                raise SourceUnavailable()
            directory = self.root / "generations" / generation
            lock = lock_generation(directory)
            try:
                manifest = validated_snapshot(directory, generation)
                return GenerationPin(self, directory, generation, int(meta["epoch"]), manifest, lock)
            except BaseException:
                lock.close()
                raise
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError) as exc:
            raise SourceUnavailable() from exc

    def check_meta(self, meta):
        verified = float(meta.get("verified_at", 0))
        if (
            not math.isfinite(verified)
            or verified <= 0
            or time.time() - verified > self.max_age
            or verified > time.time() + 1
        ):
            raise SourceUnavailable("source_stale")
        if not meta.get("active"):
            raise SourceUnavailable()

    def rollback(self, generation):
        with self.locked(), self.pin(generation) as pin, self.writer() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES('active',?)", (pin.generation,))
            db.execute("UPDATE meta SET value=CAST(value AS INTEGER)+1 WHERE key='epoch'")
            return pin.generation


class GenerationPin:
    def __init__(self, store, directory, generation, epoch, manifest, lock):
        self.store, self.directory = store, directory
        self.generation, self.epoch, self.manifest = generation, epoch, manifest
        self._lock = lock
        self.index = directory / "index.sqlite"
        with closing(sqlite3.connect(self.index.as_uri() + "?mode=ro", uri=True)) as db:
            self.page_ids = dict(db.execute("SELECT revision,pageid FROM documents"))

    def close(self):
        self._lock.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def lease(self):
        if self._lock.closed:
            raise SourceUnavailable()
        db = self.store.reader()
        try:
            db.execute("BEGIN")
            meta = dict(db.execute("SELECT key,value FROM meta"))
            self.store.check_meta(meta)
            if int(meta["epoch"]) != self.epoch:
                raise SourceUnavailable("source_visibility_changed")
            return db
        except (sqlite3.Error, ValueError, KeyError) as exc:
            db.close()
            raise SourceUnavailable() from exc
        except BaseException:
            db.close()
            raise

    def check(self):
        with closing(self.lease()):
            pass

    def attach(self, db):
        self.check()
        db.execute("PRAGMA busy_timeout=200")
        db.execute("ATTACH DATABASE ? AS visibility", (self.store.control.as_uri() + "?mode=ro",))
        condition = "v.state='public' AND v.revision=d.revision AND v.title=d.title AND v.raw_hash=d.raw_hash"
        db.execute(
            f"CREATE TEMP VIEW evidence AS SELECT e.* FROM main.evidence e JOIN main.documents d ON d.revision=e.revision JOIN visibility.visibility v ON v.pageid=d.pageid WHERE {condition}"
        )
        db.execute(
            f"CREATE TEMP VIEW catalog AS SELECT c.* FROM main.catalog c JOIN main.documents d ON d.revision=c.revision JOIN visibility.visibility v ON v.pageid=d.pageid WHERE {condition}"
        )


def validated_snapshot(directory, generation):
    # Readers reuse validation only while every immutable artifact keeps its file identity.
    files = ("manifest.json", "index.sqlite", "corpus.json", "vectors.sqlite")
    signature = []
    for filename in files:
        try:
            stat = (directory / filename).stat()
        except FileNotFoundError:
            if filename != "vectors.sqlite":
                raise
            signature.append(None)
        else:
            signature.append(
                (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
            )
    return _validated_snapshot(directory, generation, tuple(signature)).copy()


@lru_cache(maxsize=16)
def _validated_snapshot(directory, generation, signature):
    return validate_generation(directory, generation)


def validate_generation(directory, expected):
    manifest = json.loads((directory / "manifest.json").read_text())
    if (
        manifest["generation"] != expected
        or manifest["schema"] != SCHEMA
        or digest(directory / "index.sqlite") != manifest["index_sha256"]
        or digest(directory / "corpus.json") != manifest["corpus_sha256"]
    ):
        raise ValueError("generation integrity failure")
    with closing(
        sqlite3.connect((directory / "index.sqlite").as_uri() + "?mode=ro", uri=True)
    ) as db:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("index corrupt")
        if db.execute("SELECT version,schema_version FROM manifest").fetchone() != (
            manifest["index_version"],
            SCHEMA,
        ):
            raise ValueError("index version mismatch")
        pages = json.loads((directory / "corpus.json").read_text())["query"]["pages"]
        wanted = sorted(
            (
                p["pageid"],
                p["revisions"][0]["revid"],
                p["title"],
                hashlib.sha256(p["revisions"][0]["slots"]["main"]["content"].encode()).hexdigest(),
            )
            for p in pages
        )
        if (
            list(db.execute("SELECT pageid,revision,title,raw_hash FROM documents ORDER BY pageid"))
            != wanted
        ):
            raise ValueError("document identity mismatch")
        if db.execute(
            "SELECT count(*) FROM evidence e LEFT JOIN documents d ON d.revision=e.revision AND d.title=e.title WHERE d.pageid IS NULL"
        ).fetchone()[0]:
            raise ValueError("orphan evidence")
        if list(db.execute("SELECT id,title,body FROM evidence ORDER BY id")) != list(
            db.execute("SELECT rowid,title,body FROM search ORDER BY rowid")
        ):
            raise ValueError("search mismatch")
        if db.execute(
            "SELECT count(*) FROM catalog c LEFT JOIN documents d ON c.revision=d.revision WHERE d.pageid IS NULL"
        ).fetchone()[0]:
            raise ValueError("orphan catalog")
        if db.execute(
            "SELECT count(*) FROM evidence e LEFT JOIN catalog c ON c.revision=e.revision WHERE c.revision IS NULL"
        ).fetchone()[0]:
            raise ValueError("missing product catalog")
        if index_version(db) != manifest["index_version"]:
            raise ValueError("semantic index hash mismatch")
        ids = {r[0] for r in db.execute("SELECT id FROM evidence")}
    if manifest.get("vectors_sha256"):
        if digest(directory / "vectors.sqlite") != manifest["vectors_sha256"]:
            raise ValueError("vector file corrupt")
        with closing(
            sqlite3.connect((directory / "vectors.sqlite").as_uri() + "?mode=ro", uri=True)
        ) as vectors:
            version, model, dimensions = vectors.execute(
                "SELECT version,model,dimensions FROM metadata"
            ).fetchone()
            rows = vectors.execute("SELECT evidence_id,vector FROM vectors").fetchall()
            if (
                version != manifest["index_version"]
                or {r[0] for r in rows} != ids
                or any(len(r[1]) != dimensions * 4 for r in rows)
            ):
                raise ValueError("vector generation mismatch")
    return manifest

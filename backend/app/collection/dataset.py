"""Durable research corpus, independent of successful wiki publication.

Snapshots are immutable and owner scoped. Entity IDs remain stable across revisions;
``snapshot_id`` identifies the exact submitted evidence and text. No embeddings or
model calls are performed here. Excel export uses portable OOXML and needs no
optional desktop or Python spreadsheet runtime on the production server.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile

from app.storage.pipeline import connect, read_connection

_TABLES = (
    """CREATE TABLE IF NOT EXISTS dataset_snapshots (
        snapshot_id TEXT PRIMARY KEY, owner TEXT NOT NULL, product_id TEXT NOT NULL,
        record_json TEXT NOT NULL, body_wikitext TEXT NOT NULL, metadata_json TEXT NOT NULL,
        created_at REAL NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS dataset_owner_product
        ON dataset_snapshots(owner, product_id, created_at)""",
    """CREATE TABLE IF NOT EXISTS dataset_outcomes (
        outcome_id TEXT PRIMARY KEY, owner TEXT NOT NULL, snapshot_id TEXT NOT NULL,
        result_json TEXT NOT NULL, photo_json TEXT NOT NULL, created_at REAL NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS dataset_outcome_snapshot
        ON dataset_outcomes(owner, snapshot_id, created_at)""",
    """CREATE INDEX IF NOT EXISTS dataset_outcome_owner ON dataset_outcomes(owner)""",
    """CREATE TABLE IF NOT EXISTS photo_backfill (
        owner TEXT NOT NULL, product_id TEXT NOT NULL, snapshot_id TEXT NOT NULL,
        status TEXT NOT NULL, reason TEXT NOT NULL, detail_json TEXT NOT NULL,
        created_at REAL NOT NULL, updated_at REAL NOT NULL,
        PRIMARY KEY(owner, product_id))""",
    """CREATE INDEX IF NOT EXISTS photo_backfill_queue ON photo_backfill(owner,status,updated_at,product_id)""",
)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _id(kind, *values):
    return kind + "_" + hashlib.sha256(_json(values).encode()).hexdigest()[:32]


def _begin_immediate(conn):
    # Schema reads in _initialize can open SQLite's implicit transaction.
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")


def _initialize(conn):
    # execute individually: executescript would implicitly commit callers' transactions.
    for sql in _TABLES:
        conn.execute(sql)
    from app.plugin.photo_acquisition import ensure

    ensure(conn)


def capture(owner, product_id, record, body_wikitext="", metadata=None):
    """Persist exact research BEFORE any validation/network/wiki write can fail.

    ``metadata`` may contain mode, preparation_id, source_review and submitted
    full_wikitext. Same content returns the same snapshot on retries.
    """
    if not owner or not product_id or not isinstance(record, dict):
        raise ValueError("dataset_identity_required")
    if record.get("product_id") not in (None, product_id):
        raise ValueError("dataset_product_identity_conflict")
    metadata = metadata or {}
    if not isinstance(metadata, dict) or not isinstance(body_wikitext, str):
        raise ValueError("dataset_invalid_payload")
    snapshot_id = _id("snapshot", owner, product_id, record, body_wikitext, metadata)
    with connect() as conn:
        _initialize(conn)
        conn.execute(
            "INSERT OR IGNORE INTO dataset_snapshots VALUES (?,?,?,?,?,?,?)",
            (
                snapshot_id,
                owner,
                product_id,
                _json(record),
                body_wikitext,
                _json(metadata),
                time.time(),
            ),
        )
        row = conn.execute(
            "SELECT created_at FROM dataset_snapshots WHERE snapshot_id=? AND owner=?",
            (snapshot_id, owner),
        ).fetchone()
    return {
        "snapshot_id": snapshot_id,
        "product_id": product_id,
        "data_saved": True,
        "created_at": row["created_at"],
    }


def _positive_revision(value):
    return value if type(value) is int and value > 0 else 0


def _photo_projection(current, photo, *, latest):
    """Only newer observed document evidence can reverse a verified photo state."""
    included = photo.get("included_verified") is True
    previous = json.loads(current["detail_json"]) if current else {}
    revision = _positive_revision(photo.get("checked_revision_id"))
    prior_revision = _positive_revision(previous.get("checked_revision_id"))
    absence = photo.get("absence_verified") is True and revision > 0
    if current:
        if current["status"] == "complete" and not included:
            return absence and revision > prior_revision
        if (included or absence) and prior_revision and revision <= prior_revision:
            return False
        if not included and not absence and (current["status"] == "complete" or not latest):
            return False
    elif not included and not latest:
        return False
    return True


def _write_photo_projection(conn, owner, product_id, snapshot_id, photo, now, *, latest):
    current = conn.execute(
        "SELECT status,detail_json FROM photo_backfill WHERE owner=? AND product_id=?",
        (owner, product_id),
    ).fetchone()
    if _photo_projection(current, photo, latest=latest):
        included = photo.get("included_verified") is True
        conn.execute(
            """INSERT INTO photo_backfill VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(owner, product_id) DO UPDATE SET
               snapshot_id=excluded.snapshot_id, status=excluded.status,
               reason=excluded.reason, detail_json=excluded.detail_json, updated_at=excluded.updated_at""",
            (
                owner,
                product_id,
                snapshot_id,
                "complete" if included else "pending",
                "" if included else photo.get("reason") or "representative_photo_unavailable",
                _json(photo),
                now,
                now,
            ),
        )
        return not included
    return bool(current and current["status"] == "pending")


def finish(owner, snapshot_id, result, *, photo=None):
    """Append immutable idempotent outcomes; monotonically project observed photos."""
    if not isinstance(result, dict):
        raise ValueError("dataset_invalid_result")
    photo = dict(photo or {})
    revision = next(
        (
            _positive_revision(result.get(k))
            for k in ("revision_id", "wiki_revision_id", "published_revision_id")
            if _positive_revision(result.get(k))
        ),
        0,
    )
    published = result.get("published") is True and revision > 0
    result = {**result, "publication_verified": published}
    included = photo.get("included") is True and photo.get("verified") is True
    photo["included_verified"] = included
    # Keep outcome identities stable across upgrades; enrich only derived projection data.
    projected_photo = dict(photo)
    if not _positive_revision(projected_photo.get("checked_revision_id")) and published:
        projected_photo["checked_revision_id"] = revision
    outcome_id = _id("outcome", owner, snapshot_id, result, photo)
    now = time.time()
    with connect() as conn:
        _initialize(conn)
        _begin_immediate(conn)
        snapshot = conn.execute(
            "SELECT product_id FROM dataset_snapshots WHERE owner=? AND snapshot_id=?",
            (owner, snapshot_id),
        ).fetchone()
        if snapshot is None:
            raise ValueError("dataset_snapshot_not_found")
        inserted = conn.execute(
            "INSERT OR IGNORE INTO dataset_outcomes VALUES (?,?,?,?,?,?)",
            (outcome_id, owner, snapshot_id, _json(result), _json(photo), now),
        ).rowcount
        if inserted:
            latest = conn.execute(
                "SELECT snapshot_id FROM dataset_snapshots WHERE owner=? AND product_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1",
                (owner, snapshot["product_id"]),
            ).fetchone()[0]
            pending = _write_photo_projection(
                conn,
                owner,
                snapshot["product_id"],
                snapshot_id,
                projected_photo,
                now,
                latest=latest == snapshot_id,
            )
            from app.plugin.photo_acquisition import record_outcome_event

            record_outcome_event(
                conn, owner, snapshot["product_id"], outcome_id, projected_photo, result
            )
        else:
            current = conn.execute(
                "SELECT status FROM photo_backfill WHERE owner=? AND product_id=?",
                (owner, snapshot["product_id"]),
            ).fetchone()
            pending = bool(current and current[0] == "pending")
    return {
        "outcome_id": outcome_id,
        "snapshot_id": snapshot_id,
        "publication_verified": published,
        "photo_pending": pending,
    }


def _replay_photo_state(rows):
    """Fold every outcome in order, starting from an empty projection."""
    state = {}
    count = 0
    for row in rows:
        photo, result = json.loads(row["photo_json"]), json.loads(row["result_json"])
        photo["included_verified"] = photo.get("included") is True and photo.get("verified") is True
        revision = next(
            (
                _positive_revision(result.get(key))
                for key in ("revision_id", "wiki_revision_id", "published_revision_id")
                if _positive_revision(result.get(key))
            ),
            0,
        )
        if not _positive_revision(photo.get("checked_revision_id")) and result.get(
            "publication_verified"
        ):
            photo["checked_revision_id"] = revision
        current = state.get(row["product_id"])
        fake = (
            {"status": current["status"], "detail_json": _json(current["detail"])}
            if current
            else None
        )
        if _photo_projection(fake, photo, latest=bool(row["latest"])):
            included = photo.get("included_verified") is True
            state[row["product_id"]] = {
                "snapshot_id": row["snapshot_id"],
                "status": "complete" if included else "pending",
                "reason": ""
                if included
                else photo.get("reason") or "representative_photo_unavailable",
                "detail": photo,
                "created_at": current["created_at"] if current else row["created_at"],
                "updated_at": row["created_at"],
            }
        count += 1
    return state, count


def repair_photo_backfill(owner, *, dry_run=False):
    """Rebuild the derived queue from outcomes and events after the result is verified.

    The current queue is not deleted before that verification. In-progress locks and
    retry checkpoints on image jobs stay in place, and a locked product row is kept
    even when the rebuilt projection no longer mentions it.
    """
    from app.plugin.photo_acquisition import locked_product_ids

    with connect() as conn:
        _initialize(conn)
        _begin_immediate(conn)
        rows = list(
            conn.execute(
                "SELECT s.product_id,s.snapshot_id,o.result_json,o.photo_json,o.created_at,"
                "s.rowid=(SELECT n.rowid FROM dataset_snapshots n WHERE n.owner=s.owner AND n.product_id=s.product_id "
                "ORDER BY n.created_at DESC,n.rowid DESC LIMIT 1) AS latest "
                "FROM dataset_outcomes o JOIN dataset_snapshots s ON s.owner=o.owner AND s.snapshot_id=o.snapshot_id "
                "WHERE o.owner=? ORDER BY o.created_at,o.rowid",
                (owner,),
            )
        )
        expected = conn.execute(
            "SELECT COUNT(*) FROM dataset_outcomes WHERE owner=?", (owner,)
        ).fetchone()[0]
        state, count = _replay_photo_state(rows)
        if count != expected or count != len(rows):
            conn.rollback()
            raise RuntimeError("photo_backfill_rebuild_unverified")
        existing = {
            row["product_id"]: row
            for row in conn.execute("SELECT * FROM photo_backfill WHERE owner=?", (owner,))
        }
        locked = locked_product_ids(conn, owner)
        preserved_locks = {
            row["job_id"]: row["lock_json"]
            for row in conn.execute(
                "SELECT job_id, lock_json FROM image_jobs WHERE owner=?", (owner,)
            )
        }
        for product_id, item in state.items():
            conn.execute(
                """INSERT INTO photo_backfill VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(owner, product_id) DO UPDATE SET
                   snapshot_id=excluded.snapshot_id, status=excluded.status,
                   reason=excluded.reason, detail_json=excluded.detail_json,
                   updated_at=excluded.updated_at""",
                (
                    owner,
                    product_id,
                    item["snapshot_id"],
                    item["status"],
                    item["reason"],
                    _json(item["detail"]),
                    item["created_at"],
                    item["updated_at"],
                ),
            )
        for product_id in existing:
            if product_id not in state and product_id not in locked:
                conn.execute(
                    "DELETE FROM photo_backfill WHERE owner=? AND product_id=?",
                    (owner, product_id),
                )
        for job_id, lock_json in preserved_locks.items():
            conn.execute(
                "UPDATE image_jobs SET lock_json=? WHERE job_id=? AND lock_json!=?",
                (lock_json, job_id, lock_json),
            )
        states = {
            row[0]: row[1]
            for row in conn.execute(
                "SELECT status,COUNT(*) FROM photo_backfill WHERE owner=? GROUP BY status", (owner,)
            )
        }
        if dry_run:
            conn.rollback()
    return {
        "outcomes_preserved": count,
        "photo_complete": states.get("complete", 0),
        "photo_pending": states.get("pending", 0),
    }


def photo_backfill(owner, *, limit=100, offset=0, status="pending"):
    if status not in {"pending", "complete"}:
        raise ValueError("invalid_backfill_status")
    with read_connection() as conn:
        if (
            conn is None
            or not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='photo_backfill'"
            ).fetchone()
        ):
            return []
        rows = conn.execute(
            "SELECT * FROM photo_backfill WHERE owner=? AND status=? ORDER BY updated_at, product_id LIMIT ? OFFSET ?",
            (owner, status, min(500, max(1, limit)), max(0, offset)),
        ).fetchall()
    rows = [{**dict(row), "detail": json.loads(row["detail_json"])} for row in rows]
    from app.plugin.photo_acquisition import overlay

    return overlay(owner, rows)


def _array(value):
    return value if isinstance(value, list) else []


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _sources(record, product_id):
    return {
        str(s.get("source_id", index)): _id(
            "source", product_id, s.get("source_id", index), s.get("url", "")
        )
        for index, s in enumerate(_array(record.get("sources")))
        if isinstance(s, dict)
    }


def _facts(record):
    for name, fact in _mapping(record.get("fields")).items():
        yield "fields." + name, fact, {}
    for index, config in enumerate(_array(record.get("configurations"))):
        if isinstance(config, dict):
            scope = {k: v for k, v in config.items() if k in {"name", "condition"}}
            for name, fact in config.items():
                if name not in scope:
                    yield f"configurations.{index}.{name}", fact, scope
    for index, revision in enumerate(_array(record.get("revisions"))):
        if isinstance(revision, dict):
            scope = {k: v for k, v in revision.items() if k not in {"fields", "configurations"}}
            for path, fact, child_scope in _facts(revision):
                yield f"revisions.{index}.{path}", fact, {**scope, **child_scope}
    for index, sku in enumerate(_array(record.get("skus"))):
        if not isinstance(sku, dict):
            continue
        yield (
            f"skus.{index}",
            sku,
            {k: sku[k] for k in ("sku", "variant", "hardware_revision") if k in sku},
        )
    for index, conflict in enumerate(_array(record.get("source_conflicts"))):
        if not isinstance(conflict, dict):
            continue
        yield f"source_conflicts.{index}", {**conflict, "state": "conflicted"}, {}
    for index, note in enumerate(_array(record.get("notes"))):
        yield f"notes.{index}", note, {}


def _conflict_path(path):
    path = re.sub(r"\[(\d+)\]", r".\1", str(path).removeprefix("$."))
    if not path.startswith(("fields.", "revisions.", "configurations.", "skus.")):
        path = "fields." + path
    return path


def _conflicts(record, prefix=""):
    """Index submitted disputes, including revision-local and root-qualified paths."""
    found = {}
    for conflict in _array(record.get("source_conflicts")):
        if isinstance(conflict, dict) and conflict.get("field"):
            path = prefix + _conflict_path(conflict["field"])
            found.setdefault(path, []).append(conflict)
    for index, revision in enumerate(_array(record.get("revisions"))):
        if isinstance(revision, dict):
            found.update(_conflicts(revision, f"{prefix}revisions.{index}."))
    return found


def _export_fact(value, conflicts, source_map, source_records):
    """A stored claim or client review never proves a fact was server verified."""
    value = dict(value) if isinstance(value, dict) else {"value": value}
    ids = list(_array(value.get("source_ids")))
    alternatives = list(_array(value.get("alternatives")))
    if conflicts:
        alternatives.append(dict(value))
        for conflict in conflicts:
            for candidate in _array(conflict.get("alternatives")):
                if candidate not in alternatives:
                    alternatives.append(candidate)
            ids.extend(s for s in _array(conflict.get("source_ids")) if s not in ids)
        value = {"state": "conflicted", "alternatives": alternatives, "source_ids": ids}
    known = bool(ids) and all(str(s) in source_map for s in ids)
    failed = any(source_records.get(str(s), {}).get("read_status") == "failed" for s in ids)
    state = value.get("state") or ("asserted" if known and not failed else "unverified")
    return {
        "value": value,
        "state": state,
        "alternatives": alternatives,
        "verification_status": "unverified",
        "source_status": "failed"
        if failed
        else "referenced"
        if known
        else "unresolved"
        if ids
        else "missing",
        "source_ids": [source_map.get(str(s), str(s)) for s in ids],
    }


def _paragraphs(body):
    heading = ""
    ordinal = 0
    for block in re.split(r"\n\s*\n", body.strip()):
        if not block.strip():
            continue
        for part in re.split(r"(?m)^(={2,6}[^\n]+={2,6})\s*$", block):
            part = part.strip()
            if not part:
                continue
            if re.fullmatch(r"={2,6}[^\n]+={2,6}", part):
                heading = part.strip("= ")
            else:
                yield ordinal, heading, part
                ordinal += 1


def _snapshot_selection(owner, product_ids=None, latest_only=True, *, payload=True):
    columns = "s.*" if payload else "s.owner,s.product_id,s.snapshot_id,s.created_at"
    if product_ids is not None:
        selected = sorted(set(product_ids))
        if not selected:
            return f"SELECT s.rowid AS sequence,{columns} FROM dataset_snapshots s WHERE 0", []
    else:
        selected = None
    if latest_only:
        # Find one indexed rowid per requested product before touching payload pages.
        # A correlated predicate on every history row still scales with history size.
        if selected is not None:
            products = " UNION ALL ".join("SELECT ? AS product_id" for _ in selected)
            params = [owner, *selected]
        else:
            products = "SELECT DISTINCT product_id FROM dataset_snapshots WHERE owner=?"
            params = [owner, owner]
        sql = (
            f"SELECT s.rowid AS sequence,{columns} FROM dataset_snapshots s WHERE s.rowid IN ("
            "SELECT (SELECT n.rowid FROM dataset_snapshots n WHERE n.owner=? AND n.product_id=p.product_id "
            "ORDER BY n.created_at DESC,n.rowid DESC LIMIT 1) FROM (" + products + ") p)"
        )
        return sql, params
    where, params = "s.owner=?", [owner]
    if selected is not None:
        where += " AND s.product_id IN (" + ",".join("?" for _ in selected) + ")"
        params.extend(selected)
    return f"SELECT s.rowid AS sequence,{columns} FROM dataset_snapshots s WHERE " + where, params


def _selected_rows(owner, snapshots):
    snapshots = [dict(row) for row in snapshots]
    outcomes = []
    with connect() as conn:
        for offset in range(0, len(snapshots), 200):
            ids = [s["snapshot_id"] for s in snapshots[offset : offset + 200]]
            if ids:
                outcomes.extend(
                    conn.execute(
                        "SELECT o.rowid AS sequence,o.* FROM dataset_outcomes o WHERE o.owner=? AND o.snapshot_id IN ("
                        + ",".join("?" for _ in ids)
                        + ") ORDER BY o.created_at,o.rowid",
                        [owner, *ids],
                    ).fetchall()
                )
    outcomes.sort(key=lambda row: (row["created_at"], row["sequence"]))
    return _entity_rows(snapshots, outcomes)


def export_rows(owner, *, product_ids=None, latest_only=True):
    """Six lossless linked tables; scope products before payload reads/decodes."""
    selected = sorted(set(product_ids)) if product_ids is not None else None
    if selected is not None and len(selected) > 200:
        rows = {name: [] for name in ("products", "facts", "body", "sources", "images", "results")}
        for offset in range(0, len(selected), 200):
            batch = export_rows(
                owner, product_ids=selected[offset : offset + 200], latest_only=latest_only
            )
            for name in rows:
                rows[name].extend(batch[name])
        return rows
    selection, parameters = _snapshot_selection(owner, selected, latest_only)
    with connect() as conn:
        _initialize(conn)
        snapshots = conn.execute(
            selection + " ORDER BY s.created_at,s.rowid", parameters
        ).fetchall()
    return _selected_rows(owner, snapshots)


def _entity_rows(snapshots, outcomes):
    rows = {name: [] for name in ("products", "facts", "body", "sources", "images", "results")}
    selected = {s["snapshot_id"] for s in snapshots}
    for snapshot in snapshots:
        record = json.loads(snapshot["record_json"])
        pid = snapshot["product_id"]
        common = {"product_id": pid, "snapshot_id": snapshot["snapshot_id"]}
        source_ids = _sources(record, pid)
        rows["products"].append(
            {
                **common,
                **{
                    k: record.get(k)
                    for k in (
                        "category",
                        "manufacturer",
                        "model",
                        "variant",
                        "hardware_revision",
                        "model_number",
                    )
                },
                "created_at": snapshot["created_at"],
                "record_json": record,
                "body_wikitext": snapshot["body_wikitext"],
                "metadata": json.loads(snapshot["metadata_json"]),
            }
        )
        for index, source in enumerate(_array(record.get("sources"))):
            if isinstance(source, dict):
                local_id = str(source.get("source_id", index))
                rows["sources"].append(
                    {
                        **source,
                        **common,
                        "source_id": source_ids[local_id],
                        "record_source_id": local_id,
                    }
                )
        conflicts = _conflicts(record)
        source_records = {
            str(source.get("source_id", index)): source
            for index, source in enumerate(_array(record.get("sources")))
            if isinstance(source, dict)
        }
        for path, fact, scope in _facts(record):
            exported = _export_fact(fact, conflicts.get(path, []), source_ids, source_records)
            rows["facts"].append(
                {
                    **common,
                    "fact_id": _id("fact", pid, path, scope),
                    "path": path,
                    "condition": scope,
                    **exported,
                }
            )
        for ordinal, heading, text in _paragraphs(snapshot["body_wikitext"]):
            rows["body"].append(
                {
                    **common,
                    "paragraph_id": _id("paragraph", pid, heading, text),
                    "ordinal": ordinal,
                    "heading": heading,
                    "text": text,
                    "source_ids": [
                        stable
                        for local, stable in source_ids.items()
                        if re.search(r"\b" + re.escape(local) + r"\b", text)
                    ],
                }
            )
    by_snapshot = {s["snapshot_id"]: s for s in snapshots}
    for outcome in outcomes:
        if outcome["snapshot_id"] not in selected:
            continue
        snapshot = by_snapshot[outcome["snapshot_id"]]
        common = {
            "product_id": snapshot["product_id"],
            "snapshot_id": outcome["snapshot_id"],
            "outcome_id": outcome["outcome_id"],
        }
        result = json.loads(outcome["result_json"])
        photo = json.loads(outcome["photo_json"])
        rows["results"].append(
            {**result, **common, "created_at": outcome["created_at"], "result_json": result}
        )
        rows["images"].append(
            {
                **photo,
                **common,
                "image_id": _id(
                    "image", snapshot["product_id"], photo.get("filename", ""), photo.get("url", "")
                ),
                "photo_json": photo,
            }
        )
    return rows


def status(owner):
    """Aggregate scalar result fields without reading Record or body payloads."""
    with connect() as conn:
        _initialize(conn)
        selection, parameters = _snapshot_selection(owner, payload=False)
        result = conn.execute(
            "WITH selected AS ("
            + selection
            + """), latest AS (
              SELECT s.product_id,o.result_json,o.photo_json FROM selected s
              LEFT JOIN dataset_outcomes o ON o.owner=s.owner AND o.snapshot_id=s.snapshot_id
                AND o.rowid=(SELECT n.rowid FROM dataset_outcomes n
                  WHERE n.owner=s.owner AND n.snapshot_id=s.snapshot_id
                  ORDER BY n.created_at DESC,n.rowid DESC LIMIT 1))
            SELECT COUNT(*) AS products,
              COALESCE(SUM(json_extract(result_json,'$.publication_verified')=1),0) AS published,
              COALESCE(SUM(COALESCE(json_extract(result_json,'$.publication_verified'),0)!=1),0) AS data_only,
              COALESCE(SUM(COALESCE(json_extract(result_json,'$.draft_id'),'')!=''),0) AS draft_saved,
              COALESCE(SUM(COALESCE(json_extract(result_json,'$.draft_id'),'')!='' AND json_extract(result_json,'$.content_action')='created'),0) AS document_created,
              COALESCE(SUM(COALESCE(json_extract(result_json,'$.draft_id'),'')!='' AND json_extract(result_json,'$.content_action')='enriched'),0) AS document_enriched,
              COALESCE(SUM(json_extract(result_json,'$.no_change')=1 OR json_extract(result_json,'$.content_action')='unchanged' OR json_extract(result_json,'$.outcome') IN ('unchanged','no_change')),0) AS unchanged,
              COALESCE(SUM(COALESCE(json_extract(result_json,'$.error_code'),'')!=''),0) AS blocked
            FROM latest""",
            parameters,
        ).fetchone()
        counts = dict(result)
        counts["snapshots"] = conn.execute(
            "SELECT COUNT(*) FROM dataset_snapshots WHERE owner=?", (owner,)
        ).fetchone()[0]
        counts["photo_included"] = conn.execute(
            "SELECT COUNT(*) FROM photo_backfill WHERE owner=? AND status='complete'",
            (owner,),
        ).fetchone()[0]
        counts["photo_pending"] = conn.execute(
            "SELECT COUNT(*) FROM photo_backfill WHERE owner=? AND status='pending'", (owner,)
        ).fetchone()[0]
    return counts


def export_jsonl(owner, path, *, product_ids=None, latest_only=True):
    """Stream snapshot batches instead of materializing the owner's full corpus."""
    counts = dict.fromkeys(("products", "facts", "body", "sources", "images", "results"), 0)
    selected = sorted(set(product_ids)) if product_ids is not None else None
    groups = (
        [selected[i : i + 200] for i in range(0, len(selected), 200)]
        if selected is not None
        else [None]
    )
    with Path(path).open("w", encoding="utf-8") as file:
        for products in groups:
            selection, parameters = _snapshot_selection(owner, products, latest_only)
            last = None
            while True:
                suffix = " AND (s.created_at>? OR (s.created_at=? AND s.rowid>?))" if last else ""
                args = [*parameters, *([last[0], last[0], last[1]] if last else []), 100]
                with connect() as conn:
                    _initialize(conn)
                    snapshots = conn.execute(
                        selection + suffix + " ORDER BY s.created_at,s.rowid LIMIT ?", args
                    ).fetchall()
                if not snapshots:
                    break
                rows = _selected_rows(owner, snapshots)
                for entity, values in rows.items():
                    counts[entity] += len(values)
                    for value in values:
                        file.write(_json({"entity": entity, **value}) + "\n")
                last = snapshots[-1]["created_at"], snapshots[-1]["sequence"]
    return counts


_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def _xml(element):
    return tostring(element, encoding="utf-8", xml_declaration=True)


def _column(index):
    text = ""
    while index:
        index, rem = divmod(index - 1, 26)
        text = chr(65 + rem) + text
    return text


def _cell_text(value):
    text = _json(value) if isinstance(value, (dict, list)) else str(value)
    # XML 1.0 disallows these control characters; escape reversibly as JSON notation.
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", lambda m: f"\\u{ord(m[0]):04x}", text)


def _sheet(values):
    headers = list(dict.fromkeys(k for value in values for k in value)) or [
        "product_id",
        "snapshot_id",
    ]
    headers += ["__part", "__parts"]
    root = Element("worksheet", xmlns=_NS)
    views = SubElement(root, "sheetViews")
    view = SubElement(views, "sheetView", workbookViewId="0")
    SubElement(view, "pane", ySplit="1", topLeftCell="A2", activePane="bottomLeft", state="frozen")
    columns = SubElement(root, "cols")
    for index, name in enumerate(headers, 1):
        width = (
            55
            if name in {"text", "record_json", "body_wikitext", "value", "result_json", "metadata"}
            else 25
        )
        SubElement(
            columns, "col", min=str(index), max=str(index), width=str(width), customWidth="1"
        )
    data = SubElement(root, "sheetData")

    def write_row(index, items):
        row = SubElement(data, "row", r=str(index))
        for col, item in enumerate(items, 1):
            if item is None:
                continue
            attrs = {"r": f"{_column(col)}{index}", "s": "1" if index == 1 else "0"}
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                cell = SubElement(row, "c", **attrs)
                SubElement(cell, "v").text = str(item)
            else:
                cell = SubElement(row, "c", **attrs, t="inlineStr")
                node = SubElement(
                    SubElement(cell, "is"),
                    "t",
                    {"{http://www.w3.org/XML/1998/namespace}space": "preserve"},
                )
                node.text = _cell_text(item)

    write_row(1, headers)
    row_index = 2
    for value in values:
        encoded = {
            k: (_cell_text(v) if isinstance(v, (str, dict, list)) else v) for k, v in value.items()
        }
        parts = max(
            [1] + [(len(v) + 14999) // 15000 for v in encoded.values() if isinstance(v, str)]
        )
        for part in range(parts):
            output = [
                v[part * 15000 : (part + 1) * 15000]
                if isinstance(v := encoded.get(k), str) and len(v) > 15000
                else v
                for k in headers[:-2]
            ]
            write_row(row_index, [*output, part + 1, parts])
            row_index += 1
    if row_index > 1048577:
        raise ValueError("dataset_excel_row_limit_exceeded_use_jsonl")
    SubElement(root, "autoFilter", ref=f"A1:{_column(len(headers))}{row_index - 1}")
    return _xml(root)


def export_xlsx(owner, path, *, product_ids=None, latest_only=True):
    """Six linked data sheets. Long cell values use __part/__parts without truncation.

    All external text uses inline strings, so spreadsheet formulas are never executed.
    JSONL is the preferred machine-consumption format; Excel retains full JSON too.
    """
    rows = export_rows(owner, product_ids=product_ids, latest_only=latest_only)
    content_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    types = Element("Types", xmlns=content_ns)
    for extension, typ in (
        ("rels", "application/vnd.openxmlformats-package.relationships+xml"),
        ("xml", "application/xml"),
    ):
        SubElement(types, "Default", Extension=extension, ContentType=typ)
    for part, typ in (("workbook", "sheet.main"), ("styles", "styles")):
        SubElement(
            types,
            "Override",
            PartName=f"/xl/{part}.xml",
            ContentType=f"application/vnd.openxmlformats-officedocument.spreadsheetml.{typ}+xml",
        )
    workbook = Element(
        "workbook",
        xmlns=_NS,
        **{"xmlns:r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"},
    )
    sheets = SubElement(workbook, "sheets")
    relations = Element("Relationships", xmlns=rel_ns)
    package_relations = Element("Relationships", xmlns=rel_ns)
    SubElement(
        package_relations,
        "Relationship",
        Id="rId1",
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
        Target="xl/workbook.xml",
    )
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        for index, (name, values) in enumerate(rows.items(), 1):
            SubElement(sheets, "sheet", name=name, sheetId=str(index), **{"r:id": f"rId{index}"})
            SubElement(
                relations,
                "Relationship",
                Id=f"rId{index}",
                Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet",
                Target=f"worksheets/sheet{index}.xml",
            )
            SubElement(
                types,
                "Override",
                PartName=f"/xl/worksheets/sheet{index}.xml",
                ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
            )
            archive.writestr(f"xl/worksheets/sheet{index}.xml", _sheet(values))
        SubElement(
            relations,
            "Relationship",
            Id="styles",
            Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles",
            Target="styles.xml",
        )
        archive.writestr("[Content_Types].xml", _xml(types))
        archive.writestr("_rels/.rels", _xml(package_relations))
        archive.writestr("xl/workbook.xml", _xml(workbook))
        archive.writestr("xl/_rels/workbook.xml.rels", _xml(relations))
        archive.writestr(
            "xl/styles.xml",
            f"""<styleSheet xmlns="{_NS}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF17365D"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf fontId="0" fillId="0" borderId="0" numFmtId="0" xfId="0"/><xf fontId="1" fillId="2" borderId="0" numFmtId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>""",
        )
    return {name: len(values) for name, values in rows.items()}

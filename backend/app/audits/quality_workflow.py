"""Git-backed local audit ledger. No network, database or Wiki integrations.

An immutable hash-chained event is the commit point. Queue/progress are derived
projections: a crash during projection writes is recovered with rebuild, never by
overwriting result history. Git commits are the cross-session persistence boundary.
"""

from __future__ import annotations

import copy
import fcntl
import json
import math
import os
import re
import tempfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from jsonschema import Draft202012Validator, FormatChecker

from app.audits.quality_identity import digest
from app.audits.quality_schema import (
    CHECKS,
    IDENTITY_FIELDS,
    PRIORITIES,
    identity_schema,
    result_schema,
)
from app.core.timeutil import utc_iso


def now():
    return utc_iso()


def require_timestamp(value):
    # jsonschema's date-time checker can be a no-op without its optional extras.
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})", value
    ):
        raise ValueError("Timestamp must be an RFC3339 date-time with timezone")
    return datetime.fromisoformat(value.upper().replace("Z", "+00:00"))


def read(path):
    if path.is_symlink():
        raise ValueError(f"Symlink is not an audit data file: {path.name}")
    return json.loads(path.read_text())


def atomic_json(path, value, *, exclusive=False):
    if path.is_symlink():
        raise ValueError("Refusing a symlink output")
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=".audit-tmp-", delete=False
    ) as f:
        temporary = Path(f.name)
        try:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
            if exclusive:
                os.link(temporary, path)  # Atomic no-overwrite publication.
            else:
                os.replace(temporary, path)
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            temporary.unlink(missing_ok=True)


@contextmanager
def locked(root):
    path = root / ".audit.lock"
    if path.is_symlink():
        raise ValueError("Symlink lock is not allowed")
    with path.open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def initial_item(product, batch):
    return {
        **copy.deepcopy(product),
        "identity_fields_scope": "INITIAL_SNAPSHOT",
        "initial_identity": {
            k: copy.deepcopy(product[k])
            for k in ("page_id", "wiki_title", "wiki_revision_id", *IDENTITY_FIELDS)
        },
        "observed_identity": None,
        "batch_id": batch,
        "identity_verification_status": "NOT_VERIFIED",
        "fact_verification_status": "NOT_VERIFIED",
        "source_verification_status": "NOT_VERIFIED",
        "sku_verification_status": "NOT_VERIFIED",
        "image_verification_status": "NOT_VERIFIED",
        "review_status": "PENDING",
        "priority": "UNASSESSED",
        "next_action": "CHAT_WEB_REVIEW",
        "last_checked_at": None,
        "last_result_id": None,
        "result_history": [],
        "wiki_exists": True,
        "recheck_reason": None,
        "projection_validation_status": "HISTORICAL_SNAPSHOT",
        "manufacturer_page_candidate": None,
        "missing_sources": None,
        "key_specs_checklist_ref": f"audit-policy.md#{product['category']}",
    }


def initialize(root: Path, inventory: dict, *, batch_size=35):
    if not 30 <= batch_size <= 40:
        raise ValueError("Batch size must be 30–40")
    if root.is_symlink():
        raise ValueError("Audit root cannot be a symlink")
    protected = [
        "audit-config.json",
        "progress.json",
        "quality-audit-queue.json",
        "result.schema.json",
        "events",
    ]
    if any((root / name).exists() or (root / name).is_symlink() for name in protected):
        raise ValueError("Audit workflow already exists; never replace existing audit data")
    if (root / "inventory.json").exists() and read(root / "inventory.json") != inventory:
        raise ValueError("Existing inventory differs; preserve it and review explicitly")
    rows = inventory["products"]
    ids = [p["page_id"] for p in rows]
    if not ids or ids != sorted(set(ids)) or len(ids) != inventory["total_products"]:
        raise ValueError("Products must have unique, sorted page IDs and matching totals")
    if set(ids) & set(inventory["excluded_deleted_page_ids"] + inventory["excluded_test_page_ids"]):
        raise ValueError("Excluded page in quality queue")
    root.mkdir(parents=True, exist_ok=True)
    (root / "events").mkdir()
    (root / "events/.gitkeep").write_text("")
    (root / ".gitignore").write_text(".audit.lock\n.audit-tmp-*\n")
    config = {
        "kind": "sffwiki_quality_audit_config",
        "version": 1,
        "inventory_sha256": digest(inventory),
        "result_schema_sha256": digest(result_schema()),
        "batch_size": batch_size,
        "created_at": inventory["generated_at"],
        "source_commit": inventory["source_commit"],
        "issue": 62,
    }
    if not (root / "inventory.json").exists():
        atomic_json(root / "inventory.json", inventory, exclusive=True)
    atomic_json(root / "result.schema.json", result_schema(), exclusive=True)
    atomic_json(root / "audit-config.json", config, exclusive=True)
    state = replay(root)
    project(root, state)
    return state[1]


def reset_review(item, reason):
    for field in (
        "identity_verification_status",
        "fact_verification_status",
        "source_verification_status",
        "sku_verification_status",
        "image_verification_status",
    ):
        item[field] = "NOT_VERIFIED"
    item.update(
        review_status="RECHECK_REQUIRED",
        priority="UNASSESSED",
        next_action="RECHECK_CURRENT_WIKI_REVISION",
        recheck_reason=reason,
        last_checked_at=None,
    )


def validate_result(result, schema):
    if schema != result_schema():
        raise ValueError("Unknown result schema; remote/custom schemas are not loaded")
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(result)
    require_timestamp(result["checked_at"])
    evidence = {e["evidence_id"]: e for e in result["evidence"]}
    if len(evidence) != len(result["evidence"]):
        raise ValueError("Duplicate evidence IDs")
    for e in evidence.values():
        require_timestamp(e["checked_at"])
        u = urlsplit(e["url"])
        if (
            u.scheme not in {"https", "http"}
            or not u.hostname
            or u.username
            or u.password
            or any(c.isspace() for c in e["url"])
        ):
            raise ValueError("Evidence must use credential-free HTTP(S) URLs")
        if {k.casefold() for k, _ in parse_qsl(u.query)} & {
            "token",
            "access_token",
            "refresh_token",
            "password",
            "session",
        }:
            raise ValueError("Do not store credentials in evidence URLs")
    latest = result.get("latest_wiki_read")
    if latest is not None:
        checked = require_timestamp(latest["checked_at"])
        if any(latest[k] != result[k] for k in ("page_id", "wiki_title", "wiki_revision_id")):
            raise ValueError("Latest Wiki read must match result page/title/revision")
        proof = evidence.get(latest["evidence_ref"])
        if proof is None or proof["kind"] != "wiki_snapshot":
            raise ValueError("Latest Wiki read requires wiki_snapshot evidence")
        if checked != require_timestamp(proof["checked_at"]) or checked > require_timestamp(
            result["checked_at"]
        ):
            raise ValueError(
                "Latest Wiki read time must match its evidence and precede result finalization"
            )
    for group in (result["findings"], result["questions"]):
        id_key = "finding_id" if group is result["findings"] else "question_id"
        if len({x[id_key] for x in group}) != len(group):
            raise ValueError("Duplicate finding/question IDs")
    for check in [*result["checks"].values(), *result["findings"], *result["questions"]]:
        if any(ref not in evidence for ref in check["evidence_refs"]):
            raise ValueError("Unknown evidence reference")
        if (
            check.get("status") in {"VERIFIED", "NOT_APPLICABLE", "ANSWERED", "RESOLVED"}
            and not check["evidence_refs"]
        ):
            raise ValueError("Verified/decided claims require actual evidence references")
    for question in result["questions"]:
        if question["status"] == "ANSWERED" and not (question["answer"] or "").strip():
            raise ValueError("Answered question requires an explicit recorded answer")
        if question["status"] == "OPEN" and question["answer"] is not None:
            raise ValueError("An open question cannot have an implied answer")
        if question["status"] == "ANSWERED" and not any(
            evidence[r]["kind"] == "user_decision" for r in question["evidence_refs"]
        ):
            raise ValueError("A user answer needs recorded user-decision evidence")
    if result["review_status"] == "NEEDS_USER_INPUT" and not any(
        q["status"] == "OPEN" for q in result["questions"]
    ):
        raise ValueError("NEEDS_USER_INPUT requires an open question")
    ranks = [PRIORITIES.index(f["severity"]) for f in result["findings"] if f["status"] == "OPEN"]
    expected = (
        PRIORITIES[max(ranks)]
        if ranks
        else None
        if result["review_status"] == "COMPLETED"
        else "UNASSESSED"
    )
    if result["priority"] != expected:
        raise ValueError("Priority must follow evidenced findings, not lack of review")
    if any(not f["evidence_refs"] for f in result["findings"]):
        raise ValueError("Findings require evidence")
    supports = {
        "identity": {"manufacturer", "retailer", "technical_review"},
        "facts": {"manufacturer", "technical_review", "measurement"},
        "sources": {"manufacturer", "technical_review", "retailer", "measurement"},
        "sku": {"manufacturer", "retailer", "technical_review"},
        "images": {"wiki_snapshot", "manufacturer", "technical_review"},
    }
    for key, check in result["checks"].items():
        if check["status"] == "VERIFIED" and not any(
            evidence[r]["kind"] in supports[key] for r in check["evidence_refs"]
        ):
            raise ValueError(f"Evidence kind does not support {key} verification")
    image = result["checks"]["images"]
    if image["status"] == "VERIFIED" and not any(
        evidence[r]["kind"] == "image_license" for r in image["evidence_refs"]
    ):
        raise ValueError("Verified image review requires license/rights evidence")
    if image["status"] == "NOT_APPLICABLE" and not any(
        evidence[r]["kind"] == "wiki_snapshot" for r in image["evidence_refs"]
    ):
        raise ValueError("No-image exception requires a current Wiki snapshot")
    if result["review_status"] == "COMPLETED":
        if not result["projection_valid"]:
            raise ValueError("Invalid projection needs follow-up, not completion")
        if any(
            result["checks"][k]["status"] != "VERIFIED" for k in ("identity", "facts", "sources")
        ):
            raise ValueError("Identity/facts/sources must be verified to complete")
        if any(
            c["status"] not in {"VERIFIED", "NOT_APPLICABLE"} for c in result["checks"].values()
        ):
            raise ValueError("Unverified/conflicting check cannot complete")
        if any(x["status"] == "OPEN" for x in [*result["findings"], *result["questions"]]):
            raise ValueError("Open questions/findings cannot complete")


def apply_event(items, claims, results, event, schema):
    kind, payload = event["type"], event["payload"]
    keys = {
        "START": {"batch_id", "session_id"},
        "PAUSE": {"batch_id", "session_id"},
        "RETRY": {"page_ids"},
        "OBSERVE": {"observations"},
        "IMPORT": {"results"},
    }
    if kind not in keys or set(payload) != keys[kind]:
        raise ValueError("Unknown event type/payload fields")
    if kind == "START":
        batch, session = payload["batch_id"], payload["session_id"]
        if batch not in claims or not session.strip() or claims[batch] is not None:
            raise ValueError("Batch already claimed or invalid session")
        eligible = [
            x
            for x in items.values()
            if x["batch_id"] == batch
            and x["review_status"] in {"PENDING", "RECHECK_REQUIRED"}
            and x["wiki_exists"]
        ]
        if not eligible:
            raise ValueError("No pending/recheck items; completed items cannot be reprocessed")
        claims[batch] = session
        for item in eligible:
            item["review_status"] = "IN_PROGRESS"
    elif kind == "PAUSE":
        batch = payload["batch_id"]
        if batch not in claims or claims[batch] != payload["session_id"]:
            raise ValueError("Only the owning session may pause a batch")
        claims[batch] = None
        for item in items.values():
            if item["batch_id"] == batch and item["review_status"] == "IN_PROGRESS":
                item["review_status"] = "PENDING"
    elif kind == "RETRY":
        ids = payload["page_ids"]
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("Retry needs distinct page IDs")
        for pid in ids:
            item = items[pid]
            if (
                claims[item["batch_id"]] is not None
                or item["review_status"] not in {"HELD", "FAILED", "NEEDS_USER_INPUT"}
                or not item["wiki_exists"]
            ):
                raise ValueError(
                    "Pause the batch and explicitly select held/failed items for retry"
                )
            reset_review(item, "EXPLICIT_RETRY")
    elif kind == "OBSERVE":
        if not payload["observations"]:
            raise ValueError("Empty observations")
        seen = set()
        for observation in payload["observations"]:
            required = {
                "page_id",
                "wiki_title",
                "wiki_revision_id",
                "wiki_exists",
                "evidence_refs",
            }
            optional = {"observed_identity", "observed_at"}
            if not required <= set(observation) or set(observation) - required - optional:
                raise ValueError(
                    "Observation requires exact page/title/revision/existence/evidence fields"
                )
            pid = observation["page_id"]
            refs = observation["evidence_refs"]
            if (
                type(pid) is not int
                or pid in seen
                or pid not in items
                or not isinstance(refs, list)
                or not refs
                or any(not isinstance(r, str) or not r.strip() for r in refs)
            ):
                raise ValueError("Duplicate/unknown observation or missing evidence")
            seen.add(pid)
            item = items[pid]
            observed = None
            if "observed_identity" in observation:
                Draft202012Validator(identity_schema()).validate(observation["observed_identity"])
                require_timestamp(observation.get("observed_at"))
                if not observation["wiki_exists"]:
                    raise ValueError("Missing page cannot provide observed identity")
                observed = {
                    **{k: copy.deepcopy(observation[k]) for k in required},
                    "observed_at": observation["observed_at"],
                    "values": copy.deepcopy(observation["observed_identity"]),
                    "evidence_level": "WEB_REPORTED",
                }
            elif "observed_at" in observation:
                raise ValueError("Observation timestamp requires observed identity")
            if (
                not isinstance(observation["wiki_exists"], bool)
                or not isinstance(observation["wiki_title"], str)
                or not observation["wiki_title"].strip()
            ):
                raise ValueError("Invalid existence/title observation")
            rev = observation["wiki_revision_id"]
            if (observation["wiki_exists"] and (type(rev) is not int or rev < 1)) or (
                not observation["wiki_exists"] and rev is not None
            ):
                raise ValueError("Existing page needs revision; missing page needs null revision")
            if (
                item["wiki_revision_id"] is not None
                and rev is not None
                and rev < item["wiki_revision_id"]
            ):
                raise ValueError("Stale observation cannot roll back the known Wiki revision")
            page_changed = (item["wiki_title"], item["wiki_revision_id"], item["wiki_exists"]) != (
                observation["wiki_title"],
                rev,
                observation["wiki_exists"],
            )
            identity_changed = observed is not None and (
                item["observed_identity"] is None
                or item["observed_identity"]["values"] != observed["values"]
            )
            if page_changed or identity_changed:
                reset_review(
                    item,
                    "WIKI_TITLE_REVISION_OR_EXISTENCE_CHANGED"
                    if page_changed
                    else "WEB_OBSERVED_IDENTITY_CHANGED",
                )
                item.update(
                    {k: observation[k] for k in ("wiki_title", "wiki_revision_id", "wiki_exists")}
                )
                item["latest_observation"] = observation
                item["observed_identity"] = observed
                item.update(projection_valid=None, projection_validation_status="RECHECK_REQUIRED")
                if not item["wiki_exists"]:
                    item.update(review_status="HELD", next_action="REVIEW_MISSING_PAGE_WITH_USER")
                # Release only this batch; completed results/history are preserved.
                claims[item["batch_id"]] = None
                for sibling in items.values():
                    if (
                        sibling["batch_id"] == item["batch_id"]
                        and sibling["review_status"] == "IN_PROGRESS"
                    ):
                        sibling["review_status"] = "PENDING"
            elif observed is not None:
                item["observed_identity"] = observed
    elif kind == "IMPORT":
        seen = set()
        for result in payload["results"]:
            validate_result(result, schema)
            pid, rid = result["page_id"], result["result_id"]
            if pid in seen or rid in results:
                raise ValueError("Duplicate product/result in import")
            seen.add(pid)
            if pid not in items:
                raise ValueError("Unknown page ID in result")
            item = items[pid]
            if (
                result["batch_id"] != item["batch_id"]
                or claims[item["batch_id"]] != result["session_id"]
            ):
                raise ValueError("Result belongs to a different batch/session")
            if not item["wiki_exists"] or (result["wiki_title"], result["wiki_revision_id"]) != (
                item["wiki_title"],
                item["wiki_revision_id"],
            ):
                raise ValueError("Stale result title/revision; observe and re-review")
            if item["review_status"] != "IN_PROGRESS":
                raise ValueError(
                    "Completed/held item requires an explicit retry or revision change"
                )
            previous = results.get(item["last_result_id"])
            if previous and (previous["wiki_title"], previous["wiki_revision_id"]) == (
                result["wiki_title"],
                result["wiki_revision_id"],
            ):
                for group, key in (("questions", "question_id"), ("findings", "finding_id")):
                    carried = {entry[key]: entry for entry in result[group]}
                    for old in previous[group]:
                        if old["status"] == "OPEN" and old[key] not in carried:
                            raise ValueError(
                                "Open questions/findings cannot disappear on retry; record the answer/resolution"
                            )
                        if (
                            old["status"] == "OPEN"
                            and group == "questions"
                            and carried[old[key]]["question"] != old["question"]
                        ):
                            raise ValueError(
                                "Keep the original open question text when recording a decision"
                            )
            results[rid] = result
            fields = (
                "identity_verification_status",
                "fact_verification_status",
                "source_verification_status",
                "sku_verification_status",
                "image_verification_status",
            )
            item.update(
                {
                    field: result["checks"][key]["status"]
                    for field, key in zip(fields, CHECKS, strict=True)
                }
            )
            item.update(
                review_status=result["review_status"],
                priority=result["priority"],
                last_checked_at=result["checked_at"],
                last_result_id=rid,
                projection_valid=result["projection_valid"],
                projection_validation_status="WEB_RESULT_RECORDED",
                recheck_reason=None,
                next_action="DONE"
                if result["review_status"] == "COMPLETED"
                else "EXPLICIT_RETRY_OR_USER_DECISION",
            )
            latest = result.get("latest_wiki_read")
            if latest is not None and "observed_identity" in latest:
                item["observed_identity"] = {
                    **{
                        k: latest[k]
                        for k in ("page_id", "wiki_title", "wiki_revision_id", "wiki_exists")
                    },
                    "observed_at": latest["checked_at"],
                    "values": copy.deepcopy(latest["observed_identity"]),
                    "evidence_refs": [latest["evidence_ref"]],
                    "result_id": rid,
                    "evidence_level": "WEB_REPORTED",
                }
            item["result_history"].append(rid)
        for batch in claims:
            if not any(
                x["batch_id"] == batch and x["review_status"] == "IN_PROGRESS"
                for x in items.values()
            ):
                claims[batch] = None
    else:
        raise ValueError("Unknown audit event type")


def replay(root):
    if root.is_symlink() or (root / "events").is_symlink():
        raise ValueError("Audit root/event directory cannot be a symlink")
    config = read(root / "audit-config.json")
    inventory = read(root / "inventory.json")
    schema = read(root / "result.schema.json")
    if (
        config["kind"] != "sffwiki_quality_audit_config"
        or digest(inventory) != config["inventory_sha256"]
        or digest(schema) != config["result_schema_sha256"]
        or schema != result_schema()
    ):
        raise ValueError("Immutable inventory/schema changed; do not silently reseed")
    rows = inventory["products"]
    if [x["page_id"] for x in rows] != sorted({x["page_id"] for x in rows}):
        raise ValueError("Duplicate/unsorted inventory")
    batch_count = max(1, math.ceil(len(rows) / config["batch_size"]))
    if len(rows) >= 30:
        batch_count = min(max(batch_count, math.ceil(len(rows) / 40)), len(rows) // 30)
    width, extra = divmod(len(rows), batch_count)
    sizes = [width + (n < extra) for n in range(batch_count)]
    batches, offset = [], 0
    for size in sizes:
        batches.append(rows[offset : offset + size])
        offset += size
    items, claims = {}, {}
    for n, products in enumerate(batches, 1):
        batch = f"B{n:03d}"
        claims[batch] = None
        items.update({p["page_id"]: initial_item(p, batch) for p in products})
    head, results, events = digest(config), {}, []
    for n, path in enumerate(sorted((root / "events").glob("*.json")), 1):
        event = read(path)
        if set(event) != {
            "sequence",
            "previous_hash",
            "recorded_at",
            "type",
            "payload",
            "event_hash",
        }:
            raise ValueError("Invalid checkpoint fields")
        require_timestamp(event["recorded_at"])
        body = {k: v for k, v in event.items() if k != "event_hash"}
        if (
            path.name != f"{n:08d}.json"
            or event["sequence"] != n
            or event["previous_hash"] != head
            or event["event_hash"] != digest(body)
        ):
            raise ValueError(
                "Broken/forked checkpoint chain; retain history and reconcile explicitly"
            )
        apply_event(items, claims, results, event, schema)
        head = event["event_hash"]
        events.append(event)
    batch_rows = []
    for batch, session in claims.items():
        members = [x for x in items.values() if x["batch_id"] == batch]
        counts = dict(sorted(Counter(x["review_status"] for x in members).items()))
        status = (
            "COMPLETED"
            if all(x["review_status"] == "COMPLETED" for x in members)
            else "IN_PROGRESS"
            if session
            else "READY"
            if any(
                x["review_status"] in {"PENDING", "RECHECK_REQUIRED"} and x["wiki_exists"]
                for x in members
            )
            else "HELD"
        )
        batch_rows.append(
            {
                "batch_id": batch,
                "page_ids": [x["page_id"] for x in members],
                "status": status,
                "session_id": session,
                "counts": counts,
                "verified_products": counts.get("COMPLETED", 0),
            }
        )
    resume = next((b for b in batch_rows if b["session_id"]), None) or next(
        (b for b in batch_rows if b["status"] == "READY"), None
    )
    last_completed = None
    # Last completion event, not merely highest numbered completed batch.
    for event in reversed(events):
        if event["type"] == "IMPORT":
            completed = [
                r["batch_id"]
                for r in event["payload"]["results"]
                if r["review_status"] == "COMPLETED"
            ]
            last_completed = next(
                (
                    b
                    for b in reversed(completed)
                    if next(x for x in batch_rows if x["batch_id"] == b)["status"] == "COMPLETED"
                ),
                None,
            )
            if last_completed:
                break
    counts = dict(sorted(Counter(x["review_status"] for x in items.values()).items()))
    queue = {
        "kind": "sffwiki_product_quality_queue",
        "schema_version": 1,
        "checkpoint_head": head,
        "total_products": len(items),
        "items": list(items.values()),
    }
    progress = {
        "kind": "sffwiki_product_quality_progress",
        "schema_version": 1,
        "inventory_sha256": digest(inventory),
        "checkpoint_head": head,
        "checkpoint_sequence": len(events),
        "total_products": len(items),
        "total_batches": len(batch_rows),
        "batch_size": config["batch_size"],
        "preparation_status": "READY",
        "prepared_products": len(items),
        "verified_products": counts.get("COMPLETED", 0),
        "review_counts": counts,
        "batch_counts": dict(sorted(Counter(b["status"] for b in batch_rows).items())),
        "batches": batch_rows,
        "last_activity_at": events[-1]["recorded_at"] if events else config["created_at"],
        "last_completed_batch": last_completed,
        "next_resume_batch": resume["batch_id"] if resume else None,
        "related_source_commit": config["source_commit"],
        "github_issue": 62,
        "preparation_branch": "docs/product-quality-audit-phase2",
        "unresolved_errors": [
            {
                "page_id": x["page_id"],
                "result_id": x["last_result_id"],
                "summary": results[x["last_result_id"]]["summary"],
            }
            for x in items.values()
            if x["review_status"] == "FAILED"
        ],
        "attention_required_page_ids": [
            x["page_id"]
            for x in items.values()
            if x["review_status"] in {"HELD", "FAILED", "NEEDS_USER_INPUT", "RECHECK_REQUIRED"}
        ],
    }
    return queue, progress, results


def project(root, state):
    atomic_json(root / "quality-audit-queue.json", state[0])
    atomic_json(root / "progress.json", state[1])


def status(root):
    state = replay(root)
    if (
        read(root / "quality-audit-queue.json") != state[0]
        or read(root / "progress.json") != state[1]
    ):
        raise ValueError("Derived queue/progress is stale or edited; rebuild from preserved events")
    return state


def mutate(root, kind, payload, *, expected_head):
    payload = copy.deepcopy(payload)
    with locked(root):
        state = status(root)
        head = state[1]["checkpoint_head"]
        if expected_head != head:
            raise ValueError("Stale checkpoint; pull and validate before writing")
        if kind == "IMPORT":
            incoming = payload["results"]
            if not incoming:
                raise ValueError("Empty result import")
            novel = []
            seen_ids, seen_pages = set(), set()
            for result in incoming:
                rid, pid = result["result_id"], result["page_id"]
                if rid in seen_ids or pid in seen_pages:
                    raise ValueError("Duplicate product/result within import")
                seen_ids.add(rid)
                seen_pages.add(pid)
                if rid in state[2]:
                    if state[2][rid] != result:
                        raise ValueError("Result ID conflict; preserve the old result")
                else:
                    novel.append(result)
            if not novel:
                return state[1]
            payload = {"results": novel}
        if kind == "START":
            claim = next(
                (b for b in state[1]["batches"] if b["batch_id"] == payload["batch_id"]), None
            )
            if claim and claim["session_id"] == payload["session_id"]:
                return state[1]
        body = {
            "sequence": state[1]["checkpoint_sequence"] + 1,
            "previous_hash": head,
            "recorded_at": now(),
            "type": kind,
            "payload": payload,
        }
        event = {**body, "event_hash": digest(body)}
        # Validate the entire transaction in memory before the immutable commit.
        items = {x["page_id"]: copy.deepcopy(x) for x in state[0]["items"]}
        claims = {b["batch_id"]: b["session_id"] for b in state[1]["batches"]}
        apply_event(
            items, claims, copy.deepcopy(state[2]), event, read(root / "result.schema.json")
        )
        atomic_json(root / "events" / f"{body['sequence']:08d}.json", event, exclusive=True)
        state = replay(root)
        project(root, state)
        return state[1]


def rebuild(root):
    with locked(root):
        state = replay(root)
        # A projection may lag a newly committed event after a crash, but it must
        # never acknowledge history missing from the retained chain. In particular,
        # deleting the last event must not look like a legitimate rollback to 0%.
        heads = {digest(read(root / "audit-config.json"))}
        heads.update(read(p)["event_hash"] for p in (root / "events").glob("*.json"))
        for name in ("quality-audit-queue.json", "progress.json"):
            path = root / name
            if path.exists() and read(path).get("checkpoint_head") not in heads:
                raise ValueError(
                    "Acknowledged history is missing/altered; restore it from Git before rebuild"
                )
        project(root, state)
        return state[1]

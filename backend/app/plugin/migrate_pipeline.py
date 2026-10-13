"""Migrate an SQLite backup copy only. Source and existing wiki/Draft rows remain intact."""

import argparse
import hashlib
import json
import os
import sqlite3
from pathlib import Path

from app.core.config import settings
from app.plugin import store


def _preserved(conn, tables):
    columns = {
        "drafts": "draft_id,owner,wikitext,content_hash",
        "product_records": "product_id,owner,record_json",
        "publications": "*",
    }
    return {
        name: hashlib.sha256(
            json.dumps(
                [tuple(row) for row in conn.execute(f"SELECT {fields} FROM {name} ORDER BY 1,2")],
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        for name, fields in columns.items()
        if name in tables
    }


def repair_approval_failures(conn, evidence_log: Path) -> list[str]:
    """Repair only pending rows backed by the exact failed call/hash; never create consent."""
    repaired = []
    with evidence_log.open(encoding="utf-8") as lines:
        for line in lines:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            failed = next(
                (
                    note
                    for note in entry.get("notes", [])
                    if note.get("event") == "publish_elicit_failed"
                    and note.get("error_type") == "NoBackChannelError"
                ),
                None,
            )
            call = entry.get("request", {}).get("body", {}).get("json", {})
            params = call.get("params", {})
            if (
                not failed
                or call.get("method") != "tools/call"
                or params.get("name") != "publish_wiki_draft"
            ):
                continue
            arguments = params.get("arguments", {})
            changed = conn.execute(
                "UPDATE drafts SET status='approval_unavailable' WHERE draft_id=? AND content_hash=? AND status='awaiting_approval' AND NOT EXISTS (SELECT 1 FROM publications p WHERE p.draft_id=drafts.draft_id)",
                (arguments.get("draft_id"), arguments.get("content_hash")),
            )
            if changed.rowcount:
                repaired.append(arguments["draft_id"])
    return repaired


def migrate_copy(source: Path, output: Path, evidence_log: Path | None = None) -> dict:
    source, output = source.resolve(), output.resolve()
    if source == output or not source.is_file():
        raise ValueError("source must be an existing DB; output must be a different new path")
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    with (
        sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as original,
        sqlite3.connect(output) as copied,
    ):
        original.backup(copied)
        tables = {r[0] for r in copied.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        preserved = _preserved(copied, tables)
        before = {
            name: copied.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            if name in tables
            else 0
            for name in ("product_records", "drafts")
        }
    previous = settings.PLUGIN_DB_PATH
    try:
        settings.PLUGIN_DB_PATH = str(output)
        with store.connect() as conn:
            repaired = repair_approval_failures(conn, evidence_log) if evidence_log else []
            after = {
                name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in before
            }
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            history = conn.execute("SELECT COUNT(*) FROM product_record_history").fetchone()[0]
            links = conn.execute("SELECT COUNT(*) FROM draft_products").fetchone()[0]
            after_preserved = _preserved(conn, tables)
        if before != after or integrity != "ok" or preserved != after_preserved:
            raise ValueError("migration validation failed; inspect the output copy")
        return {
            "source_unchanged": True,
            "output": str(output),
            "counts": after,
            "history_entries": history,
            "draft_links": links,
            "integrity": integrity,
            "ids_and_originals_preserved": True,
            "repaired_approval_failures": repaired,
            "apply": "operator_review_required",
        }
    finally:
        settings.PLUGIN_DB_PATH = previous


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--evidence-log", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            migrate_copy(args.source, args.output, args.evidence_log), ensure_ascii=False, indent=2
        )
    )


if __name__ == "__main__":
    main()

"""Offline GitHub audit workflow; never call Wiki, database or manufacturer APIs.

Run from backend: python -m app.cli.product_quality_audit validate
All mutations require the checkpoint_head read from validate/progress.json.
"""

import argparse
import json
import subprocess
from pathlib import Path

from jsonschema.exceptions import ValidationError

from app.audits import quality_workflow as workflow
from app.audits.quality_identity import build_inventory

REPO = Path(__file__).resolve().parents[3]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO / "docs/audits/product-quality")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser(
        "init", help="Initialize once, retaining existing matching inventory/docs"
    )
    init.add_argument("--batch-size", type=int, default=35)
    for name in ("validate", "status", "next", "rebuild"):
        commands.add_parser(name)
    batch = commands.add_parser("batch", help="Read one ready-to-use Web product packet")
    batch.add_argument("--batch", required=True)
    for name in ("start", "pause", "retry", "observe", "import-results"):
        command = commands.add_parser(name)
        command.add_argument("--expected-head", required=True)
        if name in {"start", "pause"}:
            command.add_argument("--batch", required=True)
            command.add_argument("--session", required=True)
        elif name == "retry":
            command.add_argument("--page-id", type=int, action="append", required=True)
        else:
            command.add_argument("--file", type=Path, required=True)
    args = parser.parse_args(argv)
    root = args.root
    try:
        if args.command == "init":
            if (root / "inventory.json").exists():
                previous = workflow.read(root / "inventory.json")
                commit, timestamp = previous["source_commit"], previous["generated_at"]
            else:
                commit = subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
                ).strip()
                timestamp = workflow.now()
            inventory = build_inventory(REPO, source_commit=commit, generated_at=timestamp)
            result = workflow.initialize(root, inventory, batch_size=args.batch_size)
        elif args.command == "rebuild":
            result = workflow.rebuild(root)
        elif args.command in {"validate", "status", "next", "batch"}:
            queue, progress, _ = workflow.status(root)
            if args.command == "batch":
                batch = next((b for b in progress["batches"] if b["batch_id"] == args.batch), None)
                if batch is None:
                    raise ValueError("Unknown batch")
                result = {
                    "mode": "CHAT_WEB_REVIEW_ONLY",
                    "checkpoint_head": progress["checkpoint_head"],
                    "batch": batch,
                    "products": [x for x in queue["items"] if x["batch_id"] == args.batch],
                    "review_targets": [
                        x["page_id"]
                        for x in queue["items"]
                        if x["batch_id"] == args.batch
                        and x["wiki_exists"]
                        and x["review_status"] in {"PENDING", "RECHECK_REQUIRED", "IN_PROGRESS"}
                    ],
                    "completed_page_ids": [
                        x["page_id"]
                        for x in queue["items"]
                        if x["batch_id"] == args.batch and x["review_status"] == "COMPLETED"
                    ],
                    "policy": "audit-policy.md",
                    "result_schema": "result.schema.json",
                    "authority": "No Wiki/Record/image write authorization. Re-read current Wiki revisions in Web before review.",
                }
            elif args.command == "next":
                result = {
                    "checkpoint_head": progress["checkpoint_head"],
                    "next_resume_batch": progress["next_resume_batch"],
                    "attention_required_page_ids": progress["attention_required_page_ids"],
                }
            else:
                result = progress
        else:
            if args.command in {"start", "pause"}:
                kind, payload = (
                    args.command.upper(),
                    {"batch_id": args.batch, "session_id": args.session},
                )
            elif args.command == "retry":
                kind, payload = "RETRY", {"page_ids": args.page_id}
            else:
                raw = workflow.read(args.file)
                kind = "OBSERVE" if args.command == "observe" else "IMPORT"
                key = "observations" if kind == "OBSERVE" else "results"
                if not isinstance(raw, dict) or set(raw) != {key} or not isinstance(raw[key], list):
                    raise ValueError(f"Input must be an object containing only the {key} array")
                payload = raw
            result = workflow.mutate(root, kind, payload, expected_head=args.expected_head)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError, ValidationError) as exc:
        parser.exit(2, f"Audit error: {str(exc)[:600]}\n")


if __name__ == "__main__":
    main()

"""Read-only photo planning and checked application for existing articles.

Dry-run does not initialize the database, register candidates, upload, or edit the wiki.
Apply re-checks the live page, bytes, rights and product match. A manifest is not evidence.
"""

import argparse
import json
from pathlib import Path

from app.integrations.mediawiki.errors import MediaWikiNotConfigured
from app.plugin.photo_acquisition import canonical_manifest, plan_revisions


def _normalized_spec(wikitext):
    import json

    import mwparserfromhell

    code = mwparserfromhell.parse(wikitext or "")
    for template in code.filter_templates(recursive=False):
        if not template.has("정규화 사양"):
            continue
        raw = str(template.get("정규화 사양").value)
        raw = raw.replace("<nowiki>", "").replace("</nowiki>", "").strip()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}
    return {}


def _product_id(spec):
    if spec.get("product_id"):
        return str(spec["product_id"])
    identity = spec.get("identity") if isinstance(spec.get("identity"), dict) else {}
    category, manufacturer, model = (
        identity.get("category"),
        identity.get("manufacturer"),
        identity.get("model"),
    )
    if category and manufacturer and model:
        return f"{category}:{manufacturer}:{model}"
    return None


def _range(value):
    start, separator, end = value.partition(":")
    if not separator:
        raise argparse.ArgumentTypeError("revision range must be START:END")
    return int(start), int(end)


def _live_reader():
    from app.integrations.mediawiki.api import WikiApi
    from app.integrations.mediawiki.revisions import get_page_snapshot
    from app.plugin.drafts import content_hash
    from app.plugin.photo_acquisition import photo_value

    api = WikiApi(timeout=20)

    def read_revision(revision_id):
        payload = api.get(
            action="query",
            revids=revision_id,
            prop="revisions|info",
            rvprop="ids|content",
            rvslots="main",
        )
        page = (payload.get("query", {}).get("pages") or [None])[0]
        if not page or page.get("missing") or page.get("pageid") is None:
            return {
                "ambiguous": True,
                "hold_reason": "ambiguous_target",
                "base_revision_id": revision_id,
            }
        revision = (page.get("revisions") or [{}])[0]
        slot = (revision.get("slots") or {}).get("main") or {}
        return {
            "page_id": page.get("pageid"),
            "page_title": page.get("title"),
            "wikitext": slot.get("content") or revision.get("content") or "",
        }

    def read_latest(page_id, title):
        from app.integrations.mediawiki.fileinfo import verify_wiki_file

        snapshot = get_page_snapshot(title)
        spec = _normalized_spec(snapshot.wikitext)
        identity = spec.get("identity") if isinstance(spec.get("identity"), dict) else {}
        photo = photo_value(snapshot.wikitext)
        observed = {}
        if photo:
            checked = verify_wiki_file(photo)
            observed = {
                "filename": checked.get("filename") or photo,
                "caption": "",
                "page_text": "",
                "links": [],
            }
            if checked.get("status") == "verified" and checked.get("url"):
                observed["url"] = checked["url"]
        return {
            "page_id": page_id or snapshot.page_id,
            "page_title": snapshot.page_title,
            "revision_id": snapshot.revision_id,
            "wikitext": snapshot.wikitext,
            "body_hash": content_hash(snapshot.wikitext),
            "product_id": _product_id(spec),
            "product": identity,
            "photo": photo,
            "observed": observed,
            "account_id": None,
            "wiki_id": None,
        }

    return read_revision, read_latest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision-range", type=_range)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--account-id", default="")
    parser.add_argument("--wiki-id", default="")
    args = parser.parse_args(argv)
    if args.dry_run and args.apply:
        raise SystemExit("dry-run and apply are separate commands")
    if args.dry_run:
        if not args.revision_range or not args.output or not args.manifest:
            raise SystemExit("dry-run requires --revision-range, --output and --manifest")
        start, end = args.revision_range
        try:
            read_revision, read_latest = _live_reader()
            manifest = plan_revisions(
                start, end, read_revision=read_revision, read_latest=read_latest
            )
        except MediaWikiNotConfigured:
            report = {
                "applied": False,
                "hold_reason": "connection_or_permission_missing",
                "command": "python -m app.cli.photo_backfill --revision-range "
                f"{start}:{end} --dry-run --output {args.output} --manifest {args.manifest}",
                "requirements": [
                    "MW_SITE_URL for anonymous read access, or an already connected wiki session",
                    "no database migration, upload, or wiki edit is performed by dry-run",
                ],
            }
            args.output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(json.dumps({"wrote": str(args.output), "hold_reason": report["hold_reason"]}))
            raise SystemExit(2) from None
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(manifest, ensure_ascii=False, indent=2)
        args.output.write_text(text, encoding="utf-8")
        args.manifest.write_text(text, encoding="utf-8")
        print(
            json.dumps(
                {"items": len(manifest["items"]), "manifest_hash": manifest["manifest_hash"]}
            )
        )
        return
    if not args.apply:
        raise SystemExit("specify --dry-run or --apply")
    if not args.manifest:
        raise SystemExit("--apply requires --manifest")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if canonical_manifest(manifest)["manifest_hash"] != manifest.get("manifest_hash"):
        raise SystemExit("manifest_hash_mismatch")
    report = {
        "applied": False,
        "hold_reason": "connection_or_permission_missing",
        "command": f"python -m app.cli.photo_backfill --manifest {args.manifest} --apply",
        "requirements": [
            "an existing connected account with edit and upload rights",
            "the migrated plugin database from the deployed server",
            "re-check of revision, bytes, rights and product match at apply time",
        ],
    }
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    raise SystemExit(2)


if __name__ == "__main__":
    main()

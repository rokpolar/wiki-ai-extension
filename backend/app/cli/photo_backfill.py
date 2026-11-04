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


def _product_id(spec, *, owner="", title=""):
    """Prefer an explicit id, then one saved publication, then the shared identity id."""
    if spec.get("product_id"):
        return str(spec["product_id"])
    identity = spec.get("identity") if isinstance(spec.get("identity"), dict) else {}
    from app.products.normalize import canonical_product_id

    generated = canonical_product_id(
        str(identity.get("category") or ""),
        str(identity.get("manufacturer") or ""),
        str(identity.get("model") or ""),
    )
    if owner and title:
        from app.plugin import store

        found = store.product_ids_for_title(title, owner)
        if len(found) > 1 or (found and generated and found[0] != generated):
            return None
        if len(found) == 1:
            return found[0]
    return generated


def _stored_candidates(product_id, owner="", account_id="", wiki_id=""):
    """Read this owner's candidates. Rows cannot prove a wiki, so they stay unscoped."""
    import sqlite3

    from app.core.config import settings

    path = settings.PLUGIN_DB_PATH
    if (
        not product_id
        or not owner
        or not account_id
        or not wiki_id
        or not path
        or path == ":memory:"
        or not Path(path).exists()
    ):
        return []
    connection = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        names = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "image_candidates" not in names:
            return []
        columns = {row[1] for row in connection.execute("PRAGMA table_info(image_candidates)")}
        wanted = [
            name
            for name in (
                "candidate_id",
                "product_id",
                "image_url",
                "sha256",
                "rights_status",
                "match_status",
                "source_page_url",
                "wiki_filename",
            )
            if name in columns
        ]
        if "owner" not in columns:
            return []
        if "account_id" in columns:
            wanted.append("account_id")
        if "wiki_id" in columns:
            wanted.append("wiki_id")
        rows = connection.execute(
            f"SELECT {', '.join(wanted)} FROM image_candidates WHERE product_id=? AND owner=?",
            (product_id, owner),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        connection.close()
    scoped = []
    for row in rows:
        data = dict(row)
        owned = bool(
            data.get("account_id")
            and data.get("wiki_id")
            and data.get("account_id") == account_id
            and data.get("wiki_id") == wiki_id
        )
        data["wiki_scoped"] = owned
        data["migration_review"] = not owned
        scoped.append(data)
    return scoped


def _range(value):
    start, separator, end = value.partition(":")
    if not separator:
        raise argparse.ArgumentTypeError("revision range must be START:END")
    return int(start), int(end)


def _execution_context(claimed_account="", claimed_wiki=""):
    """Identity comes from the wiki login, never from an unverified command argument."""
    session = _wiki_session()
    if session is None:
        if claimed_account or claimed_wiki:
            raise SystemExit("account_context_mismatch")
        return None
    username, cookies = session
    from app.core.errors import ApiError
    from app.plugin.principal import resolve

    try:
        principal = resolve(username, cookies)
    except ApiError:
        raise SystemExit("account_context_mismatch") from None
    if claimed_account and claimed_account != principal.account_id:
        raise SystemExit("account_context_mismatch")
    if claimed_wiki and claimed_wiki != principal.wiki_id:
        raise SystemExit("wiki_context_mismatch")
    return {
        "username": principal.username,
        "owner": principal.username,
        "account_id": principal.account_id,
        "wiki_id": principal.wiki_id,
        "user_id": principal.user_id,
        "cookies": cookies,
    }


def _readonly_product_ids(title, owner):
    import sqlite3

    from app.core.config import settings

    path = settings.PLUGIN_DB_PATH
    if not path or path == ":memory:" or not Path(path).exists():
        return []
    title = title.replace("_", " ").strip()
    connection = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        names = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        found = []
        if "product_records" in names:
            found.extend(
                row["product_id"]
                for row in connection.execute(
                    "SELECT product_id FROM product_records WHERE replace(wiki_title,'_',' ')=? COLLATE NOCASE AND owner=?",
                    (title, owner),
                )
            )
        if "draft_products" in names and "drafts" in names:
            found.extend(
                row["product_id"]
                for row in connection.execute(
                    "SELECT p.product_id FROM draft_products p JOIN drafts d ON p.draft_id=d.draft_id "
                    "WHERE replace(d.page_title,'_',' ')=? COLLATE NOCASE AND p.owner=?",
                    (title, owner),
                )
            )
    except sqlite3.Error:
        return []
    finally:
        connection.close()
    return list(dict.fromkeys(found))


def _product_id_for_page(spec, *, owner="", title=""):
    generated = _product_id(spec)
    if not owner or not title:
        return generated
    found = _readonly_product_ids(title, owner)
    if len(found) > 1 or (found and generated and found[0] != generated):
        return None
    if len(found) == 1:
        return found[0]
    return generated


def _live_reader(context=None):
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
        sources = spec.get("sources") if isinstance(spec.get("sources"), list) else []
        official = next(
            (item.get("url") for item in sources if isinstance(item, dict) and item.get("url")),
            "",
        )
        photo = photo_value(snapshot.wikitext)
        owner = context["owner"] if context else ""
        product_id = _product_id_for_page(spec, owner=owner, title=snapshot.page_title)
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
            "product_id": product_id,
            "product": identity,
            "photo": photo,
            "official_source_url": official,
            "stored_candidates": _stored_candidates(
                product_id,
                owner=owner,
                account_id=context["account_id"] if context else "",
                wiki_id=context["wiki_id"] if context else "",
            )
            if context
            else [],
            "observed": observed,
            "owner": owner,
            "account_id": context["account_id"] if context else None,
            "wiki_id": context["wiki_id"] if context else None,
        }

    return read_revision, read_latest


def _refuse_apply(args, reason):
    report = {
        "applied": False,
        "hold_reason": reason,
        "command": f"python -m app.cli.photo_backfill --manifest {args.manifest} --apply",
        "requirements": [
            "MW_NATIVE_USERNAME and MW_NATIVE_PASSWORD for the existing wiki login",
            "that account's edit and upload rights",
            "re-check of revision, bytes, rights and product match at apply time",
        ],
    }
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    raise SystemExit(2)


def _wiki_session():
    import os

    from app.services.auth import wiki_clientlogin

    username = os.environ.get("MW_NATIVE_USERNAME") or os.environ.get("MW_BOT_USERNAME")
    password = os.environ.get("MW_NATIVE_PASSWORD") or os.environ.get("MW_BOT_PASSWORD")
    if not username or not password:
        return None
    login = wiki_clientlogin(username, password)
    return username, login.cookies


def _rights(cookies):
    from app.integrations.mediawiki.api import WikiApi

    info = WikiApi(cookies=cookies).userinfo("rights")
    return set(info.get("rights") or [])


def _apply_reader(context):
    from app.integrations.mediawiki.revisions import get_page_snapshot
    from app.plugin.drafts import content_hash
    from app.plugin.photo_acquisition import photo_value

    def read_latest(page_id, title):
        snapshot = get_page_snapshot(title, wiki_cookies=context["cookies"])
        spec = _normalized_spec(snapshot.wikitext)
        identity = spec.get("identity") if isinstance(spec.get("identity"), dict) else {}
        sources = spec.get("sources") if isinstance(spec.get("sources"), list) else []
        official = next(
            (item.get("url") for item in sources if isinstance(item, dict) and item.get("url")),
            "",
        )
        product_id = _product_id_for_page(spec, owner=context["owner"], title=snapshot.page_title)
        return {
            "page_id": snapshot.page_id or page_id,
            "page_title": snapshot.page_title,
            "revision_id": snapshot.revision_id,
            "wikitext": snapshot.wikitext,
            "body_hash": content_hash(snapshot.wikitext),
            "product_id": product_id,
            "product": identity,
            "photo": photo_value(snapshot.wikitext),
            "official_source_url": official,
            "owner": context["owner"],
            "account_id": context["account_id"],
            "wiki_id": context["wiki_id"],
            "stored_candidates": _stored_candidates(
                product_id,
                owner=context["owner"],
                account_id=context["account_id"],
                wiki_id=context["wiki_id"],
            ),
            "observed": {},
        }

    return read_latest


def _apply_writer(cookies, username):
    from app.integrations.mediawiki.revisions import update_page

    def write(title, text, revision):
        saved = update_page(
            title,
            text,
            base_revision_id=revision,
            summary="대표 이미지 반영",
            wiki_cookies=cookies,
            wiki_username=username,
        )
        return {
            "revision_id": saved.revision_id,
            "wikitext": saved.wikitext,
            "page_title": saved.page_title,
        }

    return write


def _apply_file_lookup(cookies):
    from app.plugin.photo_acquisition import default_file_lookup

    def lookup(filename):
        return default_file_lookup(filename)

    return lookup


def _apply_renderer(cookies):
    from app.integrations.mediawiki.api import WikiApi

    def render(text):
        parsed = WikiApi(cookies=cookies).post(
            action="parse", text=text, contentmodel="wikitext", prop="text"
        )
        return (parsed.get("parse") or {}).get("text") or ""

    return render


def _apply_uploader(username, cookies):
    from types import SimpleNamespace

    from app.plugin.photo_acquisition import default_uploader

    session = SimpleNamespace(username=username, wiki_cookies=cookies)

    def upload(selected):
        return default_uploader(session, selected.get("page_title") or "File")(selected)

    def recover(intent):
        return default_uploader(session, intent.get("page_title") or "File").recover(intent)

    def authorize(selected):
        return default_uploader(session, selected.get("page_title") or "File").authorize(selected)

    def provenance(intent, name):
        return default_uploader(session, intent.get("page_title") or "File").provenance(
            intent, name
        )

    upload.recover = recover
    upload.authorize = authorize
    upload.provenance = provenance
    return upload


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
            context = _execution_context(args.account_id, args.wiki_id)
            read_revision, read_latest = _live_reader(context)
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
    try:
        context = _execution_context(args.account_id, args.wiki_id)
    except SystemExit as exc:
        if str(exc) in {"account_context_mismatch", "wiki_context_mismatch"}:
            _refuse_apply(args, str(exc))
        raise
    if context is None:
        _refuse_apply(args, "connection_or_permission_missing")
    try:
        rights = _rights(context["cookies"])
    except MediaWikiNotConfigured:
        _refuse_apply(args, "connection_or_permission_missing")
    if not {"edit", "upload"} <= rights:
        _refuse_apply(args, "edit_or_upload_permission_missing")
    from app.plugin.photo_acquisition import apply_manifest

    report = apply_manifest(
        manifest,
        reader=_apply_reader(context),
        writer=_apply_writer(context["cookies"], context["username"]),
        file_lookup=_apply_file_lookup(context["cookies"]),
        renderer=_apply_renderer(context["cookies"]),
        uploader=_apply_uploader(context["username"], context["cookies"]),
        resume=args.resume,
        execution={
            "owner": context["owner"],
            "username": context["username"],
            "account_id": context["account_id"],
            "wiki_id": context["wiki_id"],
        },
    )
    report["applied"] = any(
        item.get("applied") or item.get("already") for item in report["results"]
    )
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()

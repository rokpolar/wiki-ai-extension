"""Build frozen product fixtures without the retired product MCP flow."""

import app.mcp_server.tools.wiki_read as _deps_mcp_server_tools_wiki_read
from app.documents import pipeline as document_pipeline
from app.integrations.mediawiki.revisions import PageSnapshot
from app.products.linking import current_infobox
from app.products.record import infobox_hash, normalize_record
from tests.drafts.test_policy_drafts import _draft_env, _Wiki
from tests.storage_fixtures import seed_record

BODY = "== 개요 ==\n소형 케이스이다.\n== 상세 ==\n공식 부피는 11.5 L이다.<ref>https://maker.example/sg13</ref>\n== 각주 ==\n<references />"


def configure(monkeypatch, *, exists=False):
    wiki = _Wiki(
        PageSnapshot(
            "SilverStone SG13",
            exists,
            5 if exists else None,
            "t",
            "{{Case|이름=SilverStone SG13}}\n" + BODY if exists else "",
            "u",
        )
    )
    _draft_env(monkeypatch, wiki)
    monkeypatch.setattr(document_pipeline, "get_page_snapshot", wiki.snapshot)
    monkeypatch.setattr(
        document_pipeline, "preview", lambda *a: dict(rendered_html="preview", diff_html="diff")
    )
    return wiki


def frozen_record(record, *, wiki_title=""):
    """Seed a valid historical Record; this is not a replacement public write API."""
    normalized = normalize_record(record)
    assert normalized["ok"], normalized
    title = wiki_title or None
    snapshot = _deps_mcp_server_tools_wiki_read.get_page_snapshot(title) if title else None
    saved = seed_record(
        "alice",
        normalized["normalized_record"],
        wiki_title=title,
        wiki_revision_id=snapshot.revision_id if snapshot and snapshot.exists else None,
        infobox_hash=infobox_hash(current_infobox(snapshot.wikitext, normalized["template"]))
        if snapshot and snapshot.exists
        else None,
    )
    return {**normalized, **saved}

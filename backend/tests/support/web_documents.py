"""Shared web documents test support."""

import asyncio
import json

import mwparserfromhell

import app.storage.db as db
from app.documents import candidates, pipeline
from app.integrations.mediawiki import revisions
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server import context as tools
from app.products.projection import PARAMETER
from app.publication import engine as publication_engine
from tests.support.draft_publication import PRINCIPAL
from tests.support.fake_wiki import make_support_web_documents_wiki
from tests.support.tool_dependencies import patch_tool_dependency

CPU = dict(category="cpu", manufacturer="Intel", model="Core i5-12400")


CPU_TEXT = "{{CPU|이름=Intel Core i5-12400|제조사=Intel|코어/스레드=6 코어 / 12 스레드|소켓 규격=LGA1700}}\n== 개요 ==\n사용자가 제공한 CPU 설명이다.\n== 각주 ==\n<references />"


BODY = "== 안내 ==\n사용자가 정한 절차를 따른다."


USER_DATA = [
    dict(
        source_id="u1",
        kind="user_provided",
        evidence="사용자가 제공한 모델, 사양과 설명",
        targets=["document"],
    )
]


Wiki = make_support_web_documents_wiki(PRINCIPAL, PageSnapshot, WikiApiError)


def setup_document_wiki(monkeypatch):
    wiki = Wiki()
    monkeypatch.setattr(pipeline, "get_page_snapshot", wiki.snapshot)
    monkeypatch.setattr(
        pipeline, "preview", lambda *a: dict(rendered_html="preview", diff_html="diff")
    )
    monkeypatch.setattr(
        candidates, "get_template_data", lambda *a: {"params": {"사진": {"type": "wiki-file-name"}}}
    )
    monkeypatch.setattr(publication_engine, "create_page", wiki.create)
    monkeypatch.setattr(publication_engine, "update_page", wiki.update)
    monkeypatch.setattr(revisions, "WikiApi", lambda **kw: wiki)
    patch_tool_dependency(
        monkeypatch, "_session", lambda *a: tools.WikiSession(username="alice", wiki_cookies={})
    )
    patch_tool_dependency(
        monkeypatch, "_write_session", lambda: tools.WikiSession(username="alice", wiki_cookies={})
    )
    patch_tool_dependency(monkeypatch, "_draft_principal", lambda *a: PRINCIPAL)
    return wiki


def prepare(wiki, *, title="Intel Core i5-12400", product=CPU, mode="publish", run="web"):
    return pipeline.prepare(PRINCIPAL, {}, title, run, mode, product=product)


def validate(p, text=CPU_TEXT, sources=None, **kwargs):
    return pipeline.validate(
        PRINCIPAL,
        {},
        "",
        text,
        preparation_id=p["preparation_id"],
        sources=USER_DATA if sources is None else sources,
        **kwargs,
    )


def submit(p, v, text=CPU_TEXT, key="s1", sources=None, **kwargs):
    return asyncio.run(
        pipeline.submit(
            PRINCIPAL,
            {},
            p["preparation_id"],
            p["publication_intent"],
            key,
            text,
            v["candidate_hash"],
            sources=USER_DATA if sources is None else sources,
            **kwargs,
        )
    )


def counts():
    with db.connect() as conn:
        return {
            t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in (
                "drafts",
                "product_records",
                "document_submissions",
                "publication_targets",
            )
        }


def _projection(wikitext):
    import re

    match = re.search(r"<nowiki>(\{.*?\})</nowiki>", wikitext)
    return json.loads(match.group(1))


def rendered(wiki, monkeypatch, preview):
    monkeypatch.setattr(pipeline, "preview", lambda *a: preview)
    wiki.pages[CPU_TITLE] = PageSnapshot(CPU_TITLE, True, 5, "t", CPU_TEXT, "u", 42, 0)
    return pipeline.validate(
        PRINCIPAL,
        {},
        CPU_TITLE,
        CPU_TEXT + "\n추가 문장이다.",
        base_revision_id=5,
        product=CPU,
        sources=USER_DATA,
    )


CPU_TITLE = "Intel Core i5-12400"


IDENTITY_TITLE = "Intel Core i5-12400"
LEGACY_PRODUCT_ID = "cpu:intel:core-i5-12400"


def existing_product_page(wiki, *, product_id=LEGACY_PRODUCT_ID, identity=None, valid=True):
    candidate = candidates.validate(
        IDENTITY_TITLE, CPU_TEXT, wiki.snapshot(IDENTITY_TITLE), product=CPU, sources=USER_DATA
    )
    assert candidate["ready"]
    data = _projection(candidate["wikitext"])
    data["identity"].update(identity or {})
    if product_id is not None:
        data["identity"]["product_id"] = product_id
    if not valid:
        data["display_hash"] = "invalid"
    code = mwparserfromhell.parse(candidate["wikitext"])
    code.filter_templates(recursive=False)[0].add(
        PARAMETER, "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"
    )
    text = str(code)
    wiki.pages[IDENTITY_TITLE] = PageSnapshot(
        IDENTITY_TITLE, True, 811, "t", text, "https://wiki.test/page", 42, 0
    )
    return text

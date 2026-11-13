"""Small real-transport Web check. Only the isolated native-validation wiki is allowed."""

import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def main():
    # Refuse production before importing clients or authenticating.
    public = urlsplit(os.environ.get("MW_PUBLIC_URL", ""))
    site = urlsplit(os.environ.get("MW_SITE_URL", ""))
    assert (
        public.scheme == "http"
        and public.hostname == "127.0.0.1"
        and public.port == 49330
    )
    assert site.scheme == "http" and site.hostname in {"wiki", "127.0.0.1"}
    assert os.environ.get("PLUGIN_DB_PATH", "").startswith("/tmp/web-review-")

    import app.storage.db as store
    from app.documents import pipeline
    from app.integrations.mediawiki.api import WikiApi
    from app.integrations.mediawiki.identity import from_userinfo
    from app.integrations.mediawiki.revisions import get_page_snapshot
    from app.publication import engine as publication_engine
    from app.services.auth import wiki_clientlogin

    login = wiki_clientlogin("NativeAdmin", "NativeFixturePassword123")
    cookies = login.cookies
    principal = from_userinfo(
        login.username, WikiApi(cookies=cookies).userinfo("groups")
    )
    suffix = uuid.uuid4().hex[:12]
    evidence = [
        dict(
            source_id="u1",
            kind="user_provided",
            evidence="격리 시험용 본문과 제품 사양",
            targets=["document"],
        )
    ]
    body = "== 안내 ==\n격리 검증용 절차를 설명한다."
    results = []

    def prepare(title, product=None):
        return pipeline.prepare(
            principal,
            cookies,
            title,
            "web-review-" + suffix,
            "publish",
            product=product,
        )

    def validate(prepared, text, **kwargs):
        return pipeline.validate(
            principal,
            cookies,
            "",
            text,
            preparation_id=prepared["preparation_id"],
            sources=evidence,
            **kwargs,
        )

    def submit(prepared, checked, text, key, **kwargs):
        return asyncio.run(
            pipeline.submit(
                principal,
                cookies,
                prepared["preparation_id"],
                "publish",
                key,
                text,
                checked["candidate_hash"],
                sources=evidence,
                **kwargs,
            )
        )

    p = prepare("Web 검증 안내 " + suffix)
    checked = validate(p, body)
    assert checked["ready"] and checked["preview"]["rendered_html"]
    result = submit(p, checked, body, "general")
    assert (
        result["published"] and result["namespace"] == 0 and result["revision_id"] > 0
    )
    assert (
        pipeline.read_submission(principal, p["preparation_id"], "general")["receipt"]
        == result["receipt"]
    )
    assert submit(p, checked, body, "general")["revision_id"] == result["revision_id"]
    results.append({k: result[k] for k in ("page_title", "revision_id", "url")})

    identity = dict(category="case", manufacturer="ReviewFixture", model=suffix)
    title = identity["manufacturer"] + " " + identity["model"]
    text = (
        "{{Case|이름="
        + title
        + "|제조사=ReviewFixture|사이즈=100 × 200 × 300 mm (W×D×H)|메인보드 호환=Mini-ITX}}\n"
        + body
    )
    p = prepare(title, identity)
    checked = validate(p, text)
    assert checked["ready"], checked
    # Lose the real response after MediaWiki accepted this one write.
    create = publication_engine.create_page
    calls = []

    def lose_response(*args, **kwargs):
        calls.append(args[0])
        create(*args, **kwargs)
        raise TimeoutError("isolated fixture response loss")

    publication_engine.create_page = lose_response
    try:
        result = submit(p, checked, text, "lost-response")
    finally:
        publication_engine.create_page = create
    assert result["published"] and result["already"] and len(calls) == 1
    assert (
        get_page_snapshot(title, wiki_cookies=cookies).revision_id
        == result["revision_id"]
    )
    results.append({k: result[k] for k in ("page_title", "revision_id", "url")})

    p = prepare("Web 질문 검증 " + suffix)
    conflicts = [
        dict(
            field="section:안내",
            source_ids=["u1"],
            details="두 구성의 적용 조건이 다름",
            severity="core",
        )
    ]
    checked = validate(p, body, conflicts=conflicts)
    assert checked["outcome"] == "needs_user_input"
    assert (
        submit(p, checked, body, "question", conflicts=conflicts)["outcome"]
        == "needs_user_input"
    )
    assert not get_page_snapshot(p["page_title"], wiki_cookies=cookies).exists
    revised = body + "\n구성을 구분하여 절차를 적용한다."
    result = submit(p, validate(p, revised), revised, "answered")
    assert result["published"]
    results.append({k: result[k] for k in ("page_title", "revision_id", "url")})

    with store.connect() as conn:
        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "drafts",
                "product_records",
                "work_items",
                "document_publications",
                "publication_targets",
            )
        }
    assert counts == dict(
        drafts=0,
        product_records=0,
        work_items=0,
        document_publications=3,
        publication_targets=0,
    )
    print(
        json.dumps(
            dict(
                passed=True, isolated_wiki=public.netloc, results=results, counts=counts
            ),
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()

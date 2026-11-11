"""The web reviewer renders privately and versions edits without publishing/consent reuse."""

import pytest

import app.drafts.store as draft_store
import app.storage.db as db
import app.storage.draft_rows as draft_rows
from app.api import mcp_drafts
from app.core.config import settings
from app.core.hashing import content_hash
from app.drafts import management as draft_management
from app.drafts import review as draft_review
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.publication import approvals as publication_store
from app.publication import attempts as publication_attempts
from app.services.auth import COOKIE_NAME
from tests.drafts.test_draft_publication import PRINCIPAL, approved, prepared
from tests.storage_fixtures import seed_record


@pytest.fixture
def review(monkeypatch, user_client):
    wiki, draft = prepared(monkeypatch)
    monkeypatch.setattr(mcp_drafts.principal, "resolve", lambda *args: PRINCIPAL)
    user_client.cookies.set(COOKIE_NAME, "test-session")
    token = user_client.get("/api/mcp-drafts/csrf").json()["csrf_token"]
    return user_client, wiki, draft, {"Origin": "https://wiki.test", "X-CSRF-Token": token}


def edit_body(draft, text=None):
    return {
        "expected_content_hash": draft["content_hash"],
        "wikitext": text if text is not None else draft["wikitext"] + "\n추가한 검토 문장이다.",
        "idempotency_key": "browser-review-save",
    }


def test_render_uses_authenticated_parse_post_and_wiki_styles(monkeypatch):
    _, draft = prepared(monkeypatch)
    calls = []

    class Api:
        def __init__(self, *, cookies):
            assert cookies == {"wiki": "session"}

        def post(self, **params):
            calls.append(params)
            return {
                "parse": {
                    "text": '<div class="mw-parser-output"><img src="/images/part.png" srcset="/images/part.png 1x, /images/part2.png 2x"><a href="#cite_note-1">[1]</a><a href="/w/index.php?title=Case">Case</a><script>alert(1)</script><img src="javascript:bad" onerror="bad()"><iframe src="/private"></iframe></div>',
                    "headhtml": '<!doctype html><html><head><link rel="stylesheet" href="/w/load.php?modules=site.styles"><link rel="stylesheet" href="https://evil.test/style.css"><script>private_config()</script></head><body class="skin-vector skin-vector-2022">',
                    "categorieshtml": '<div id="catlinks">케이스</div>',
                }
            }

    monkeypatch.setattr(draft_review, "WikiApi", Api)
    result = draft_review.render(draft, {"wiki": "session"}, "수정할 초안")
    assert calls[0]["action"] == "parse"
    assert calls[0]["text"] == "수정할 초안"
    assert calls[0]["title"] == draft["page_title"]
    assert calls[0]["preview"] is True
    html = result["document"]
    assert "https://wiki.test/w/load.php?modules=site.styles" in html
    assert "https://wiki.test/images/part.png" in html
    assert "https://wiki.test/images/part2.png 2x" in html
    assert 'href="about:srcdoc#cite_note-1"' in html
    assert 'href="https://wiki.test/w/index.php?title=Case"' in html
    assert 'id="catlinks"' in html
    assert "Content-Security-Policy" in html
    for unsafe in ("<script", "private_config", "evil.test", "onerror", "javascript:", "<iframe"):
        assert unsafe not in html


def test_render_read_and_unsaved_preview_never_save_or_publish(review, monkeypatch):
    client, wiki, draft, headers = review
    seen = []

    def render(row, cookies, text=None):
        seen.append((row["draft_id"], text))
        return {"document": "<!doctype html><p>위키 미리보기</p>", "content_hash": "hash"}

    monkeypatch.setattr(draft_review, "render", render)
    url = f"/api/mcp-drafts/{draft['draft_id']}/render"
    result = client.get(url)
    assert result.status_code == 200
    assert result.headers["cache-control"] == "private, no-store"
    body = edit_body(draft)
    body.pop("idempotency_key")
    assert client.post(url, json=body).status_code == 403
    preview = client.post(url, json=body, headers=headers)
    assert preview.status_code == 200
    assert "추가" in preview.json()["diff"]
    assert seen == [(draft["draft_id"], None), (draft["draft_id"], body["wikitext"])]
    assert draft_rows.get_draft(draft["draft_id"], "alice")["wikitext"] == draft["wikitext"]
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 1
    assert wiki.saved == []


def test_web_edit_preserves_original_and_requires_fresh_approval(review):
    client, wiki, draft, headers = review
    approved(draft)
    url = f"/api/mcp-drafts/{draft['draft_id']}/edit"
    body = edit_body(draft)
    result = client.post(url, json=body, headers=headers)
    assert result.status_code == 200, result.text
    child = draft_rows.get_draft(result.json()["draft_id"], "alice")
    assert child["draft_id"] != draft["draft_id"]
    assert child["wikitext"] == body["wikitext"]
    assert child["content_hash"] != draft["content_hash"]
    assert draft_rows.get_draft(draft["draft_id"], "alice")["wikitext"] == draft["wikitext"]
    assert publication_store.approval_status(child, PRINCIPAL)["status"] != "approved"
    assert client.post(url, json=body, headers=headers).json()["draft_id"] == child["draft_id"]
    assert (
        draft_management.detail(PRINCIPAL, child["draft_id"], {})["versions"][0]["parent_draft_id"]
        == draft["draft_id"]
    )
    assert wiki.saved == []


def test_review_writes_require_workspace_origin_when_wiki_uses_another_host(review, monkeypatch):
    client, _, draft, headers = review
    monkeypatch.setattr(settings, "WEB_PUBLIC_URL", "https://workspace.test")
    url = f"/api/mcp-drafts/{draft['draft_id']}/edit"
    body = edit_body(draft)
    for origin in ("https://wiki.test", "https://workspace.test.attacker.invalid"):
        response = client.post(url, json=body, headers={**headers, "Origin": origin})
        assert response.status_code == 403
    response = client.post(url, json=body, headers={**headers, "Origin": "https://workspace.test"})
    assert response.status_code == 200, response.text
    assert (
        draft_rows.get_draft(response.json()["draft_id"], "alice")["wikitext"] == body["wikitext"]
    )


def test_browser_can_version_a_template_less_document_draft(review, monkeypatch):
    client, _, base, headers = review
    text = "== 안내 ==\n사용자가 제공한 일반 문서의 초안이다."
    draft = draft_store.save_draft(
        {
            "owner": base["owner"],
            "page_title": base["page_title"],
            "mode": "new",
            "template_name": None,
            "wikitext": text,
            "content_hash": content_hash(text),
            "base_revision_id": None,
            "policy_version": base["policy_version"],
            "schema_version": base["schema_version"],
            "validation": {"ok": True, "errors": [], "warnings": [], "review_items": []},
            "refs": {},
        }
    )
    monkeypatch.setattr(
        "app.drafts.saving.get_template_data",
        lambda *_: pytest.fail("A template-less document must not fetch TemplateData"),
    )
    body = edit_body(draft, text + "\n검토한 내용을 추가했다.")
    response = client.post(f"/api/mcp-drafts/{draft['draft_id']}/edit", json=body, headers=headers)
    assert response.status_code == 200, response.text
    child = draft_rows.get_draft(response.json()["draft_id"], base["owner"])
    assert child["template_name"] is None and child["wikitext"] == body["wikitext"]
    assert draft_rows.get_draft(draft["draft_id"], base["owner"])["wikitext"] == text


@pytest.mark.parametrize("path", ["edit", "render"])
def test_web_review_enforces_ownership_hash_csrf_and_payload(review, monkeypatch, path):
    client, _, draft, headers = review
    body = edit_body(draft)
    if path == "render":
        body.pop("idempotency_key")
    url = f"/api/mcp-drafts/{draft['draft_id']}/{path}"
    assert client.post(url, json=body).status_code == 403
    assert (
        client.post(url, json=body, headers={**headers, "Origin": "https://evil.test"}).status_code
        == 403
    )
    assert (
        client.post(
            url, json={**body, "expected_content_hash": "0" * 64}, headers=headers
        ).status_code
        == 409
    )
    assert client.post(url, json={**body, "approved": True}, headers=headers).status_code == 422
    monkeypatch.setattr(
        mcp_drafts.principal,
        "resolve",
        lambda *args: type(PRINCIPAL)("bob", "test-wiki", 2, "other"),
    )
    assert client.post(url, json=body, headers=headers).status_code == 404
    assert client.get(f"/api/mcp-drafts/{draft['draft_id']}/render").status_code == 404


def test_web_edit_cannot_rebase_changed_wiki_or_edit_published_draft(review):
    client, wiki, draft, headers = review
    url = f"/api/mcp-drafts/{draft['draft_id']}/edit"
    wiki.page = PageSnapshot(draft["page_title"], True, 10, "t", "changed", "u")
    assert client.post(url, json=edit_body(draft), headers=headers).json()["code"] == "stale_draft"
    with db.connect() as conn:
        conn.execute("UPDATE drafts SET status='published' WHERE draft_id=?", (draft["draft_id"],))
    assert (
        client.post(url, json=edit_body(draft), headers=headers).json()["code"]
        == "published_draft_immutable"
    )
    assert wiki.saved == []


def test_web_edit_does_not_race_uncertain_publication(review):
    client, _, draft, headers = review
    publication_attempts.claim(draft, PRINCIPAL, approved(draft))
    result = client.post(
        f"/api/mcp-drafts/{draft['draft_id']}/edit", json=edit_body(draft), headers=headers
    )
    assert result.status_code == 409 and result.json()["code"] == "publication_in_progress"


def test_preview_failure_is_actionable_and_does_not_change_draft(review, monkeypatch):
    client, _, draft, _ = review

    def unavailable(*args):
        raise WikiApiError("private internal server detail", code="parse-error")

    monkeypatch.setattr(draft_review, "render", unavailable)
    result = client.get(f"/api/mcp-drafts/{draft['draft_id']}/render")
    assert result.status_code == 503
    assert result.json()["code"] == "WIKI_PREVIEW_UNAVAILABLE"
    assert "private internal" not in result.text


def test_edit_preserves_linked_record_sources_and_rejects_record_conflict(review):
    from tests.products.test_record_contract import case_record

    client, _, draft, headers = review
    record = case_record()
    record.update(product_id="case:formd:t1v21", manufacturer="FormD", model="T1 V2.1")
    record["sources"][0]["applies_to"]["model"] = record["model"]
    saved = seed_record("alice", record, wiki_title=None, wiki_revision_id=None, infobox_hash=None)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO draft_products VALUES (?,?,?,?)",
            (draft["draft_id"], "alice", record["product_id"], saved["record_hash"]),
        )
    url = f"/api/mcp-drafts/{draft['draft_id']}/edit"
    response = client.post(url, json=edit_body(draft), headers=headers)
    assert response.status_code == 200, response.text
    link = draft_rows.draft_product(response.json()["draft_id"], "alice")
    assert (
        link["product_id"] == record["product_id"] and link["record_hash"] == saved["record_hash"]
    )
    child = draft_rows.get_draft(response.json()["draft_id"], "alice")
    assert child["refs"]["sources"] == draft["refs"]["sources"]
    conflicting = edit_body(draft, draft["wikitext"].replace("FormD T1 V2.1", "Other Model"))
    conflicting["idempotency_key"] = "conflicting-edit"
    assert (
        client.post(url, json=conflicting, headers=headers).json()["code"]
        == "product_draft_identity_conflict"
    )
    with db.connect() as conn:
        conn.execute(
            "UPDATE draft_products SET record_hash='changed' WHERE draft_id=?", (draft["draft_id"],)
        )
    assert (
        client.post(url, json=edit_body(draft), headers=headers).json()["code"]
        == "record_version_conflict"
    )


def test_edit_mode_retains_base_revision_and_does_not_drop_content(review):
    client, wiki, draft, headers = review
    wiki.page = PageSnapshot(draft["page_title"], True, 10, "t", draft["wikitext"], "u")
    with db.connect() as conn:
        conn.execute(
            "UPDATE drafts SET mode='edit',base_revision_id=10 WHERE draft_id=?",
            (draft["draft_id"],),
        )
    response = client.post(
        f"/api/mcp-drafts/{draft['draft_id']}/edit", json=edit_body(draft), headers=headers
    )
    assert response.status_code == 200, response.text
    child = draft_rows.get_draft(response.json()["draft_id"], "alice")
    assert child["mode"] == "edit" and child["base_revision_id"] == 10
    assert child["validation"]["ok"]
    wiki.page = PageSnapshot(draft["page_title"], True, 11, "t", "later", "u")
    assert (
        client.post(
            f"/api/mcp-drafts/{child['draft_id']}/edit", json=edit_body(child), headers=headers
        ).json()["code"]
        == "stale_draft"
    )

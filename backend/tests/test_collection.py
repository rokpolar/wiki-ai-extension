"""갤러리 수집과 Work 큐. 위키에는 쓰지 않는다."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from app.collection import queue
from app.collection.collector import collect, mention_rows, post_status_counts
from app.collection.eligibility import case_eligibility, component_eligibility
from app.collection.mentions import extract_mentions, score
from app.core.config import settings
from app.integrations.dcinside.errors import DcFetchError
from app.integrations.dcinside.listing import parse_gallery_list
from app.plugin import store

LIST_HTML = (Path(__file__).parent / "fixtures" / "collection" / "sff_list.html").read_text()
POST_HTML = (Path(__file__).parent / "fixtures" / "collection" / "post.html").read_text()
NOW = datetime(2026, 10, 3, 12, 0, 0)


class FakeClient:
    def __init__(
        self, posts: dict[str, str] | None = None, fail: dict[str, DcFetchError] | None = None
    ):
        self.posts = posts or {}
        self.fail = fail or {}
        self.calls: list[str] = []

    def get_html(self, url: str, *, params: dict | None = None) -> str:
        self.calls.append(url)
        if params and "page" in params:
            return LIST_HTML
        if url in self.fail:
            raise self.fail[url]
        return self.posts.get(url, POST_HTML)


def _collect(client, **kwargs):
    return collect(
        client,
        known={"FormD T1 V2.1": "wiki:FormD T1 V2.1"},
        gallery_id="sff",
        now=NOW,
        sleep=lambda _seconds: None,
        **kwargs,
    )


# ─── 대상 판정 ─────────────────────────────────────────────────────────────


def test_case_volume_size_is_not_disqualifying_but_method_mismatch_requires_review():
    assert case_eligibility(15.0, "external_box")["status"] == "eligible"
    assert case_eligibility(15.01, "external_box")["status"] == "eligible"
    assert case_eligibility(26.3, "manufacturer_stated")["status"] == "eligible"
    assert case_eligibility(None, "external_box")["status"] == "review"
    mismatch = case_eligibility(9.95, "external_box", (200, 300, 400))
    assert mismatch["status"] == "review"
    assert "L" in mismatch["reason"]


def test_gpu_is_not_excluded_by_slot_count_alone():
    assert (
        component_eligibility("gpu", sff_build_posts=1, official_sff_use=False)["status"]
        == "eligible"
    )
    assert (
        component_eligibility("gpu", sff_build_posts=0, official_sff_use=False)["status"]
        == "review"
    )


# ─── 언급 ──────────────────────────────────────────────────────────────────


def test_repeated_mentions_in_one_post_count_once_and_sales_do_not_score():
    text = "FormD T1 V2.1 FormD T1 V2.1 폼디 ZT-D40820D-10P"
    mentions = extract_mentions(text, {"FormD T1 V2.1": "wiki:FormD T1 V2.1"})
    keys = {item.candidate_key for item in mentions}
    assert keys == {"wiki:FormD T1 V2.1", "ambiguous:폼디", "sku:ZTD40820D10P"}
    rows = [
        {
            "candidate_key": "wiki:FormD T1 V2.1",
            "post_no": 1,
            "is_sale": 0,
            "is_build": 1,
            "match_kind": "known_title",
        },
        {
            "candidate_key": "wiki:FormD T1 V2.1",
            "post_no": 1,
            "is_sale": 0,
            "is_build": 1,
            "match_kind": "known_title",
        },
        {
            "candidate_key": "wiki:FormD T1 V2.1",
            "post_no": 2,
            "is_sale": 1,
            "is_build": 0,
            "match_kind": "known_title",
        },
    ]
    ranked = score(rows)
    assert ranked[0]["distinct_posts"] == 1
    assert ranked[0]["build_posts"] == 1


def test_ambiguous_alias_is_not_auto_confirmed():
    ranked = score(
        [
            {
                "candidate_key": "ambiguous:폼디",
                "post_no": 1,
                "is_sale": 0,
                "is_build": 0,
                "match_kind": "ambiguous_alias",
            }
        ]
    )
    assert ranked[0]["needs_review"] is True


# ─── 수집 ──────────────────────────────────────────────────────────────────


def test_list_parser_ignores_notice_ad_and_sidebar():
    posts = parse_gallery_list(LIST_HTML)
    assert [post.post_no for post in posts] == [301, 302, 303, 250]
    assert posts[0].subject == "완성"
    assert posts[0].posted_at == "2026-09-30 10:00:00"


def test_collect_skips_old_posts_and_does_not_call_them_unmentioned(monkeypatch):
    monkeypatch.setattr(settings, "SFF_COLLECTION_REQUEST_DELAY_SEC", 0)
    summary = _collect(FakeClient())
    statuses = post_status_counts("sff")
    assert 250 not in {row["post_no"] for row in mention_rows("sff")}
    assert statuses.get("fetched") == 3
    assert summary["stopped"] == "reached_cutoff"
    assert "unmentioned" not in statuses


def test_deleted_and_blocked_posts_keep_their_status(monkeypatch):
    monkeypatch.setattr(settings, "SFF_COLLECTION_REQUEST_DELAY_SEC", 0)
    client = FakeClient(
        fail={
            "https://gall.dcinside.com/mgallery/board/view/?id=sff&no=301": DcFetchError(
                "FETCH_FAILED", "디시 요청 실패 (HTTP 404)."
            ),
            "https://gall.dcinside.com/mgallery/board/view/?id=sff&no=302": DcFetchError(
                "BLOCKED", "차단"
            ),
        }
    )
    summary = _collect(client)
    assert post_status_counts("sff")["deleted"] == 1
    assert summary["stopped"] == "blocked"
    assert "unmentioned" not in post_status_counts("sff")


def test_edited_post_is_recollected_once(monkeypatch):
    monkeypatch.setattr(settings, "SFF_COLLECTION_REQUEST_DELAY_SEC", 0)
    monkeypatch.setattr(settings, "SFF_COLLECTION_REVISIT_DAYS", 0)
    second = POST_HTML.replace("정말 작습니다", "측판이 바뀌었습니다")
    client = FakeClient()
    _collect(client)
    client.posts["https://gall.dcinside.com/mgallery/board/view/?id=sff&no=301"] = second
    again = _collect(client)
    assert again["edited"] >= 1
    with store.connect() as conn:
        row = conn.execute(
            "SELECT body_revisions FROM gallery_posts WHERE gallery_id = 'sff' AND post_no = 301"
        ).fetchone()
    assert row["body_revisions"] == 1


def test_second_collect_does_not_duplicate_posts(monkeypatch):
    monkeypatch.setattr(settings, "SFF_COLLECTION_REQUEST_DELAY_SEC", 0)
    _collect(FakeClient())
    again = _collect(FakeClient())
    assert again["new_posts"] == 0
    assert post_status_counts("sff")["fetched"] == 3


# ─── 작업 큐 ───────────────────────────────────────────────────────────────


def test_two_workers_cannot_lease_the_same_product():
    item = queue.enqueue("wiki:FormD T1 V2.1")
    alice = queue.lease("alice", 3)
    bob = queue.lease("bob", 3)
    assert [row["item_id"] for row in alice] == [item["item_id"]]
    assert bob == []
    with pytest.raises(queue.QueueError, match="lease"):
        queue.transition(item["item_id"], "bob", "eligible")


def test_published_requires_a_real_publication_record():
    item = queue.enqueue("wiki:T30")
    queue.lease("alice")
    for state in ("eligible", "sourced", "drafted", "validated"):
        queue.transition(item["item_id"], "alice", state)
    with pytest.raises(queue.QueueError, match="게시 원장"):
        queue.transition(item["item_id"], "alice", "published", draft_id="drf_missing")


def test_block_records_a_reason_and_stops_the_item():
    item = queue.enqueue("wiki:B650I")
    queue.lease("alice")
    blocked = queue.transition(
        item["item_id"], "alice", "blocked", blocked_reason="source_blocked", error="HTTP 403"
    )
    assert blocked["state"] == "blocked"
    assert blocked["blocked_reason"] == "source_blocked"
    assert queue.lease("bob") == []


def test_explicit_operator_recovery_preserves_attempts_and_errors():
    item = queue.enqueue("wiki:B650I", {"research": "preserved"})
    leased = queue.lease("alice")[0]
    blocked = queue.transition(
        item["item_id"], "alice", "blocked", blocked_reason="source_blocked", error="HTTP 403"
    )
    assert queue.lease("alice") == []
    with pytest.raises(queue.QueueError, match="lease"):
        queue.transition(item["item_id"], "alice", "discovered")
    resumed = queue.requeue_blocked(
        item["item_id"], operator="operator", reason="source reachable again"
    )
    assert resumed["state"] == "discovered" and resumed["attempts"] == 0
    assert resumed["detail"] == {"research": "preserved"}
    assert resumed["blocked_reason"] is None and resumed["last_error"] is None
    history = queue.recovery_history(item["item_id"])
    assert len(history) == 1
    assert history[0]["operator"] == "operator"
    assert history[0]["previous"]["attempts"] == leased["attempts"]
    assert history[0]["previous"]["blocked_reason"] == blocked["blocked_reason"]
    assert history[0]["previous"]["last_error"] == "HTTP 403"
    assert queue.lease("alice")[0]["item_id"] == item["item_id"]
    with pytest.raises(queue.QueueError, match="blocked"):
        queue.requeue_blocked(item["item_id"], operator="operator", reason="duplicate recovery")


def test_operator_recovery_requires_reason_and_valid_state():
    item = queue.enqueue("wiki:Needs review")
    queue.lease("alice")
    queue.transition(item["item_id"], "alice", "blocked", blocked_reason="max_attempts")
    for kwargs in [
        {"operator": "", "reason": "reviewed"},
        {"operator": "ops", "reason": ""},
        {"operator": "ops", "reason": "reviewed", "to_state": "published"},
    ]:
        with pytest.raises(queue.QueueError):
            queue.requeue_blocked(item["item_id"], **kwargs)
    assert queue.recovery_history(item["item_id"]) == []


def test_work_run_returns_at_most_the_configured_count(monkeypatch):
    monkeypatch.setattr(settings, "WORK_MAX_ITEMS_PER_RUN", 3)
    for index in range(5):
        queue.enqueue(f"product:{index}")
    assert len(queue.lease("alice", 100)) == 3


def test_operator_recovery_keeps_draft_link_and_refuses_uncertain_publication(monkeypatch):
    from app.plugin import publication_store
    from tests.test_draft_publication import PRINCIPAL, approved, prepared

    _, draft = prepared(monkeypatch)
    item = queue.enqueue("wiki:" + draft["page_title"])
    queue.lease("alice")
    for state in ("eligible", "sourced", "drafted"):
        queue.transition(item["item_id"], "alice", state, draft_id=draft["draft_id"])
    queue.transition(item["item_id"], "alice", "blocked", blocked_reason="edit_conflict")
    attempt, _ = publication_store.claim(draft, PRINCIPAL, approved(draft))
    for uncertain in (False, True):
        if uncertain:
            publication_store.fail(attempt, "network_timeout", True)
        with pytest.raises(queue.QueueError, match="불확실"):
            queue.requeue_blocked(item["item_id"], operator="ops", reason="reviewed")
    assert queue.recovery_history(item["item_id"]) == []
    publication_store.fail(attempt, "editconflict", False)
    resumed = queue.requeue_blocked(item["item_id"], operator="ops", reason="failure confirmed")
    assert resumed["draft_id"] == draft["draft_id"]
    assert queue.recovery_history(item["item_id"])[0]["previous"]["draft_id"] == draft["draft_id"]


def test_operator_recovery_cli_records_and_reads_history():
    import json
    import os
    import subprocess
    import sys

    item = queue.enqueue("wiki:CLI recovery")
    queue.lease("alice")
    queue.transition(item["item_id"], "alice", "blocked", blocked_reason="source_blocked")
    env = {**os.environ, "PLUGIN_DB_PATH": settings.PLUGIN_DB_PATH}
    prefix = [sys.executable, "-m", "app.cli.work_queue"]
    result = subprocess.run(
        prefix + ["requeue", item["item_id"], "--operator", "ops", "--reason", "source checked"],
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    assert json.loads(result.stdout)["state"] == "discovered"
    history = subprocess.run(
        prefix + ["history", item["item_id"]], env=env, text=True, capture_output=True, check=True
    )
    assert json.loads(history.stdout)[0]["reason"] == "source checked"

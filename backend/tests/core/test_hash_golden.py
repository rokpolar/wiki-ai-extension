"""Pin the exact output of every hash whose value is stored or shown outside this process.

These values end up in SQLite rows, idempotency keys, client-held tokens, Redis keys and
the public wiki (display_hash). A refactor that changes one byte here breaks old rows,
logs every client out, or makes published pages look stale. Update an expected value
only together with a migration for the data that holds it.
"""

import json
from types import SimpleNamespace

import pytest

import app.core.hashing as hashing
import app.core.hashing as photo_hashing
import app.storage.legacy as legacy_records
from app.audit import report
from app.core.config import settings
from app.dataset import dataset
from app.documents import candidates as document_candidates
from app.drafts import service as drafts
from app.images import receipts as image_upload_receipts
from app.integrations.mediawiki import identity as principal_module
from app.mcp_server.auth import provider as auth_provider
from app.policy.validate import validate_draft
from app.products import projection, record
from app.wikitext import patches

VALUE = {"제품": "Mini W OC", "size": [1.5, 2, None], "nested": {"b": True, "a": "<x>"}}
CANONICAL = "83eba707fecf8fcefbf849c131d0250379201653f6b8ffc979cb2779bbf3d560"


def test_canonical_json_digests_match_and_stay_fixed():
    assert hashing.digest(VALUE) == CANONICAL
    assert photo_hashing.digest(VALUE) == CANONICAL
    assert dataset._id("snap", "PSU", VALUE) == "snap_c3b4a0ef3fa5fd973bcf08f19f2f89cc"
    assert (
        legacy_records.product_record_hash(VALUE, "제목", 12, "abc")
        == "51bde819015ae2a79b73d4aa55c90af5c3af0e9dfc8f52307a901da5a4bf2207"
    )


def test_text_hashes_stay_fixed():
    assert (
        drafts.content_hash("  {{틀}}\n본문  \n")
        == "ef7409572040da412f9a840fba8134f291ea8570980be4b18b5073152f4db106"
    )
    assert (
        patches.sha("본문\n") == "d0bb9a4b74de533001ce57dc13db6183b9ca93244d7e025413f6739f89265a2f"
    )
    assert (
        auth_provider._digest("client-1")
        == "5704de18fc6045e4d08c3a261162795689ba6a0383964109350f8fad3c4ad972"
    )


def test_spaced_json_hashes_stay_fixed():
    display = {"이름": "A", "크기": "1 x 2"}
    assert record.infobox_hash(display) == "feb8c2c40efd6e58"
    text = projection.infobox_projection("psu", {}, [], display)
    data = json.loads(text[text.index("{") : text.rindex("}") + 1])
    assert data["display_hash"] == (
        "feb8c2c40efd6e5879058641ed7599f6d9c2392a1869dbefa8dfb75c8650c923"
    )
    assert (
        report.findings_hash([{"t": "A"}], [{"c": "x"}])
        == "08574f2ce64238e914eff54ac16973b45f3ee95d1d9d45b3c42726b8fe5f038c"
    )


def test_issue_ids_stay_fixed():
    assert document_candidates.issue("code", "메시지", field="f")["issue_id"] == (
        "0982412b89c4cc78049f5281"
    )
    result = validate_draft(
        "본문만 있음",
        template_name=None,
        image_param=None,
        mode="new",
        base_wikitext="",
        templatedata=None,
        fields=None,
    )
    ids = [item["issue_id"] for key in ("errors", "warnings", "info") for item in result[key]]
    assert ids == ["b90fa3dfb5325641cbf50f63"]


def test_upload_receipt_scope_stays_fixed():
    who = SimpleNamespace(username="alice", account_id="acc", wiki_id="wiki")
    scope = image_upload_receipts._scope(who, {"candidate_id": "c1", "sha256": "ff"}, "문서")
    assert scope == "971579746edb21a05c0e4f5ced233db7e98e1f11a5ee0091ad9ba3c67f507f97"


@pytest.fixture
def wiki_url(monkeypatch):
    monkeypatch.setattr(settings, "MW_PUBLIC_URL", "https://wiki.example")


def test_principal_ids_stay_fixed(wiki_url):
    who = principal_module.from_userinfo("alice", {"name": "alice", "id": 7})
    assert (who.wiki_id, who.user_id) == ("24844492e6b05909e738c84d", 7)
    assert who.account_id == "880065b0696e9ca273ad5bc63e13b7e90688fa59402b2df27f9677565e7c4995"


def test_audit_event_chain_digest_matches_the_recorded_b001_event():
    from pathlib import Path

    from app.audits.quality_identity import digest as audit_digest
    from app.core.hashing import digest as core_digest

    events = Path(__file__).resolve().parents[3] / "docs/audits/product-quality/events"
    event = json.loads((events / "00000001.json").read_text())
    body = {key: value for key, value in event.items() if key != "event_hash"}
    assert audit_digest(body) == core_digest(body) == event["event_hash"]
    assert event["event_hash"] == "51f230e70d797d5fe7da9e87b567a64836634dfbb5a577a2a4943529b2069cd3"

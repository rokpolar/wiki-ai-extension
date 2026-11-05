"""초안 저장·검증, 미리보기, 게시.

게시 대상은 제목, 내용 hash, 사용자, base revision, 정책·스키마 버전에 묶인 초안이다.
검증 결과(서버의 판단)와 게시 허가(사람의 판단)는 따로 기록한다.

같은 초안을 다시 게시하면 원장을 먼저 본다. 저장은 됐는데 응답을 못 받은 경우에는
승인된 시도의 표식·작성자·부모 revision·내용 hash가 같은 revision만 복구한다.
"""

from __future__ import annotations

import difflib
import hashlib

from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.integrations.mediawiki.revisions import create_page, get_page_snapshot, update_page
from app.plugin import store
from app.policy.validate import validate_draft


def content_hash(wikitext: str) -> str:
    return hashlib.sha256((wikitext or "").strip().encode()).hexdigest()


def assess(
    *,
    owner: str,
    wikitext: str,
    template_name: str | None,
    image_param: str | None,
    mode: str,
    base_wikitext: str,
    templatedata: dict | None,
    fields: dict | None,
    related: list[dict] | None,
    product_id: str = "",
    edit_policy: str = "preserve",
) -> dict:
    """Validate a candidate without creating a Draft, Record, or wiki page."""
    from app.products.linking import revision_document_warnings

    record = store.get_product_record(product_id, owner) if product_id else None
    return validate_draft(
        wikitext,
        template_name=template_name,
        image_param=image_param,
        mode=mode,
        base_wikitext=base_wikitext,
        related=related,
        templatedata=templatedata,
        fields=fields,
        edit_policy=edit_policy,
        extra_warnings=revision_document_warnings(wikitext, record["record"]) if record else None,
    )


def build_and_validate(
    *,
    owner: str,
    page_title: str,
    mode: str,
    wikitext: str,
    template_name: str | None,
    image_param: str | None,
    base_revision_id: int | None,
    base_wikitext: str,
    templatedata: dict | None,
    fields: dict | None,
    related: list[dict] | None,
    sources: list[dict] | None,
    image_refs: list[str] | None,
    product_id: str = "",
    record_hash: str = "",
    idempotency_key: str = "",
    patches: list[dict] | None = None,
    source_draft_id: str = "",
    expected_content_hash: str = "",
    edit_policy: str = "preserve",
) -> dict:
    validation = assess(
        owner=owner,
        wikitext=wikitext,
        template_name=template_name,
        image_param=image_param,
        mode=mode,
        base_wikitext=base_wikitext,
        templatedata=templatedata,
        fields=fields,
        related=related,
        product_id=product_id,
        edit_policy=edit_policy,
    )
    return store.save_draft(
        {
            "owner": owner,
            "page_title": page_title,
            "mode": mode,
            "template_name": template_name,
            "wikitext": wikitext,
            "content_hash": content_hash(wikitext),
            "base_revision_id": base_revision_id,
            "policy_version": EDITORIAL_POLICY_VERSION,
            "schema_version": PRODUCT_SCHEMA_VERSION,
            "validation": validation,
            "refs": {
                "sources": sources or [],
                "images": image_refs or [],
                "related": related or [],
                "patches": patches or [],
                "edit_policy": edit_policy,
            },
        },
        product_id=product_id,
        record_hash=record_hash,
        idempotency_key=idempotency_key,
        source_draft_id=source_draft_id,
        expected_content_hash=expected_content_hash,
    )


def preview(draft: dict, *, wiki_cookies: dict | None) -> dict:
    if draft.get("refs", {}).get("native_draft"):
        from app.plugin import wiki_drafts

        return wiki_drafts.preview(draft, wiki_cookies)
    current = get_page_snapshot(draft["page_title"], wiki_cookies=wiki_cookies)
    diff = "\n".join(
        difflib.unified_diff(
            (current.wikitext or "").splitlines(),
            draft["wikitext"].splitlines(),
            fromfile=f"revision {current.revision_id}" if current.exists else "(new)",
            tofile=f"draft {draft['draft_id']}",
            lineterm="",
        )
    )
    changes = []
    before = (current.wikitext or "").splitlines()
    after = draft["wikitext"].splitlines()
    for op, i, j, k, end_new in difflib.SequenceMatcher(None, before, after).get_opcodes():
        if op != "equal":
            changes.append(
                {
                    "operation": op,
                    "old_start": i + 1,
                    "old_end": j,
                    "new_start": k + 1,
                    "new_end": end_new,
                    "old_lines": before[i:j][:100],
                    "new_lines": after[k:end_new][:100],
                    "truncated": j - i > 100 or end_new - k > 100,
                }
            )
    return {
        "diff_changes": changes[:100],
        "diff_truncated": len(diff) > 20000
        or len(changes) > 100
        or any(c["truncated"] for c in changes),
        "draft_id": draft["draft_id"],
        "page_title": draft["page_title"],
        "mode": draft["mode"],
        "status": draft["status"],
        "content_hash": draft["content_hash"],
        "current_revision_id": current.revision_id,
        "base_revision_id": draft["base_revision_id"],
        "stale": _stale_reason(draft, current),
        "diff": diff[:20000],
        "validation": draft["validation"],
    }


def stale_reasons(draft: dict, current) -> list[str]:
    """Every reason at once. A version change must not hide that the page now exists."""
    reasons = []
    if (
        draft["policy_version"] != EDITORIAL_POLICY_VERSION
        or draft["schema_version"] != PRODUCT_SCHEMA_VERSION
    ):
        reasons.append("policy_or_schema_changed")
    if draft["mode"] == "new" and current.exists:
        reasons.append("page_now_exists")
    if draft["mode"] == "edit":
        if not current.exists:
            reasons.append("page_missing")
        elif not draft["base_revision_id"]:
            reasons.append("base_revision_required")
        elif current.revision_id != draft["base_revision_id"]:
            reasons.append("page_changed_since_draft")
    return reasons


def _stale_reason(draft: dict, current) -> str | None:
    reasons = stale_reasons(draft, current)
    return reasons[0] if reasons else None


def reconcile(
    draft: dict, *, wiki_cookies: dict | None, attempt: dict | None = None
) -> dict | None:
    """원장이나 위키에 이미 게시된 흔적이 있으면 그 결과를 돌려준다."""
    from app.integrations.mediawiki.revisions import find_published_revision
    from app.integrations.mediawiki.urls import page_url
    from app.plugin import publication_store

    publication = store.get_publication(draft["draft_id"])
    if (
        publication
        and isinstance(publication["revision_id"], int)
        and publication["revision_id"] > 0
        and publication["content_hash"] == draft["content_hash"]
    ):
        return {
            "published": True,
            "already": True,
            **publication,
            "url": page_url(draft["page_title"]),
        }
    if attempt:
        current = find_published_revision(draft, attempt, wiki_cookies=wiki_cookies)
        if current:
            publication = publication_store.confirm(
                draft, attempt, current.revision_id, "reconciled_after_lost_response"
            )
            return {"published": True, "already": True, **publication, "url": current.url}
    return None


def publish(
    draft: dict,
    *,
    approval_source: str,
    summary: str,
    wiki_cookies: dict,
    wiki_username: str,
    attempt: dict | None = None,
) -> dict:
    from app.plugin import publication_engine, publication_store

    if not attempt:
        raise ValueError("publication_attempt_required")
    if draft.get("refs", {}).get("native_draft"):
        from app.plugin import wiki_drafts

        wiki_drafts.assert_current(draft, wiki_cookies)
        source = draft["refs"]["native_draft"]
        # Preserve a permanent pointer without moving/deleting the shared draft.
        summary = f"초안 [[Special:PermanentLink/{source['revision_id']}]] {summary}"

    def confirm(snapshot):
        publication = publication_store.confirm(
            draft, attempt, snapshot.revision_id, approval_source
        )
        return {"published": True, "already": False, **publication, "url": snapshot.url}

    return publication_engine.write_candidate(
        draft,
        attempt,
        summary=summary,
        cookies=wiki_cookies,
        username=wiki_username,
        confirm=confirm,
        reconcile=lambda: reconcile(draft, wiki_cookies=wiki_cookies, attempt=attempt),
        create=create_page,
        update=update_page,
    )

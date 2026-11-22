"""Server-configured authorization for automatic replacement of existing product pages."""

import app.products.records as record_store
import app.storage.draft_rows as draft_rows
from app.core.config import settings
from app.products.normalize import identity_key


def enabled(principal) -> bool:
    accounts = {
        value.strip()
        for value in settings.PLUGIN_AUTOMATION_EDIT_ACCOUNTS.split(",")
        if value.strip()
    }
    return principal.account_id in accounts


def policy(principal) -> dict:
    allowed = enabled(principal)
    return {
        "existing_product_pages": "replace_and_publish" if allowed else "draft_then_consent",
        "new_pages": "publish_on_explicit_request",
        "collection_mode": "persisted_explicit_intent",
        "legacy_new_page_consent": "required_without_host_publish_action",
        "automatic_edit_publication": allowed,
        "official_spec_conflicts": "review_required",
        "multiple_hardware_versions": "one_model_page_with_revision_infoboxes",
        "authorization_source": "server_account_policy" if allowed else None,
    }


def matches_title(title: str, record: dict) -> bool:
    if ":" in title:
        return False
    names = [
        record["model"],
        f"{record['manufacturer']} {record['model']}",
        record.get("model_number") or "",
        *record.get("aliases", []),
    ]
    return identity_key(title) in {identity_key(name) for name in names if name.strip()}


def can_replace(principal, title: str, record: dict) -> bool:
    return enabled(principal) and matches_title(title, record)


def authorized_draft(draft: dict, principal) -> bool:
    from app.products.record import normalize_record

    if not enabled(principal) or draft["mode"] != "edit" or not draft.get("base_revision_id"):
        return False
    link = draft_rows.draft_product(draft["draft_id"], draft["owner"])
    if not link or not link["record_hash"]:
        return False
    record = record_store.get_product_record(link["product_id"], draft["owner"])
    return bool(
        record
        and record["record_hash"] == link["record_hash"]
        and record["wiki_title"] == draft["page_title"]
        and can_replace(principal, draft["page_title"], record["record"])
        and normalize_record(record["record"])["ok"]
    )

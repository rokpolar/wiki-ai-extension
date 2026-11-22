"""Product families and account-authorized existing-page replacement/publication."""

import asyncio
from copy import deepcopy

import pytest

import app.storage.db as db
import app.storage.draft_rows as draft_rows
from app.core.config import settings
from app.drafts import automation
from app.drafts import completion as draft_completion
from app.drafts import publish as publication
from app.drafts import service as drafts
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server import context as tools
from app.products.contract import example_record
from app.products.linking import revision_document_errors
from app.products.match import match_products
from app.products.record import normalize_record
from app.products.schema import schema_document
from app.publication import attempts as publication_attempts
from app.wikitext.wikitext import generate_wikitext
from tests.draft_helpers import save_private_draft
from tests.product_helpers import frozen_record
from tests.storage_fixtures import seed_record
from tests.support.automation_policy import complete, edit_env, family_record
from tests.support.draft_publication import PRINCIPAL
from tests.support.policy_drafts import _fn
from tests.support.tool_dependencies import patch_tool_dependency


@pytest.mark.parametrize(
    "category,template", [("cpu", "CPU"), ("ram", "DRAM"), ("ssd", "SSD"), ("accessory", "잡템")]
)
def test_new_categories_export_working_sourced_records(category, template):
    spec = schema_document(category)["categories"][category]
    result = normalize_record(spec["example"])
    assert result["ok"], result["errors"]
    assert result["template"] == template
    assert result["infobox_fields"]["제조사"] == "Example"
    assert not result["unsupported_fields"]


def test_new_category_facts_render_into_live_template_parameter_names():
    cpu = normalize_record(example_record("cpu"))
    assert cpu["infobox_fields"]["코어/스레드"] == "8 코어 / 16 스레드"
    ssd = example_record("ssd")
    ssd["fields"].update(
        read_speed={"value": 7000, "unit": "MB/s", "source_ids": ["s1"]},
        write_speed={"value": 5000, "unit": "MB/s", "source_ids": ["s1"]},
    )
    assert (
        normalize_record(ssd)["infobox_fields"]["읽기/쓰기 속도"]
        == "읽기 7000 MB/s / 쓰기 5000 MB/s"
    )
    ram = example_record("ram")
    ram["fields"]["speed"] = {"value": 6000, "unit": "MT/s", "source_ids": ["s1"]}
    assert normalize_record(ram)["infobox_fields"]["동작 클럭"] == "6000 MT/s"


def test_multiple_versions_share_title_without_mixing_their_facts():
    record = family_record()
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    first, second = result["infoboxes"]
    # The one infobox of an older page shows only what every version shares, as on main.
    assert result["infobox_fields"]["이름"] == "Example Example Model"
    assert "부피" not in result["infobox_fields"] and "버전" not in result["infobox_fields"]
    assert [first["버전"], second["버전"]] == ["V1", "V2"]
    assert first["이름"] == second["이름"] == "Example Example Model"
    assert first["부피"].startswith("9.9 L") and second["부피"].startswith("10.5 L")
    page = generate_wikitext("Case", result["infoboxes"], "== 개요 ==\n제품이다.")
    assert not revision_document_errors(page, record, result)

    def problems(text):
        return {e["code"] for e in revision_document_errors(text, record, result)}

    # A box showing another revision's value is refused, as is a missing or unknown revision.
    assert problems(page.replace("10.5 L", "9.9 L")) == {"revision_infobox_mismatch"}
    assert problems(generate_wikitext("Case", [first], "")) == {"revision_infobox_missing"}
    assert problems(page.replace("|버전=V2", "|버전=V3")) == {
        "revision_infobox_missing",
        "revision_infobox_unknown",
    }
    # The generated status is not a specification value.
    assert not problems(page.replace("|문서 상태=production", "|문서 상태=test", 1))


def test_legacy_common_infobox_may_show_only_what_every_version_shares():
    record = family_record()
    result = normalize_record(record)
    common = "{{Case|이름=Example Example Model}}\n== 개요 ==\n제품이다.\n== V1 ==\n9.9 L"
    assert not revision_document_errors(common, record, result)
    shown = common.replace("Model}}", "Model|부피=9.9 L}}")
    assert any(
        e["code"] == "mixed_revision_infobox"
        for e in revision_document_errors(shown, record, result)
    )
    stale = common.replace("Model}}", "Model|정규화 사양=<nowiki>{}</nowiki>|문서 상태=test}}")
    assert not revision_document_errors(stale, record, result)


def test_revision_specific_sources_cannot_leak_into_other_versions_or_common_fields():
    record = family_record()
    record["revisions"][1]["fields"]["volume"]["source_ids"] = ["V1"]
    assert any(e["code"] == "revision_conflict" for e in normalize_record(record)["errors"])
    record = family_record()
    record["fields"]["volume"] = deepcopy(record["revisions"][0]["fields"]["volume"])
    assert any(e["code"] == "revision_conflict" for e in normalize_record(record)["errors"])


def test_inch_conversion_is_arithmetic_and_keeps_original_source():
    record = example_record("gpu")
    record["fields"] = {
        "official_length": {"value": "6.6", "unit": "in", "source_ids": ["s1"]},
        "length": {
            "value": "167.64",
            "unit": "mm",
            "source_ids": ["s1"],
            "value_origin": "calculated",
            "derivation": {"operation": "unit_conversion", "inputs": ["/fields/official_length"]},
        },
    }
    assert normalize_record(record)["ok"]
    record["fields"]["length"]["value"] = 168
    assert any(e["code"] == "invalid_derivation" for e in normalize_record(record)["errors"])


def test_sku_sources_keep_their_color_and_hardware_scope():
    record = example_record("cpu_cooler")
    record["fields"] = {}
    record["sources"][0]["applies_to"]["variant"] = "BLACK"
    record["skus"] = [{"sku": "COOLER-BLACK", "color": "BLACK", "source_ids": ["s1"]}]
    assert normalize_record(record)["ok"]
    record["skus"][0]["color"] = "WHITE"
    assert any(e["code"] == "revision_conflict" for e in normalize_record(record)["errors"])


def test_same_title_with_wrong_existing_model_remains_the_edit_target():
    out = match_products(
        [
            {
                "page_title": "ASRock B850I Lightning WiFi",
                "wikitext": "{{Motherboard|이름=ASRock B850M Pro RS}}",
            }
        ],
        product_name="B850I Lightning WiFi",
        manufacturer="ASRock",
    )
    assert out["exact_match"]["body_identity_conflict"]
    assert out["exact_match"]["title_identity_match"]
    assert not out["exact_match"]["auto_edit_allowed"]


def test_workflow_and_matching_advertise_the_account_edit_policy(monkeypatch):
    edit_env(monkeypatch)
    principal = tools._draft_principal(tools._session())
    patch_tool_dependency(monkeypatch, "_profile_identity", lambda session: principal.profile())
    profile = _fn("get_profile")(mode="draft")
    assert profile["automation_policy"]["automatic_edit_publication"]
    assert profile["preflight"]["execution_path"] == "web"
    assert "submit_product" not in profile["preflight"]["required_tools"]
    assert _fn("get_product_schema")("cpu")["categories"]["cpu"]["template"] == "CPU"

    def matching(infobox_name, status="candidate_found", complete=True):
        matched = match_products(
            [
                {
                    "page_title": "ASRock B850I Lightning WiFi",
                    "wikitext": f"{{{{Motherboard|이름={infobox_name}|제조사=ASRock}}}}",
                }
            ],
            product_name="B850I Lightning WiFi",
            manufacturer="ASRock",
        )
        matched.update(match_status=status, search_complete=complete)
        patch_tool_dependency(monkeypatch, "find_product_pages", lambda **kwargs: matched)
        result = _fn("find_matching_product_pages")(
            [{"product_name": "B850I Lightning WiFi", "manufacturer": "ASRock"}]
        )
        return result, result["items"][0]["exact_match"]["auto_edit_allowed"]

    result, allowed = matching("ASRock B850I Lightning WiFi")
    assert allowed
    # A title match alone never authorizes an edit: the infobox names another model,
    # the search was incomplete, or several exact candidates remain.
    assert not matching("Other model")[1]
    assert not matching("ASRock B850I Lightning WiFi", status="incomplete", complete=False)[1]
    assert not matching("ASRock B850I Lightning WiFi", status="ambiguous")[1]
    assert result["automation_policy"]["automatic_edit_publication"]


@pytest.mark.parametrize("category", ["case", "cpu", "ram", "ssd", "accessory"])
def test_authorized_edit_publishes_without_a_dialog_and_keeps_existing_content(
    monkeypatch, category
):
    wiki, record, saved, draft = edit_env(monkeypatch, category=category)
    assert draft["refs"]["edit_policy"] == "preserve"
    assert draft["validation"]["ok"] and not draft["validation"]["review_items"]
    assert complete(record, saved, draft)["outcome"] == "draft_reported"
    result = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert result["published"] and result["revision_id"] == 11
    assert result["approval_channel"] == "automation_policy"
    assert "<ref>기존 출처</ref>" in wiki.page.wikitext and "[[분류:기존]]" in wiki.page.wikitext
    again = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert again["already"] and len(wiki.saved) == 1


def test_authorized_edit_that_drops_existing_content_is_refused_through_web_edits(monkeypatch):
    from app.drafts import review as draft_review

    wiki, record, saved, draft = edit_env(monkeypatch, replace=True)
    removed = {
        e["kind"] for e in draft["validation"]["errors"] if e["code"] == "removed_existing_content"
    }
    assert draft["refs"]["edit_policy"] == "preserve" and {"ref", "category"} <= removed
    result = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert not result.get("published") and not wiki.saved
    child = draft_review.save_edit(
        PRINCIPAL, draft["draft_id"], draft["content_hash"], draft["wikitext"] + " 문장.", {}, "e"
    )
    assert not child["validation"]["ok"], child
    stored = draft_rows.get_draft(child["draft_id"], "alice")
    assert stored["refs"]["edit_policy"] == "preserve"


def test_family_versions_complete_and_publish_on_the_general_model_page(monkeypatch):
    wiki, _, old, _ = edit_env(monkeypatch)
    record = family_record()
    saved = frozen_record(record=record, wiki_title=wiki.page.page_title)
    assert saved["saved"], saved
    evidence = [
        {
            "source_ids": ["V1", "V2"],
            "evidence": "Compared each official version separately",
            "scope": "claims",
        }
    ]
    text = "{{Case|이름=Example Example Model|제조사=Example}}\n== 개요 ==\n여러 하드웨어 버전을 제공하는 제품이다.\n== 버전별 사양 ==\n=== V1 ===\n제조사 표기 부피는 9.9 L이다.\n=== V2 ===\n제조사 표기 부피는 10.5 L이다.<ref>기존 출처</ref>\n[[분류:기존]]"
    created = save_private_draft(
        page_title=wiki.page.page_title,
        mode="edit",
        full_wikitext=text,
        base_revision_id=10,
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
    )
    assert created["saved"], created
    done = draft_completion.complete(
        "alice",
        record["product_id"],
        created["draft_id"],
        saved["record_hash"],
        created["content_hash"],
        source_review=evidence,
    )
    assert done["outcome"] == "draft_reported", done
    published = asyncio.run(
        publication.publish(PRINCIPAL, created["draft_id"], created["content_hash"], {})
    )
    assert published["published"] and published["revision_id"] == 11
    assert wiki.page.page_title == "Example Example Model"
    assert "=== V1 ===" in wiki.page.wikitext and "=== V2 ===" in wiki.page.wikitext


def test_non_authorized_account_still_requires_consent(monkeypatch):
    wiki, record, saved, draft = edit_env(monkeypatch, enabled=False, replace=False)
    assert complete(record, saved, draft)["outcome"] == "draft_reported"
    result = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert result["outcome"] == "approval_required" and not wiki.saved


def test_automatic_authorization_does_not_cover_new_or_unrelated_pages(monkeypatch):
    _, _, _, draft = edit_env(monkeypatch)
    assert not automation.authorized_draft({**draft, "mode": "new"}, PRINCIPAL)
    assert not automation.authorized_draft({**draft, "page_title": "Unrelated product"}, PRINCIPAL)


def test_auto_edit_does_not_publish_when_wiki_revision_changed(monkeypatch):
    wiki, record, saved, draft = edit_env(monkeypatch)
    assert complete(record, saved, draft)["outcome"] == "draft_reported"
    wiki.page = PageSnapshot(wiki.page.page_title, True, 12, "t", wiki.page.wikitext, "u")
    result = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert result["outcome"] == "stale_draft" and not wiki.saved


def test_auto_grant_revoked_before_write_is_rechecked(monkeypatch):
    wiki, record, saved, draft = edit_env(monkeypatch)
    assert complete(record, saved, draft)["outcome"] == "draft_reported"
    claim = publication_attempts.claim

    def revoke(*args):
        result = claim(*args)
        monkeypatch.setattr(settings, "PLUGIN_AUTOMATION_EDIT_ACCOUNTS", "")
        return result

    monkeypatch.setattr(publication_attempts, "claim", revoke)
    result = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert result["error_code"] == "automation_authorization_revoked" and not wiki.saved


def test_official_spec_conflict_is_still_a_hard_validation_failure(monkeypatch):
    wiki, record, _, _ = edit_env(monkeypatch)
    record["source_conflicts"] = [
        {
            "field": "fields.volume",
            "source_ids": ["s1"],
            "details": "Official tables disagree for the same version and measurement basis",
        }
    ]
    out = normalize_record(record)
    assert not out["ok"]
    assert any(e["code"] == "official_spec_conflict" for e in out["errors"])
    assert not wiki.saved


def test_auto_publish_revalidates_a_conflicting_stored_record(monkeypatch):
    wiki, record, saved, draft = edit_env(monkeypatch)
    record["source_conflicts"] = [
        {
            "field": "fields.volume",
            "source_ids": ["s1"],
            "details": "Official same-version values disagree",
        }
    ]
    # A legacy/imported Record may bypass the public save validator. Publishing must not.
    raw = seed_record(
        "alice",
        record,
        wiki_title=wiki.page.page_title,
        wiki_revision_id=10,
        infobox_hash=None,
    )
    bad = drafts.build_and_validate(
        owner="alice",
        page_title=wiki.page.page_title,
        mode="edit",
        wikitext=draft["wikitext"],
        template_name="Case",
        image_param=None,
        base_revision_id=10,
        base_wikitext=wiki.page.wikitext,
        templatedata=None,
        fields=None,
        related=[],
        sources=[],
        image_refs=[],
        product_id=record["product_id"],
        record_hash=raw["record_hash"],
    )
    result = asyncio.run(publication.publish(PRINCIPAL, bad["draft_id"], bad["content_hash"], {}))
    assert result["error_code"] == "record_needs_review" and not wiki.saved
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM draft_approvals").fetchone()[0] == 0


def test_a_stored_replace_product_policy_validates_as_preserve(monkeypatch):
    wiki, record, saved, draft = edit_env(monkeypatch, replace=True)
    checked = drafts.build_and_validate(
        owner="alice",
        page_title=wiki.page.page_title,
        mode="edit",
        wikitext=draft["wikitext"],
        template_name="Case",
        image_param=None,
        base_revision_id=10,
        base_wikitext=wiki.page.wikitext,
        templatedata=None,
        fields=None,
        related=[],
        sources=[],
        image_refs=[],
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
        edit_policy="replace_product",
    )
    assert "removed_existing_content" in {e["code"] for e in checked["validation"]["errors"]}
    from app.drafts import management as draft_management

    child = draft_management.revalidate(PRINCIPAL, checked["draft_id"], checked["content_hash"], {})
    stored = draft_rows.get_draft(child["draft_id"], "alice")
    assert stored["refs"]["edit_policy"] == "preserve"
    assert not child["validation"]["ok"]

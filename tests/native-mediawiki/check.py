"""Real local MediaWiki transport check. Refuses non-loopback targets."""
# ruff: noqa: E402

import asyncio
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
URL = os.environ.get("NATIVE_CHECK_URL", "http://127.0.0.1:49330")
CONTAINER = os.environ.get("NATIVE_CHECK_CONTAINER", "sffwiki-native-mariadb-check")
SKIP_MAINTENANCE = os.environ.get("NATIVE_CHECK_SKIP_MAINTENANCE") == "1"
os.environ.update(
    MW_SITE_URL=os.environ.get("MW_SITE_URL") or URL + "/",
    MW_PUBLIC_URL=URL + "/",
    PLUGIN_DB_PATH=os.environ.get("PLUGIN_DB_PATH")
    or "/private/tmp/sffwiki-native-check.sqlite3",
)

from app.cli.install_native_wiki import plan_pages
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.native import require_draft_namespace
from app.integrations.mediawiki.revisions import (
    create_page,
    get_page_snapshot,
    update_page,
)
from app.plugin import drafts, product_pipeline, wiki_drafts
from app.plugin.submission_receipts import lookup
from app.plugin.principal import from_userinfo
from app.products.contract import example_record
from app.products.infobox import template_params
from app.products.wiki_record import read
from app.services.auth import wiki_clientlogin


def main():
    assert URL.startswith("http://127.0.0.1:"), "fixture refuses a public wiki target"
    login = wiki_clientlogin("NativeAdmin", "NativeFixturePassword123")
    cookies = login.cookies
    api = WikiApi(cookies=cookies)
    principal = from_userinfo(login.username, api.userinfo("groups"))
    require_draft_namespace(cookies)

    def save(title, text):
        current = get_page_snapshot(title, wiki_cookies=cookies)
        options = dict(
            summary="Local native workflow fixture",
            wiki_cookies=cookies,
            wiki_username=principal.username,
        )
        if current.exists:
            return update_page(
                title, text, base_revision_id=current.revision_id, **options
            )
        return create_page(title, text, **options)

    template = (
        '<includeonly><div class="infobox">{{{이름|}}} / {{{부피|}}}</div></includeonly><noinclude><templatedata>'
        + json.dumps(
            {"params": {k: {"type": "string"} for k in template_params("case")}},
            ensure_ascii=False,
        )
        + "</templatedata></noinclude>"
    )
    if not get_page_snapshot("틀:Case", wiki_cookies=cookies).exists:
        save("틀:Case", template)
    pages = plan_pages(lambda title: get_page_snapshot(title, wiki_cookies=cookies))
    save("틀:제품 색인", pages.pop("틀:제품 색인"))
    if os.environ.get("NATIVE_CHECK_SETUP_ONLY") == "declare":
        return
    if not SKIP_MAINTENANCE:
        subprocess.run(
            [
                "docker",
                "exec",
                CONTAINER,
                "php",
                "maintenance/run.php",
                "Cargo:cargoRecreateData",
                "--table",
                "SFFProductIndex",
                "--quiet",
            ],
            check=True,
        )
    for title, text in pages.items():
        save(title, text)
    if os.environ.get("NATIVE_CHECK_SETUP_ONLY") == "connect":
        return
    if not SKIP_MAINTENANCE:
        subprocess.run(
            [
                "docker",
                "exec",
                "--user",
                "www-data",
                CONTAINER,
                "php",
                "maintenance/run.php",
                "runJobs",
                "--maxjobs",
                "1000",
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )

    model = uuid.uuid4().hex
    maker = "Maker" + uuid.uuid4().hex[:10]
    prepared = product_pipeline.prepare(
        principal,
        cookies,
        "case",
        maker,
        model,
        "native-check-" + model,
        publication_intent="publish",
        draft_backend="mediawiki",
    )
    assert prepared["prepared"], prepared
    record = example_record("case")
    record.update(product_id=prepared["product_id"], manufacturer=maker, model=model)
    for source in record["sources"]:
        source["applies_to"]["model"] = model
    submission = dict(
        idempotency_key="publish-1",
        record=record,
        body_wikitext="== 개요 ==\n로컬 검사 제품.\n== 각주 ==\n<references />",
    )
    lose_responses = os.environ.get("NATIVE_CHECK_LOST_RESPONSES") == "1"
    native_create, target_create = wiki_drafts.create_page, drafts.create_page
    writes = {"native": 0, "target": 0}

    def lost_native(*args, **kwargs):
        writes["native"] += 1
        native_create(*args, **kwargs)
        raise TimeoutError("simulated lost native response after commit")

    def lost_target(*args, **kwargs):
        writes["target"] += 1
        target_create(*args, **kwargs)
        raise TimeoutError("simulated lost publication response after commit")

    if lose_responses:
        wiki_drafts.create_page, drafts.create_page = lost_native, lost_target
    try:
        try:
            result = asyncio.run(
                product_pipeline.submit(
                    principal,
                    cookies,
                    prepared["preparation_id"],
                    "publish",
                    **submission,
                )
            )
        except TimeoutError:
            assert lose_responses
            result = asyncio.run(
                product_pipeline.submit(
                    principal,
                    cookies,
                    prepared["preparation_id"],
                    "publish",
                    **submission,
                )
            )
    finally:
        wiki_drafts.create_page, drafts.create_page = native_create, target_create
    if lose_responses:
        assert writes == {"native": 1, "target": 1}, writes
    assert result.get("published") and result["revision_id"] > 0, result
    native = result["native_draft"]
    assert native["page_id"] and native["revision_id"] > 0
    repeated = asyncio.run(
        product_pipeline.submit(
            principal,
            cookies,
            prepared["preparation_id"],
            "publish",
            idempotency_key="publish-1",
            record=record,
            body_wikitext="== 개요 ==\n로컬 검사 제품.\n== 각주 ==\n<references />",
        )
    )
    assert repeated["revision_id"] == result["revision_id"] and repeated["already"]
    verified = lookup(
        prepared["preparation_id"], "publish-1", prepared["receipt_token"]
    )
    assert verified["receipt"] == result["receipt"] and verified["published"]
    snapshot = get_page_snapshot(prepared["page_title"], wiki_cookies=cookies)
    old_volume = read(snapshot, {"category": "case"})["record"]["fields"]["volume"][
        "value"
    ]
    assert old_volume
    import mwparserfromhell

    code = mwparserfromhell.parse(snapshot.wikitext)
    code.filter_templates()[0].add("부피", "12.34 L")
    changed = save(prepared["page_title"], str(code))
    assert (
        read(changed, {"category": "case"})["record"]["fields"]["volume"]["value"]
        == 12.34
    )
    draft = {"refs": {"native_draft": native}, "wikitext": snapshot.wikitext}
    collaborator = wiki_clientlogin("Collaborator", "NativeFixturePassword123")
    update_page(
        native["page_title"],
        snapshot.wikitext + "\n공동 편집",
        base_revision_id=native["revision_id"],
        summary="다른 계정의 공용 초안 편집",
        wiki_cookies=collaborator.cookies,
        wiki_username=collaborator.username,
    )
    try:
        wiki_drafts.assert_current(draft, cookies)
    except ValueError as error:
        assert str(error) == "native_draft_revision_conflict"
    else:
        raise AssertionError("manual draft edit was not detected")
    if not SKIP_MAINTENANCE:
        subprocess.run(
            [
                "docker",
                "exec",
                "--user",
                "www-data",
                CONTAINER,
                "php",
                "maintenance/run.php",
                "runJobs",
                "--maxjobs",
                "1000",
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
    cargo = api.get(
        action="cargoquery",
        tables="SFFProductIndex",
        fields="_pageName=title",
        limit=500,
    )["cargoquery"]
    assert all(not row["title"]["title"].startswith("초안:") for row in cargo), cargo
    assert any(row["title"]["title"] == prepared["page_title"] for row in cargo), cargo
    print(
        json.dumps(
            {
                "mediawiki": "1.45.3",
                "published_revision": result["revision_id"],
                "draft_revision": native["revision_id"],
                "duplicate_publication": False,
                "manual_edit_observed": True,
                "draft_conflict_detected": True,
                "cargo_excludes_drafts": True,
                "native_and_publication_lost_responses_recovered": lose_responses,
                "native_url": native["url"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

"""Actual PageForms edit retains provenance metadata and invalidates old facts."""

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlencode

import mwparserfromhell

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.cli.install_native_wiki import plan_pages  # noqa: E402
from app.integrations.mediawiki.api import WikiApi  # noqa: E402
from app.integrations.mediawiki.revisions import get_page_snapshot, update_page  # noqa: E402
from app.products.linking import current_infobox  # noqa: E402
from app.products.wiki_record import read  # noqa: E402
from app.services.auth import wiki_clientlogin  # noqa: E402

assert os.environ["MW_PUBLIC_URL"].startswith("http://127.0.0.1:"), "fixture only"
login = wiki_clientlogin("NativeAdmin", "NativeFixturePassword123")
api = WikiApi(cookies=login.cookies)
pages = api.get(
    action="cargoquery", tables="SFFProductIndex", fields="_pageName=title", limit=100
)["cargoquery"]
target = next(
    row["title"]["title"] for row in pages if row["title"]["title"].startswith("Maker")
)
before = get_page_snapshot(target, wiki_cookies=login.cookies)
fields = current_infobox(before.wikitext, "Case")
title = "Form:SFFWiki Case"
form = get_page_snapshot(title, wiki_cookies=login.cookies)
text = plan_pages(lambda t: get_page_snapshot(t, wiki_cookies=login.cookies))[title]
update_page(
    title,
    text,
    base_revision_id=form.revision_id,
    summary="Validation form metadata preservation",
    wiki_cookies=login.cookies,
    wiki_username=login.username,
)
response = api.post(
    action="pfautoedit",
    form="SFFWiki Case",
    target=target,
    query=urlencode({"Case[부피]": "12.35 L"}),
    token=api.token("csrf"),
)
assert "error" not in response, response
after = get_page_snapshot(target, wiki_cookies=login.cookies)
edited = current_infobox(after.wikitext, "Case")
assert edited["부피"] == "12.35 L", response
assert edited["정규화 사양"] == fields["정규화 사양"]
assert edited["문서 상태"] == fields["문서 상태"]
assert read(after, {"category": "case"})["record"]["fields"]["volume"]["value"] == 12.35


def body(text):
    code = mwparserfromhell.parse(text)
    code.remove(code.filter_templates(recursive=False)[0])
    return str(code).strip()


assert body(before.wikitext) == body(after.wikitext)
print(
    json.dumps(
        {
            "pageforms_edit_confirmed": True,
            "projection_metadata_preserved": True,
            "document_status_preserved": True,
            "body_preserved": True,
            "volume": 12.35,
            "wiki_revision": after.revision_id,
        }
    )
)

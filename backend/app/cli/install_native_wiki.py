"""Reviewable MediaWiki Cargo/PageForms installer. Default is a read-only plan."""

import argparse
import json
import os

from app.core.config import settings
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.revisions import create_page, get_page_snapshot, update_page
from app.products.infobox import template_params
from app.products.schema import CATEGORIES
from app.services.auth import wiki_clientlogin


def plan_pages(snapshot_for):
    pages = {
        "틀:제품 색인": "<noinclude>{{#cargo_declare:_table=SFFProductIndex|Template=String|Category=String|PageRevision=Integer}}</noinclude>"
    }
    for category, schema in CATEGORIES.items():
        name = schema["template"]
        title = "틀:" + name
        old = snapshot_for(title)
        hook = "<!-- sffwiki:native-index -->"
        if old.exists and hook not in old.wikitext:
            store = (
                "<includeonly>{{#ifeq:{{NAMESPACENUMBER}}|0|{{#cargo_store:_table=SFFProductIndex|Template="
                + name
                + "|Category="
                + category
                + "|PageRevision={{REVISIONID}}}}}}</includeonly>"
            )
            pages[title] = (
                hook
                + "\n<noinclude>{{#cargo_attach:_table=SFFProductIndex}}</noinclude>\n<includeonly>{{#default_form:SFFWiki "
                + name
                + "}}</includeonly>\n"
                + store
                + "\n"
                + old.wikitext
            )
        form = [
            "<noinclude>위키 인포박스 편집 양식입니다.</noinclude><includeonly>",
            "{{{for template|" + name + "}}}",
        ]
        for param in template_params(category):
            if param in {"정규화 사양", "문서 상태"}:
                form.append("{{{field|" + param + "|hidden}}}")
                continue  # Preserve metadata without exposing derived JSON as a human input.
            form.extend(
                [
                    "; " + param,
                    "{{{field|"
                    + param
                    + "|input type="
                    + ("textarea" if param == "SKU 사양" else "text")
                    + "}}}",
                ]
            )
        form.extend(
            [
                "{{{end template}}}",
                "{{{standard input|free text|rows=20}}}",
                "{{{standard input|save}}}",
                "{{{standard input|preview}}}",
                "</includeonly>",
            ]
        )
        pages["Form:SFFWiki " + name] = "\n".join(form)
    return pages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--phase", choices=("declare", "connect"), default="connect")
    parser.add_argument("--target", required=True, help="Exact MW_PUBLIC_URL")
    args = parser.parse_args()
    if args.target.rstrip("/") != settings.MW_PUBLIC_URL.rstrip("/"):
        raise SystemExit("target does not match MW_PUBLIC_URL")
    cookies, username = {}, ""
    if args.apply:
        username = os.environ["MW_NATIVE_USERNAME"]
        login = wiki_clientlogin(username, os.environ["MW_NATIVE_PASSWORD"])
        cookies = login.cookies
    api = WikiApi(cookies=cookies)
    capabilities = api.get(action="query", meta="siteinfo", siprop="extensions|namespaces")
    extensions = {item["name"] for item in capabilities["query"]["extensions"]}
    if not {"Cargo", "PageForms", "TemplateData"} <= extensions:
        raise SystemExit("required MediaWiki extensions are missing")
    pages = plan_pages(lambda title: get_page_snapshot(title, wiki_cookies=cookies))
    if args.phase == "declare":
        pages = {"틀:제품 색인": pages["틀:제품 색인"]}
    elif args.apply:
        # Attach only after Cargo's physical table exists. Otherwise Cargo cannot
        # register the attached templates during their first parse.
        api.get(action="cargoquery", tables="SFFProductIndex", fields="_pageName=title", limit=1)
    results = []
    for title, text in pages.items():
        current = get_page_snapshot(title, wiki_cookies=cookies)
        result = {
            "title": title,
            "base_revision_id": current.revision_id,
            "changed": current.wikitext != text,
            "proposed_wikitext": text,
        }
        if args.apply and result["changed"]:
            options = {
                "summary": "문서 자동화 위키 색인·편집 양식 연결",
                "wiki_cookies": cookies,
                "wiki_username": username,
            }
            saved = (
                update_page(title, text, base_revision_id=current.revision_id, **options)
                if current.exists
                else create_page(title, text, **options)
            )
            result["revision_id"] = saved.revision_id
        results.append(result)
    print(json.dumps({"applied": args.apply, "pages": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

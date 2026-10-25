"""MediaWiki-native previews and public draft namespace capability checks."""

from app.integrations.mediawiki.api import WikiApi


def require_draft_namespace(cookies):
    data = WikiApi(cookies=cookies).get(action="query", meta="siteinfo", siprop="namespaces")
    namespaces = data.get("query", {}).get("namespaces", {})
    namespaces = namespaces.values() if isinstance(namespaces, dict) else namespaces
    if not any(n.get("id") == 118 and (n.get("name") or n.get("*")) == "초안" for n in namespaces):
        raise ValueError("mediawiki_draft_namespace_unavailable")


def preview(title, text, cookies, current_revision_id=None):
    api = WikiApi(cookies=cookies, timeout=30)
    parsed = api.post(
        action="parse", title=title, text=text, contentmodel="wikitext", prop="text|parsewarnings"
    )
    compared = api.post(
        action="compare",
        **(
            {"fromrev": current_revision_id}
            if current_revision_id
            else {"fromtext": "", "fromtitle": title}
        ),
        toslots="main",
        **{"totext-main": text, "tocontentmodel-main": "wikitext"},
        totitle=title,
        prop="diff",
    )
    return {
        "rendered_html": parsed["parse"]["text"],
        "diff_html": compared["compare"]["body"],
        "parse_warnings": parsed["parse"].get("parsewarnings", []),
        "preview_backend": "mediawiki",
    }

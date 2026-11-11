"""MediaWiki parser previews and revision comparisons."""

from app.integrations.mediawiki.api import WikiApi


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

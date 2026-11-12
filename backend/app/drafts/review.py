"""Private browser review: render through MediaWiki and save immutable draft versions."""

from __future__ import annotations

from html import escape
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from app.core.errors import AppError
from app.drafts import management as draft_management
from app.drafts import service as drafts
from app.integrations.mediawiki import WikiApi
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.urls import page_url
from app.publication import attempts as publication_attempts


def require_version(principal, draft_id: str, expected_hash: str) -> dict:
    draft = draft_management.require_draft(principal, draft_id)
    if draft["content_hash"] != expected_hash:
        raise AppError("draft_version_conflict")
    return draft


def render(draft: dict, wiki_cookies: dict, wikitext: str | None = None) -> dict:
    text = draft["wikitext"] if wikitext is None else wikitext
    # POST keeps private text out of access-log URLs. This parses only; it never edits a page.
    payload = (
        WikiApi(cookies=wiki_cookies)
        .post(
            action="parse",
            title=draft["page_title"],
            text=text,
            contentmodel="wikitext",
            prop="text|headhtml|categorieshtml",
            useskin="vector-2022",
            preview=True,
            disableeditsection=True,
            disablelimitreport=True,
        )
        .get("parse", {})
    )
    if not isinstance(payload.get("text"), str):
        raise WikiApiError("위키 미리보기 응답에 본문이 없습니다.", code="invalid_preview")
    return {
        "draft_id": draft["draft_id"],
        "content_hash": drafts.content_hash(text),
        "document": _document(draft["page_title"], payload),
    }


def _document(title: str, parsed: dict) -> str:
    """Retain wiki styles, isolate the result, and omit executable wiki/skin scripts."""
    base = page_url(title)
    public = urlsplit(base)
    origin = f"{public.scheme}://{public.netloc}"
    head = BeautifulSoup(parsed.get("headhtml", ""), "html.parser")
    styles = []
    for link in head.select('link[rel~="stylesheet"][href]'):
        href = urljoin(base, link["href"])
        target = urlsplit(href)
        if (target.scheme, target.netloc) == (public.scheme, public.netloc):
            styles.append(f'<link rel="stylesheet" href="{escape(href, quote=True)}">')
    styles.extend(str(tag) for tag in head.find_all("style"))
    body_classes = (
        " ".join(head.body.get("class", [])) if head.body else "skin-vector skin-vector-2022"
    )
    content = BeautifulSoup(parsed["text"] + parsed.get("categorieshtml", ""), "html.parser")
    for tag in content.find_all(
        ["script", "iframe", "object", "embed", "form", "base", "meta", "link"]
    ):
        tag.decompose()
    for tag in content.find_all(True):
        for name in list(tag.attrs):
            if name.lower().startswith("on") or name.lower() in {"srcdoc", "action", "formaction"}:
                del tag[name]
        for name in ("href", "src", "poster"):
            value = tag.get(name)
            if not value:
                continue
            if name == "href" and value.startswith("#"):
                # srcdoc inherits the parent URL as its base; plain # links would
                # otherwise navigate the frame back to the draft-management app.
                tag[name] = "about:srcdoc" + value
                continue
            absolute = urljoin(base, value)
            if urlsplit(absolute).scheme not in {"http", "https"}:
                del tag[name]
            else:
                tag[name] = absolute
        if tag.get("srcset"):
            tag["srcset"] = ", ".join(
                " ".join([urljoin(base, parts[0]), *parts[1:]])
                for item in tag["srcset"].split(",")
                if (parts := item.split())
                and urlsplit(urljoin(base, parts[0])).scheme in {"http", "https"}
            )
        if tag.name == "a" and tag.get("href", "").startswith(("http://", "https://")):
            tag["target"] = "_blank"
            tag["rel"] = "noopener noreferrer"
    policy = (
        f"default-src 'none'; script-src 'none'; style-src {origin} 'unsafe-inline'; "
        f"img-src https: http: data:; font-src {origin} data:; "
        "base-uri 'none'; form-action 'none'; frame-src 'none'"
    )
    return (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="referrer" content="no-referrer">'
        f'<meta http-equiv="Content-Security-Policy" content="{escape(policy, quote=True)}">'
        f"<title>{escape(title)} — 비공개 초안 미리보기</title>"
        + "".join(styles)
        + "<style>body{margin:0;background:#fff;color:#202122}main.mw-body{margin:0;padding:1.5rem;min-width:0;border:0}"
        ".vector-body{font-size:1rem}img{max-width:100%;height:auto}.mw-body-content{overflow-wrap:anywhere}"
        ".mw-parser-output{display:flow-root}table{max-width:100%}"
        '@media(max-width:600px){.mw-parser-output>table[style*="float"]{float:none!important;clear:both!important;margin:0 auto 1rem!important}}</style>'
        + f'</head><body class="{escape(body_classes, quote=True)}"><main class="mw-body">'
        + f'<h1 class="firstHeading mw-first-heading">{escape(title)}</h1>'
        + f'<div id="bodyContent" class="vector-body"><div id="mw-content-text" class="mw-body-content">{content}</div></div>'
        + "</main></body></html>"
    )


def save_edit(
    principal, draft_id: str, expected_hash: str, text: str, wiki_cookies: dict, key: str
) -> dict:
    from app.drafts import saving

    parent = require_version(principal, draft_id, expected_hash)
    if not text.strip():
        raise AppError("empty_draft")
    if parent["status"] == "published":
        raise AppError("published_draft_immutable")
    if publication_attempts.active_attempt(draft_id, principal):
        raise AppError("publication_in_progress")
    current = drafts.get_page_snapshot(parent["page_title"], wiki_cookies=wiki_cookies)
    # Old policy can be revalidated during saving, but a changed base must never be silently rebased.
    if (
        parent["mode"] == "new"
        and current.exists
        or parent["mode"] == "edit"
        and (not current.exists or current.revision_id != parent["base_revision_id"])
    ):
        raise AppError("stale_draft")
    result = saving.save_draft(
        principal,
        wiki_cookies,
        page_title=parent["page_title"],
        mode=parent["mode"],
        template_name=parent["template_name"] or "",
        full_wikitext=text,
        base_revision_id=parent["base_revision_id"],
        source_draft_id=draft_id,
        expected_content_hash=expected_hash,
        idempotency_key=key,
    )
    if not result.get("saved"):
        raise ValueError(result.get("error_code") or "draft_save_failed")
    return result

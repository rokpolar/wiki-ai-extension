"""Main-namespace document verification and catalog discovery."""

from __future__ import annotations

from typing import cast
from urllib.parse import urlencode

import httpx

from ..domain.models import (
    CaseSpec,
    WikiPageVerification,
    WikiSearchItem,
    WikiSearchResponse,
    WikiModelAuditItem,
    WikiModelAuditResponse,
)
from ..domain.wiki_titles import _BLOCKED, build_wiki_page_url, clean_title  # noqa: F401  (re-exported)
from .sffwiki_parser import _norm, _sanitize_wiki_url

_REQUIRED = "모델을 제출하려면 먼저 SFFWiki 문서를 작성해야 합니다."
_UNAVAILABLE = "SFFWiki 문서 존재 여부를 확인할 수 없습니다."


def build_wiki_create_url(title: str) -> str:
    return build_wiki_page_url(title) + "?action=edit"


def _safe_url(url):
    try:
        return _sanitize_wiki_url(url)
    except ValueError:
        return None


def _records(cat, category):
    if category in (None, "case"):
        yield from cat.cases
    target = "cooler" if category == "aio" else category
    for part in cat.parts:
        if target is None or part.category == target:
            yield part


def _keys(item):
    return [_norm(v) for v in (item.wikiTitle, *item.wikiAliases, item.name, item.id) if v]


def _match(cat, title, category):
    key = _norm(title)
    items = [item for item in _records(cat, category) if not item.isGeneric]
    if not key:
        return None
    return next((item for item in items if item.wikiTitle and _norm(item.wikiTitle) == key), None) or next(
        (item for item in items if key in _keys(item)), None
    )


def _metadata(item):
    if not item:
        return {}
    case = isinstance(item, CaseSpec)
    has_model = bool(item.glbUrl) if case else item.modelTier == "glb"
    return dict(
        matchedId=item.id,
        hasExistingModel=has_model,
        specs={"dimensionsMm": item.dimensionsMm} if case else item.specs.model_dump(exclude_none=True),
        existingGlbUrl=item.glbUrl if has_model else None,
        existingPreviewUrl=item.previewUrl if has_model else None,
    )


def _source(cat, item):
    return (
        "sffwiki-filter"
        if cat.source == "sffwiki+seed" or getattr(item, "source", None) == "sffwiki"
        else "seed"
    )


class WikiPageVerifier:
    def __init__(self, settings, adapter, http_get=None):
        self.api = settings.SFFWIKI_MEDIAWIKI_API_URL
        self.adapter = adapter
        self.http_get = http_get or self._get

    @staticmethod
    def _get(url):
        response = httpx.get(url, timeout=4)
        response.raise_for_status()
        return response.json()

    def _query(self, **params):
        return self.http_get(
            self.api + ("&" if "?" in self.api else "?") + urlencode(dict(params, format="json"))
        )

    def verify_page(self, title, category=None) -> WikiPageVerification:
        title = clean_title(title)
        cat = self.adapter.get_catalog()
        item = _match(cat, title, category)
        live = cat.source == "sffwiki+seed"

        def missing(source, reason=_REQUIRED):
            return WikiPageVerification(
                exists=False,
                wikiTitle=title,
                source=source,
                reason=reason,
                createUrl=build_wiki_create_url(title),
            )

        def found(source, canonical, url, match):
            kind = ("case" if isinstance(match, CaseSpec) else "part") if match else None
            return WikiPageVerification(
                exists=True,
                source=source,
                wikiTitle=canonical,
                matchedKind=kind,
                wikiUrl=_safe_url(url) or build_wiki_page_url(canonical),
                **self._existing(_metadata(match), match),
            )

        if self.api:
            def _fetch_mw_page(query_title: str):
                result = self._query(
                    action="query",
                    titles=query_title,
                    redirects=1,
                    prop="info",
                    inprop="url",
                    formatversion=2,
                )
                return result["query"]["pages"][0]

            try:
                page = _fetch_mw_page(title)
            except Exception:
                return missing("mediawiki", _UNAVAILABLE)

            if not isinstance(page, dict) or not isinstance(page.get("ns"), int):
                return missing("mediawiki", _UNAVAILABLE)
            if page["ns"] != 0 or page.get("invalid"):
                raise ValueError("SFFWiki 일반 문서만 사용할 수 있습니다.")
            if page.get("missing"):
                # Fallback for case-only MediaWiki title mismatches (e.g., DEEPCOOL vs DeepCool)
                try:
                    hits = self._query(action="opensearch", search=title, namespace=0, limit=5)
                    candidates = hits[1] if isinstance(hits, list) and len(hits) > 1 and isinstance(hits[1], list) else []
                    case_match = next(
                        (c for c in candidates if isinstance(c, str) and _norm(c) == _norm(title) and c != title),
                        None,
                    )
                    if case_match:
                        page = _fetch_mw_page(case_match)
                except Exception:
                    pass

            if not isinstance(page, dict) or not isinstance(page.get("ns"), int):
                return missing("mediawiki", _UNAVAILABLE)
            if page["ns"] != 0 or page.get("invalid"):
                raise ValueError("SFFWiki 일반 문서만 사용할 수 있습니다.")
            if page.get("missing"):
                return missing("mediawiki")
            if not isinstance(page.get("pageid"), int) or page["pageid"] <= 0:
                return missing("mediawiki", _UNAVAILABLE)
            try:
                canonical = clean_title(cast(str, page.get("title")))
            except ValueError:
                return missing("mediawiki", _UNAVAILABLE)
            return found(
                "mediawiki",
                canonical,
                page.get("fullurl") or page.get("canonicalurl"),
                item if item and item.wikiTitle and _norm(item.wikiTitle) == _norm(canonical)
                else _match(cat, canonical, category) or item,
            )
        if item and item.wikiTitle:
            return found(_source(cat, item), clean_title(item.wikiTitle), item.wikiUrl, item)
        return missing("sffwiki-filter" if live else "offline")

    def _existing(self, meta: dict, item) -> dict:
        """Fill the current model preview and the latest approved render job for update flows."""
        if not meta.get("hasExistingModel"):
            return meta
        if not meta.get("existingPreviewUrl"):
            try:
                meta["existingPreviewUrl"] = self.adapter._resolve_asset_meta(meta["existingGlbUrl"])[1]
            except Exception:
                pass
        store = getattr(self.adapter, "submission_store", None)
        if store is not None:
            try:
                latest = store.latest_approved_for_titles(_keys(item), meta["existingGlbUrl"])
            except Exception:
                latest = None
            if latest is not None:
                meta["existingRenderJobId"] = latest.renderJobId
        return meta

    def search_pages(self, q="", category=None, limit=15) -> WikiSearchResponse:
        cat = self.adapter.get_catalog()
        needle = _norm(q)
        items = []
        for item in _records(cat, category):
            if not item.wikiTitle or not any(needle in key for key in _keys(item)):
                continue
            case = isinstance(item, CaseSpec)
            items.append(
                WikiSearchItem(
                    wikiTitle=item.wikiTitle,
                    wikiUrl=_safe_url(item.wikiUrl) or build_wiki_page_url(item.wikiTitle),
                    kind="case" if case else "part",
                    category="case" if case else item.category,
                    brand=item.brand,
                    source=_source(cat, item),
                    **_metadata(item),
                )
            )

        def rank(i):
            title = _norm(i.wikiTitle)
            return (title != needle, not title.startswith(needle), i.hasExistingModel, title)

        items.sort(key=rank)
        if self.api and q.strip():
            seen = {_norm(i.wikiTitle) for i in items}
            try:
                titles = self._query(action="opensearch", search=q.strip(), namespace=0, limit=limit)[1]
            except Exception:
                titles = []
            for raw in titles if isinstance(titles, list) else []:
                try:
                    title = clean_title(raw)
                except ValueError:
                    continue
                if _norm(title) not in seen:
                    items.append(
                        WikiSearchItem(
                            wikiTitle=title,
                            wikiUrl=build_wiki_page_url(title),
                            kind="page",
                            category=category,
                            source="mediawiki",
                        )
                    )
                    seen.add(_norm(title))
        return WikiSearchResponse(items=items[:limit])

    def audit_models(self, live=False) -> WikiModelAuditResponse:
        items = []
        for item in _records(self.adapter.get_catalog(), None):
            case = isinstance(item, CaseSpec)
            if item.isGeneric or not (item.glbUrl if case else item.modelTier == "glb"):
                continue
            valid = bool(
                (item.wikiTitle or "").strip()
                and item.wikiUrl
                and item.wikiUrl.startswith("https://")
                and _safe_url(item.wikiUrl)
            )
            if valid and live and self.api:
                page = self.verify_page(item.wikiTitle)
                valid = page.exists and page.source == "mediawiki"
            items.append(
                WikiModelAuditItem(
                    id=item.id,
                    kind="case" if case else "part",
                    wikiTitle=item.wikiTitle,
                    wikiUrl=item.wikiUrl,
                    valid=valid,
                )
            )
        count = sum(i.valid for i in items)
        return WikiModelAuditResponse(
            totalModels=len(items),
            validModels=count,
            missingWikiCount=len(items) - count,
            allLinked=count == len(items),
            items=items,
        )

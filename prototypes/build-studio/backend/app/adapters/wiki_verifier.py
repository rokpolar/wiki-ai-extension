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
    catalog_category,
)
from ..domain.wiki_titles import _BLOCKED, build_wiki_page_url, clean_title  # noqa: F401  (re-exported)
from ..domain.wiki_titles import DEFAULT_SITE_URL, clean_product_title, title_key
from .sffwiki_parser import _norm, _sanitize_wiki_url
from .wiki_auth import mediawiki_headers, site_url
from .wiki_identity import (
    WikiLookupFailed,
    WikiPageIdentity,
    WikiPageIndex,
    query_result,
    split_redirects,
    trace_former_titles,
)

_REQUIRED = "모델을 제출하려면 먼저 SFFWiki 문서를 작성해야 합니다."
_UNAVAILABLE = "SFFWiki 문서 존재 여부를 확인할 수 없습니다."


class NotAnArticle(ValueError):
    """The title belongs to a namespace that holds no product documents."""


def build_wiki_create_url(title: str, site: str = DEFAULT_SITE_URL) -> str:
    return build_wiki_page_url(title, site) + "?action=edit"


def _safe_url(url):
    try:
        return _sanitize_wiki_url(url)
    except ValueError:
        return None


def _records(cat, category):
    if category in (None, "case"):
        yield from cat.cases
    target = catalog_category(category) if category else None
    for part in cat.parts:
        if target is None or part.category == target:
            yield part


def _keys(item):
    return [_norm(v) for v in (item.wikiTitle, *item.wikiAliases, item.name, item.id) if v]


def _match(cat, title, category):
    key = _norm(title)
    items = [item for item in _records(cat, category) if not item.isGeneric and not item._wiki_detached]
    if not key:
        return None
    exact = title_key(title)
    for names in (lambda i: [i.wikiTitle], lambda i: i.wikiAliases):
        if item := next((i for i in items if exact in (title_key(name) for name in names(i) if name)), None):
            return item
    return next((item for item in items if item.wikiTitle and _norm(item.wikiTitle) == key), None) or next(
        (item for item in items if key in _keys(item)), None
    )


def _match_page(cat, page: WikiPageIdentity, requested, category):
    """The catalog item of a looked-up page; an item recorded for another page id never matches."""
    items = [item for item in _records(cat, category) if not item.isGeneric]
    if item := next((i for i in items if i._wiki_page_id == page.page_id), None):
        return item
    former = {title_key(title) for title in page.former_titles}
    for item in (
        _match(cat, page.title, category),
        next((i for i in items if former & {title_key(t) for t in (i.wikiTitle, *i.wikiAliases) if t}), None),
        requested,
    ):
        if item is not None and not item._wiki_page_id:
            return item
    return None


def _metadata(item, category=None):
    """What the catalog knows; the existing model is the radiator when that is what ``category`` asks about."""
    if not item:
        return {}
    case = isinstance(item, CaseSpec)
    radiator = category == "aio_rad" and not case
    glb_url = item.radiatorGlbUrl if radiator else item.glbUrl
    has_model = bool(glb_url)
    return dict(
        matchedId=item.id,
        hasExistingModel=has_model,
        specs={"dimensionsMm": item.dimensionsMm} if case else item.specs.model_dump(exclude_none=True),
        existingGlbUrl=glb_url or None,
        # A part has one preview, which shows the waterblock once there is one.
        existingPreviewUrl=item.previewUrl if has_model and not (radiator and item.glbUrl) else None,
    )


def _wiki_dimensions(item) -> list[float] | None:
    """Dimensions the wiki or the curated catalog states; never those measured from the model itself."""
    if item is None:
        return None
    if isinstance(item, CaseSpec):
        return None if item._measured_axes else item.dimensionsMm or None
    return [value for axis, value in zip(("widthMm", "lengthMm", "heightMm"), item.specs.dimensions_wdh())
            if value and axis not in item._measured_axes] or None


def _source(cat, item):
    return (
        "sffwiki-filter"
        if cat.source == "sffwiki+seed" or getattr(item, "source", None) == "sffwiki"
        else "seed"
    )


class WikiPageVerifier:
    def __init__(self, settings, adapter, http_get=None):
        self.settings = settings
        self.site = site_url(settings)
        self.api = settings.SFFWIKI_MEDIAWIKI_API_URL
        self.adapter = adapter
        self.http_get = http_get or self._get
        self.pages = WikiPageIndex(self._query, settings.SFFWIKI_CACHE_TTL_SEC) if self.api else None

    def _get(self, url):
        response = httpx.get(url, timeout=4, headers=mediawiki_headers(self.settings, url))
        response.raise_for_status()
        return response.json()

    def _query(self, **params):
        return self.http_get(
            self.api + ("&" if "?" in self.api else "?") + urlencode(dict(params, format="json"))
        )

    def _fetch_page(self, title: str) -> tuple[dict, list[dict]]:
        payload = self._query(
            action="query",
            titles=title,
            redirects=1,
            prop="info|redirects",
            inprop="url",
            rdnamespace=0,
            rdlimit="max",
            rdprop="pageid|title|fragment",
            formatversion=2,
        )
        page = query_result(payload)["pages"][0]
        if not isinstance(page, dict) or not isinstance(page.get("ns"), int):
            raise WikiLookupFailed("unexpected MediaWiki page")
        if page["ns"] != 0 or page.get("invalid"):
            raise NotAnArticle("SFFWiki 일반 문서만 사용할 수 있습니다.")
        if payload.get("continue"):
            raise WikiLookupFailed("too many redirects to list")
        return page, page.get("redirects") or []

    def identify_page(self, title: str, *, trace: bool = False) -> WikiPageIdentity:
        """Ask the wiki which page ``title`` is now; ``trace`` also follows chains of redirects back.

        Raises ValueError for unusable titles and WikiLookupFailed whenever the answer is not certain.
        """
        title = clean_product_title(title)
        if not self.api:
            return WikiPageIdentity("unchecked", title)
        try:
            page, rows = self._fetch_page(title)
            if page.get("missing"):
                # Fallback for case-only MediaWiki title mismatches (e.g., DEEPCOOL vs DeepCool)
                hits = self._query(action="opensearch", search=title, namespace=0, limit=5)
                candidates = hits[1] if isinstance(hits, list) and len(hits) > 1 and isinstance(hits[1], list) else []
                case_match = next(
                    (c for c in candidates if isinstance(c, str) and _norm(c) == _norm(title) and c != title), None)
                if case_match:
                    page, rows = self._fetch_page(case_match)
            if page.get("missing"):
                return WikiPageIdentity("missing", title)
            page_id = page.get("pageid")
            if type(page_id) is not int or page_id <= 0:
                raise WikiLookupFailed("page without an id")
            try:
                canonical = clean_title(cast(str, page.get("title")))
            except ValueError as exc:
                raise WikiLookupFailed("unusable canonical title") from exc
            try:
                clean_product_title(canonical)
            except ValueError as exc:
                raise NotAnArticle(str(exc)) from exc
            former, other = (trace_former_titles(self._query, page_id, canonical, rows) if trace
                             else split_redirects(page_id, rows))
        except (NotAnArticle, WikiLookupFailed):
            raise
        except Exception as exc:
            raise WikiLookupFailed(type(exc).__name__) from exc
        return WikiPageIdentity("found", canonical, page_id, page.get("fullurl") or page.get("canonicalurl"),
                                tuple(former), tuple(other))

    def verify_page(self, title, category=None) -> WikiPageVerification:
        title = clean_product_title(title)
        cat = self.adapter.get_catalog()
        item = _match(cat, title, category)
        live = cat.source == "sffwiki+seed"

        def missing(source, reason=_REQUIRED, **known):
            return WikiPageVerification(
                exists=False,
                wikiTitle=title,
                source=source,
                reason=reason,
                createUrl=build_wiki_create_url(title, self.site),
                **known,
            )

        def found(source, canonical, url, match):
            kind = ("case" if isinstance(match, CaseSpec) else "part") if match else None
            page = WikiPageVerification(
                exists=True,
                source=source,
                wikiTitle=canonical,
                matchedKind=kind,
                wikiUrl=_safe_url(url) or build_wiki_page_url(canonical, self.site),
                **self._existing(_metadata(match, category)),
            )
            page._wiki_dimensions = _wiki_dimensions(match)
            page._specs_unavailable = cat._incomplete
            return page

        if self.api:
            try:
                page = self.identify_page(title)
            except WikiLookupFailed:
                # An outage says nothing about the page, but a model the catalog knows is still there.
                return missing("mediawiki", _UNAVAILABLE, **_metadata(item, category))
            if page.status == "missing":
                result = missing("mediawiki")
            else:
                result = found("mediawiki", page.title, page.url, _match_page(cat, page, item, category))
            result._identity = page
            return result
        if item and item.wikiTitle:
            result = found(_source(cat, item), clean_title(item.wikiTitle), item.wikiUrl, item)
            result._identity = WikiPageIdentity("unchecked", result.wikiTitle)
            return result
        result = missing("sffwiki-filter" if live else "offline")
        result._identity = WikiPageIdentity("unchecked", title)
        return result

    def _existing(self, meta: dict) -> dict:
        """Fill the preview and the render job of the model being served, for update flows."""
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
                serving = store.approved_for_glb(meta["existingGlbUrl"])
            except Exception:
                serving = None
            if serving is not None:
                meta["existingRenderJobId"] = serving.renderJobId
                meta["existingPreviewUrl"] = meta.get("existingPreviewUrl") or serving.publishedPreviewUrl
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
                    wikiUrl=_safe_url(item.wikiUrl) or build_wiki_page_url(item.wikiTitle, self.site),
                    kind="case" if case else "part",
                    category="case" if case else item.category,
                    brand=item.brand,
                    source=_source(cat, item),
                    **_metadata(item, category),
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
                            wikiUrl=build_wiki_page_url(title, self.site),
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

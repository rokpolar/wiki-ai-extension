"""Compare product titles and infobox candidates; a score does not authorize editing. Only a
unique full normalized name or model-number match is exact_match. Token coverage gathers
probable candidates only. Do not merge manufacturer or revision conflicts. Final identity
requires checking Wiki content against official sources.
"""

from __future__ import annotations

import re

import mwparserfromhell

from app.core.titles import template_key
from app.products.infobox import category_for_template
from app.products.normalize import canonical_product_id, identity_key, normalize_sku, query_recall
from app.products.page_identity import strip_maker
from app.products.projection import PARAMETER, load_projection
from app.products.revision_boxes import name_key, page_boxes, revision_id
from app.products.schema import CATEGORIES
from app.wikitext.infobox import params_of

PROBABLE_MIN = 0.55

_NAME_FIELDS = ("이름", "제품명")
_MAKER_FIELDS = ("제조사",)
_SKU_FIELDS = ("모델번호", "모델명", "모델", "SKU", "제품코드", "제품 코드", "제조사 제품 코드")

# Full desktop CPU names only. A family label, arbitrary number or partial
# alias is not evidence that two pages describe different products.
_CPU_MODELS = (
    ("amd", "ryzen", r"(?:amd)?ryzen([3579])([1-9][0-9]{3}(?:x3d|xt|[xgf])?)"),
    ("intel", "core", r"(?:intel)?corei([3579])([1-9][0-9]{2,4}(?:kf|ks|xe|[kftxs])?)"),
    ("intel", "coreultra", r"(?:intel)?coreultra([3579])([1-9][0-9]{2}(?:kf|[kft])?)"),
)


def _cpu_model(name):
    key = identity_key(name)
    for maker, family, pattern in _CPU_MODELS:
        if match := re.fullmatch(pattern, key):
            return maker, family, *match.groups()
    return None


def _distinct_cpu_model(requested, manufacturer, title, page_name):
    query = _cpu_model(requested)
    title_model = _cpu_model(title)
    body_model = _cpu_model(page_name)
    # A contradictory or unrecognized infobox must remain unresolved. Preserve
    # title/body exact-match precedence for repairing an existing article.
    return bool(
        query
        and identity_key(manufacturer) == query[0]
        and title_model
        and title_model == body_model
        and title_model[3] != query[3]
    )


def _infobox(wikitext: str) -> tuple[str, dict[str, str]]:
    allowed = {spec["template"].casefold() for spec in CATEGORIES.values()}
    for template in mwparserfromhell.parse(wikitext or "").filter_templates(recursive=False):
        name = template_key(template.name)
        if name in allowed:
            return name, params_of(template)
    return "", {}


def _revisions(wikitext: str, template: str) -> list[dict]:
    """The hardware revisions a page lists, one per infobox, in page order, each with the
    hardware revision the page is read as binding it to. Only a valid page of one product's
    revisions lists any.
    """
    from types import SimpleNamespace

    from app.products.wiki_record import read

    page = page_boxes(wikitext)
    category = category_for_template(template)
    if not page.has_revisions or page.category != category:
        return []
    observed = read(SimpleNamespace(wikitext=wikitext, revision_id=None), {"category": category})
    return [
        {"label": box["name"], "hardware_revision": box["hardware_revision"]}
        for box in observed["infoboxes"]
    ]


def _product_id(template: str, fields: dict[str, str], page_name: str, page_maker: str) -> str:
    """The Product ID a page stores, else the one its identity derives."""
    stored = load_projection(fields.get(PARAMETER), {})
    identity = stored.get("identity") if isinstance(stored, dict) else None
    if isinstance(identity, dict) and identity.get("product_id"):
        return str(identity["product_id"])
    category = category_for_template(template)
    model = strip_maker(identity_key(page_name), page_maker)
    return canonical_product_id(category or "", page_maker, model) or ""


def _field(fields: dict[str, str], names: tuple[str, ...]) -> str:
    folded = {key.casefold(): value for key, value in fields.items()}
    for name in names:
        if value := folded.get(name.casefold()):
            return value
    return ""


def _sku_conflict(requested: str, candidate_sku: str) -> bool:
    if not requested or not candidate_sku:
        return False
    return requested != candidate_sku


def score_candidate(
    candidate: dict,
    *,
    product_name: str = "",
    manufacturer: str = "",
    model_number: str = "",
) -> dict | None:
    """Score one candidate page; return None below the threshold."""
    title = candidate.get("page_title") or ""
    template_name, fields = _infobox(candidate.get("wikitext") or "")
    page_name = _field(fields, _NAME_FIELDS) or title
    page_maker = _field(fields, _MAKER_FIELDS)
    page_sku = normalize_sku(_field(fields, _SKU_FIELDS))
    requested_sku = normalize_sku(model_number)
    matched_by: list[str] = []

    sku_hit = bool(requested_sku) and requested_sku in {page_sku, normalize_sku(title)}
    revisions = _revisions(candidate.get("wikitext") or "", template_name) if template_name else []
    candidate_name = " ".join(
        part for part in (title, page_name, *(r["label"] for r in revisions)) if part
    )
    recall = query_recall(product_name, candidate_name) if product_name else 0.0

    def model_key(name):
        # Search and submission share one manufacturer-prefix rule (page_identity).
        return strip_maker(identity_key(name), manufacturer)

    name_equal = bool(product_name) and any(
        model_key(product_name) == model_key(name) for name in (title, page_name)
    )
    title_equal = bool(product_name) and model_key(product_name) == model_key(title)
    # A query that names a hardware revision of this page's model is about this page.
    # The title stands for the model only when it names the model the infoboxes name.
    # Labels compare as the page compares them, in any script (初期, 改良).
    revision_names = [page_name] + ([title] if model_key(title) == model_key(page_name) else [])

    def revision_key(name):
        return strip_maker(name_key(name), manufacturer)

    named = next(
        (
            r
            for r in revisions
            if product_name
            and revision_key(product_name)
            in {revision_key(f"{name} {r['label']}") for name in revision_names}
        ),
        None,
    )
    title_equal = title_equal or named is not None
    maker_hit = bool(manufacturer) and (
        manufacturer.casefold() in title.casefold()
        or manufacturer.casefold() in page_maker.casefold()
    )

    if sku_hit:
        confidence = 0.96
        matched_by.append("model_number")
        exact = True
    elif title_equal or name_equal and not _sku_conflict(requested_sku, page_sku):
        confidence = 0.93
        matched_by.append("normalized_product_name")
        if named is not None:
            matched_by.append("hardware_revision")
        exact = True
    else:
        confidence = (0.15 if maker_hit else 0.0) + 0.85 * recall
        exact = False

    body_conflict = bool(
        manufacturer and page_maker and identity_key(manufacturer) != identity_key(page_maker)
    )
    if body_conflict and not title_equal:
        exact = False
    if not exact:
        confidence = min(confidence, 0.89)
    if maker_hit:
        matched_by.append("manufacturer")
    if product_name and recall > 0:
        matched_by.append("normalized_product_name")
    if not matched_by or confidence < PROBABLE_MIN:
        return None
    result = {
        "page_title": title,
        "confidence": round(min(confidence, 1.0), 2),
        "matched_by": list(dict.fromkeys(matched_by)),
        "exact": exact,
        "auto_edit_allowed": False,
        "identity_confirmed": False,
        "title_identity_match": title_equal,
        "body_identity_conflict": body_conflict
        or (
            title_equal
            and named is None
            and bool(page_name)
            and model_key(product_name) != model_key(page_name)
        ),
        "match_reason": "Full-title/infobox candidate; compare body and official sources before editing.",
        "distinct_cpu_model": not exact
        and not body_conflict
        and template_name == "cpu"
        and _distinct_cpu_model(product_name, manufacturer, title, _field(fields, _NAME_FIELDS)),
    }
    if revisions:
        # Each revision of a model page has its own ID under the one Product.
        product_id = _product_id(template_name, fields, page_name, page_maker)

        def listed(revision):
            label, hardware = revision["label"], revision["hardware_revision"] or revision["label"]
            return {
                "label": label,
                "revision_id": revision_id(product_id, hardware) if product_id else None,
            }

        result["revisions"] = [listed(r) for r in revisions]
        result["matched_revision"] = listed(named) if named is not None else None
    return result


def exact_candidates(scored: list[dict]) -> list[dict]:
    """Prefer full-title matches; callers must not confirm exact when several remain."""
    return [item for item in scored if item["title_identity_match"]] or [
        item for item in scored if item["exact"]
    ]


def match_products(candidates: list[dict], **query) -> dict:
    """Return one exact match and probable candidates; leave exact_match empty for tied exact
    scores.
    """
    scored = [
        item for item in (score_candidate(candidate, **query) for candidate in candidates) if item
    ]
    scored.sort(key=lambda item: item["confidence"], reverse=True)
    exacts = exact_candidates(scored)
    exact = exacts[0] if len(exacts) == 1 else None
    probable = []
    for item in scored:
        if exact and item["page_title"] == exact["page_title"]:
            continue
        probable.append({key: value for key, value in item.items() if key != "exact"})
    exact_payload = (
        None if exact is None else {key: value for key, value in exact.items() if key != "exact"}
    )
    return {"exact_match": exact_payload, "probable_matches": probable}

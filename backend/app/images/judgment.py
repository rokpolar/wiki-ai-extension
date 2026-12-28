"""Independent product, file and rights judgments."""

from __future__ import annotations

import inspect
import re

from bs4 import BeautifulSoup

import app.images.evaluation as _image_evaluation
import app.images.extract as _image_extract
import app.images.rights as _image_rights
import app.images.sources as _image_sources

JUDGMENTS = ("verified", "needs_review", "rejected")

FAILURES = (
    "search_not_performed",
    "no_candidate_found",
    "rights_unverified",
    "model_mismatch",
    "upload_failed",
    "source_unavailable",
)

HOLD_FAILURES = frozenset({"rights_unverified", "model_mismatch"})

_COLOR_WORDS = ("블랙", "화이트", "실버", "레드", "블루", "black", "white", "silver", "red", "blue")

_MODEL_TOKEN = re.compile(r"[A-Za-z0-9]+(?:[-+][A-Za-z0-9]+)+")


def identity_from(product, title=""):
    """Server-side product identity. Manufacturer is not an image rights holder."""
    product = product or {}
    if not isinstance(product, dict):
        product = {}
    number = str(product.get("model_number") or product.get("sku") or "")
    return {
        "category": str(product.get("category") or ""),
        "manufacturer": str(product.get("manufacturer") or ""),
        "model": str(product.get("model") or ""),
        "model_number": number,
        "sku": str(product.get("sku") or number),
        "hardware_revision": str(product.get("hardware_revision") or ""),
        "variant": str(product.get("variant") or ""),
        "color": str(product.get("color") or ""),
        "output": str(product.get("output") or product.get("watt") or ""),
        "series": str(product.get("series") or ""),
        "generation": str(product.get("generation") or ""),
        "title": title or "",
    }


def _clean_observed(observed):
    """Drop caller verdicts. Only fetched structure can be judged."""
    observed = dict(observed or {})
    for key in ("verified", "match_status", "rights_status", "complete", "file_status"):
        observed.pop(key, None)
    return observed


def _watts(text):
    return set(re.findall(r"(\d+)\s*w\b", text or "", re.I))


def _tiers(text):
    return {
        tier
        for tier in ("titanium", "platinum", "gold", "silver", "bronze")
        if re.search(rf"\b{tier}\b", text or "", re.I)
    }


def _generations(text):
    return {item.casefold() for item in re.findall(r"atx\s*3\.\d", text or "", re.I)}


def _identity_text(identity):
    return " ".join(
        str(identity.get(key) or "")
        for key in (
            "manufacturer",
            "model",
            "model_number",
            "hardware_revision",
            "variant",
            "sku",
            "output",
        )
    )


def _power_numbers(text):
    return set(re.findall(r"(?<!\d)(\d{3,4})(?!\d)", text or ""))


def judgment_conflicts(left, right):
    for extractor in (_watts, _tiers, _generations):
        wanted, seen = extractor(left), extractor(right)
        if wanted and seen and wanted != seen:
            return True
    wanted, seen = _power_numbers(left), _power_numbers(right)
    return bool(wanted and seen and wanted.isdisjoint(seen))


def _judge_product_match(identity, observed):
    observed = _clean_observed(observed)
    observed.pop("identity", None)
    caption = str(observed.get("caption") or "")
    structured = observed.get("structured") if isinstance(observed.get("structured"), dict) else {}
    models = [str(item) for item in observed.get("models") or [] if str(item).strip()]
    if structured.get("model_number"):
        models.append(str(structured["model_number"]))
    if structured.get("model"):
        models.append(str(structured["model"]))
    models = list(dict.fromkeys(models))
    revisions = [str(item) for item in observed.get("revisions") or [] if str(item).strip()]
    if structured.get("hardware_revision"):
        revisions.append(str(structured["hardware_revision"]))
    colors = [
        str(item)
        for item in (observed.get("colors") or structured.get("colors") or [])
        if str(item).strip()
    ]
    number = identity.get("model_number") or ""
    wanted_revision = identity.get("hardware_revision") or ""
    name = identity.get("model") or ""
    title = identity.get("title") or ""
    evidence = caption[:240]
    blob = " ".join([caption, *models, *revisions])
    name_only = (
        bool(name)
        and caption.strip() in {name, title}
        and not number
        and not observed.get("direct_product_image")
    )
    if judgment_conflicts(_identity_text(identity), blob):
        return {
            "match_status": "rejected",
            "failure_reason": "model_mismatch",
            "evidence": "출력, 등급, 세대가 이미지 설명과 다릅니다. " + evidence,
        }
    if name_only or (not models and not revisions and number and number not in caption):
        return {
            "match_status": "needs_review",
            "failure_reason": "",
            "evidence": "이미지 캡션, 구조화 데이터에 이 모델의 연결이 없습니다.",
        }
    if len(set(models)) > 1 or len(set(colors)) > 1:
        return {
            "match_status": "needs_review",
            "failure_reason": "",
            "evidence": "여러 모델 또는 색상에 공통으로 연결된 이미지입니다. " + evidence,
        }
    if len(set(colors)) == 1 and not identity.get("color"):
        return {
            "match_status": "needs_review",
            "failure_reason": "",
            "evidence": "특정 색상 이미지이며 제품 색상이 확정되지 않았습니다. " + evidence,
        }
    if (
        number
        and models
        and number not in models
        and _image_extract.compact_url_text(number) not in _image_extract.compact_url_text(blob)
    ):
        return {
            "match_status": "rejected",
            "failure_reason": "model_mismatch",
            "evidence": "이미지의 모델 번호가 제품과 다릅니다. " + evidence,
        }
    if wanted_revision and revisions and wanted_revision not in revisions:
        return {
            "match_status": "rejected",
            "failure_reason": "model_mismatch",
            "evidence": "이미지의 리비전이 제품과 다릅니다. " + evidence,
        }
    target = number or name
    linked = (
        bool(target)
        and _image_extract.compact_url_text(target)
        and _image_extract.compact_url_text(target) in _image_extract.compact_url_text(blob)
    )
    direct = bool(observed.get("direct_product_image")) and linked
    numbered = bool(number) and (models == [number] or (not models and number in caption))
    if (direct or numbered) and (
        not wanted_revision
        or wanted_revision in revisions
        or wanted_revision in caption
        or not revisions
    ):
        if _watts(blob) and not _watts(_identity_text(identity)) and not number:
            return {
                "match_status": "needs_review",
                "failure_reason": "",
                "evidence": "이미지의 출력 구분이 제품 식별과 연결되지 않았습니다. " + evidence,
            }
        return {"match_status": "verified", "failure_reason": "", "evidence": evidence or target}
    return {
        "match_status": "needs_review",
        "failure_reason": "",
        "evidence": evidence or "이미지별 연결 근거가 부족합니다.",
    }


def judge_product_match(identity, observed):
    legacy = _judge_product_match(identity, observed)
    constraint = _image_evaluation.identity_constraints(identity, observed)
    if constraint and constraint[0] == "needs_review" and legacy["match_status"] == "rejected":
        return {**legacy, "reason_code": "model_mismatch", "comparisons": constraint[2]}
    if constraint:
        status, reason, comparisons = constraint
        return {
            "match_status": status,
            "failure_reason": "model_mismatch" if status == "rejected" else "",
            "reason_code": reason,
            "comparisons": comparisons,
            "evidence": str(observed.get("caption") or "")[:240],
        }
    result = legacy
    return {
        **result,
        "reason_code": "exact_model"
        if result["match_status"] == "verified"
        else "identity_unconfirmed",
        "comparisons": [
            {
                "field": "model",
                "expected": identity.get("model_number") or identity.get("model"),
                "observed": observed.get("models") or [],
                "caption": str(observed.get("caption") or "")[:500],
            }
        ],
    }


def judge_rights(observed):
    """Reuse the image-scoped rights checker. A page-wide license link is not enough."""

    observed = _clean_observed(observed)
    if observed.get("transient") or observed.get("fetch_error"):
        return {
            "rights_status": "needs_review",
            "failure_reason": "source_unavailable",
            "evidence": "",
        }
    html = observed.get("html") or ""
    source = str(observed.get("source_page_url") or "")
    image = str(observed.get("image_url") or "")
    if not html or not source or not image:
        return {
            "rights_status": "needs_review",
            "failure_reason": "rights_unverified",
            "evidence": "",
        }
    record = {
        "source_page_url": source,
        "image_url": image,
        "rights_holder": str(observed.get("rights_holder") or ""),
        "reuse_basis_type": str(observed.get("reuse_basis_type") or "unknown"),
        "reuse_basis": str(observed.get("reuse_basis") or ""),
        "license_name": str(observed.get("license_name") or ""),
        "license_url": str(observed.get("license_url") or ""),
        "attribution_text": str(observed.get("attribution_text") or ""),
    }
    result = _image_rights.evaluate_document(record, BeautifulSoup(html, "html.parser"), source)
    if result.get("rights_status") != "verified":
        return {
            "rights_status": "needs_review",
            "failure_reason": "rights_unverified",
            "evidence": "",
        }
    return {
        "rights_status": "verified",
        "failure_reason": "",
        "evidence": result.get("rights_evidence") or "",
        "license_name": record["license_name"],
        "license_url": record["license_url"],
    }


def parse_html_observation(html, url, identity):
    """Compatibility view: choose only an image linked to the requested product.

    Acquisition uses the complete candidate list, then validates bytes separately.
    """
    candidates = _image_sources.source_candidates(html, url, identity)
    linked = [
        item
        for item in candidates
        if not item.get("quality_hints")
        and judge_product_match(identity, item)["match_status"] == "verified"
    ]
    if linked:
        return linked[0]
    if (
        len(candidates) == 1
        and judge_product_match(identity, candidates[0])["match_status"] == "rejected"
    ):
        return candidates[0]
    return {
        "html": html or "",
        "source_page_url": url,
        "image_url": "",
        "caption": "",
        "direct_product_image": False,
        "source_kind": "external",
    }


def prioritize_extracted(candidates, identity):
    # Spend the bounded download budget on product-linked images before UI assets.
    # This order is not a match or rights approval.
    return sorted(
        candidates,
        key=lambda item: (
            bool(item.get("quality_hints")),
            judge_product_match(identity, item)["match_status"] != "verified",
            not bool(item.get("structured")),
        ),
    )


def fetch_from_page(image_fetcher, url, page_url=""):
    """Call an image fetcher with the page it was found on, if the fetcher takes a ``referer``."""
    if page_url:
        try:
            parameters = inspect.signature(image_fetcher).parameters
        except (TypeError, ValueError):
            parameters = {}
        if "referer" in parameters or any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()
        ):
            return image_fetcher(url, referer=page_url)
    return image_fetcher(url)


def validate_observation(observed, image_fetcher):
    """Keep byte failures and quality holds distinct from product/rights judgments."""
    content, check = fetch_from_page(
        image_fetcher, observed["image_url"], observed.get("source_page_url") or ""
    )
    observed["file_validation"] = check.get("file_validation") or {}
    observed["byte_error"] = check.get("error_code") or ""
    for key in ("sha256", "mime", "width", "height"):
        observed[key] = check.get(key)
    if content is None:
        observed["observed_file_status"] = "invalid"
    elif check.get("status") == "validated" and not observed.get("quality_hints"):
        observed["observed_file_status"] = "ready" if check.get("sha256") else ""
    else:
        observed["observed_file_status"] = "quality_review"
    return observed

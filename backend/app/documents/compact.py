"""Smaller prepare/validate responses for runs that write many documents. Nothing a step
needs is dropped: compact responses leave out the reference material a writer already holds
(the policy, the record JSON Schema) and the rendered preview, and say how to get them.
"""

from __future__ import annotations

import re
from copy import deepcopy
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# What a writer needs from a category's schema to fill one page: the rows to research and
# their formats. The record JSON Schema and the example record are for Product Record
# callers, and web writing submits wikitext with sources.
_SCHEMA_KEEP = ("template", "fields", "configurations", "infobox_research")
_RESIZE_QUERY_KEYS = frozenset(
    {"w", "h", "width", "height", "resize", "fit", "quality", "q", "ssl", "auto", "dpr", "crop"}
)
_DIM_SUFFIX = re.compile(r"-\d{2,4}x\d{2,4}(?=\.[a-z0-9]+$)", re.I)


def canonical_image_key(url: str) -> str:
    """Normalize away CDN/WordPress resize parameters and -WxH suffixes to group duplicate sizes."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw
    path = _DIM_SUFFIX.sub("", parts.path)
    kept = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.casefold() not in _RESIZE_QUERY_KEYS
    ]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(kept), ""))


def _slim_candidate(item: dict) -> dict:
    raw_validation = item.get("file_validation")
    validation: dict = raw_validation if isinstance(raw_validation, dict) else {}
    file_status = item.get("file_status") or ""
    match_status = item.get("match_status") or ""
    raw_rights = item.get("rights_status") or ""
    rights_status = (
        "verified"
        if raw_rights == "verified"
        else "attributed"
        if file_status == "ready" and raw_rights != "rejected"
        else raw_rights
    )
    uploadable = (
        file_status in {"ready", "verified"}
        and match_status != "rejected"
        and raw_rights != "rejected"
    )
    return {
        "candidate_id": item.get("candidate_id") or "",
        "image_url": item.get("image_url") or "",
        "source_page_url": item.get("source_page_url") or "",
        "width": item.get("width") or validation.get("width"),
        "height": item.get("height") or validation.get("height"),
        "mime": item.get("mime") or validation.get("mime"),
        "file_status": file_status,
        "match_status": match_status,
        "rights_status": rights_status,
        "uploadable": uploadable,
        "quality_score": item.get("quality_score"),
    }


def compact_image_acquisition(result: dict, *, limit: int = 5) -> dict:
    """Deduplicate resized image variants and return a compact top-N list ready for direct upload."""
    raw = list(result.get("candidates") or [])
    grouped: dict[str, dict] = {}
    for item in raw:
        slim = _slim_candidate(item)
        key = canonical_image_key(slim["image_url"]) or slim["candidate_id"]
        pixels = (slim["width"] or 0) * (slim["height"] or 0)
        score = slim["quality_score"] or 0
        rank = (int(slim["uploadable"]), slim["match_status"] == "verified", pixels, score)
        prev = grouped.get(key)
        if prev is None or rank > prev["_rank"]:
            grouped[key] = {**slim, "_rank": rank}
    unique = sorted(grouped.values(), key=lambda x: x["_rank"], reverse=True)
    top = [{k: v for k, v in item.items() if k != "_rank"} for item in unique[: max(1, limit)]]
    any_uploadable = any(item["uploadable"] for item in top)
    raw_search = result.get("search")
    search: dict = raw_search if isinstance(raw_search, dict) else {}
    return {
        "job_id": result.get("job_id"),
        "product_id": result.get("product_id"),
        "page_title": result.get("page_title"),
        "processing_status": result.get("processing_status"),
        "wiki_filename": result.get("wiki_filename") or "",
        "last_failure_reason": result.get("last_failure_reason") or "",
        "stage_failures": search.get("stage_failures") or {},
        "operation_requests": result.get("operation_requests", 0),
        "total_candidates": len(raw),
        "unique_candidates": len(unique),
        "candidates": top,
        "selected": _slim_candidate(result["selected"]) if result.get("selected") else None,
        "compact": True,
        "next_action": (
            "Call upload_image_candidate(candidate_id, page_title, preparation_id=...) directly on "
            "an uploadable=true candidate; no need to call register_external_image again."
            if any_uploadable
            else "Try another product/review URL or upload_user_image."
        ),
    }


def compact_schema(schema: dict) -> dict:
    out = {"product_schema_version": schema.get("product_schema_version")}
    for name, category in (schema.get("categories") or {}).items():
        out["category"] = name
        out.update({key: deepcopy(category[key]) for key in _SCHEMA_KEEP if key in category})
    return out


def compact_preparation(result: dict) -> dict:
    """The preparation without the editorial policy and with the schema's writing part."""
    out = dict(result)
    policy = out.pop("policy", None)
    if isinstance(policy, dict):
        out["policy_version"] = policy.get("editorial_policy_version")
    schema = out.pop("schema", None)
    if isinstance(schema, dict):
        out["schema"] = compact_schema(schema)
    out["compact"] = True
    out["reference"] = (
        "Compact response: the editorial policy and the record JSON Schema are left out. "
        "Call get_editorial_policy when policy_version differs from the one you hold, and "
        "get_product_schema(category) for the full schema."
    )
    return out


def compact_validation(result: dict) -> dict:
    """The validation without the rendered preview HTML and the unified diff. Errors,
    questions, warnings, coverage, the render check, hashes and the wikitext to submit stay."""
    out = dict(result)
    diff = out.pop("diff", None)
    if isinstance(diff, str):
        lines = diff.splitlines()
        out["diff_summary"] = {
            "added": sum(
                1 for line in lines if line.startswith("+") and not line.startswith("+++")
            ),
            "removed": sum(
                1 for line in lines if line.startswith("-") and not line.startswith("---")
            ),
        }
    if isinstance(out.get("preview"), dict):
        out["preview"] = {
            key: value
            for key, value in out["preview"].items()
            if key not in {"rendered_html", "diff_html"}
        }
    out["compact"] = True
    return out


def validation_summary(result: dict, checked_at: str) -> dict:
    """What a run keeps of one validation: enough to report a document without its text."""
    return {
        "checked_at": checked_at,
        "ready": bool(result.get("ready")),
        "outcome": result.get("outcome"),
        "candidate_hash": result.get("candidate_hash"),
        "errors": [
            {"code": e.get("code"), "field": e.get("field")}
            for e in (result.get("errors") or [])[:20]
        ],
        "open_questions": len(result.get("questions") or []),
        "warnings": sorted({w.get("code") for w in result.get("warnings") or [] if w.get("code")}),
        "coverage": deepcopy(result.get("coverage") or {}),
        "source_levels": deepcopy((result.get("verification") or {}).get("levels") or {}),
        # The snapshot each source was checked against, so submit checks the same read.
        "snapshots": {
            r["source_id"]: r["snapshot_id"]
            for r in (result.get("verification") or {}).get("sources") or []
            if r.get("source_id") and r.get("snapshot_id")
        },
    }

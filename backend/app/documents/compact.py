"""Smaller prepare/validate responses for runs that write many documents. Nothing a step
needs is dropped: compact responses leave out the reference material a writer already holds
(the policy, the record JSON Schema) and the rendered preview, and say how to get them.
"""

from __future__ import annotations

from copy import deepcopy

# What a writer needs from a category's schema to fill one page: the rows to research and
# their formats. The record JSON Schema and the example record are for Product Record
# callers, and web writing submits wikitext with sources.
_SCHEMA_KEEP = ("template", "fields", "configurations", "infobox_research")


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

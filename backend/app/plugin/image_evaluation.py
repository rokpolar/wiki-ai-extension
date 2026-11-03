"""Evidence comparisons and ranking. Scores never grant upload permission."""

from __future__ import annotations

import re
from typing import Protocol


def normalized(value):
    return re.sub(r"[\W_]+", "", str(value or "").casefold())


def _generations(text):
    return set(re.findall(r"atx\s*[23]\.\d|\b20\d{2}\b", text.casefold()))


def identity_constraints(identity, observed):
    """Return a mandatory hold/rejection, or None to run the legacy comparison."""
    structured = observed.get("structured") or {}
    caption = observed.get("caption") or ""
    facts = []
    if observed.get("evidence_origin") == "ai":
        return "needs_review", "ai_evidence_only", facts
    if observed.get("shared_product_identities"):
        return "needs_review", "multiple_models", facts
    target_number = str(identity.get("model_number") or "")
    if target_number and re.search(
        r"(?<![a-z0-9])" + re.escape(target_number) + r"[a-z0-9]+", caption, re.I
    ):
        return "rejected", "model_number_mismatch", facts
    for text in [identity.get("model") or ""]:
        wanted = re.search(r"\bfocus\s+([a-z]+)\b", text, re.I)
        seen = re.search(r"\bfocus\s+([a-z]+)\b", caption, re.I)
        if wanted and seen and wanted[1].casefold() != seen[1].casefold():
            return "rejected", "series_mismatch", facts
    aliases = {
        "sku": ("sku", "mpn", "model_number"),
        "manufacturer": ("manufacturer",),
        "hardware_revision": ("hardware_revision",),
        "color": ("color",),
        "series": ("series",),
        "generation": ("generation",),
        "variant": ("variant",),
    }
    for field, keys in aliases.items():
        wanted = str(identity.get(field) or "")
        seen = [str(structured.get(key) or "") for key in keys]
        seen = [value for value in seen if value]
        if wanted and seen:
            matches = normalized(wanted) in {normalized(value) for value in seen}
            facts.append({"field": field, "expected": wanted, "observed": seen, "matches": matches})
            if not matches:
                return "rejected", field + "_mismatch", facts
    blob = " ".join([caption, *[str(value) for value in structured.values()]])
    sku = str(identity.get("sku") or "")
    if (
        sku
        and normalized(sku) != normalized(identity.get("model_number"))
        and not (structured.get("sku") or structured.get("mpn"))
    ):
        if not re.search(r"(?<![a-z0-9])" + re.escape(sku) + r"(?![a-z0-9])", caption, re.I):
            return "needs_review", "sku_unconfirmed", facts
    power = re.fullmatch(
        r"\s*(\d{2,4})(?:\s*(?:w|와트))?\s*", str(identity.get("output") or ""), re.I
    )
    if power:
        seen = set(re.findall(r"(\d{2,4})\s*w\b", blob, re.I))
        if not seen:
            return "needs_review", "output_unconfirmed", facts
        if power[1] not in seen:
            return "rejected", "output_mismatch", facts
        if len(seen) > 1:
            return "needs_review", "multiple_outputs", facts

    wanted_generation = _generations(" ".join(str(v) for v in identity.values()))
    actual_generation = _generations(blob)
    if wanted_generation:
        # ATX 2.4/3.1 and named release years are independent identifiers.
        want = {normalized(v) for v in wanted_generation}
        seen = {normalized(v) for v in actual_generation}
        facts.append({"field": "generation", "expected": sorted(want), "observed": sorted(seen)})
        if seen and not want <= seen:
            return "rejected", "generation_mismatch", facts
        if not want <= seen:
            return "needs_review", "generation_unconfirmed", facts
    revision = str(identity.get("hardware_revision") or "")
    if revision and not structured.get("hardware_revision"):
        if not re.search(r"(?<![a-z0-9])" + re.escape(revision) + r"(?![a-z0-9])", blob, re.I):
            return "needs_review", "revision_unconfirmed", facts
    color = str(identity.get("color") or "")
    if (
        color
        and observed.get("colors")
        and normalized(color) not in {normalized(v) for v in observed["colors"]}
    ):
        return "rejected", "color_mismatch", facts
    return None


def evaluate_candidate(candidate):
    """Priority only; all three independent gates remain mandatory."""
    file = candidate.get("file_validation") or {}
    score = 0
    score += 40 if candidate.get("match_status") == "verified" else 0
    score += 20 if candidate.get("file_status") in {"ready", "verified"} else 0
    score += min(10, (file.get("width") or 0) * (file.get("height") or 0) / 100000)
    score += 10 if candidate.get("rights_status") == "verified" else 0
    score += 5 if candidate.get("stage") in {"official_page", "official_media", "wiki_file"} else 0
    score += (
        5
        if any("original" in v or "download" in v for v in candidate.get("extraction_sources", []))
        else 0
    )
    return round(score, 2)


class ImageEvidenceProvider(Protocol):
    """Optional local/remote model. Output is advisory and cannot supply verdicts."""

    def analyze(self, *, image_sha256: str, identity: dict, evidence: dict) -> dict: ...


def advisory_evidence(provider: ImageEvidenceProvider, **kwargs):
    result = provider.analyze(**kwargs)
    return {
        "evidence_origin": "ai",
        "observations": result.get("observations", []),
        "provider": type(provider).__name__,
        "image_sha256": kwargs["image_sha256"],
    }

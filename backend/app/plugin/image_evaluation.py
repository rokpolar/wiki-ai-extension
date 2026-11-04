"""Evidence comparisons and ranking. Scores never grant upload permission."""

from __future__ import annotations

import re
from typing import Protocol


def normalized(value):
    return re.sub(r"[\W_]+", "", str(value or "").casefold())


def _generations(text):
    return set(re.findall(r"atx\s*[23]\.\d|\b20\d{2}\b", text.casefold()))


_IDENTITY_FIELDS = ("model", "model_number", "sku", "mpn", "variant", "title", "hardware_revision")
_MODEL_TOKEN = re.compile(
    r"(?<![a-z0-9])(?=[a-z0-9-]*[a-z])(?=[a-z0-9-]*\d)[a-z0-9]+(?:-[a-z0-9]+)*(?![a-z0-9])", re.I
)
# Specification words carry letters and digits without naming another product.
_SPEC_TOKEN = re.compile(
    r"\d+(?:w|kw|v|a|mm|cm|in|g|kg|gb|tb|mb|hz|khz|mhz|ghz|db|pin|p|k|m|x)"
    r"|\d+x\d+\w*|atx\d*|sfx\d*\w*|eps\d+\w*|80\s*plus\w*|pcie?\d*|pcigen\d|gen\d|usb\d\w*"
    r"|12v\w*|16pin|hdmi\d|dp\d|ip\d+|v\d|rev\d|ver\d|mk\d|cc\d|ul\d+|h\d",
    re.I,
)
_SHARED_LINEUP = re.compile(
    r"(?<![a-z])(?:series|lineup|line-up|family|range)(?![a-z])|시리즈|라인업|제품군", re.I
)


def _own_identifiers(identity, structured):
    values = [identity.get(key) for key in _IDENTITY_FIELDS]
    values += [structured.get(key) for key in ("model", "model_number", "sku", "mpn")]
    return {normalized(value) for value in values if normalized(value)}


def _is_own(token, own):
    compact = normalized(token)
    return any(compact in value or value in compact for value in own)


def _model_tokens(text):
    return [
        token for token in _MODEL_TOKEN.findall(str(text or "")) if not _SPEC_TOKEN.fullmatch(token)
    ]


def _other_models(identity, caption, structured):
    """Model-shaped words the requested product does not own, including `U-750/850` lists."""
    own = _own_identifiers(identity, structured)
    others = [token for token in _model_tokens(caption) if not _is_own(token, own)]
    number = str(identity.get("model_number") or identity.get("sku") or "")
    if number:
        listed = re.search(
            re.escape(number) + r"\s*(?:[/,&+]|and|및|와|과)\s*(\d{3,4})(?![\dw])", caption, re.I
        )
        if listed:
            others.append(listed[0])
    return list(dict.fromkeys(others))


def _structured_conflict(identity, structured):
    """Reject only a named product the requested identity does not own at all."""
    own = _own_identifiers(identity, {})
    values = [structured.get("model_number"), structured.get("model")]
    tokens = [token for value in values for token in _model_tokens(value)]
    if not own or not tokens or any(_is_own(token, own) for token in tokens):
        return None
    return "rejected" if _model_tokens(structured.get("model")) else "needs_review"


def _shared_photo(identity, caption, structured):
    """Several products in one image evidence. A held image keeps what was observed."""
    others = _other_models(identity, caption, structured)
    if others:
        return "multiple_models", [{"field": "models", "expected": "single", "observed": others}]
    own = " ".join(str(identity.get(key) or "") for key in _IDENTITY_FIELDS)
    if _SHARED_LINEUP.search(caption) and not _SHARED_LINEUP.search(
        own + str(identity.get("series") or "")
    ):
        return "shared_series", [{"field": "series", "expected": "single", "observed": [caption]}]
    outputs = set(re.findall(r"(\d{2,4})\s*w\b", caption, re.I))
    if len(outputs) > 1:
        return "multiple_outputs", [
            {"field": "output", "expected": "single", "observed": sorted(outputs)}
        ]
    generations = {normalized(value) for value in re.findall(r"atx\s*[23]\.\d", caption, re.I)}
    if len(generations) > 1:
        return "multiple_generations", [
            {"field": "generation", "expected": "single", "observed": sorted(generations)}
        ]
    return None


def identity_constraints(identity, observed):
    """Return a mandatory hold/rejection, or None to run the legacy comparison."""
    structured = observed.get("structured") or {}
    caption = observed.get("caption") or ""
    facts = []
    if observed.get("evidence_origin") == "ai":
        return "needs_review", "ai_evidence_only", facts
    if observed.get("shared_product_identities"):
        return "needs_review", "multiple_models", facts
    conflict = _structured_conflict(identity, structured)
    if conflict:
        observed_ids = [structured.get("model_number"), structured.get("model")]
        facts.append({"field": "structured_model", "observed": [v for v in observed_ids if v]})
        return conflict, "structured_model_mismatch", facts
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
    shared = _shared_photo(identity, caption, structured)
    if shared:
        return "needs_review", shared[0], [*facts, *shared[1]]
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

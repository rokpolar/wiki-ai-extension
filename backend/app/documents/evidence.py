"""Check each cited web source against what the server itself read from it.

The checks are deterministic and narrow. They show that the quoted numbers and most of the
quoted words are on the page the server read, that the page names the model (and the
revision a source is scoped to), and that each cited infobox row's numbers appear in the
quote. They do not show that a value belongs to this product or is correct, so a
server_verified source is evidence the quote is real, not proof of the fact.

Levels: server_verified, unverified (the server read the page and something did not match,
or the read failed), client_reported (the server never read this URL), conflicting (the
source is part of a declared source conflict), not_checked (user material or wiki pages).
Nothing here blocks publication; unverified sources are reported as a warning.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

from app.sources import snapshots

TERM_COVERAGE = 0.8
_NOT_WEB = {"user_provided", "user_decision", "wiki"}
# Rows a source does not state: generated, identity or file rows.
_SKIP_ROWS = {"이름", "제조사", "사진", "버전", "정규화 사양", "문서 상태", "SKU 사양"}
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
# Failures that say the server could not read the page, not that the page is missing.
_UNREADABLE = {"remote_block", "rate_limited", "timeout", "ssl_error", "invalid_content"}


def normalize(text: str) -> str:
    # Marks go first: NFKC would turn ™ into "TM".
    text = re.sub(r"[™®©]", "", text or "")
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    text = re.sub(r"[^\w.]+", " ", text)
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)
    # 12400mbps, 4x4 and 5.1ghz read as their parts.
    text = re.sub(r"(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)", " ", text)
    return " ".join(text.split())


def _numbers(text: str) -> set[Decimal]:
    out = set()
    for match in _NUMBER.findall(text):
        try:
            out.add(Decimal(match).normalize())
        except InvalidOperation:
            continue
    return out


# A row's unit and the larger or smaller unit a source may state it in, by the exact factor
# the wiki itself uses (1 TB = 1000 GB): 2000 GB is cited by "2TB".
_SCALES = (
    (re.compile(r"\bGB\b"), 1000),
    (re.compile(r"\bTB\b"), Decimal("0.001")),
    (re.compile(r"\bMHz\b|MT/s"), 1000),
    (re.compile(r"\bmm\b"), 10),
    (re.compile(r"\bg\b"), 1000),
)


def _scaled(number: Decimal, row: str) -> set[Decimal]:
    out = {number}
    for unit, factor in _SCALES:
        if unit.search(row):
            out.add((number / Decimal(factor)).normalize())
    return out


def _words(text: str) -> set[str]:
    return {t for t in text.split() if len(t) >= 3 and not _NUMBER.fullmatch(t)}


class _Page:
    def __init__(self, content: str):
        self.text = normalize(content)
        self.numbers = _numbers(self.text)
        self.words = set(self.text.split())

    def names(self, label: str) -> bool:
        wanted = normalize(label)
        tokens = wanted.split()
        return bool(tokens) and (
            wanted in self.text
            or all(
                t in self.words or (_NUMBER.fullmatch(t) and Decimal(t) in self.numbers)
                for t in tokens
            )
        )


def _snapshot_for(source: dict) -> tuple[dict | None, list[str]]:
    reasons = []
    url = snapshots.normal_url(source.get("url"))
    wanted = str(source.get("snapshot_id") or "").strip()
    if wanted:
        found = snapshots.get(wanted)
        if found is None:
            reasons.append("snapshot_not_found")
        elif url not in {found["requested_url"], found["final_url"], found["canonical_url"]}:
            reasons.append("snapshot_url_mismatch")
        else:
            return found, reasons
    return snapshots.latest_for(source.get("url") or ""), reasons


def _row_values(source: dict, boxes: list[tuple[str, dict]], skip: set[str]) -> dict[str, str]:
    """The displayed value of every infobox row the source targets (row@버전 for one box)."""
    out = {}
    for target in source.get("targets") or []:
        if not isinstance(target, str) or not target.startswith("infobox:"):
            continue
        row, _, label = target.removeprefix("infobox:").partition("@")
        if row in _SKIP_ROWS or row in skip:
            continue
        for box_label, params in boxes:
            if label and normalize(label) != normalize(box_label):
                continue
            value = params.get(row, "")
            if value and value.strip() and value.strip() != "해당 없음":
                out[f"{row}@{box_label}" if label else row] = value
    return out


def check_source(source, *, model="", boxes=(), skip=frozenset(), conflicted=frozenset()):
    sid = source.get("source_id")
    report = {"source_id": sid, "url": source.get("url"), "reasons": []}
    if source.get("kind") in _NOT_WEB or not source.get("url"):
        report.update(level="not_checked", reasons=[source.get("kind") or "no_url"])
        return report
    snapshot, reasons = _snapshot_for(source)
    report["reasons"] = reasons
    if snapshot is None:
        report["level"] = "client_reported"
        report["reasons"].append("no_server_read")
    else:
        report.update(snapshots.describe(snapshot))
        report.pop("requested_url", None)
        if not snapshot["success"]:
            failure = str(snapshot["error_type"] or snapshot["http_status"])
            if snapshot["error_type"] in _UNREADABLE:
                # The server could not read it (blocked, rate limited, timed out); the caller
                # may have read it in a browser, so it stays what the caller reported.
                report["level"] = "client_reported"
                report["reasons"].append("server_read_blocked:" + failure)
            else:
                report["level"] = "unverified"
                report["reasons"].append("server_read_failed:" + failure)
        else:
            compared = _compare(source, _Page(snapshot["content"]), model, boxes, skip)
            report["reasons"] += compared.pop("reasons")
            report.update(compared)
    if sid in conflicted:
        report["level"] = "conflicting"
        report["reasons"].append("source_conflict")
    return report


def _compare(source, page, model, boxes, skip):
    reasons: list[str] = []
    checks: dict = {}
    quote = normalize(str(source.get("evidence") or ""))
    if not quote:
        return {"level": "unverified", "reasons": ["no_evidence"], "checks": checks}
    missing_numbers = sorted(_numbers(quote) - page.numbers)
    words = _words(quote)
    coverage = len(words & page.words) / len(words) if words else 1.0
    checks.update(
        evidence_terms=round(coverage, 2),
        missing_numbers=[format(n, "f") for n in missing_numbers[:10]],
    )
    if missing_numbers:
        reasons.append("evidence_numbers_not_in_source")
    if coverage < TERM_COVERAGE:
        reasons.append("evidence_text_not_in_source")
    if model:
        checks["model_named"] = page.names(model)
        if not checks["model_named"]:
            reasons.append("model_not_in_source")
    revision = (source.get("applies_to") or {}).get("hardware_revision")
    if revision:
        checks["revision_named"] = page.names(revision)
        if not checks["revision_named"]:
            reasons.append("revision_not_in_source")
    quoted = _numbers(quote)
    rows = {
        row: all(_scaled(n, value) & quoted for n in _numbers(normalize(value)))
        for row, value in _row_values(source, boxes, skip).items()
    }
    if rows:
        checks["rows"] = rows
        if not all(rows.values()):
            reasons.append("row_values_not_in_evidence")
    return {
        "level": "unverified" if reasons else "server_verified",
        "reasons": reasons,
        "checks": checks,
    }


def verify(sources, *, model="", boxes=(), skip=frozenset(), conflicts=()) -> dict:
    """Check every source and mark each with its level (source['verification']), so the
    published record keeps how each citation was checked."""
    conflicted = {
        sid
        for conflict in conflicts or []
        if isinstance(conflict, dict)
        for sid in conflict.get("source_ids") or []
    }
    reports = [
        check_source(s, model=model, boxes=list(boxes), skip=set(skip), conflicted=conflicted)
        for s in sources
    ]
    for source, report in zip(sources, reports, strict=True):
        if report["level"] != "not_checked":
            source["verification"] = {
                "level": report["level"],
                **({"snapshot_id": report["snapshot_id"]} if report.get("snapshot_id") else {}),
            }
    web = [r for r in reports if r["level"] != "not_checked"]
    levels: dict[str, int] = {}
    for report in reports:
        levels[report["level"]] = levels.get(report["level"], 0) + 1
    verified = sum(r["level"] == "server_verified" for r in web)
    return {
        "claims": "unverified"
        if not web
        else "server_verified"
        if verified == len(web)
        else "partly_verified"
        if verified
        else "unverified",
        "server_source_verified": bool(web) and verified == len(web),
        "levels": levels,
        "sources": reports,
    }

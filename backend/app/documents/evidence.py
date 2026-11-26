"""Check each cited web source against what the server itself read from it.

The checks are deterministic and narrow. They show that the quoted numbers (with their
units) and most of the quoted words are on the page the server read, that the page names the
model (and the revision a source is scoped to), and that each cited infobox row's values
appear in the quote. They do not show that a value belongs to this product or is correct, so
a server_verified source is evidence the quote is real, not proof of the fact.

Levels: server_verified, unverified (the server read the page and something did not match,
or the page is missing), client_reported (the server never read this URL, or could not:
blocked, rate limited, timed out), conflicting (the source is part of a declared source
conflict), not_checked (user material or wiki pages). Nothing here blocks publication.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

from app.products.revision_boxes import revision_key
from app.sources import snapshots

TERM_COVERAGE = 0.8
MIN_WORDS = 2
_NOT_WEB = {"user_provided", "user_decision", "wiki"}
# Rows a source does not state: generated, identity or file rows.
_SKIP_ROWS = {"이름", "제조사", "사진", "버전", "정규화 사양", "문서 상태", "SKU 사양"}
# Failures that say the server could not read the page, not that the page is missing.
_UNREADABLE = {"remote_block", "rate_limited", "timeout", "ssl_error", "invalid_content"}
_NUM = re.compile(r"\d+(?:\.\d+)?")
_HANGUL = re.compile(r"[가-힣]")
_PARTICLE = re.compile(r"(?<=[가-힣])(?:에서|으로|은|는|이|가|을|를|의|에|로|와|과|도|만)$")
# Measurement units after normalization, so `2 TB` is a quantity and `M.2` is not.
_UNIT_ALIASES = {
    "mbps": "mb",
    "gbps": "gb",
    "inch": "in",
    "inches": "in",
    "years": "year",
    "yr": "year",
    "년": "year",
    "watt": "w",
    "watts": "w",
    # Endurance is written as 600 TBW or 600TB.
    "tbw": "tb",
}
_UNITS = {
    "kb", "mb", "gb", "tb", "mm", "cm", "in", "hz", "khz", "mhz", "ghz", "w", "v", "a",
    "mah", "rpm", "dba", "db", "cfm", "tbw", "g", "kg", "l", "year", "mt", "nits", "ms",
}  # fmt: skip
# Exact scales the wiki uses: a row in the key unit is also stated as value / factor in the
# other unit (2000 GB is "2 TB", 12400 MB/s is "12.4 GB/s").
_SCALES = {
    "gb": (("tb", Decimal(1000)), ("mb", Decimal("0.001"))),
    "tb": (("gb", Decimal("0.001")),),
    "mb": (("gb", Decimal(1000)),),
    "mhz": (("ghz", Decimal(1000)),),
    "ghz": (("mhz", Decimal("0.001")),),
    "mm": (("cm", Decimal(10)),),
    "cm": (("mm", Decimal("0.1")),),
    "g": (("kg", Decimal(1000)),),
    "kg": (("g", Decimal("0.001")),),
}
_REVISION_WORDS = ("rev", "revision", "ver", "version", "v", "pcb", "리비전", "버전")
_MONTHS = {
    name: i
    for i, names in enumerate(
        (
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ),
        start=1,
    )
    for name in names
}


def normalize(text: str) -> str:
    # Marks go first: NFKC would turn ™ into "TM".
    text = re.sub(r"[™®©]", "", text or "")
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    # A slash stays a token: it joins the values of a list (1000 / 2000 GB).
    text = re.sub(r"[^\w./]+", " ", text).replace("/", " / ")
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)
    # 12400mbps, 4x4 and 5.1ghz read as their parts.
    text = re.sub(r"(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)", " ", text)
    return " ".join(text.split())


def _decimal(token: str) -> Decimal | None:
    try:
        return Decimal(token).normalize()
    except InvalidOperation:
        return None


def _quantities(tokens: list[str]) -> list[tuple[Decimal, str | None]]:
    """Every number with the measurement unit that follows it, if any. A list's unit is
    written once, after its last value, and belongs to each value joined by a slash."""
    found: list[tuple[int, Decimal, str | None]] = []
    for i, token in enumerate(tokens):
        if not _NUM.fullmatch(token):
            continue
        number = _decimal(token)
        if number is None:
            continue
        unit = _UNIT_ALIASES.get(tokens[i + 1], tokens[i + 1]) if i + 1 < len(tokens) else None
        found.append((i, number, unit if unit in _UNITS else None))
    units = {i: u for i, _, u in found}
    for i, _, unit in reversed(found):
        j = i
        while unit and j >= 2 and tokens[j - 1] == "/" and units.get(j - 2, "") is None:
            units[j - 2] = unit
            j -= 2
    return [(n, units[i]) for i, n, _ in found]


def _word(token: str) -> str | None:
    """A token that carries meaning for the term check: three letters, or two in Hangul
    (용량, 속도), with a Korean particle removed (속도는 reads as 속도)."""
    if _NUM.fullmatch(token):
        return None
    token = _PARTICLE.sub("", token)
    if len(token) >= 3 or (_HANGUL.search(token) and len(token) >= 2):
        return token
    return None


class _Text:
    def __init__(self, content: str):
        self.text = normalize(content)
        self.tokens = self.text.split()
        self.quantities = _quantities(self.tokens)
        self.numbers = {n for n, _ in self.quantities}
        self.pairs = {(n, u) for n, u in self.quantities if u}
        self.words = {w for t in self.tokens if (w := _word(t))} | set(self.tokens)

    def has_sequence(self, tokens: list[str]) -> bool:
        return bool(tokens) and f" {' '.join(tokens)} " in f" {self.text} "

    def names(self, label: str) -> bool:
        return self.has_sequence(normalize(label).split())

    def names_revision(self, label: str) -> bool:
        """A revision label as a whole. A short one (A, 2, 1.0) counts only after a revision
        word, so the article "a" or any number on the page never counts."""
        tokens = normalize(label).split()
        if not tokens:
            return False
        short = len(tokens) == 1 and (len(tokens[0]) <= 2 or bool(_NUM.fullmatch(tokens[0])))
        if not short:
            return self.has_sequence(tokens)
        return any(self.has_sequence([word, *tokens]) for word in _REVISION_WORDS)


def _snapshot_for(source: dict, pinned: str = "") -> tuple[dict | None, list[str]]:
    """The caller's snapshot_id, else the one this preparation's last validation used (so
    submit's revalidation reads what validate read), else the URL's newest snapshot."""
    reasons: list[str] = []
    url = snapshots.normal_url(source.get("url"))
    wanted = str(source.get("snapshot_id") or "").strip()
    if not wanted and pinned:
        found = snapshots.get(pinned)
        if found and url in {found["requested_url"], found["final_url"]}:
            return found, reasons
    if wanted:
        found = snapshots.get(wanted)
        if found is None:
            reasons.append("snapshot_not_found")
        elif url not in {found["requested_url"], found["final_url"]}:
            reasons.append("snapshot_url_mismatch")
        else:
            return found, reasons
    return snapshots.latest_for(source.get("url") or ""), reasons


def _row_values(source: dict, boxes: list[tuple[str, dict]]) -> dict[str, str]:
    """The displayed value of every infobox row the source backs: row@버전 names one box;
    a row without it is every box, each checked."""
    out = {}
    many = len(boxes) > 1
    for target in source.get("targets") or []:
        if not isinstance(target, str) or not target.startswith("infobox:"):
            continue
        row, _, label = target.removeprefix("infobox:").partition("@")
        if row in _SKIP_ROWS:
            continue
        for box_label, params in boxes:
            if label and revision_key(label) != revision_key(box_label):
                continue
            value = params.get(row, "")
            if value and value.strip() and value.strip() != "해당 없음":
                out[f"{row}@{box_label}" if many else row] = value
    return out


def _row_in(value: str, quote: _Text) -> bool | None:
    """Every number of the row is in the quote: a measured one with its unit, or in the
    other unit by an exact scale. None for a row without numbers (예, a Korean name): the
    quote is often in another language, so its words cannot be compared."""
    quantities = _quantities(normalize(value).split())
    if not quantities:
        return None
    for number, unit in quantities:
        if unit is None:
            if number not in quote.numbers:
                return False
            continue
        if (number, unit) in quote.pairs:
            continue
        if not any(
            ((number / factor).normalize(), other) in quote.pairs
            for other, factor in _SCALES.get(unit, ())
        ):
            return False
    return True


def _date_in(value: str, quote: _Text) -> bool:
    """A date row (2023년 5월 30일, 2023-05) is in the quote as its year, month (a number
    or a month name) and day."""
    parts = [int(p) for p in re.findall(r"\d+", value)]
    if not parts or not 1000 <= parts[0] <= 9999:
        return False
    year, month, day = (parts + [None, None])[:3]
    numbers = {int(n) for n in quote.numbers if n == n.to_integral_value()}
    months = {_MONTHS[t] for t in quote.tokens if t in _MONTHS} | numbers
    return (
        year in numbers and (month is None or month in months) and (day is None or day in numbers)
    )


def check_source(
    source, *, model="", boxes=(), dates=frozenset(), conflicted=frozenset(), pinned=""
):
    sid = source.get("source_id")
    report = {"source_id": sid, "url": source.get("url"), "reasons": []}
    if source.get("kind") in _NOT_WEB or not source.get("url"):
        report.update(level="not_checked", reasons=[source.get("kind") or "no_url"])
        return report
    snapshot, reasons = _snapshot_for(source, pinned)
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
                # The caller may have read it in a browser: it stays what they reported.
                report["level"] = "client_reported"
                report["reasons"].append("server_read_blocked:" + failure)
            else:
                report["level"] = "unverified"
                report["reasons"].append("server_read_failed:" + failure)
        else:
            compared = _compare(source, _Text(snapshot["content"]), model, boxes, dates)
            report["reasons"] += compared.pop("reasons")
            report.update(compared)
    if sid in conflicted:
        report["level"] = "conflicting"
        report["reasons"].append("source_conflict")
    return report


def _compare(source, page: _Text, model, boxes, dates):
    reasons: list[str] = []
    checks: dict = {}
    quote = _Text(str(source.get("evidence") or ""))
    if not quote.tokens:
        return {"level": "unverified", "reasons": ["no_evidence"], "checks": checks}
    missing = sorted(
        {
            n
            for n, u in quote.quantities
            if ((n, u) not in page.pairs if u else n not in page.numbers)
        }
    )
    words = {w for t in quote.tokens if (w := _word(t))}
    coverage = len(words & page.words) / len(words) if words else 0.0
    checks.update(
        evidence_terms=round(coverage, 2),
        missing_numbers=[format(n, "f") for n in missing[:10]],
    )
    if missing:
        reasons.append("evidence_numbers_not_in_source")
    if len(words) < MIN_WORDS:
        reasons.append("evidence_too_short")
    elif coverage < TERM_COVERAGE:
        reasons.append("evidence_text_not_in_source")
    if model:
        checks["model_named"] = page.names(model)
        if not checks["model_named"]:
            reasons.append("model_not_in_source")
    revision = (source.get("applies_to") or {}).get("hardware_revision")
    if revision:
        checks["revision_named"] = page.names_revision(revision)
        if not checks["revision_named"]:
            reasons.append("revision_not_in_source")
    compared = {
        key: _date_in(value, quote) if key.partition("@")[0] in dates else _row_in(value, quote)
        for key, value in _row_values(source, list(boxes)).items()
    }
    rows = {key: ok for key, ok in compared.items() if ok is not None}
    if rows:
        checks["rows"] = rows
        if not all(rows.values()):
            reasons.append("row_values_not_in_evidence")
    if len(rows) < len(compared):
        checks["rows_not_compared"] = sorted(k for k, ok in compared.items() if ok is None)
    return {
        "level": "unverified" if reasons else "server_verified",
        "reasons": reasons,
        "checks": checks,
    }


def verify(sources, *, model="", boxes=(), dates=frozenset(), conflicts=(), pins=None) -> dict:
    """Check every source and mark each with its level (source['verification']), so the
    published record keeps how each citation was checked when it was cited."""
    conflicted = {
        sid
        for conflict in conflicts or []
        if isinstance(conflict, dict)
        for sid in conflict.get("source_ids") or []
    }
    reports = [
        check_source(
            s,
            model=model,
            boxes=list(boxes),
            dates=set(dates),
            conflicted=conflicted,
            pinned=str((pins or {}).get(s.get("source_id")) or ""),
        )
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
        "claims": "server_verified"
        if web and verified == len(web)
        else "partly_verified"
        if verified
        else "unverified",
        "server_source_verified": bool(web) and verified == len(web),
        "levels": levels,
        "sources": reports,
    }

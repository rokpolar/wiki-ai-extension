"""Deterministic page checks. Each returns issues, or raises to say why it could not run."""

import json
import re
from dataclasses import dataclass, field

import mwparserfromhell

from app.audit.catalog import (
    CATEGORY_ALIASES,
    EXPECTED_CATEGORY,
    ISSUES,
    PSU_BODY_TOPICS,
)
from app.core.titles import template_name
from app.integrations.mediawiki.fileinfo import normalize_file_name
from app.policy.validate import validate_draft
from app.products import reconcile
from app.products.applicability import applies_to_any, recommended_fields, views
from app.products.dimensions import axis_problem
from app.products.facts import PLACEHOLDER_LOCATORS
from app.products.format_contract import canonical_param
from app.products.format_report import report_wikitext
from app.products.infobox import category_for_template, research_targets
from app.products.linking import current_infobox
from app.products.memory import stated_by_skus
from app.products.normalize import identity_key
from app.products.projection import PARAMETER, load_projection, public_product_document
from app.products.record import CORE_FIELDS
from app.products.revision_boxes import BoxKind, PageBoxes, page_boxes
from app.products.schema import CATEGORIES
from app.products.values import ValueProblem, parse
from app.products.wiki_record import read

_TEST_TITLE = re.compile(r"test|테스트", re.IGNORECASE)
_TOKEN = re.compile(r"[0-9a-z가-힣]+")
_VERSION = re.compile(r"\bV\d{1,2}(?:\.\d+)?\b|초기형|수정형|리비전|Rev\.?\s?\d")
_HAN = re.compile(r"[一-鿿]+")
_FUSED_LATIN = re.compile(r"[가-힣][a-z]{3,}")
_EMPTY_BODY_CHARS = 40
_THIN_BODY_CHARS = 600


class NotApplicable(Exception):
    pass


class NotChecked(Exception):
    pass


@dataclass
class Page:
    data: dict
    kind: str
    template: str | None = None
    category: str | None = None
    params: dict = field(default_factory=dict)
    spec: dict | None = None
    body: str = ""
    files: dict = field(default_factory=dict)
    links: dict = field(default_factory=dict)
    boxes: PageBoxes = field(default_factory=lambda: PageBoxes(BoxKind.NONE))

    @property
    def shown(self) -> list[dict]:
        """What each product infobox of the page shows: one per hardware revision."""
        return [box.filled() for box in self.boxes.boxes] or [self.params]

    @property
    def title(self):
        return self.data["page_title"]

    @property
    def wikitext(self):
        return self.data["wikitext"]


def issue(code, *, field="", evidence, severity=None):
    return {
        "issue_code": code,
        "field": field,
        "severity": severity or ISSUES[code][0],
        "evidence": str(evidence)[:300],
        "recommended_action": ISSUES[code][1],
    }


def inspect(data):
    """Decide what kind of page this is. Only explicit markers make a page a test page."""
    code = mwparserfromhell.parse(data["wikitext"])
    top = code.filter_templates(recursive=False)
    box = next((t for t in top if category_for_template(_name(t))), None)
    body = str(code)
    for template in top:
        body = body.replace(str(template), "", 1)
    page = Page(data, "general", body=body)
    if box is not None:
        page.template = _name(box)
        page.category = category_for_template(page.template)
        page.params = current_infobox(data["wikitext"], page.template)
        page.boxes = page_boxes(data["wikitext"])
        parsed = load_projection(page.params.get(PARAMETER))
        page.spec = parsed if isinstance(parsed, dict) else None
        page.kind = "product"
    status = (page.spec or {}).get("document_status")
    if not public_product_document(data["page_title"], data["wikitext"], status):
        page.kind = "test"
    elif box is None and any(
        category_for_template(_name(t)) or (t.has("이름") and t.has("제조사"))
        for t in code.filter_templates(recursive=True)
    ):
        page.kind = "unreadable_infobox"
    return page


def _name(template):
    return template_name(template.name)


def _product_only(page):
    if page.kind == "unreadable_infobox":
        raise NotChecked("infobox_not_top_level")
    if page.kind != "product":
        raise NotApplicable


def _tokens(text):
    return set(_TOKEN.findall(text.casefold()))


def _param_for(category, key):
    path = "fields." + key
    for target in research_targets(category):
        if path in target["record_paths"]:
            return target["param"]
    return None


def _states(category, param, text):
    """Whether a row states what it maps: a row of several specs (6 코어 / 12 스레드) states
    them only when it reads as all of them. A reference or a link is read as its reader sees it.
    """
    text = reconcile.shown(text)
    if not text:
        return False
    paths = next(t["record_paths"] for t in research_targets(category) if t["param"] == param)
    if len(paths) < 2:
        return True
    try:
        canonical_param(category, param, text)
    except (ValueError, KeyError, TypeError):
        return False
    return True


def _filled(page, key):
    """A spec is filled when it is common, or stated for every revision of a page with one
    infobox per revision.
    """
    spec = page.spec or {}
    param = _param_for(page.category, key)
    if page.boxes.has_revisions:
        # Each infobox is complete: a spec with a row is filled when every infobox shows it,
        # whatever a stale projection still stores.
        if param is not None:
            return all(_states(page.category, param, shown.get(param)) for shown in page.shown)
        revisions = [r for r in spec.get("revisions") or [] if isinstance(r, dict)]
        return key in (spec.get("fields") or {}) or bool(
            revisions and all(key in (r.get("fields") or {}) for r in revisions)
        )
    if key in (spec.get("fields") or {}):
        return True
    # A spec every SKU of a family states (each capacity's price) is stated.
    if key in stated_by_skus(page.category or "", spec.get("skus")):
        return True
    return param is None or bool(page.params.get(param))


def check_identity(page):
    _product_only(page)
    found = []
    if page.category != "motherboard" and not page.params.get("제조사"):
        found.append(
            issue("MISSING_MANUFACTURER", field="제조사", evidence="제조사 칸이 비어 있음")
        )
    name = page.params.get("이름", "")
    if name and identity_key(name) != identity_key(page.title):
        found.append(_name_issue(name, page.title))
    identity = (page.spec or {}).get("identity") or {}
    if identity.get("model"):
        full = f"{identity.get('manufacturer', '')} {identity['model']}"
        if identity_key(page.title) not in {identity_key(full), identity_key(identity["model"])}:
            found.append(
                issue(
                    "PROJECTION_IDENTITY_MISMATCH",
                    field=PARAMETER,
                    evidence=f"제목 {page.title!r}, 정규화 사양 {full!r}",
                )
            )
    number = identity.get("model_number")
    skus = [row.get("sku") for row in (page.spec or {}).get("skus") or [] if isinstance(row, dict)]
    if number and skus and identity_key(number) not in {identity_key(s or "") for s in skus}:
        found.append(
            issue("SKU_IDENTITY_MISMATCH", field="skus", evidence=f"모델 번호 {number}, SKU {skus}")
        )
    found.extend(_revision_layout(page))
    if not (page.spec or {}).get("revisions"):
        words = sorted({m.group(0) for m in _VERSION.finditer(page.body)} - set(page.title.split()))
        if words:
            found.append(
                issue(
                    "VERSION_SCOPE_UNCLEAR",
                    field="revisions",
                    evidence=f"본문의 버전 표현 {words}, 정규화 revisions 없음",
                )
            )
    return found


def _revision_layout(page):
    """One infobox per hardware revision, or revisions kept inside a single infobox."""
    if page.boxes.kind is BoxKind.INVALID:
        return [
            issue(
                "REVISION_INFOBOX_INVALID",
                field=problem.value,
                evidence=f"인포박스 {len(page.boxes.boxes)}개: {problem.value}",
            )
            for problem in page.boxes.problems
        ]
    names = [r.get("name") for r in (page.spec or {}).get("revisions") or [] if isinstance(r, dict)]
    if page.boxes.kind is BoxKind.SINGLE and names:
        return [
            issue(
                "REVISION_INFOBOXES_MISSING",
                field="revisions",
                evidence=f"버전 {names}이(가) 한 인포박스와 정규화 사양에만 있음",
            )
        ]
    return []


def _name_issue(name, title):
    left, right = _tokens(name), _tokens(title)
    shorter, longer = sorted((identity_key(name), identity_key(title)), key=len)
    coverage = len(shorter) / max(len(longer), 1)
    if left <= right or right <= left:
        severity = "low" if coverage >= 0.5 else "medium" if coverage >= 0.35 else "high"
    else:
        severity = "medium" if left & right else "high"
    return issue(
        "NAME_MISMATCH", field="이름", severity=severity, evidence=f"제목 {title!r}, 이름 {name!r}"
    )


def _deciding_facts(page):
    """The facts applicability rules read, one set per infobox: the stored record, with a
    visible row filling a fact the record lacks.
    """
    schema = CATEGORIES.get(page.category or "", {}).get("fields", {})
    shown = {}
    for key, spec in schema.items():
        raw = page.params.get(spec.get("param") or "")
        if not raw:
            continue
        try:
            shown[key] = parse(spec, raw)
        except (ValueProblem, ValueError, TypeError, KeyError):
            continue
    return [{**shown, **view} for view in views(page.spec if isinstance(page.spec, dict) else {})]


def check_infobox(page):
    _product_only(page)
    found = []
    core = CORE_FIELDS.get(page.category, set())
    facts = _deciding_facts(page)
    for key in sorted(core):
        if not _filled(page, key) and applies_to_any(page.category, key, facts):
            found.append(
                issue(
                    "MISSING_CORE_SPEC",
                    field=_param_for(page.category, key) or key,
                    evidence=f"핵심 사양 {key}이 비어 있음",
                )
            )
    for key in recommended_fields(page.category):
        if key not in core and not _filled(page, key) and applies_to_any(page.category, key, facts):
            found.append(
                issue(
                    "MISSING_RECOMMENDED_SPEC",
                    field=_param_for(page.category, key) or key,
                    severity="medium" if page.category == "psu" else None,
                    evidence=f"권장 사양 {key}이 비어 있음",
                )
            )
    report = report_wikitext(page.title, page.wikitext, page.data.get("revision_id"))
    unresolved = [c for c in report["changes"] if c["status"] == "unresolved" and c["before"]]
    for change in unresolved:
        found.append(
            issue(
                "INFOBOX_VALUE_NONSTANDARD",
                field=change["param"],
                evidence=f"{change['before']!r}: {change.get('message', '')}",
            )
        )
    normalizable = [c["param"] for c in report["changes"] if c["status"] == "format_only"]
    if normalizable:
        found.append(
            issue("INFOBOX_FORMAT_NORMALIZABLE", field="format", evidence=f"대상 칸 {normalizable}")
        )
    found.extend(_projection(page))
    for position, shown in enumerate(page.shown):
        size = axis_problem(page.category, shown)
        if size:
            code = (
                "DIMENSION_AXIS_INVALID" if size["kind"] == "fixed_axis" else "DIMENSION_AXIS_ORDER"
            )
            label = page.boxes.boxes[position].label if page.boxes.has_revisions else ""
            found.append(
                issue(
                    code,
                    field="크기" + (f"@{label}" if label else ""),
                    evidence=f"{size['value']!r}: {size['message']}",
                )
            )
    found.extend(_editorial(page))
    return found


def _projection(page):
    if not page.params.get(PARAMETER):
        return [issue("PROJECTION_MISSING", field=PARAMETER, evidence="정규화 사양 칸이 없음")]
    if page.spec is None:
        return [issue("PROJECTION_INVALID", field=PARAMETER, evidence="정규화 사양이 JSON이 아님")]
    snapshot = _Snapshot(page.wikitext, page.data.get("revision_id"))
    if read(snapshot, {"category": page.category})["projection_valid"]:
        return []
    return [
        issue(
            "PROJECTION_INVALID",
            field=PARAMETER,
            evidence="표시값 hash, 계약 버전, 범주 중 하나가 정규화 사양과 다름",
        )
    ]


@dataclass
class _Snapshot:
    wikitext: str
    revision_id: int | None


def _editorial(page):
    result = validate_draft(page.wikitext, template_name=page.template, mode="new")
    found = []
    for item in result["warnings"] + result["errors"]:
        code = {
            "author_note": "INTERNAL_NOTE_EXPOSED",
            "infobox_note": "INTERNAL_NOTE_EXPOSED",
            "injected_instruction": "INJECTED_INSTRUCTION",
        }.get(item["code"])
        if code:
            found.append(
                issue(
                    code,
                    field=item.get("field", "body"),
                    evidence=item.get("line", item["message"]),
                )
            )
    return found


def check_sources(page):
    _product_only(page)
    sources = [s for s in (page.spec or {}).get("sources") or [] if isinstance(s, dict)]
    if not sources and not page.data["extlinks"]:
        return [issue("SOURCE_MISSING", field="sources", evidence="외부 링크와 출처가 모두 없음")]
    found = []
    known = {s.get("source_id") for s in sources}
    if page.spec:
        scopes = [("", page.spec.get("fields") or {})]
        scopes += [
            (f"@{r.get('name')}", r.get("fields") or {})
            for r in page.spec.get("revisions") or []
            if isinstance(r, dict)
        ]
        for suffix, facts in scopes:
            for key, value in facts.items():
                ids = value.get("source_ids") if isinstance(value, dict) else None
                spec = CATEGORIES[page.category]["fields"].get(key, {})
                dangling = [i for i in ids or [] if i not in known]
                if dangling:
                    found.append(
                        issue(
                            "FIELD_SOURCE_DANGLING",
                            field=key + suffix,
                            evidence=f"없는 출처 ID {dangling}",
                        )
                    )
                elif not ids and spec.get("major"):
                    found.append(
                        issue(
                            "FIELD_SOURCE_MISSING", field=key + suffix, evidence="source_ids 없음"
                        )
                    )
    model = ((page.spec or {}).get("identity") or {}).get("model")
    for source in sources:
        applies = (source.get("applies_to") or {}).get("model")
        if model and applies and identity_key(applies) != identity_key(model):
            found.append(
                issue(
                    "SOURCE_MODEL_MISMATCH",
                    field=source.get("source_id", ""),
                    evidence=f"출처 적용 모델 {applies!r}, 문서 모델 {model!r}",
                )
            )
    if sources and all(
        str(s.get("locator") or "").strip() in PLACEHOLDER_LOCATORS for s in sources
    ):
        found.append(
            issue(
                "SOURCE_LOCATOR_PLACEHOLDER",
                field="sources",
                evidence=f"출처 {len(sources)}건의 위치가 구체적이지 않음",
            )
        )
    if plain_body(page) and "<ref" not in page.body:
        found.append(issue("BODY_CITATION_MISSING", field="body", evidence="본문에 각주 참조 없음"))
    return found


def source_urls(page):
    urls = [s.get("url") for s in (page.spec or {}).get("sources") or [] if isinstance(s, dict)]
    return sorted({u for u in [*urls, *page.data["extlinks"]] if u})


def check_source_links(page):
    _product_only(page)
    urls = source_urls(page)
    if not page.links:
        raise NotChecked("not_requested")
    if not urls:
        raise NotApplicable
    found = [
        issue("SOURCE_UNREACHABLE", field=url, evidence=f"HTTP {page.links[url]['http']}")
        for url in urls
        if page.links.get(url, {}).get("status") == "dead"
    ]
    if not found and any(page.links.get(u, {}).get("status") != "ok" for u in urls):
        raise NotChecked("source_response_inconclusive")
    return found


def plain_body(page):
    parsed = mwparserfromhell.parse(page.body)
    for heading in parsed.filter_headings():
        parsed.remove(heading)
    return parsed.strip_code().strip()


def check_body(page):
    _product_only(page)
    plain = plain_body(page)
    if len(plain) < _EMPTY_BODY_CHARS:
        return [issue("BODY_EMPTY", field="body", evidence=f"본문 {len(plain)}자")]
    found = []
    if len(page.body.strip()) < _THIN_BODY_CHARS:
        found.append(issue("BODY_THIN", field="body", evidence=f"본문 {len(page.body.strip())}자"))
    visible = " ".join(
        [plain, *(v for shown in page.shown for k, v in shown.items() if k != PARAMETER)]
    )
    mixed = _HAN.findall(visible) + _FUSED_LATIN.findall(visible)
    if mixed:
        found.append(
            issue("BODY_LANGUAGE_MIX", field="body", evidence=f"언어 혼합 표현 {mixed[:6]}")
        )
    return found


def skeleton(page):
    """First body paragraph with the page's own values removed, to spot repeated wording."""
    text = plain_body(page).split("\n\n")[0]
    values = [page.title, *(v for shown in page.shown for k, v in shown.items() if k != PARAMETER)]
    for value in sorted({v for v in values if len(v) > 1}, key=len, reverse=True):
        text = text.replace(value, "#")
    return re.sub(r"\d+(?:\.\d+)?", "#", text).strip()[:120]


def check_images(page):
    """Every product infobox's photo: one per hardware revision on a revision page."""
    _product_only(page)
    if not CATEGORIES[page.category].get("photo", True):
        raise NotApplicable
    if not page.boxes.has_revisions:
        return _image_issues(page, page.params.get("사진", ""), "사진")
    found, unchecked = [], None
    for box in page.boxes.boxes:
        try:
            found += _image_issues(page, box.params.get("사진", ""), f"사진@{box.label}")
        except NotChecked as exc:
            unchecked = unchecked or exc
    if unchecked is not None and not found:
        raise unchecked
    return found


def _image_issues(page, raw, field):
    if not raw:
        return [issue("IMAGE_MISSING", field=field, evidence="사진 칸이 비어 있음")]
    name = normalize_file_name(raw)
    if not name:
        raise NotChecked("image_value_not_a_filename")
    info = page.files.get(name)
    if info is None:
        raise NotChecked("file_read_failed")
    if not info["exists"]:
        return [issue("IMAGE_FILE_NOT_FOUND", field=name, evidence="위키에 파일 판이 없음")]
    if info["rights_evidence"]["status"] == "insufficient":
        return [
            issue(
                "IMAGE_RIGHTS_EVIDENCE_INSUFFICIENT",
                field=name,
                evidence=json.dumps(info["rights_evidence"], ensure_ascii=False),
            )
        ]
    return []


def check_image_model(page):
    _product_only(page)
    if not page.params.get("사진"):
        raise NotApplicable
    raise NotChecked("needs_visual_review")


def check_structure(page):
    if page.kind == "test":
        return [issue("TEST_PAGE", field="status", evidence="테스트 표시가 있는 문서")]
    if page.kind == "general":
        if _TEST_TITLE.search(page.title):
            return [
                issue("UNMARKED_TEST_PAGE", field="status", evidence="제목만 테스트 문서처럼 보임")
            ]
        raise NotApplicable
    _product_only(page)
    found = []
    categories = set(page.data["categories"])
    expected = EXPECTED_CATEGORY.get(page.category)
    if expected and expected not in categories:
        found.append(issue("CATEGORY_MISSING", field="category", evidence=f"{expected} 없음"))
    for alias, standard in CATEGORY_ALIASES.items():
        if alias in categories and standard in categories:
            found.append(
                issue("CATEGORY_ALIAS_DUPLICATE", field=alias, evidence=f"{alias}, {standard}")
            )
    others = (categories & set(EXPECTED_CATEGORY.values())) - ({expected} if expected else set())
    if others:
        found.append(
            issue(
                "CATEGORY_TEMPLATE_MISMATCH",
                field="category",
                evidence=f"틀 {page.template}, 분류 {sorted(others)}",
            )
        )
    return found


def research_gaps(page):
    """What to look up for this page. Only PSU has body topics the infobox cannot hold."""
    if page.kind != "product":
        return {}
    keys = [*sorted(CORE_FIELDS.get(page.category, set())), *recommended_fields(page.category)]
    facts = _deciding_facts(page)
    missing = [
        _param_for(page.category, k) or k
        for k in dict.fromkeys(keys)
        if not _filled(page, k) and applies_to_any(page.category, k, facts)
    ]
    topics = []
    if page.category == "psu":
        topics = [
            name
            for name, pattern in PSU_BODY_TOPICS.items()
            if not re.search(pattern, page.body, re.IGNORECASE)
        ]
    return {"missing_fields": missing, "body_topics": topics}


CHECKS = {
    "identity": check_identity,
    "infobox": check_infobox,
    "sources": check_sources,
    "source_links": check_source_links,
    "body": check_body,
    "images": check_images,
    "image_model": check_image_model,
    "structure": check_structure,
}

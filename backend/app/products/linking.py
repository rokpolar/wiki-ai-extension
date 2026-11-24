"""Link structured records to Wiki revisions and mark manual edits as stale."""

from __future__ import annotations

from app.products.infobox import category_for_template, template_params
from app.products.memory import SKU_CATEGORIES, SKU_PARAM, load_sku_rows
from app.products.projection import PARAMETER
from app.products.reconcile import bind, differing_rows, generated, read_box
from app.products.record import infobox_hash, normalize_record
from app.products.revision_boxes import (
    REVISION_PARAM,
    BoxKind,
    BoxProblem,
    PageBoxes,
    page_boxes,
    revision_key,
    stored_hardware_revision,
)
from app.wikitext.infobox import infobox_params as current_infobox


def _revision_page(wikitext: str, category: str | None):
    """The page's infoboxes when they are one per hardware revision of a product of this
    category, else None.
    """
    page = page_boxes(wikitext)
    return page if page.has_revisions and page.category == category else None


def infobox_fields(wikitext: str, template: str) -> dict | list[dict]:
    """The infobox's parameters as a draft check wants them: one dict, or one per infobox on a
    page with one infobox per hardware revision.
    """
    page = _revision_page(wikitext, category_for_template(template))
    if page is not None:
        return [box.filled() for box in page.boxes]
    return current_infobox(wikitext, template)


def page_infobox_hash(wikitext: str, template: str) -> str:
    """Hash of what a page's product infoboxes show. One infobox hashes as it always has; a
    page with one infobox per revision hashes every infobox, so an edit to any of them counts,
    and so does a page that now holds another product's infobox too.
    """
    page = page_boxes(wikitext)
    if page.kind is BoxKind.INVALID:
        return infobox_hash({str(i): box.filled() for i, box in enumerate(page.boxes)})
    if not (page.has_revisions and page.category == category_for_template(template)):
        return infobox_hash(current_infobox(wikitext, template))
    return infobox_hash({box.label: box.filled() for box in page.boxes})


def stale_status(stored: dict, snapshot) -> dict:
    """Detect Wiki changes since the record; do not overwrite changed pages with structured
    data.
    """
    if not stored.get("wiki_title"):
        return {"stale": False, "reason": None}
    if not snapshot.exists:
        return {
            "stale": stored.get("wiki_revision_id") is not None,
            "reason": "page_missing" if stored.get("wiki_revision_id") is not None else None,
        }
    if stored.get("wiki_revision_id") is None:
        return {"stale": True, "reason": "page_now_exists"}
    if snapshot.revision_id == stored.get("wiki_revision_id"):
        return {"stale": False, "reason": None}
    normalized = normalize_record(stored["record"])
    live = page_infobox_hash(snapshot.wikitext, normalized["template"])
    if live != stored.get("infobox_hash"):
        return {"stale": True, "reason": "infobox_edited_on_wiki"}
    return {"stale": False, "reason": "revision_changed_infobox_same"}


def matches_record_identity(wikitext: str, record: dict, normalized: dict) -> bool:
    """Compare explicit names/aliases, never fuzzy search candidates."""
    from app.products.normalize import identity_key

    if not normalized["ok"]:
        return False
    box = current_infobox(wikitext, normalized["template"])
    names = [(normalized.get("infobox_fields") or {}).get("이름", ""), *record.get("aliases", [])]
    return identity_key(box.get("이름", "")) in {identity_key(name) for name in names if name}


def linked_record_problem(wikitext: str, record: dict, normalized: dict):
    """First problem between a draft text and its linked, normalized Record, or None.

    Returns (error_code, errors): the identity check comes before version-section checks.
    Callers turn the code into their own response shape.
    """
    if not matches_record_identity(wikitext, record, normalized):
        return "product_draft_identity_conflict", []
    errors = revision_document_errors(wikitext, record, normalized)
    return (errors[0]["code"], errors) if errors else None


_PAGE_PROBLEMS = {
    BoxProblem.UNRELATED: "한 문서에 서로 다른 제품의 인포박스가 있습니다.",
    BoxProblem.LABEL_REQUIRED: "인포박스가 둘 이상이면 모두 `버전`이 있어야 합니다.",
    BoxProblem.DUPLICATE: "같은 `버전`의 인포박스가 둘 이상입니다.",
    BoxProblem.PROJECTION_OUTSIDE_FIRST: "정규화 사양은 첫 인포박스에만 둡니다.",
    BoxProblem.REPEATED_PARAMETER: "한 인포박스에 같은 칸이 둘 이상입니다. 하나만 두세요.",
    BoxProblem.NESTED: "제품 인포박스가 다른 틀이나 태그 안에 있습니다.",
}
# Parameters the server generates or the image workflow owns; they never carry a spec.
_GENERATED = {"이름", REVISION_PARAM, "제조사", "사진", PARAMETER, "문서 상태"}


def _page_issues(page) -> list[dict]:
    return [
        {"code": problem.value, "message": _PAGE_PROBLEMS[problem], "field": REVISION_PARAM}
        for problem in page.problems
    ]


def _legacy_errors(page, record: dict, keys) -> list[dict]:
    """One infobox without `버전` for a record that has revisions: it may show only the
    infobox the record's common facts make, as on a page that has no revisions.
    """
    common = normalize_record({**record, "revisions": []})["infobox_fields"]
    box = page.first.params
    return [
        {
            "code": "mixed_revision_infobox",
            "message": "버전마다 `버전`이 있는 인포박스를 쓰거나, 이 인포박스에는 공통 사양만 쓰세요.",
            "field": key,
        }
        for key in keys
        if box.get(key) and box[key] != common.get(key)
    ]


def _revision_infobox_errors(page, record: dict) -> list[dict]:
    """Each infobox of the page must state what the record states for its revision, read and
    reconciled as reading the page back would: a row missing from it is as wrong as a row that
    differs, and a row the record would not show (용량 the SKUs imply) is not missing.
    """
    category = record["category"]
    hardware = bind(page.boxes, record)
    wanted = {revision_key(stored_hardware_revision(r)): r["name"] for r in record["revisions"]}
    found = [revision_key(h) for h in hardware]
    issues = [
        {
            "code": "revision_infobox_missing",
            "message": "Record의 버전에 해당하는 인포박스가 문서에 없습니다.",
            "field": name,
        }
        for key, name in wanted.items()
        if key not in found
    ]
    references = generated(record)
    for box, hardware_revision, key in zip(page.boxes, hardware, found, strict=True):
        if key not in wanted:
            issues.append(
                {
                    "code": "revision_infobox_unknown",
                    "message": "Record에 없는 버전의 인포박스입니다.",
                    "field": box.label,
                }
            )
            continue
        issues.extend(
            {
                "code": "revision_infobox_mismatch",
                "message": f"{box.label} 인포박스의 값이 그 버전의 Record 사양과 다릅니다.",
                "field": param,
            }
            for param in differing_rows(
                category, read_box(category, box, hardware_revision), record, references[key]
            )
        )
    return issues


def revision_document_errors(wikitext: str, record: dict, normalized: dict) -> list[dict]:
    """Every infobox must say what the record says about its revision, and no revision's
    specs may sit in another's infobox or in the common one.
    """
    page = page_boxes(wikitext)
    if page.kind is BoxKind.INVALID:
        return _page_issues(page)
    if page.category != record["category"]:
        page = PageBoxes(BoxKind.NONE)
    revisions = record.get("revisions")
    if page.kind is not BoxKind.REVISIONS and record.get("category") in SKU_CATEGORIES:
        # One infobox lists every SKU, as the infobox of a record without revisions does.
        common = normalize_record({**record, "revisions": []}) if revisions else normalized
        expected = load_sku_rows(common["infobox_fields"].get(SKU_PARAM))
        actual = load_sku_rows(current_infobox(wikitext, normalized["template"]).get(SKU_PARAM))
        if expected != actual or expected is None:
            return [
                {
                    "code": "memory_sku_mismatch",
                    "message": "SKU별 사양을 Record의 검증된 조합과 일치시켜 주세요.",
                    "field": SKU_PARAM,
                }
            ]
    if page.kind is BoxKind.REVISIONS and not revisions:
        return [
            {
                "code": "revision_infobox_unknown",
                "message": "Record에 버전이 없는데 인포박스에 `버전`이 있습니다.",
                "field": REVISION_PARAM,
            }
        ]
    if not revisions or page.kind is BoxKind.NONE:
        return []
    if page.kind is BoxKind.SINGLE:
        keys = [p for p in template_params(record["category"]) if p not in _GENERATED]
        return _legacy_errors(page, record, keys)
    # A page with one infobox per revision holds the record to that layout's rules.
    strict = normalize_record(record, revision_infoboxes=True)
    if strict["errors"]:
        return [
            {"code": e["code"], "message": e["message"], "field": e.get("path", "")}
            for e in strict["errors"]
        ]
    return _revision_infobox_errors(page, strict["normalized_record"]) + _binding_errors(
        wikitext, record
    )


def _binding_errors(wikitext: str, record: dict) -> list[dict]:
    """Each infobox must be bound to the hardware revision the record gives its `버전`, as
    the page is read: a swapped binding would move every fact to the other revision.
    """
    from types import SimpleNamespace

    from app.products.wiki_record import read

    wanted = {
        revision_key(r["name"]): revision_key(stored_hardware_revision(r))
        for r in record["revisions"]
    }
    observed = read(
        SimpleNamespace(wikitext=wikitext, revision_id=None), {"category": record["category"]}
    )
    return [
        {
            "code": "revision_hardware_mismatch",
            "message": f"{box['name']} 인포박스가 Record와 다른 하드웨어 버전에 묶여 있습니다.",
            "field": box["name"],
        }
        for box in observed.get("infoboxes", [])
        if wanted.get(revision_key(box["name"]))
        not in {None, revision_key(box["hardware_revision"])}
    ]

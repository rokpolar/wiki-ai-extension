"""One product page, several hardware revisions, one infobox per revision.

A model page lists each explicitly named hardware revision in its own complete infobox:
the same `이름` and `제조사`, a distinct `버전`, and every spec that revision has. All boxes
belong to one Product Record. Specs every revision states identically are stored once in
the record's `fields`; the rest live in `revisions[].fields`, so a spec can never be read
as belonging to another revision.

This module is the one rule set for that shape. Validation, extraction, the audit, product
matching and draft linking all classify a page with `classify_boxes` and split facts with
`split_common`, so they cannot disagree about what a page means.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, TypeVar

import mwparserfromhell

from app.products.infobox import category_for_template
from app.products.projection import PARAMETER
from app.products.schema import CATEGORIES
from app.wikitext.infobox import params_of

REVISION_PARAM = "버전"
_NAME_PARAM = "이름"
_MAKER_PARAM = "제조사"

K = TypeVar("K", bound=Hashable)
V = TypeVar("V")


class BoxKind(StrEnum):
    NONE = "none"
    SINGLE = "single"
    REVISIONS = "revisions"
    INVALID = "invalid"


class BoxProblem(StrEnum):
    UNRELATED = "unrelated_product_infoboxes"
    LABEL_REQUIRED = "revision_label_required"
    DUPLICATE = "duplicate_revision"
    PROJECTION_OUTSIDE_FIRST = "projection_outside_first_infobox"
    # MediaWiki shows the last of a repeated parameter, a reader of the text the first.
    REPEATED_PARAMETER = "duplicate_infobox_parameter"
    # A product infobox inside other markup, where a reader of the top level does not see it.
    NESTED = "product_infobox_nested"


@dataclass(frozen=True, eq=False)
class Box:
    """One product infobox on a page. `label` is its `버전` as written, `key` its identity key.
    `params` are the parameters with a value, as a reader of the page sees them: an empty
    duplicate never hides an earlier value.
    """

    node: Any
    category: str
    params: dict[str, str]
    label: str
    key: str

    def filled(self) -> dict[str, str]:
        return dict(self.params)


@dataclass(frozen=True, eq=False)
class PageBoxes:
    kind: BoxKind
    boxes: tuple[Box, ...] = ()
    problems: tuple[BoxProblem, ...] = ()

    @property
    def first(self) -> Box | None:
        return self.boxes[0] if self.boxes else None

    @property
    def category(self) -> str | None:
        return self.boxes[0].category if self.boxes else None

    @property
    def has_revisions(self) -> bool:
        return self.kind is BoxKind.REVISIONS

    def by_key(self) -> dict[str, Box]:
        return {box.key: box for box in self.boxes if box.key}


# A prefix names the kind of label, it is not part of the revision: Rev. A, Rev B, Ver.2, V2.
_LABEL_PREFIX = re.compile(r"^(?:revision|rev|version|ver|v)(?:\.\s*|\s+|(?=\d))", re.IGNORECASE)


def label_hardware_revision(label: str) -> str:
    """The hardware revision a `버전` label names, when no stored revision says otherwise."""
    text = " ".join(str(label or "").split())
    stripped = _LABEL_PREFIX.sub("", text, count=1).strip()
    return stripped or text


def revision_key(hardware_revision: str) -> str:
    """How two spellings of one hardware revision compare: Rev. A, rev A and A are one."""
    return name_key(label_hardware_revision(hardware_revision))


def name_key(text: str) -> str:
    """How two names, labels or hardware revisions compare on a revision page: `identity_key`,
    keeping the letters of every script, so 初期 and 改良 never compare equal.
    """
    folded = unicodedata.normalize("NFKC", text or "").casefold().replace("_", " ")
    folded = re.sub(r"(?<!\d)\.|\.(?!\d)", "", folded)
    return re.sub(r"[^\w.+]|_", "", folded)


def stored_hardware_revision(revision: Mapping[str, Any]) -> str:
    """The hardware revision a stored revision is for. A revision written before every
    revision had to name one is named by its `name`, as it always was.
    """
    return str(revision.get("hardware_revision") or revision.get("name") or "")


def revision_id(product_id: str, hardware_revision: str) -> str:
    """Stable ID of one revision of a product. Derived, never stored."""
    return f"{product_id}@{revision_key(hardware_revision)}"


def _box(node, category: str) -> Box:
    params = params_of(node, keep_empty=False)
    # A comment is not part of the label a reader sees.
    label = " ".join(mwparserfromhell.parse(params.get(REVISION_PARAM, "")).strip_code().split())
    return Box(node, category, params, label, revision_key(label))


def nested_boxes(code) -> list[tuple[Any, str]]:
    """The product infoboxes of parsed wikitext that are not at its top level."""
    top = {id(node) for node in code.filter_templates(recursive=False)}
    return [
        (node, category)
        for node in code.filter_templates(recursive=True)
        if id(node) not in top and (category := category_for_template(str(node.name)))
    ]


def classify_boxes(
    boxes: Iterable[tuple[Any, str]], nested: Iterable[tuple[Any, str]] = ()
) -> PageBoxes:
    """Classify the product infoboxes of a page, given as (template node, category) pairs
    in page order.

    - none: no product infobox.
    - single: one infobox without `버전`.
    - revisions: every infobox has its own non-empty `버전`, all name one product (same
      category, `이름` and `제조사`), and only the first carries `정규화 사양`.
    - invalid: anything else, with every problem found.

    One infobox with a `버전` is a page with a single documented revision. A product infobox
    inside other markup (`nested`) makes a page with a `버전` anywhere invalid; a page of one
    infobox without one reads as it always did.
    """
    items = tuple(_box(node, category) for node, category in boxes)
    hidden = tuple(_box(node, category) for node, category in nested)
    labeled = any(box.label for box in (*items, *hidden))
    if hidden and labeled:
        return PageBoxes(BoxKind.INVALID, items or hidden, (BoxProblem.NESTED,))
    if not items:
        return PageBoxes(BoxKind.NONE)
    if len(items) == 1 and not items[0].label:
        return PageBoxes(BoxKind.SINGLE, items)
    problems: list[BoxProblem] = []
    if len(items) == 1 and not items[0].key:
        problems.append(BoxProblem.LABEL_REQUIRED)
    if any(_repeated(box.node) for box in items):
        problems.append(BoxProblem.REPEATED_PARAMETER)
    if len(items) > 1:
        names = {name_key(box.params.get(_NAME_PARAM, "")) for box in items}
        makers = {name_key(box.params.get(_MAKER_PARAM, "")) for box in items}
        if len({box.category for box in items}) > 1 or len(names) > 1 or len(makers) > 1:
            problems.append(BoxProblem.UNRELATED)
        if any(not box.key for box in items):
            problems.append(BoxProblem.LABEL_REQUIRED)
        keys = [box.key for box in items if box.key]  # an empty one is LABEL_REQUIRED
        if len(set(keys)) != len(keys):
            problems.append(BoxProblem.DUPLICATE)
        if any(box.params.get(PARAMETER) for box in items[1:]):
            problems.append(BoxProblem.PROJECTION_OUTSIDE_FIRST)
    if problems:
        return PageBoxes(BoxKind.INVALID, items, tuple(problems))
    return PageBoxes(BoxKind.REVISIONS, items)


def _repeated(node) -> bool:
    names = [str(param.name).strip() for param in node.params]
    return len(names) != len(set(names))


def page_boxes(wikitext: str) -> PageBoxes:
    """Classify every top-level product infobox of a page. Another product's infobox counts
    too: it makes the page one that names more than one product.
    """
    code = mwparserfromhell.parse(wikitext or "")
    found = []
    for node in code.filter_templates(recursive=False):
        if category := category_for_template(str(node.name)):
            found.append((node, category))
    return classify_boxes(found, nested_boxes(code))


def scoped_source_ids(sources: Iterable[Any]) -> set[str]:
    """The sources that apply to one hardware revision only."""
    return {
        source["source_id"]
        for source in sources or []
        if isinstance(source, dict)
        and isinstance(source.get("applies_to"), dict)
        and source["applies_to"].get("hardware_revision")
        and isinstance(source.get("source_id"), str)
    }


def split_common(
    per_box: Sequence[Mapping[K, V]], scoped: Iterable[str] = ()
) -> tuple[dict[K, V], list[dict[K, V]]]:
    """Split what each box states into what every box states identically and the rest.

    A key is common only when every box has it with an identical value and the value cites
    no source in `scoped`, the sources of one revision; otherwise it stays on each box that
    states it. With one box nothing is common: what a lone revision states is that
    revision's. Facts are keyed by field name, configurations by (name, condition). Order
    follows the first box.
    """
    if len(per_box) < 2:
        return {}, [dict(box) for box in per_box]
    scoped = set(scoped)
    first, rest = per_box[0], per_box[1:]
    common = {
        key: value
        for key, value in first.items()
        if not scoped.intersection(_source_ids(value))
        and all(key in other and other[key] == value for other in rest)
    }
    return common, [{k: v for k, v in box.items() if k not in common} for box in per_box]


def revision_skus(skus: Iterable[Any], hardware_revision: str) -> list[dict]:
    """The SKUs a revision's infobox lists: those of every revision and its own."""
    key = revision_key(hardware_revision)
    return [
        sku
        for sku in skus or []
        if isinstance(sku, dict)
        and (
            not revision_key(sku.get("hardware_revision") or "")
            or revision_key(sku["hardware_revision"]) == key
        )
    ]


def merge_skus(per_box: Sequence[Sequence[dict]], hardware_revisions: Sequence[str]) -> list[dict]:
    """The product's SKUs from what each revision's infobox lists. A row every infobox lists
    identically is the product's; a row only some list is the revision's of each that lists
    it. With one infobox every row is that revision's, as every fact is.
    """
    common = (
        [row for row in per_box[0] if all(row in rows for rows in per_box[1:])]
        if len(per_box) > 1
        else []
    )
    merged = list(common)
    for rows, hardware_revision in zip(per_box, hardware_revisions, strict=True):
        for row in rows:
            # A row names its revision as the page binds the infobox it is in.
            tagged = {**row, "hardware_revision": hardware_revision}
            if row not in common and tagged not in merged:
                merged.append(tagged)
    return merged


def _source_ids(*scopes: Any) -> list[str]:
    found: list[str] = []

    def collect(value):
        if isinstance(value, dict):
            for source_id in value.get("source_ids") or []:
                if source_id not in found:
                    found.append(source_id)
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)

    for scope in scopes:
        collect(scope)
    return found


def _view_configurations(configurations, scope: str) -> list[dict]:
    return [
        {
            "name": config["name"],
            "condition": config.get("condition", ""),
            "scope": scope,
            "fields": {
                key: fact for key, fact in config.items() if key not in {"name", "condition"}
            },
        }
        for config in configurations or []
    ]


def _tagged(record: Mapping[str, Any], facts: Mapping[str, Any] | None, scope: str) -> dict:
    """The facts, each tagged with its scope. A fact the category's schema does not know is
    kept in the record but was never checked, so it stays out of the views.
    """
    known = CATEGORIES.get(record.get("category") or "", {}).get("fields")
    return {
        key: {**fact, "scope": scope} if isinstance(fact, dict) else fact
        for key, fact in (facts or {}).items()
        if known is None or key in known
    }


def common_view(record: Mapping[str, Any]) -> dict:
    """What the product states for every revision, for retrieval."""
    return {
        "product_id": record.get("product_id"),
        "fields": (fields := _tagged(record, record.get("fields"), "common")),
        "configurations": (
            configurations := _view_configurations(record.get("configurations"), "common")
        ),
        "source_ids": _source_ids(fields, configurations),
    }


def revision_views(record: Mapping[str, Any]) -> list[dict]:
    """One self-contained view per revision, each fact tagged `common` or `revision`, so a
    retrieved passage names the revision it holds for.
    """
    product_id = record.get("product_id") or ""
    views = []
    for revision in record.get("revisions") or []:
        hardware_revision = revision.get("hardware_revision") or ""
        fields = {
            **_tagged(record, record.get("fields"), "common"),
            **_tagged(record, revision.get("fields"), "revision"),
        }
        configurations = [
            *_view_configurations(record.get("configurations"), "common"),
            *_view_configurations(revision.get("configurations"), "revision"),
        ]
        views.append(
            {
                "revision_id": revision_id(product_id, hardware_revision) if product_id else None,
                "product_id": product_id,
                "name": revision.get("name"),
                "hardware_revision": hardware_revision,
                "fields": fields,
                "configurations": configurations,
                "source_ids": _source_ids(fields, configurations),
            }
        )
    return views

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
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, TypeVar

import mwparserfromhell

from app.core.titles import template_key
from app.products.infobox import category_for_template
from app.products.normalize import identity_key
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


@dataclass(frozen=True, eq=False)
class Box:
    """One product infobox on a page. `label` is its `버전` as written, `key` its identity key."""

    node: Any
    category: str
    params: dict[str, str]
    label: str
    key: str

    def filled(self) -> dict[str, str]:
        """The parameters with a value, as a reader of the page sees them."""
        return {name: value for name, value in self.params.items() if value}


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
    return identity_key(label_hardware_revision(hardware_revision))


def revision_id(product_id: str, hardware_revision: str) -> str:
    """Stable ID of one revision of a product. Derived, never stored."""
    return f"{product_id}@{revision_key(hardware_revision)}"


def _box(node, category: str) -> Box:
    params = params_of(node)
    label = params.get(REVISION_PARAM, "").strip()
    return Box(node, category, params, label, revision_key(label))


def classify_boxes(boxes: Iterable[tuple[Any, str]]) -> PageBoxes:
    """Classify the product infoboxes of a page, given as (template node, category) pairs
    in page order.

    - none: no product infobox.
    - single: one infobox without `버전`.
    - revisions: every infobox has its own non-empty `버전`, all name one product (same
      category, `이름` and `제조사`), and only the first carries `정규화 사양`.
    - invalid: anything else, with every problem found.

    One infobox with a `버전` is a page with a single documented revision.
    """
    items = tuple(_box(node, category) for node, category in boxes)
    if not items:
        return PageBoxes(BoxKind.NONE)
    if len(items) == 1 and not items[0].label:
        return PageBoxes(BoxKind.SINGLE, items)
    problems: list[BoxProblem] = []
    if len(items) > 1:
        names = {identity_key(box.params.get(_NAME_PARAM, "")) for box in items}
        makers = {identity_key(box.params.get(_MAKER_PARAM, "")) for box in items}
        if len({box.category for box in items}) > 1 or len(names) > 1 or len(makers) > 1:
            problems.append(BoxProblem.UNRELATED)
        if any(not box.label for box in items):
            problems.append(BoxProblem.LABEL_REQUIRED)
        keys = [box.key for box in items if box.key]
        if len(set(keys)) != len(keys):
            problems.append(BoxProblem.DUPLICATE)
        if any(box.params.get(PARAMETER) for box in items[1:]):
            problems.append(BoxProblem.PROJECTION_OUTSIDE_FIRST)
    if problems:
        return PageBoxes(BoxKind.INVALID, items, tuple(problems))
    return PageBoxes(BoxKind.REVISIONS, items)


def page_boxes(wikitext: str, category: str | None = None) -> PageBoxes:
    """Classify a page's top-level product infoboxes. With a category, only calls of that
    category's template count, so a page that also carries another product's infobox is read
    for the one asked about.
    """
    template = template_key(CATEGORIES[category]["template"]) if category else None
    found = []
    for node in mwparserfromhell.parse(wikitext or "").filter_templates(recursive=False):
        if template is not None:
            if template_key(node.name) == template and category:
                found.append((node, category))
        elif found_category := category_for_template(str(node.name)):
            found.append((node, found_category))
    return classify_boxes(found)


def split_common(per_box: Sequence[Mapping[K, V]]) -> tuple[dict[K, V], list[dict[K, V]]]:
    """Split what each box states into what every box states identically and the rest.

    A key is common only when every box has it with an identical value; otherwise it stays
    on each box that states it. Facts are keyed by field name, configurations by
    (name, condition). Order follows the first box.
    """
    if not per_box:
        return {}, []
    first, rest = per_box[0], per_box[1:]
    common = {
        key: value
        for key, value in first.items()
        if all(key in other and other[key] == value for other in rest)
    }
    return common, [{k: v for k, v in box.items() if k not in common} for box in per_box]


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


def _tagged(facts: Mapping[str, Any] | None, scope: str) -> dict:
    return {
        key: {**fact, "scope": scope} if isinstance(fact, dict) else fact
        for key, fact in (facts or {}).items()
    }


def common_view(record: Mapping[str, Any]) -> dict:
    """What the product states for every revision, for retrieval."""
    return {
        "product_id": record.get("product_id"),
        "fields": _tagged(record.get("fields"), "common"),
        "configurations": _view_configurations(record.get("configurations"), "common"),
        "source_ids": _source_ids(record.get("fields"), record.get("configurations")),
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
            **_tagged(record.get("fields"), "common"),
            **_tagged(revision.get("fields"), "revision"),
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

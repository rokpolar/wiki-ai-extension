"""Validate an unsaved article. Product facts are derived from its visible infobox."""

import difflib
import re
from copy import deepcopy
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import mwparserfromhell

import app.core.hashing as hashing
import app.products.records as record_store
import app.storage.db as db
from app.core.errors import AppError
from app.core.hashing import content_hash
from app.core.timeutil import utc_date
from app.core.titles import same_title
from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.documents.evidence import verify as verify_evidence
from app.images.photo_field import reflect_empty_photo
from app.integrations.mediawiki import get_template_data
from app.integrations.mediawiki.fileinfo import verify_wiki_file
from app.integrations.mediawiki.uploads import template_image_param
from app.policy.validate import removed_sections, validate_draft
from app.products import page_identity
from app.products.applicability import coverage
from app.products.dimensions import axis_problem
from app.products.facts import PLACEHOLDER_LOCATORS
from app.products.format_contract import (
    canonical_param,
    lay_out,
    plain_markup,
    rewrite_normalizable,
)
from app.products.infobox import (
    category_for_template,
    research_targets,
)
from app.products.linking import current_infobox
from app.products.normalize import canonical_product_id, identity_key
from app.products.projection import PARAMETER, infobox_projection, load_projection
from app.products.reconcile import (
    bind,
    cite_rows,
    indexed,
    keyed,
    keyed_conflicts,
    read_box,
    reconcile,
    ref_definitions,
    row_owner,
    row_sources,
    unmatched_targets,
    unsettled_conflicts,
)
from app.products.record import CORE_FIELDS, normalize_record
from app.products.revision_boxes import (
    REVISION_PARAM,
    BoxKind,
    BoxProblem,
    classify_boxes,
    name_key,
    nested_boxes,
    revision_key,
    scoped_source_ids,
    stored_hardware_revision,
)
from app.products.rows import (
    CORE_CONFLICT_CHOICES,
    ask,
    choice,
    cited,
    issue,
    parse_skus,
    plain,
    read_rows,
    same_configurations,
    states_same,
    target_ids,
)
from app.products.schema import CATEGORIES, SOURCE_KINDS
from app.products.values import ValueProblem
from app.products.wiki_record import read
from app.wikitext.infobox import params_of

KEEP_PAGE = "keep_existing_page"


def mainspace(snapshot, title):
    if snapshot.namespace != 0 or not same_title(snapshot.page_title, title):
        raise AppError("main_namespace_target_required")


def product_boxes(code):
    found = (
        (node, category_for_template(str(node.name)))
        for node in code.filter_templates(recursive=False)
    )
    return [(node, category) for node, category in found if category]


def _sources(inputs, product, evidence_date=None):
    sources, errors, warnings = [], [], []
    seen = set()
    for raw in inputs:
        if not isinstance(raw, dict):
            errors.append(issue("invalid_source", "근거는 객체여야 합니다."))
            continue
        source = dict(raw)
        sid, kind = source.get("source_id"), source.get("kind")
        if (
            not isinstance(sid, str)
            or not sid.strip()
            or sid in seen
            or kind not in {*SOURCE_KINDS, "user_decision", "wiki"}
        ):
            errors.append(issue("invalid_source", "고유 source_id와 지원되는 kind가 필요합니다."))
            continue
        seen.add(sid)
        targets = source.get("targets")
        if targets is None or targets == []:
            source["targets"] = ["document"]
        elif not isinstance(targets, list) or any(not isinstance(t, str) or not t for t in targets):
            errors.append(
                issue(
                    "source_targets_required",
                    "document, section:<제목>, infobox:<칸>, infobox:<칸>@<버전> 또는 구성 범위를 지정하세요.",
                    source_ids=[sid],
                )
            )
            source["targets"] = []
        source.setdefault("read_status", "client_reported")
        if kind not in {"user_provided", "user_decision"}:
            try:
                url = urlsplit(source.get("url", ""))
                valid = (
                    url.scheme in {"http", "https"}
                    and url.hostname
                    and not url.username
                    and not url.password
                )
            except (ValueError, TypeError):
                valid = False
            if not valid or source.get("read_status") not in {"observed", "client_reported"}:
                errors.append(
                    issue(
                        "source_not_read",
                        "접근 가능한 URL과 실제 조회 근거가 필요합니다.",
                        source_ids=[sid],
                    )
                )
        if not isinstance(source.get("evidence"), str) or not source["evidence"].strip():
            if kind in {"user_provided", "user_decision"}:
                errors.append(
                    issue(
                        "missing_evidence",
                        "실제로 읽은 근거 또는 사용자 제공 내용을 연결하세요.",
                        source_ids=[sid],
                    )
                )
            else:
                source["evidence"] = str(source.get("locator") or source.get("url") or "출처 참조")
        if product and kind == "user_decision":
            errors.append(
                issue(
                    "decision_is_not_fact_evidence",
                    "사용자의 선택은 제품 사양의 근거가 아닙니다.",
                    source_ids=[sid],
                )
            )
        source.setdefault("checked_at", evidence_date or utc_date())
        if kind == "user_provided":
            source.setdefault("locator", "사용자 제공 자료")
        elif kind == "user_decision":
            source.setdefault("locator", "사용자 결정")
        elif str(source.get("locator") or "").strip() in PLACEHOLDER_LOCATORS:
            warnings.append(
                issue(
                    "source_locator_recommended",
                    "가능하면 출처의 어느 표, 절, 문단인지 locator에 적어 두면 좋습니다.",
                    source_ids=[sid],
                )
            )
            source["locator"] = "본문 근거"
        if product:
            source.setdefault("applies_to", {"model": product["model"]})
        sources.append(source)
    return sources, errors, warnings


def _reach(source, boxes):
    """The infoboxes a source's targets speak for: those its `infobox:<칸>@<버전>` targets name
    when it names only such targets, else every infobox.
    """
    targets = source.get("targets") or []
    if targets and all(t.startswith("infobox:") and "@" in t for t in targets):
        scoped = {revision_key(target.rpartition("@")[2]) for target in targets}
        return [box for box in boxes if revision_key(box[0]) in scoped]
    return boxes


def _verify_sources(evidence, boxes, identity, conflicts, pins=None):
    """Check each web source against the server's own read of it (app.documents.evidence).
    Rows are compared as validate returns them, so submit's revalidation of that text
    checks the same values."""
    category = boxes[0][1] if boxes else None

    def shown(key, value):
        text = plain(value)
        if not category:
            return text
        try:
            return canonical_param(category, key, text)
        except (ValueProblem, ValueError, TypeError, KeyError):
            return text

    displayed = [
        (
            plain(params_of(node).get("버전", "")),
            {k: shown(k, v) for k, v in params_of(node).items()},
        )
        for node, _ in boxes
    ]
    dates = {
        spec["param"]
        for spec in (CATEGORIES[category]["fields"].values() if category else ())
        if spec.get("kind") == "date" and spec.get("param")
    }
    return verify_evidence(
        evidence,
        model=str((identity or {}).get("model") or ""),
        boxes=displayed,
        dates=dates,
        conflicts=conflicts,
        pins=pins,
    )


def _public_sources(record, params, retained_ids=(), boxes=None):
    """Publish citation identity, not raw user material or private research notes. `boxes`,
    (버전, hardware revision, displayed values) for each infobox of a revision page, limit a
    user's material to the rows whose facts cite it.
    """
    used = set(retained_ids)

    def collect(value):
        if isinstance(value, dict):
            used.update(value.get("source_ids", []))
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)

    for key in ("fields", "configurations", "skus", "revisions", "source_conflicts"):
        collect(record.get(key, {}))
    visible = "; ".join(
        f"{key}: {plain(value)}" for key, value in params.items() if key != PARAMETER
    )
    cites = [row_sources(record, hardware) for _, hardware, _ in boxes or []]
    public = []
    for source in record["sources"]:
        if source["source_id"] not in used:
            continue
        entry = {
            key: source[key]
            for key in ("source_id", "kind", "url", "checked_at", "verification")
            if key in source
        }
        entry["applies_to"] = {
            key: value
            for key, value in source["applies_to"].items()
            if key in {"model", "hardware_revision", "variant"}
        }
        entry["locator"] = (
            "사용자 제공 자료" if source["kind"] == "user_provided" else source["locator"]
        )
        if source["kind"] == "user_provided" and boxes is None:
            entry["evidence"] = visible
        elif source["kind"] == "user_provided":
            # What a source backs is what cites it, never what an edit of the prose reaches.
            rows = [
                f"{key}@{label}: {plain(value)}"
                for (label, _, display), cited_by in zip(boxes, cites, strict=True)
                for key, value in display.items()
                if source["source_id"] in cited_by.get(key, ())
            ]
            if not rows and not source.get("targets") and source.get("evidence"):
                # A source the page keeps and no row cites now keeps what it was published with.
                entry["evidence"] = source["evidence"]
            else:
                entry["evidence"] = "; ".join(
                    rows
                    or [
                        f"{key}@{label}: {plain(value)}"
                        for label, _, display in _reach(source, boxes)
                        for key, value in display.items()
                        if key != PARAMETER
                    ]
                )
        public.append(entry)
    return public


def _retained_metadata(boxes_text, category, identity, sources, conflicts, baseline):
    """Hidden metadata (aliases, sources, conflicts) the edit must keep, and whether the
    candidate's own projection still describes the same product. `boxes_text` is the text of
    the product infobox, or of every infobox of a page with one per hardware revision.
    """

    proposed = read(SimpleNamespace(wikitext=boxes_text, revision_id=None), {"category": category})
    retained = baseline or {}
    preserve_projection = proposed["projection_valid"] and all(
        identity_key(str(proposed["record"].get(key) or ""))
        == identity_key(str(identity.get(key) or ""))
        for key in ("manufacturer", "model")
    )
    if preserve_projection:
        retained = proposed["record"]
    if retained.get("aliases"):
        identity.setdefault("aliases", deepcopy(retained["aliases"]))
    # Existing hidden metadata has no separate visible parameter. Preserve it rather
    # than regenerating empty arrays during an unrelated article edit.
    sources = deepcopy(sources)
    for source in retained.get("sources", []):
        if not any(s["source_id"] == source["source_id"] for s in sources):
            sources.append(deepcopy(source))
    conflicts = deepcopy(conflicts)
    for conflict in retained.get("source_conflicts", []):
        if conflict not in conflicts:
            conflicts.append(deepcopy(conflict))
    return retained, preserve_projection, sources, conflicts


def _preserved_product_id(baseline, identity, errors):
    """Keep the Product ID observed on the compared wiki revision when identity matches."""
    if not (baseline and baseline.get("product_id")):
        return ""
    observed_id = baseline["product_id"]
    same_identity = all(
        identity_key(str(baseline.get(key) or "")) == identity_key(str(identity.get(key) or ""))
        for key in ("manufacturer", "model", "model_number", "hardware_revision", "variant")
    )
    if (
        not isinstance(observed_id, str)
        or not same_identity
        or identity.get("product_id") not in (None, "", observed_id)
    ):
        errors.append(
            issue(
                "existing_product_identity_conflict",
                "현재 위키의 제품 ID와 식별 정보가 다릅니다. 기존 ID를 바꾸지 말고 대상을 확인하세요.",
                field="product_id",
            )
        )
        return ""
    # An observed public ID is durable identity, not a fresh normalization request.
    identity["product_id"] = observed_id
    return observed_id


def _merge_baseline_sources(record, inherited, errors):
    """Sources the compared page cites stay; an ID never names a different source."""
    existing = {s["source_id"]: s for s in record["sources"]}
    for source in inherited["sources"]:
        current = existing.get(source["source_id"])
        if current is None:
            record["sources"].append(source)
        elif any(current.get(key) != source.get(key) for key in ("kind", "url", "applies_to")):
            errors.append(
                issue(
                    "source_id_rebound",
                    "기존 출처 ID를 다른 근거에 재사용하지 마세요.",
                    source_ids=[source["source_id"]],
                )
            )


def _inherit_baseline(
    code, category, params, configs, baseline, record, errors, questions, old_params
):
    """Only inherit typed data from the actual compared wiki revision, never from an
    arbitrary candidate's hidden JSON. Every visible parameter was reparsed before this.
    A fact whose row neither the compared page nor the candidate shows was stored hidden,
    so no writer removed it, and it is kept.
    """
    inherited = deepcopy(baseline)
    # Filled on either page; an emptied row in the edit does not hide the old value.
    shown = {name for name, value in old_params.items() if value}
    shown |= {name for name, value in params.items() if value}
    visible_paths = {
        path
        for target in research_targets(category)
        if target["param"] in shown
        for path in target["record_paths"]
    }
    for key, fact in inherited["fields"].items():
        if "fields." + key not in visible_paths:
            record["fields"].setdefault(key, fact)
    for old in inherited["configurations"]:
        scope = (old["name"], old.get("condition", ""))
        current = configs.get(scope)
        if current:
            for key, fact in old.items():
                if (
                    key not in {"name", "condition"}
                    and "configurations[]." + key not in visible_paths
                ):
                    current.setdefault(key, fact)
    proposed = load_projection(params.get(PARAMETER), {})
    record["revisions"] = (
        proposed.get("revisions", inherited.get("revisions", []))
        if isinstance(proposed, dict)
        else inherited.get("revisions", [])
    )
    if isinstance(record["revisions"], list):
        retained_version_names = {
            v.get("name")
            for v in record["revisions"]
            if isinstance(v, dict) and isinstance(v.get("name"), str)
        }
        for version in inherited.get("revisions", []):
            if version["name"] not in retained_version_names and _section_text(
                code, version["name"]
            ):
                errors.append(
                    issue(
                        "version_facts_removed",
                        "본문에 남은 버전의 구조화 사양을 삭제하지 말고 함께 유지하세요.",
                        field="section:" + version["name"],
                    )
                )
    # Root assertions must not collapse distinct version-specific values.
    for key in record["fields"]:
        alternatives = [
            v["fields"][key] for v in inherited.get("revisions", []) if key in v.get("fields", {})
        ]
        if (
            alternatives
            and key not in inherited["fields"]
            and any(f != alternatives[0] for f in alternatives[1:])
        ):
            questions.append(
                ask(
                    "mixed_revision_infobox",
                    "서로 다른 버전 사양을 한 인포박스의 공통 값으로 넣을 수 없습니다.",
                    "버전마다 `버전`을 붙인 인포박스를 하나씩 써서 각 버전의 사양을 그 인포박스에만 적을까요?",
                    field=key,
                    choices=CORE_CONFLICT_CHOICES,
                )
            )
    _merge_baseline_sources(record, inherited, errors)


def _normalized_issues(record, *, revision_infoboxes=False):
    """Normalize the Record; conflicts become questions, other problems errors."""
    errors, questions, warnings = [], [], []
    normalized = normalize_record(record, revision_infoboxes=revision_infoboxes)
    for error in normalized["errors"]:
        if error["code"] in {"official_spec_conflict", "model_conflict", "revision_conflict"}:
            questions.append(
                ask(
                    error["code"],
                    error["message"],
                    "출처의 모델, 버전, 조건과 서술 범위를 확인해 주세요.",
                    field=error.get("field", error.get("path", "")),
                    source_ids=error.get("source_ids", []),
                    choices=CORE_CONFLICT_CHOICES,
                )
            )
        else:
            errors.append(error)
    warnings.extend(normalized["warnings"])
    return normalized, errors, questions, warnings


def _embed_projection(
    nodes, category, normalized, params_list, identity, skus, retained, labels=None
):
    """Rewrite display values and set the projection parameter in its layout slot. `nodes` is
    the product infobox, or with `labels` (their `버전`) every infobox of a page with one per
    hardware revision: the projection goes in the first and binds each.
    """
    # Normalizable display strings, including supported composite fields, are
    # rewritten by the shared renderer. Unreadable text and references stay.
    for node, params in zip(nodes, params_list, strict=True):
        for change in rewrite_normalizable(node, category):
            params[change["param"]] = change["after"]
    clean = normalized["normalized_record"]
    shown = [{k: v for k, v in params.items() if k != PARAMETER} for params in params_list]
    revisions = clean.get("revisions", [])
    displays = boxes = None
    if labels:
        displays = [
            (stored_hardware_revision(revision), display)
            for revision, display in zip(revisions, shown, strict=True)
        ]
        boxes = [
            (label, hardware, display)
            for label, (hardware, display) in zip(labels, displays, strict=True)
        ]
    nodes[0].add(
        PARAMETER,
        infobox_projection(
            category,
            clean["fields"],
            clean["configurations"],
            shown[0],
            sources=_public_sources(
                clean,
                params_list[0],
                [s["source_id"] for s in retained.get("sources", [])],
                boxes,
            ),
            skus=skus,
            revisions=revisions,
            identity=identity,
            source_conflicts=clean.get("source_conflicts"),
            displays=displays,
        ),
    )
    for node in nodes:
        lay_out(node, category)


def _plain_names(node):
    return all(plain_markup(p.name) for p in node.params)


def _keep_retained(category, params, fields, retained_fields):
    """The embedded projection keeps facts no visible row states. A fact a row does state is
    read from that row: the display hash binds the text, not its items. The matching hash
    means the row text is the one the stored sources backed, so a corrected reading keeps
    those sources.
    """
    shown = {name for name, value in params.items() if value and name != PARAMETER}
    row_fields = {
        path.removeprefix("fields.")
        for target in research_targets(category)
        if target["param"] in shown
        for path in target["record_paths"]
        if path.startswith("fields.")
    }
    # A stored fact for a shown row that the row's reading did not produce is dropped,
    # e.g. a scalar capacity next to the capacity set a DRAM row states.
    kept = {
        key: deepcopy(fact)
        for key, fact in retained_fields.items()
        if key in fields or key not in row_fields
    }
    for key, fact in fields.items():
        if key not in kept:
            kept[key] = fact
        elif not states_same(kept[key], fact):
            kept[key] = (
                {**fact, "source_ids": kept[key].get("source_ids", [])}
                if kept[key].get("source_ids")
                else fact
            )
    return kept


def _normalize_infobox_name(
    nodes, params_list, identity, questions, warnings, *, key_fn=identity_key
):
    """Auto-prefix manufacturer when `이름` gives the exact model alone; ask only on real mismatch."""
    title_name = page_identity.full_name(identity)
    model_only = page_identity.full_name(identity, with_manufacturer=False)
    actual = plain(params_list[0].get("이름", ""))
    if key_fn(actual) == key_fn(title_name):
        return
    maker = plain(params_list[0].get("제조사", ""))
    same_maker = not maker or identity_key(maker) == identity_key(identity.get("manufacturer", ""))
    if actual and same_maker and key_fn(actual) == key_fn(model_only):
        for node, params in zip(nodes, params_list, strict=True):
            node.add("이름", title_name)
            params["이름"] = title_name
        warnings.append(
            issue(
                "infobox_name_normalized",
                f"인포박스 이름 '{actual}'을 '{title_name}'으로 자동 정규화했습니다.",
                field="이름",
            )
        )
        return
    questions.append(
        ask(
            "product_identity_conflict",
            "인포박스 이름과 대상 모델이 다릅니다.",
            "어느 모델이 실제 작성 대상인지 확인해 주세요.",
            field="이름",
        )
    )


def _product(code, node, category, identity, sources, conflicts, baseline=None, old_params=None):
    errors: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if not _plain_names(node):
        # A comment or template call hides which name MediaWiki matches. Change nothing.
        errors.append(
            issue(
                "infobox_parameter_name_markup",
                "인포박스 칸 이름에서 주석이나 틀을 지워 주세요.",
            )
        )
        return None, errors, questions, warnings
    names = [str(p.name).strip() for p in node.params]
    if len(set(names)) != len(names):
        errors.append(issue("duplicate_infobox_parameter", "중복 인포박스 칸을 정리하세요."))
    else:
        # The server owns the layout; display values and evidence follow it.
        lay_out(node, category)
    params = params_of(node)
    identity = dict(identity or {})
    retained, preserve_projection, sources, conflicts = _retained_metadata(
        str(node), category, identity, sources, conflicts, baseline
    )
    if (
        identity.get("category") not in {None, "", category}
        or not identity.get("manufacturer")
        or not identity.get("model")
    ):
        questions.append(
            ask(
                "product_identity_required",
                "정확한 제조사와 전체 모델명이 필요합니다.",
                "어느 제조사, 모델, 버전을 작성할까요?",
            )
        )
        return None, errors, questions, warnings
    preserved_id = _preserved_product_id(baseline, identity, errors)
    _normalize_infobox_name([node], [params], identity, questions, warnings)
    fields, configs, normalized_conflicts = read_rows(
        node, category, params, sources, conflicts, errors, questions, warnings
    )
    skus = parse_skus(params, sources, deepcopy(retained.get("skus", [])), errors)
    record = {
        **identity,
        "category": category,
        "product_id": preserved_id
        or canonical_product_id(category, identity["manufacturer"], identity["model"]),
        "fields": fields,
        "configurations": list(configs.values()),
        "skus": skus,
        "sources": sources,
        "source_conflicts": normalized_conflicts,
    }
    if preserve_projection:
        record["fields"] = _keep_retained(category, params, fields, retained["fields"])
        if not configs or same_configurations(retained["configurations"], configs):
            record["configurations"] = deepcopy(retained["configurations"])
        record["revisions"] = deepcopy(retained["revisions"])
    if baseline:
        _inherit_baseline(
            code, category, params, configs, baseline, record, errors, questions, old_params or {}
        )
    normalized, e, q, w = _normalized_issues(record)
    errors.extend(e)
    questions.extend(q)
    warnings.extend(w)
    if record.get("revisions"):
        warnings.append(
            issue(
                "revision_infoboxes_missing",
                "한 인포박스와 본문 문단으로 여러 하드웨어 버전을 나눠 적은 문서입니다. 버전마다 `버전`을 붙인 인포박스를 하나씩 쓰면 각 버전의 사양을 따로 구조화합니다.",
                field=REVISION_PARAM,
            )
        )
    if not errors and not questions:
        _embed_projection([node], category, normalized, [params], identity, skus, retained)
    return record, errors, questions, warnings


def _box_sources(sources, label):
    """The sources as one infobox of a revision page sees them. A target `infobox:<칸>@<버전>`
    reaches only the infobox of that 버전, where it counts as `infobox:<칸>`.
    """
    key = revision_key(label)

    def targets(source):
        found = []
        for target in source.get("targets", []):
            base, at, scope = target.rpartition("@")
            if not (at and base.startswith("infobox:")):
                found.append(target)
            elif revision_key(scope) == key:
                found.append(base)
        return found

    return [{**source, "targets": targets(source)} for source in sources]


def _in_box(item, label):
    """An issue found in one infobox of a revision page names that infobox in its field."""
    value = {**item, "field": f"{item.get('field', '')}@{label}"}
    value["issue_id"] = hashing.digest(
        {key: value.get(key) for key in ("code", "message", "field", "source_ids")}
    )[:24]
    return value


_CONFLICT_FIELD = re.compile(r"(?:\$\.)?(?:(revisions\[\d+\])\.)?(?:fields\.)?(.+)")
_DISPUTED = re.compile(r"(?:revisions\[@([^\]]*)\]\.)?(?:fields\.)?([a-z_]+)")


def _page_conflicts(conflicts, category, errors):
    """The caller's conflicts on a revision page, each naming its fact by schema key."""
    schema = CATEGORIES[category]
    found = []
    for conflict in conflicts:
        field = conflict.get("field") if isinstance(conflict, dict) else None
        named = _CONFLICT_FIELD.fullmatch(field) if isinstance(field, str) else None
        if named is None:
            errors.append(issue("invalid_conflict", "충돌 항목에 field와 출처가 필요합니다."))
            continue
        revision, name = named.groups()
        key = next((k for k, s in schema["fields"].items() if s.get("param") == name), name)
        item = {**conflict, "field": f"{revision}.fields.{key}" if revision else key}
        if item not in found:
            found.append(item)
    return found


def _drop_disputed(category, boxes, keys, conflicts):
    """An optional conflicting value leaves every infobox the conflict is about, before any fact
    is read or found common.
    """
    for conflict in conflicts:
        named = _DISPUTED.fullmatch(conflict.get("field") or "")
        if conflict.get("severity") != "optional" or named is None:
            continue
        revision, key = named.groups()
        param = CATEGORIES[category]["fields"].get(key, {}).get("param")
        if not param or key in CORE_FIELDS.get(category, set()):
            continue
        for box, box_key in zip(boxes, keys, strict=True):
            if revision in {None, box_key} and box.node.has(param):
                box.node.remove(param)


def _unchanged(page, category, stored, candidate):
    """The record `stored` (the projection text of the compared wiki revision) certifies when
    the candidate's infoboxes are exactly the ones it binds, in order, and the candidate's own
    projection, if any, is that one. None otherwise.
    """
    if not stored or candidate not in (None, load_projection(stored, {})):
        return None
    nodes = [mwparserfromhell.parse(str(box.node)).nodes[0] for box in page.boxes]
    nodes[0].add(PARAMETER, stored)
    observed = read(
        SimpleNamespace(wikitext="\n".join(map(str, nodes)), revision_id=None),
        {"category": category},
    )
    return observed["record"] if observed["projection_valid"] else None


def _unsourced(error, record, labels):
    """A fact without a source, named by the source target that would back it."""
    path = error.get("path", "")
    found = re.fullmatch(
        r"\$\.(?:revisions\[(\d+)\]\.)?(?:fields|configurations\[\d+\])\.(\w+)\.source_ids",
        path,
    )
    empty = error["code"] == "missing_source" or (
        error["code"] == "bad_value" and error.get("actual") == []
    )
    if not empty or found is None:
        return error
    index, key = found.groups()
    param = row_owner(record["category"], key)
    if param is None:
        return error
    target = f"infobox:{param}" + (f"@{labels[int(index)]}" if index is not None else "")
    return issue(
        "missing_source",
        f"'{target}' 칸의 근거가 없습니다. 이 칸을 대상으로 하는 출처를 다시 연결하세요.",
        field=target,
    )


def _revision_product(code, page, identity, sources, conflicts, baseline, stored=None):
    """A page with one complete infobox per hardware revision. A page whose infoboxes the
    compared wiki revision certifies unchanged keeps its record whole; otherwise every infobox
    is read from its rows (`reconcile`), and only what no row shows is kept.
    """
    errors: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    category = page.category
    if not all(_plain_names(box.node) for box in page.boxes):
        errors.append(
            issue(
                "infobox_parameter_name_markup",
                "인포박스 칸 이름에서 주석이나 틀을 지워 주세요.",
            )
        )
        return None, errors, questions, warnings
    for box in page.boxes:
        lay_out(box.node, category)
    identity = dict(identity or {})
    requested = sources
    retained, preserve_projection, sources, _ = _retained_metadata(
        "\n".join(str(box.node) for box in page.boxes),
        category,
        identity,
        sources,
        [],
        baseline,
    )
    if (
        identity.get("category") not in {None, "", category}
        or not identity.get("manufacturer")
        or not identity.get("model")
    ):
        questions.append(
            ask(
                "product_identity_required",
                "정확한 제조사와 전체 모델명이 필요합니다.",
                "어느 제조사, 모델, 버전을 작성할까요?",
            )
        )
        return None, errors, questions, warnings
    preserved_id = _preserved_product_id(baseline, identity, errors)
    _normalize_infobox_name(
        [box.node for box in page.boxes],
        [box.params for box in page.boxes],
        identity,
        questions,
        warnings,
        key_fn=name_key,
    )
    own = retained if preserve_projection else None
    compared = baseline or own
    candidate = load_projection(page.boxes[0].params.get(PARAMETER), None)
    # The compared wiki revision names each box's hardware revision; the candidate's own
    # verified projection only names a box the wiki revision does not.
    hardware = bind(page.boxes, baseline, own)
    keys = [revision_key(h) for h in hardware]
    if len(set(keys)) != len(keys):
        errors.append(
            issue(
                "duplicate_revision",
                "두 인포박스가 같은 하드웨어 버전에 묶입니다. 버전마다 인포박스를 하나씩 두세요.",
                field=REVISION_PARAM,
            )
        )
        return None, errors, questions, warnings
    kept = keyed(compared)["source_conflicts"] if compared else []
    added = keyed_conflicts(_page_conflicts(conflicts, category, errors), keys)
    page_conflicts = kept + [c for c in added if c not in kept]
    # An optional conflicting value leaves its row, which changes what the page shows.
    _drop_disputed(category, page.boxes, keys, page_conflicts)
    labels = [box.label for box in page.boxes]
    # Whether the structured part changed is what the infoboxes show, and nothing else.
    whole = _unchanged(page, category, stored, candidate) if baseline else own
    if whole is not None:
        built: dict[str, Any] = keyed(
            {
                key: deepcopy(whole.get(key) or default)
                for key, default in (
                    ("fields", {}),
                    ("configurations", []),
                    ("revisions", []),
                    ("skus", []),
                    ("source_conflicts", []),
                )
            }
        )
        built["source_conflicts"] += [c for c in added if c not in built["source_conflicts"]]
        built = cite_rows(category, indexed(built), requested, labels)
        params = [params_of(box.node) for box in page.boxes]
    else:
        definitions = ref_definitions(str(code))
        reads = []
        for box, hardware_revision in zip(page.boxes, hardware, strict=True):
            read_ = read_box(
                category, box, hardware_revision, _box_sources(sources, box.label), definitions
            )
            errors.extend(_in_box(item, box.label) for item in read_.errors)
            questions.extend(_in_box(item, box.label) for item in read_.questions)
            warnings.extend(_in_box(item, box.label) for item in read_.warnings)
            reads.append(read_)
        scoped = scoped_source_ids([*sources, *((baseline or {}).get("sources") or [])])
        documents = {
            s["source_id"]
            for s in sources
            if "document" in s.get("targets", [])
            and not any(str(t).startswith("infobox:") for t in s.get("targets", []))
        }
        built = reconcile(
            category, reads, compared, scoped=scoped, conflicts=page_conflicts, documents=documents
        )
        params = [read_.params for read_ in reads]
    errors.extend(
        issue(
            "source_conflict_unsettled",
            "충돌 항목이 가리키는 사양이 이제 공통이거나 한 버전의 것이거나, 다른 사양과 한 칸에 있습니다. 충돌을 다시 지정하세요.",
            field=conflict["field"],
            source_ids=conflict.get("source_ids"),
        )
        for conflict in unsettled_conflicts(category, built, params)
    )
    record = {
        **identity,
        "category": category,
        "product_id": preserved_id
        or canonical_product_id(category, identity["manufacturer"], identity["model"]),
        **built,
        "sources": sources,
    }
    errors.extend(
        issue(
            "source_target_unmatched",
            f"'{target}' 칸에 이 출처가 뒷받침하는 사양이 없습니다. 인포박스에 있는 칸과 버전을 대상으로 지정하세요.",
            field=target,
            source_ids=[source_id],
        )
        for target, source_id in unmatched_targets(record, requested)
    )
    if baseline:
        _merge_baseline_sources(record, deepcopy(baseline), errors)
    normalized, e, q, w = _normalized_issues(record, revision_infoboxes=True)
    errors.extend(_unsourced(error, record, labels) for error in e)
    questions.extend(q)
    warnings.extend(w)
    if not errors and not questions:
        _embed_projection(
            [box.node for box in page.boxes],
            category,
            normalized,
            [params_of(box.node) for box in page.boxes],
            identity,
            record["skus"],
            retained,
            labels=labels,
        )
    return record, errors, questions, warnings


def _resolve_title(title, record, snapshot, before, category, owner, decision):
    params = current_infobox(str(before), CATEGORIES[category]["template"])
    spec = load_projection(params.get(PARAMETER), {})
    stored = record_store.get_product_record(record["product_id"], owner) if owner else None
    result = page_identity.resolve(
        title,
        record,
        page_exists=snapshot.exists,
        params=params,
        spec=spec if isinstance(spec, dict) else {},
        bound_product_id=record["product_id"]
        if stored and same_title(stored.get("wiki_title") or "", title)
        else "",
    )
    if result["status"] == "unproven" and snapshot.exists and decision == KEEP_PAGE:
        return {"status": "user_decision", "basis": result["basis"]}
    return result


def _title_question(title, record, snapshot, resolution):
    product = page_identity.full_name(record)
    keep = choice(
        "기존 문서 유지",
        f"'{title}' 문서를 그대로 두고 '{product}' 제품으로 연결한 뒤 다시 검증합니다. 사양 근거나 게시 승인은 아닙니다.",
        KEEP_PAGE,
        target=f"문서 '{title}'의 제품 식별",
        revalidation_required=True,
        separate_write_required=False,
    )
    rename = choice(
        "제목 변경 검토",
        f"'{product}'로 제목을 바꾸는 작업을 따로 검토합니다. 기존 링크와 리다이렉트에 영향이 있고, 이 후보는 게시하지 않습니다.",
        "review_title_change",
        target=f"문서 제목 '{title}'",
        revalidation_required=True,
        separate_write_required=True,
    )
    other = choice(
        "다른 제품 지정",
        "현재 후보를 게시하지 않고 제조사, 모델, 버전을 다시 지정해 새로 준비합니다.",
        "change_target",
        target="제조사, 모델, 버전",
        revalidation_required=True,
        separate_write_required=False,
    )
    return ask(
        "target_identity_conflict",
        f"문서 '{title}'와 후보 제품 '{product}'가 같은 제품인지 확인되지 않았습니다.",
        f"'{title}' 문서에 '{product}' 내용을 작성할까요?",
        choices=[keep, rename, other]
        if snapshot.exists and resolution["status"] == "unproven"
        else [rename, other],
    )


def _section_text(parsed, title):
    return [
        str(section)
        for section in parsed.get_sections(include_lead=False, flat=True)
        if section.filter_headings() and str(section.filter_headings()[0].title).strip() == title
    ]


_PAGE_PROBLEMS = {
    BoxProblem.LABEL_REQUIRED: "인포박스가 둘 이상이면 모두 `버전`이 있어야 합니다.",
    BoxProblem.DUPLICATE: "같은 `버전`의 인포박스가 둘 이상입니다. 버전마다 하나씩만 두세요.",
    BoxProblem.PROJECTION_OUTSIDE_FIRST: "정규화 사양은 첫 인포박스에만 둡니다. 다른 인포박스에서 지워 주세요.",
    BoxProblem.REPEATED_PARAMETER: "한 인포박스에 같은 칸이 둘 이상입니다. 하나만 두세요.",
    BoxProblem.NESTED: "제품 인포박스를 다른 틀이나 태그 안에 두지 마세요. 문서 최상위에 두세요.",
}


def _scope_questions(code, page, old_boxes, product, errors, questions):
    """A product page has one recognizable product infobox, one per hardware revision of the
    same model, or none at all.
    """
    if BoxProblem.UNRELATED in page.problems:
        questions.append(
            ask(
                "ambiguous_product_infobox",
                "제품 인포박스가 서로 다른 제품이거나 모델 이름이 다릅니다.",
                "한 모델의 하드웨어 버전별 문서인지, 비교 문서인지 범위를 확인해 주세요.",
                choices=[
                    choice(
                        "한 모델의 버전별 인포박스",
                        "같은 이름과 제조사에 서로 다른 `버전`을 붙인 인포박스로 다시 검증합니다.",
                        "revision_infoboxes",
                    ),
                    choice(
                        "한 제품 문서",
                        "인포박스 하나만 남긴 후보를 다시 검증합니다.",
                        "single_product",
                    ),
                    choice(
                        "비교/안내 문서",
                        "제품 인포박스를 제거한 일반 문서로 다시 검증합니다.",
                        "general_article",
                    ),
                ],
            )
        )
    else:
        errors.extend(
            issue(problem.value, _PAGE_PROBLEMS[problem], field=REVISION_PARAM)
            for problem in page.problems
        )
    if (product or old_boxes) and page.kind is BoxKind.NONE:
        errors.append(
            issue("product_infobox_required", "제품 문서에는 해당 제품 인포박스가 필요합니다.")
        )
    if page.kind is BoxKind.NONE and any(
        node.has("제조사") and node.has("이름") for node in code.filter_templates()
    ):
        questions.append(
            ask(
                "unrecognized_product_template",
                "제품 틀의 범주를 확인할 수 없습니다.",
                "지원되는 제품 인포박스와 범주를 선택해 주세요.",
                choices=[
                    choice(
                        "지원되는 제품 범주를 지정",
                        "해당 범주 인포박스로 다시 검증합니다.",
                        "select_category",
                    ),
                    choice(
                        "일반 안내 문서로 작성",
                        "제품 틀 없이 본문 검증만 합니다.",
                        "general_article",
                    ),
                ],
            )
        )


def _general_conflicts(conflicts, evidence, errors, questions):
    """A general article's source conflicts become questions when they cite real sources."""
    known_ids = {source["source_id"] for source in evidence}
    for conflict in conflicts or []:
        if (
            not isinstance(conflict, dict)
            or not isinstance(conflict.get("field"), str)
            or not isinstance(conflict.get("details"), str)
            or not isinstance(conflict.get("source_ids"), list)
            or not conflict["source_ids"]
            or any(
                not isinstance(sid, str) or sid not in known_ids for sid in conflict["source_ids"]
            )
        ):
            errors.append(
                issue("invalid_conflict", "충돌 항목에 관련 필드와 실제 출처 ID를 연결하세요.")
            )
            continue
        questions.append(
            ask(
                "source_conflict",
                conflict["details"],
                "출처의 적용 조건과 서술 범위를 어떻게 구분할까요?",
                field=conflict["field"],
                source_ids=conflict["source_ids"],
                choices=CORE_CONFLICT_CHOICES,
            )
        )


def _baseline_for(
    snapshot, code, before, node, category, old_box, errors, candidate_page, old_page
):
    """The current wiki Record to compare against, or None when it cannot be trusted. A revision
    page edited on the wiki since its projection was written is read from its rows, and what
    no row shows is kept from that projection.
    """

    old_node, old_category = old_box
    # Caller identity must not overwrite the evidence used to detect an ID conflict.
    prior = read(snapshot, {"category": old_category})
    old_spec = (
        load_projection(str(old_node.get(PARAMETER).value), {}) if old_node.has(PARAMETER) else {}
    )
    old_identity = old_spec.get("identity") if isinstance(old_spec, dict) else None
    has_old_id = isinstance(old_identity, dict) and old_identity.get("product_id")
    if has_old_id and not prior["projection_valid"]:
        errors.append(
            issue(
                "existing_product_identity_unverified",
                "현재 위키의 제품 ID가 포함된 정규화 사양을 확인할 수 없습니다. 원본을 검토하세요.",
                field="product_id",
            )
        )
    if has_old_id and old_category != category:
        errors.append(
            issue(
                "existing_product_identity_conflict",
                "기존 제품 ID가 있는 문서의 제품 범주를 바꾸지 말고 대상을 확인하세요.",
                field="category",
            )
        )
    revision_pages = candidate_page.has_revisions and old_page.has_revisions
    trusted = prior["projection_valid"] or (revision_pages and prior["projection_reconciled"])
    if not (trusted and old_category == category):
        return None
    baseline = prior["record"]
    # Reconcile changed version sections instead of retaining stale hidden facts. A page with
    # one infobox per revision keeps no version facts outside its infoboxes.
    proposed = load_projection(str(node.get(PARAMETER).value) if node.has(PARAMETER) else "", {})
    unchanged_facts = (
        not isinstance(proposed, dict)
        or proposed.get("revisions", baseline["revisions"]) == baseline["revisions"]
    )
    for version in baseline.get("revisions", []) if candidate_page.kind is BoxKind.SINGLE else []:
        if (
            _section_text(code, version["name"]) != _section_text(before, version["name"])
            and unchanged_facts
        ):
            errors.append(
                issue(
                    "version_facts_need_reconciliation",
                    "변경한 버전 본문과 인포박스 정규화 사양.revisions를 근거에 맞춰 함께 갱신한 뒤 재검증하세요.",
                    field="section:" + version["name"],
                )
            )
    return baseline


def _title_resolution(
    title, record, snapshot, before, category, owner, decision, warnings, questions
):
    """Ask before writing a product under a title that does not name it."""
    if not record or page_identity.title_names_product(title, record):
        return None
    resolution = _resolve_title(title, record, snapshot, before, category, owner, decision)
    if resolution["status"] == "user_decision":
        warnings.append(
            issue(
                "title_kept_by_user_decision",
                "사용자 판단으로 기존 문서 제목을 유지합니다. 사양 근거나 게시 승인은 아닙니다.",
            )
        )
    elif resolution["status"] != "same_product":
        questions.append(_title_question(title, record, snapshot, resolution))
    return resolution


def _prose_evidence(text, snapshot, evidence, warnings):
    """Advise when changed prose has no linked or cited source; never blocks publication."""
    prose = mwparserfromhell.parse(text or "")
    for node in list(prose.filter_templates(recursive=False)):
        prose.remove(node)
    for section in prose.get_sections(include_lead=True, flat=True):
        headings = section.filter_headings()
        heading = str(headings[0].title).strip() if headings else ""
        body = str(section).strip()
        if (
            not body
            or body in snapshot.wikitext
            or not section.strip_code().strip()
            or heading in {"각주", "외부 링크", "같이 보기", "출처"}
        ):
            continue
        ids = list(
            dict.fromkeys(
                target_ids(evidence, "section:" + heading)
                + target_ids(evidence, "body")
                + cited(section, evidence)
            )
        )
        if not ids:
            warnings.append(
                issue(
                    "body_evidence_recommended",
                    "변경한 본문에 참고 출처를 연결하면 독자가 확인하기 좋습니다.",
                    field="section:" + heading,
                )
            )


def _file_checks(code, boxes, image_param, errors):
    """User decisions never certify a file. Existing files must be verified; uploaded files
    need provenance.
    """
    files = {
        str(link.title).split(":", 1)[1].split("|", 1)[0].strip()
        for link in code.filter_wikilinks()
        if str(link.title).split(":", 1)[0].casefold() in {"file", "image", "파일", "그림"}
        and ":" in str(link.title)
    }
    for node, _ in boxes if image_param else []:
        if node.has(image_param) and (name := str(node.get(image_param).value).strip()):
            files.add(name)
    if not files:
        return
    with db.connect() as conn:
        for name in files:
            checked = verify_wiki_file(name)
            if checked.get("status") != "verified":
                errors.append(
                    issue(
                        "image_not_verified", "파일을 확인하거나 후보에서 제외하세요.", field=name
                    )
                )
            pending = conn.execute(
                "SELECT 1 FROM image_candidates WHERE wiki_filename=? AND provenance_status!='written'",
                (name,),
            ).fetchone()
            if pending:
                errors.append(
                    issue(
                        "image_provenance_required",
                        "외부 이미지의 권리, 출처 기록을 먼저 완료하세요.",
                        field=name,
                    )
                )


def _candidate_hash(
    title, text, sources, conflicts, product, snapshot, image_selection, title_decision, edit_policy
):
    """The hash submit_document must present. Its input shape is part of the contract."""
    return hashing.digest(
        {
            "title": title,
            "text": text,
            "sources": sources or [],
            "conflicts": conflicts or [],
            "product": product,
            "base_revision_id": snapshot.revision_id,
            "policy": EDITORIAL_POLICY_VERSION,
            "schema": PRODUCT_SCHEMA_VERSION,
            "image_selection": image_selection or {"filename": "", "evidence_digest": ""},
            **({"title_decision": title_decision} if title_decision else {}),
            **({"edit_policy": edit_policy} if edit_policy != "preserve" else {}),
        }
    )


def validate(
    title,
    text,
    snapshot,
    *,
    product=None,
    sources=None,
    conflicts=None,
    evidence_date=None,
    image_selection=None,
    owner="",
    title_decision="",
    edit_policy="preserve",
    snapshot_pins=None,
):
    mainspace(snapshot, title)
    text = text or ""
    initial_boxes = product_boxes(mwparserfromhell.parse(text))
    initial_templatedata = (
        get_template_data(CATEGORIES[initial_boxes[0][1]]["template"]) if initial_boxes else None
    )
    initial_image_param = template_image_param(initial_templatedata) if initial_boxes else None
    if not initial_boxes or all(_plain_names(node) for node, _ in initial_boxes):
        text = reflect_empty_photo(
            text, image_selection, image_param=initial_image_param, caption=title
        )
    code = mwparserfromhell.parse(text)
    before = mwparserfromhell.parse(snapshot.wikitext or "")
    boxes, old_boxes = product_boxes(code), product_boxes(before)
    page = classify_boxes(boxes, nested_boxes(code))
    old_page = classify_boxes(old_boxes, nested_boxes(before))
    errors: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    _scope_questions(code, page, old_boxes, product, errors, questions)
    is_product = bool(boxes or old_boxes or product)
    identity = product or {}
    evidence, source_errors, source_warnings = _sources(
        sources or [], identity if is_product and identity else None, evidence_date
    )
    errors.extend(source_errors)
    warnings.extend(source_warnings)
    source_check = _verify_sources(
        evidence, boxes, identity if is_product else {}, conflicts, snapshot_pins
    )
    if not is_product:
        _general_conflicts(conflicts, evidence, errors, questions)
    record = identity_resolution = baseline = None
    template = image_param = templatedata = None
    if page.kind in {BoxKind.SINGLE, BoxKind.REVISIONS}:
        node, category = boxes[0]
        template = CATEGORIES[category]["template"]
        templatedata = (
            initial_templatedata
            if initial_boxes and initial_boxes[0][1] == category
            else get_template_data(template)
        )
        image_param = template_image_param(templatedata)
        old_usable = old_page.kind in {BoxKind.SINGLE, BoxKind.REVISIONS}
        baseline = (
            _baseline_for(
                snapshot, code, before, node, category, old_boxes[0], errors, page, old_page
            )
            if old_usable and identity
            else None
        )
        if page.kind is BoxKind.REVISIONS:
            old_node = old_boxes[0][0] if baseline and old_page.has_revisions else None
            stored = (
                str(old_node.get(PARAMETER).value)
                if old_node is not None and old_node.has(PARAMETER)
                else None
            )
            record, e, q, w = _revision_product(
                code, page, identity, evidence, conflicts or [], baseline, stored
            )
        else:
            record, e, q, w = _product(
                code,
                node,
                category,
                identity,
                evidence,
                conflicts or [],
                baseline,
                params_of(old_boxes[0][0]) if old_page.kind is BoxKind.SINGLE else {},
            )
        errors.extend(e)
        questions.extend(q)
        warnings.extend(w)
        for box in page.boxes:
            size = axis_problem(category, params_of(box.node))
            if size:
                old = (
                    old_page.by_key().get(box.key)
                    if old_page.has_revisions
                    else old_page.first
                    if old_page.kind is BoxKind.SINGLE
                    else None
                )
                old_size = old.params.get("크기", "") if old and old.params.get("크기") else None
                kept = old_size is not None and old_size == size["value"]
                target = errors if size["kind"] == "fixed_axis" and not kept else warnings
                found = issue("dimension_axis_invalid", size["message"], field="크기")
                target.append(_in_box(found, box.label) if page.has_revisions else found)
        identity_resolution = _title_resolution(
            title, record, snapshot, before, category, owner, title_decision, warnings, questions
        )
    _prose_evidence(text, snapshot, evidence, warnings)
    if not text.strip():
        errors.append(issue("empty_document", "빈 문서는 게시할 수 없습니다."))
    structural = validate_draft(
        str(code),
        template_name=template,
        image_param=image_param,
        mode="edit" if snapshot.exists else "new",
        base_wikitext=snapshot.wikitext,
        edit_policy=edit_policy,
        templatedata=templatedata,
        fields=[params_of(node) for node, _ in boxes]
        if page.has_revisions
        else params_of(boxes[0][0])
        if boxes
        else None,
    )
    errors.extend(structural["errors"])
    warnings.extend(structural["warnings"])
    _file_checks(code, boxes, image_param, errors)
    candidate_text = str(code).strip()
    fingerprint = _candidate_hash(
        title,
        candidate_text,
        sources,
        conflicts,
        product,
        snapshot,
        image_selection,
        title_decision,
        edit_policy,
    )
    return dict(
        outcome="needs_user_input" if questions else "needs_revision" if errors else "ready",
        ready=not errors and not questions,
        published=False,
        saved=False,
        page_title=title,
        content_hash=content_hash(candidate_text),
        candidate_hash=fingerprint,
        base_revision_id=snapshot.revision_id,
        wikitext=candidate_text,
        product_id=record["product_id"] if record else None,
        identity_resolution=identity_resolution,
        errors=errors,
        questions=questions,
        warnings=warnings,
        policy_version=EDITORIAL_POLICY_VERSION,
        schema_version=PRODUCT_SCHEMA_VERSION,
        edit_policy=edit_policy,
        # The rows the audit would report as missing after publication. Not blocking.
        coverage=coverage(record) if record else None,
        removed_sections=removed_sections(before, code) if snapshot.exists else [],
        verification={
            "format": "server_verified" if not errors else "failed",
            # How each web source's quote compares with what the server read from it. A
            # verified quote is real; whether the fact belongs to this product is not checked.
            **source_check,
        },
        diff="\n".join(
            difflib.unified_diff(snapshot.wikitext.splitlines(), candidate_text.splitlines())
        )[:20000],
    )

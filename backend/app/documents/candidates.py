"""Validate an unsaved article. Product facts are derived from its visible infobox."""

import difflib
import re
from copy import deepcopy
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import mwparserfromhell
from mwparserfromhell.nodes import Text

import app.core.hashing as hashing
import app.products.records as record_store
import app.storage.db as db
from app.core.errors import AppError
from app.core.hashing import content_hash
from app.core.timeutil import utc_date
from app.core.titles import same_title
from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.images.photo_field import reflect_empty_photo
from app.integrations.mediawiki import find_representative_image_param, get_template_data
from app.integrations.mediawiki.fileinfo import verify_wiki_file
from app.policy.validate import removed_sections, validate_draft
from app.products import page_identity
from app.products.dimensions import axis_problem
from app.products.format_contract import lay_out, plain_markup, rewrite_normalizable
from app.products.infobox import (
    NON_SPEC_PARAMS,
    category_for_template,
    research_targets,
    template_params,
)
from app.products.linking import current_infobox
from app.products.memory import SKU_PARAM, load_sku_rows
from app.products.normalize import canonical_product_id, identity_key
from app.products.projection import PARAMETER, infobox_projection, load_projection
from app.products.record import CORE_FIELDS, normalize_record
from app.products.revision_boxes import (
    REVISION_PARAM,
    BoxKind,
    BoxProblem,
    classify_boxes,
    label_hardware_revision,
    merge_skus,
    revision_key,
    revision_skus,
    scoped_source_ids,
    split_common,
    stored_hardware_revision,
)
from app.products.schema import CATEGORIES, SOURCE_KINDS
from app.products.values import (
    AMBIGUOUS_LIST_COMMA,
    AMBIGUOUS_LIST_COMMA_MESSAGE,
    ValueProblem,
    facts_equal,
    parse,
    render,
    split_list,
)
from app.products.wiki_record import read
from app.wikitext.infobox import params_of

NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"


def issue(code, message, *, field="", source_ids=None, question="", choices=None):
    value = dict(code=code, message=message, field=field, source_ids=source_ids or [])
    value["issue_id"] = hashing.digest(value)[:24]
    if question:
        value.update(
            question=question,
            choices=choices or [],
            decision_is_not_evidence=True,
        )
    return value


def choice(label, impact, effect, **details):
    return {"label": label, "impact": impact, "effect": effect, **details}


KEEP_PAGE = "keep_existing_page"
JUDGMENT = [
    choice(
        "이 범위로 작성",
        "선택한 대상과 서술 범위만 후보에 남기고 다시 검증합니다. 선택은 사실·이미지 권리·쓰기 승인이 아닙니다.",
        "narrow_scope",
    ),
    choice(
        "다른 대상을 지정",
        "현재 후보는 게시하지 않고 대상을 다시 준비합니다.",
        "change_target",
    ),
]
SPLIT = [
    choice(
        "조건·버전을 나눠 서술",
        "값을 합치거나 최댓값만 남기지 않고 범위별로 다시 검증합니다.",
        "split_conditions",
    ),
    choice(
        "이 주장을 후보에서 제외",
        "확인되지 않은 값을 빼고 다시 검증합니다. 제외는 사실 증명이 아닙니다.",
        "omit_claim",
    ),
]
CORE_CONFLICT_CHOICES = [
    SPLIT[0],
    choice("근거를 더 확인", "모델·출처 충돌을 해결할 때까지 게시하지 않습니다.", "research_more"),
]
COMPOSITE_PARAMS = {"메모리", "크기", "읽기/쓰기 속도", "코어/스레드"}


def ask(code, message, question, *, field="", source_ids=None, choices=None):
    return issue(
        code,
        message,
        field=field,
        source_ids=source_ids,
        question=question,
        choices=choices or JUDGMENT,
    )


def mainspace(snapshot, title):
    if snapshot.namespace != 0 or not same_title(snapshot.page_title, title):
        raise AppError("main_namespace_target_required")


def product_boxes(code):
    found = (
        (node, category_for_template(str(node.name)))
        for node in code.filter_templates(recursive=False)
    )
    return [(node, category) for node, category in found if category]


def _plain(value):
    code = mwparserfromhell.parse(value)
    # Innermost first, so removing an outer reference never detaches an inner one.
    for tag in reversed(code.filter_tags()):
        if str(tag.tag).strip().casefold() == "ref":
            code.remove(tag)
    return code.strip_code().strip()


_TEMPLATE_IN_VALUE = (
    "틀·태그·여러 줄이 들어간 값은 구조화 사양으로 읽지 않습니다. 한 줄의 텍스트로 적으세요."
)
_KEPT_MARKUP = {"''", "'''"}


def _without_refs(value):
    code = mwparserfromhell.parse(value)
    for tag in reversed(code.filter_tags()):
        if str(tag.tag).strip().casefold() == "ref":
            code.remove(tag)
    for template in code.filter_templates(recursive=False):
        if str(template.name).strip() == "!":
            code.replace(template, "|")
    return code


_LINE_TAGS = {"br", "li", "dt", "dd"}


def _readable(value, *, lines=False):
    """Plain text of a typed value, or None when stripping markup would lose part of it:
    a template or parameter keeps text in arguments, and a tag such as <math> renders
    from text strip_code drops. Bold and italic stay. A line break, <br> or list bullet
    is a boundary: free text (lines=True) keeps it as "; ", other kinds refuse it.
    """
    code = _without_refs(value)
    tags = code.filter_tags()
    allowed = _KEPT_MARKUP | (_LINE_TAGS if lines else set())
    if (
        code.filter_templates()
        or code.filter_arguments()
        or (not lines and "\n" in str(code).strip())
        or any(
            tag.wiki_markup not in _KEPT_MARKUP and str(tag.tag).strip().lower() not in allowed
            for tag in tags
        )
    ):
        return None
    for tag in tags:
        if str(tag.tag).strip().lower() == "br":
            code.replace(tag, "\n")
    rows = [" ".join(row.split()) for row in code.strip_code().splitlines()]
    return "; ".join(row for row in rows if row)


def _list_items(value):
    """List items split outside brackets; links and other markup stay inside one item."""
    nodes = _without_refs(value).nodes
    return split_list([(str(node), isinstance(node, Text)) for node in nodes], ",;")


def _fact(text, spec):
    """Only lossless, explicit forms. Never guess axes, modes or SKU combinations."""
    raw = text
    text = _readable(text, lines=spec["kind"] == "text")
    if text is None:
        raise ValueError(_TEMPLATE_IN_VALUE)
    if text in {"", "미상", "알 수 없음", "unknown"}:
        return {"state": "unknown"}
    if text == "해당 없음":
        return {"state": "not_applicable"}
    kind = spec["kind"]
    if kind == "text":
        return {"value": " ".join(text.split())}
    condition = ""
    context = re.fullmatch(r"(.*?)\s+\(([^()]*)\)", text)
    if context and kind not in {"dimensions", "price", "warranty", "list"}:
        text, condition = context.groups()
    result: dict[str, Any] = {}
    if kind in {"quantity", "integer"}:
        m = re.fullmatch(rf"({NUMBER})\s*{re.escape(spec.get('unit', ''))}", text)
        if not m:
            raise ValueError("값과 정확한 단위를 써 주세요.")
        value = float(m[1])
        if kind == "integer" and not value.is_integer():
            raise ValueError("정수가 필요합니다.")
        result = {"value": int(value) if value.is_integer() else value}
        if spec.get("unit"):
            result["unit"] = spec["unit"]
    elif kind == "enum":
        matches = [
            v
            for v in spec["choices"]
            if text.casefold() in {v.casefold(), spec.get("labels", {}).get(v, v).casefold()}
        ]
        if len(matches) != 1:
            raise ValueError(
                "허용된 표시값: "
                + ", ".join(spec.get("labels", {}).get(v, v) for v in spec["choices"])
            )
        result = {"value": matches[0]}
    elif kind == "bool":
        if text not in {"예", "아니요"}:
            raise ValueError("예 또는 아니요를 써 주세요.")
        result = {"value": text == "예"}
    elif kind == "date":
        m = re.fullmatch(r"(\d{4})(?:년\s*|-)(\d{1,2})(?:(?:월\s*|-)(\d{1,2})일?)?월?", text)
        if m:
            result = {"value": f"{m[1]}-{int(m[2]):02d}" + (f"-{int(m[3]):02d}" if m[3] else "")}
        else:
            result = {"value": text.removesuffix("년")}
    elif kind == "dimensions":
        axes = spec["axes"]
        m = re.fullmatch(
            rf"(.+?)\s*{re.escape(spec['unit'])}\s*\(([^()]+)\)(?:\s*\(([^()]*)\))?", text
        )
        if not m or tuple(re.split(r"[×xX]", m[2])) != tuple(axes):
            raise ValueError("축을 명시하세요. 예: 100 × 200 × 300 mm (W×D×H)")
        numbers = re.split(r"\s*[×xX]\s*", m[1])
        if len(numbers) != len(axes) or any(not re.fullmatch(NUMBER, n) for n in numbers):
            raise ValueError("각 축의 값이 필요합니다.")
        result = {
            "axes": {a: float(n) for a, n in zip(axes, numbers, strict=False)},
            "unit": spec["unit"],
        }
        condition = m[3] or ""
    elif kind == "number_set":
        m = re.fullmatch(rf"(.+?)\s*{re.escape(spec['unit'])}", text)
        values = re.split(r"\s*/\s*", m[1]) if m else []
        if not values or any(not re.fullmatch(NUMBER, n) for n in values):
            raise ValueError("값 목록과 단위가 필요합니다.")
        result = {
            "items": [int(n) if float(n).is_integer() else float(n) for n in values],
            "unit": spec["unit"],
        }
    elif kind == "list":
        if AMBIGUOUS_LIST_COMMA.search(text):
            raise ValueError(AMBIGUOUS_LIST_COMMA_MESSAGE)
        result = {"items": [_fact(item, spec["item"]) for item in _list_items(raw)]}
    elif kind == "warranty":
        m = re.fullmatch(rf"({NUMBER})년(?:\s*\(([^()]*)\))?", text)
        if not m:
            raise ValueError("보증 기간과 지역/조건을 명시하세요.")
        result = {"years": float(m[1]), **({"condition": m[2]} if m[2] else {})}
    elif kind == "price":
        # The shared reader, so the server's own display form (2022년 1월, 1,000) reads back.
        try:
            result = parse(spec, text)
        except ValueProblem as exc:
            raise ValueError(f"{exc} 예: 100 USD (US, 2026-10)") from exc
    else:
        raise ValueError("구성 조건을 명시하여 값을 분리해 주세요.")
    if condition:
        result["condition"] = condition
    if "condition" in result:
        result["condition"] = " ".join(result["condition"].split())
    render(spec, result)  # Reuse the shared numeric/date/unit rules.
    return result


def _sources(inputs, product, evidence_date=None):
    sources, errors = [], []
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
        if not isinstance(source.get("evidence"), str) or not source["evidence"].strip():
            errors.append(
                issue(
                    "missing_evidence",
                    "실제로 읽은 근거 또는 사용자 제공 내용을 연결하세요.",
                    source_ids=[sid],
                )
            )
        targets = source.get("targets", [])
        if (
            not isinstance(targets, list)
            or not targets
            or any(not isinstance(t, str) or not t for t in targets)
        ):
            errors.append(
                issue(
                    "source_targets_required",
                    "document, section:<제목>, infobox:<칸>, infobox:<칸>@<버전> 또는 구성 범위를 지정하세요.",
                    source_ids=[sid],
                )
            )
            source["targets"] = []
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
        if product and kind == "user_decision":
            errors.append(
                issue(
                    "decision_is_not_fact_evidence",
                    "사용자의 선택은 제품 사양의 근거가 아닙니다.",
                    source_ids=[sid],
                )
            )
        source.setdefault("checked_at", evidence_date or utc_date())
        source.setdefault("locator", "사용자 제공 자료" if kind == "user_provided" else "본문 근거")
        source.setdefault("read_status", "client_reported")
        if product:
            source.setdefault("applies_to", {"model": product["model"]})
        sources.append(source)
    return sources, errors


def _ids(sources, target):
    return [
        s["source_id"]
        for s in sources
        if target in s.get("targets", []) or "document" in s.get("targets", [])
    ]


def _cited(fragment, sources):
    found = []
    for tag in fragment.filter_tags(matches=lambda node: str(node.tag).strip().casefold() == "ref"):
        name = next(
            (
                str(attr.value).strip()
                for attr in tag.attributes
                if str(attr.name).strip().casefold() == "name"
            ),
            "",
        )
        content = str(tag.contents or "")
        urls = {
            str(link.url).strip()
            for link in mwparserfromhell.parse(content).filter_external_links()
        }
        for source in sources:
            evidence = source.get("evidence") or ""
            if source.get("source_id") and (
                source["source_id"] == name
                or (source.get("url") and source["url"] in urls)
                or (evidence and evidence in content)
            ):
                found.append(source["source_id"])
    return found


def _linked(sources, target, raw=""):
    ids = _ids(sources, target)
    if raw and "<ref" in str(raw).casefold():
        ids.extend(_cited(mwparserfromhell.parse(str(raw)), sources))
    return list(dict.fromkeys(ids))


def _reach(source, boxes):
    """The infoboxes a source speaks for: those its `infobox:<칸>@<버전>` targets name when it
    names only such targets, those of the revision it applies to when it has no targets (a
    source kept from the page), else every infobox.
    """
    targets = source.get("targets") or []
    scoped = {
        revision_key(target.rpartition("@")[2])
        for target in targets
        if target.startswith("infobox:") and "@" in target
    }
    if targets and all(t.startswith("infobox:") and "@" in t for t in targets):
        return [box for box in boxes if revision_key(box[0]) in scoped]
    applies = (source.get("applies_to") or {}).get("hardware_revision")
    if not targets and applies:
        return [box for box in boxes if revision_key(box[1]) == revision_key(applies)]
    return boxes


def _public_sources(record, params, retained_ids=(), boxes=None):
    """Publish citation identity, not raw user material or private research notes. `boxes`,
    (버전, hardware revision, displayed values) for each infobox of a revision page, limit a
    user's material to the infoboxes it speaks for.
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
        f"{key}: {_plain(value)}" for key, value in params.items() if key != PARAMETER
    )
    public = []
    for source in record["sources"]:
        if source["source_id"] not in used:
            continue
        entry = {
            key: source[key] for key in ("source_id", "kind", "url", "checked_at") if key in source
        }
        entry["applies_to"] = {
            key: value
            for key, value in source["applies_to"].items()
            if key in {"model", "hardware_revision", "variant"}
        }
        reach = _reach(source, boxes) if boxes is not None else None
        if reach is not None and len(reach) == 1 < len(boxes):
            # Targets that reach one revision's infobox only make it that revision's source,
            # which is how the page keeps it once the targets are no longer published.
            entry["applies_to"].setdefault("hardware_revision", None)
            entry["applies_to"]["hardware_revision"] = (
                entry["applies_to"]["hardware_revision"] or reach[0][1]
            )
        entry["locator"] = (
            "사용자 제공 자료" if source["kind"] == "user_provided" else source["locator"]
        )
        if source["kind"] == "user_provided":
            entry["evidence"] = (
                visible
                if boxes is None
                else "; ".join(
                    f"{key}@{label}: {_plain(value)}"
                    for label, _, display in _reach(source, boxes)
                    for key, value in display.items()
                    if key != PARAMETER
                )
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


def _normalize_conflicts(conflicts, schema, category, node, params, values, errors):
    """Map conflict fields to schema keys; drop optional conflicting values from the infobox."""
    normalized_conflicts = []
    for conflict in conflicts:
        if not isinstance(conflict, dict) or not isinstance(conflict.get("field"), str):
            errors.append(issue("invalid_conflict", "충돌 항목에 field와 출처가 필요합니다."))
            continue
        field = conflict["field"].removeprefix("fields.")
        key = next((k for k, s in schema["fields"].items() if s.get("param") == field), field)
        if {**conflict, "field": key} in normalized_conflicts:
            # A retained conflict already names the schema key the caller named by label.
            continue
        normalized_conflicts.append({**conflict, "field": key})
        if conflict.get("severity") == "optional" and key not in CORE_FIELDS.get(category, set()):
            param = schema["fields"].get(key, {}).get("param")
            if param and node.has(param):
                node.remove(param)
                params.pop(param, None)
                values.pop(param, None)
    return normalized_conflicts


def _parse_composites(category, values, schema, sources, fields, errors):
    """Composite display parameters are parsed explicitly rather than taking a maximum."""
    if category == "gpu":
        if "메모리" in values:
            m = re.fullmatch(rf"({NUMBER})\s*GB\s+(.+)", _readable(values["메모리"]) or "")
            if m:
                ids = _linked(sources, "infobox:메모리", values["메모리"])
                fields.update(
                    memory_size={"value": float(m[1]), "unit": "GB", "source_ids": ids},
                    memory_type={"value": m[2], "source_ids": ids},
                )
                values.pop("메모리")
        if "크기" in values:
            chunks = [c.strip() for c in (_readable(values["크기"]) or "").split(",")]
            parsed = {}
            for chunk in chunks:
                for key, label, unit in (
                    ("length", "길이", "mm"),
                    ("height", "높이", "mm"),
                    ("thickness", "두께", "mm"),
                    ("slot_width", "", "슬롯"),
                ):
                    m = re.fullmatch(rf"{label}\s*({NUMBER})\s*{unit}", chunk)
                    if m:
                        parsed[key] = {
                            "value": float(m[1]),
                            "unit": unit,
                            "source_ids": _linked(sources, "infobox:크기", values["크기"]),
                        }
                        break
            if len(parsed) == len(chunks):
                fields.update(parsed)
                values.pop("크기")
        if "TDP" in values:
            if values["TDP"].startswith("칩 TDP "):
                raw_tdp = values.pop("TDP")
                try:
                    fields["chip_tdp"] = {
                        **_fact(raw_tdp.removeprefix("칩 TDP "), schema["fields"]["chip_tdp"]),
                        "source_ids": _linked(sources, "infobox:TDP", raw_tdp),
                    }
                except ValueError as exc:
                    errors.append(issue("unparsed_infobox_value", str(exc), field="TDP"))
            else:
                values["TDP"] = values["TDP"].removeprefix("보드 전력 ")
    if category == "ssd" and "읽기/쓰기 속도" in values:
        m = re.fullmatch(
            rf"읽기\s+({NUMBER})\s*MB/s\s*/\s*쓰기\s+({NUMBER})\s*MB/s",
            _readable(values["읽기/쓰기 속도"]) or "",
        )
        if m:
            for key, value in zip(("read_speed", "write_speed"), m.groups(), strict=False):
                fields[key] = {
                    "value": float(value),
                    "unit": "MB/s",
                    "source_ids": _linked(
                        sources, "infobox:읽기/쓰기 속도", values["읽기/쓰기 속도"]
                    ),
                }
            values.pop("읽기/쓰기 속도")
    if category == "cpu" and "코어/스레드" in values:
        m = re.fullmatch(
            r"(\d+)\s*(?:코어)?\s*/\s*(\d+)\s*(?:스레드)?", _readable(values["코어/스레드"]) or ""
        )
        if m:
            for key, value in zip(("cores", "threads"), m.groups(), strict=False):
                fields[key] = {
                    "value": int(value),
                    "source_ids": _linked(sources, "infobox:코어/스레드", values["코어/스레드"]),
                }
            values.pop("코어/스레드")


_STATED = {"value", "items", "amount", "axes", "years", "state"}


def _stated(stored, parsed):
    """The part of a stored fact its row speaks to: what the row states, every keys's
    value and items, and nothing the row leaves out (a hidden condition, a unit the
    normalizer adds later, sources). Items are trimmed the same way, pair by pair.
    """
    if not isinstance(stored, dict) or not isinstance(parsed, dict):
        return stored
    out = {
        key: value
        for key, value in stored.items()
        if key != "condition" and (key in parsed or key in _STATED)
    }
    if isinstance(out.get("items"), list) and isinstance(parsed.get("items"), list):
        pairs = zip(out["items"], parsed["items"], strict=False)
        out["items"] = [_stated(a, b) for a, b in pairs] + out["items"][len(parsed["items"]) :]
    return out


def _states_same(stored, parsed):
    """Whether a stored fact says what its visible row says. What the row does not show
    stays hidden metadata, as sources do.
    """
    if parsed.get("condition") and parsed.get("condition") != stored.get("condition"):
        return False
    parsed = {k: v for k, v in parsed.items() if k != "condition"}
    return facts_equal(_stated(stored, parsed), parsed)


def _same_configurations(stored, parsed):
    """Whether the stored configurations say what the visible rows say."""
    stored = {(c.get("name"), c.get("condition", "")): c for c in stored}
    if set(stored) != set(parsed):
        return False
    return all(
        set(stored[scope]) == set(config)
        and all(
            _states_same(stored[scope][key], value)
            for key, value in config.items()
            if key not in {"name", "condition"}
        )
        for scope, config in parsed.items()
    )


def _parse_configurations(param, raw, conditional, sources, configs, errors, questions):
    """Values written per configuration, e.g. '기본 (측판 장착): 최대 70 mm; ...'."""
    # References go first: a citation's own semicolons must not start a configuration.
    for text in str(_without_refs(raw)).split(";"):
        readable = _readable(text)
        if readable is None:
            errors.append(issue("unparsed_infobox_value", _TEMPLATE_IN_VALUE, field=param))
            continue
        m = re.fullmatch(r"\s*([^:()]+)(?:\s*\(([^()]*)\))?\s*:\s*(.+)", readable)
        if not m:
            errors.append(
                issue(
                    "configuration_scope_required",
                    "구성을 구분하세요. 예: 기본 (측판 장착): 최대 70 mm",
                    field=param,
                )
            )
            continue
        name = m[1].strip()
        config = {"name": name, "condition": (m[2] or "").strip()}
        remainder = m[3]
        for key, spec in conditional:
            label = {
                "cpu_cooler_max_height": "최대",
                "gpu_max_length": "길이",
                "gpu_max_thickness": "두께",
            }.get(key, "")
            part = re.search(
                rf"(?:^|,\s*){label}\s*({NUMBER}\s*{re.escape(spec.get('unit', ''))})",
                remainder,
            )
            if part:
                config[key] = {
                    **_fact(part[1], spec),
                    "source_ids": _linked(sources, "infobox:" + param, raw),
                }
                remainder = remainder.replace(part.group(0), " ", 1)
        if remainder.strip(" ,"):
            # Anything left unread, a number or a qualifier such as (측판 제거 시), would be
            # dropped from the stored configuration.
            errors.append(
                issue(
                    "composite_value_unresolved",
                    "구성 안의 여러 값을 최댓값으로 합치거나 조건을 지우지 않습니다.",
                    field=param,
                )
            )
        elif not any(key in config for key, _ in conditional):
            errors.append(
                issue(
                    "unparsed_configuration",
                    "구성의 단위와 항목을 확인하세요.",
                    field=param,
                )
            )
        else:
            scope = (name, config["condition"])
            previous = configs.get(scope, {})
            for key in previous.keys() & config.keys() - {"name", "condition"}:
                if previous[key] != config[key]:
                    questions.append(
                        ask(
                            "configuration_spec_conflict",
                            "같은 구성·조건의 사양이 충돌합니다.",
                            "구성·조건 또는 출처를 어떻게 구분할까요?",
                            field=param,
                            choices=CORE_CONFLICT_CHOICES,
                        )
                    )
            configs[scope] = {**previous, **config}


def _parse_params(category, values, schema, sources, fields, configs, errors, questions, warnings):
    """Typed facts for each remaining visible infobox parameter."""
    for param, raw in values.items():
        matches = [(k, spec) for k, spec in schema["fields"].items() if spec.get("param") == param]
        conditional = [
            (k, spec)
            for k, spec in schema.get("configurations", {}).items()
            if spec.get("param") == param
        ]
        if not matches and conditional:
            _parse_configurations(param, raw, conditional, sources, configs, errors, questions)
            continue
        if not matches:
            if param in COMPOSITE_PARAMS:
                errors.append(
                    issue(
                        "composite_value_unresolved",
                        "단위·구성 조건을 지우거나 여러 값의 최댓값으로 합치지 않습니다. 표시된 값 전체를 나눠 적으세요.",
                        field=param,
                    )
                )
            else:
                # Unsupported visible data stays in the article; it cannot silently enter typed indexing.
                warnings.append(
                    issue(
                        "unmapped_infobox_value",
                        "구조화하지 못한 값을 원문으로 보존합니다.",
                        field=param,
                    )
                )
            continue
        if category == "ram" and param in {"용량", "동작 클럭"}:
            matches = [(k, s) for k, s in matches if s["kind"] == "number_set"]
        for key, spec in matches:
            try:
                fact = _fact(raw.removeprefix("전체 ") if key == "total_height" else raw, spec)
                fact["source_ids"] = _linked(sources, "infobox:" + param, raw)
                if key in fields and fields[key].get("value") != fact.get("value"):
                    questions.append(
                        ask(
                            "core_spec_conflict",
                            "같은 사양의 값이 다릅니다.",
                            "출처의 모델·버전·조건 중 어떤 차이인지 확인해 주세요.",
                            field=param,
                            choices=CORE_CONFLICT_CHOICES,
                        )
                    )
                fields[key] = fact
            except (ValueError, ValueProblem, KeyError, TypeError) as exc:
                errors.append(issue("unparsed_infobox_value", str(exc), field=param))


def _parse_skus(params, sources, skus, errors):
    """Explicit SKU rows from the infobox replace the retained ones."""
    if not params.get(SKU_PARAM):
        return skus
    skus = load_sku_rows(params[SKU_PARAM])
    if skus is None:
        errors.append(
            issue("invalid_skus", "SKU 사양에는 조합별 JSON 배열을 사용하세요.", field="SKU 사양")
        )
        skus = []
    for sku in skus:
        sku["source_ids"] = _linked(sources, "infobox:" + SKU_PARAM, params[SKU_PARAM])
    return skus


def _inherit_hidden(
    category,
    params,
    old_params,
    baseline_fields,
    baseline_configs,
    fields,
    configs,
    *,
    whole_configs=False,
):
    """A fact whose row neither the compared page nor the candidate shows was stored hidden,
    so no writer removed it: the candidate keeps it unless it states the fact itself. With
    `whole_configs`, a configuration none of whose rows either page shows is kept whole.
    """
    # Filled on either page; an emptied row in the edit does not hide the old value.
    shown = {name for name, value in old_params.items() if value}
    shown |= {name for name, value in params.items() if value}
    visible_paths = {
        path
        for target in research_targets(category)
        if target["param"] in shown
        for path in target["record_paths"]
    }
    for key, fact in baseline_fields.items():
        if "fields." + key not in visible_paths:
            fields.setdefault(key, fact)
    for old in baseline_configs:
        scope = (old["name"], old.get("condition", ""))
        current = configs.get(scope)
        if (
            whole_configs
            and current is None
            and not any(
                "configurations[]." + key in visible_paths
                for key in old
                if key not in {"name", "condition"}
            )
        ):
            configs[scope] = deepcopy(old)
        elif current:
            for key, fact in old.items():
                if (
                    key not in {"name", "condition"}
                    and "configurations[]." + key not in visible_paths
                ):
                    current.setdefault(key, fact)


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
    _inherit_hidden(
        category,
        params,
        old_params,
        inherited["fields"],
        inherited["configurations"],
        record["fields"],
        configs,
    )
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
                    "출처의 모델·버전·조건과 서술 범위를 확인해 주세요.",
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


def _read_rows(node, category, params, sources, conflicts, errors, questions, warnings):
    """Typed facts and configurations stated by the visible rows of one infobox, and the
    conflicts as the schema keys name them. An optional conflicting value leaves the row.
    """
    fields: dict[str, Any] = {}
    configs: dict[tuple[str, str], dict[str, Any]] = {}
    schema = CATEGORIES[category]
    values = {k: v for k, v in params.items() if k not in NON_SPEC_PARAMS and v}
    normalized_conflicts = _normalize_conflicts(
        conflicts, schema, category, node, params, values, errors
    )
    _parse_composites(category, values, schema, sources, fields, errors)
    _parse_params(category, values, schema, sources, fields, configs, errors, questions, warnings)
    return fields, configs, normalized_conflicts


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
        elif not _states_same(kept[key], fact):
            kept[key] = (
                {**fact, "source_ids": kept[key].get("source_ids", [])}
                if kept[key].get("source_ids")
                else fact
            )
    return kept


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
                "어느 제조사·모델·버전을 작성할까요?",
            )
        )
        return None, errors, questions, warnings
    preserved_id = _preserved_product_id(baseline, identity, errors)
    title_name = page_identity.full_name(identity)
    if identity_key(_plain(params.get("이름", ""))) != identity_key(title_name):
        questions.append(
            ask(
                "product_identity_conflict",
                "인포박스 이름과 대상 모델이 다릅니다.",
                "어느 모델이 실제 작성 대상인지 확인해 주세요.",
                field="이름",
            )
        )
    fields, configs, normalized_conflicts = _read_rows(
        node, category, params, sources, conflicts, errors, questions, warnings
    )
    skus = _parse_skus(params, sources, deepcopy(retained.get("skus", [])), errors)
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
        if not configs or _same_configurations(retained["configurations"], configs):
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


def _revisions_by_key(record):
    """A record's revisions by the key of their name, the `버전` of their infobox."""
    return {
        revision_key(revision["name"]): revision
        for revision in (record or {}).get("revisions") or []
        if isinstance(revision, dict) and isinstance(revision.get("name"), str)
    }


def _box_view(record, key):
    """What a record states for the hardware revision whose key is `key`: the facts every
    revision shares and that revision's own.
    """
    revision = next(
        (
            r
            for r in record.get("revisions") or []
            if isinstance(r, dict) and revision_key(stored_hardware_revision(r)) == key
        ),
        {},
    )
    fields = {**record.get("fields", {}), **revision.get("fields", {})}
    configurations = [*record.get("configurations", []), *revision.get("configurations", [])]
    return fields, configurations


def _hardware_revision(box, *records):
    """The hardware revision an infobox is for: the one the first of `records` that names its
    `버전` stores, else what the label names.
    """
    for record in records:
        if stored := _revisions_by_key(record).get(box.key):
            return stored_hardware_revision(stored)
    return label_hardware_revision(box.label)


_REVISION_PATH = re.compile(r"(\$\.)?revisions\[(\d+)\]")
_REVISION_POINTER = re.compile(r"/revisions/(\d+)(?=/|$)")


def _moves(stored_revisions, keys):
    """Where each stored revision is on the edited page: its place there by hardware revision."""
    return {
        index: keys.index(key)
        for index, revision in enumerate(stored_revisions)
        if isinstance(revision, dict)
        and (key := revision_key(stored_hardware_revision(revision))) in keys
    }


def _readdress(conflicts, moves):
    """Retained conflicts name a revision by its place in the stored record. Each now names the
    place its hardware revision has on the edited page; one whose revision is gone is dropped.
    """
    found = []
    for conflict in conflicts:
        field = conflict.get("field") if isinstance(conflict, dict) else None
        match = _REVISION_PATH.match(field) if isinstance(field, str) else None
        if field is None or match is None:
            found.append(conflict)
        elif int(match[2]) in moves:
            place = f"{match[1] or ''}revisions[{moves[int(match[2])]}]"
            found.append({**conflict, "field": place + field[match.end() :]})
    return found


def _repoint(value, moves, seen=None):
    """A kept fact computed from a revision's fact points at that revision's new place. A
    fact two scopes share is moved once.
    """
    seen = set() if seen is None else seen
    if isinstance(value, list):
        for item in value:
            _repoint(item, moves, seen)
    elif isinstance(value, dict):
        derivation = value.get("derivation")
        if (
            isinstance(derivation, dict)
            and isinstance(derivation.get("inputs"), list)
            and id(derivation) not in seen
        ):
            seen.add(id(derivation))
            derivation["inputs"] = [
                _REVISION_POINTER.sub(
                    lambda m: f"/revisions/{moves.get(int(m[1]), int(m[1]))}", pointer, count=1
                )
                if isinstance(pointer, str)
                else pointer
                for pointer in derivation["inputs"]
            ]
        for child in value.values():
            _repoint(child, moves, seen)


def _row_paths(category, names):
    return {
        path
        for target in research_targets(category)
        if target["param"] in names
        for path in target["record_paths"]
    }


def _keep_unchanged(category, params, old_params, fields, configs, known_fields, known_configs):
    """Rows an edit left as the compared page shows them keep the facts and sources that page
    stores for them. A changed row is read afresh.
    """
    unchanged = {name for name, value in params.items() if value and old_params.get(name) == value}
    paths = _row_paths(category, unchanged)
    fields = _keep_retained(
        category,
        params,
        fields,
        {key: fact for key, fact in known_fields.items() if "fields." + key in paths},
    )
    stored = {(c["name"], c.get("condition", "")): c for c in known_configs}
    shown = _row_paths(category, set(template_params(category)))
    for scope, config in configs.items():
        old = stored.get(scope) or {}
        for key in [k for k in config if k not in {"name", "condition"}]:
            # Each value of a configuration stands alone: an unchanged one keeps its sources.
            if key in old and "configurations[]." + key in paths:
                if _states_same(old[key], config[key]):
                    config[key] = deepcopy(old[key])
        for key, fact in old.items():
            # What no row can show stays with the configuration it belongs to.
            if key not in {"name", "condition"} and "configurations[]." + key not in shown:
                config.setdefault(key, deepcopy(fact))
    return fields


def _with_new_sources(fields, parsed, sources):
    """A fact kept from the page still gains a source the edit newly points at its row."""
    explicit = {
        source["source_id"]
        for source in sources
        if any(target.startswith("infobox:") for target in source.get("targets", []))
    }
    for key, fact in parsed.items():
        if key in {"name", "condition"} or not isinstance(fact, dict):
            continue
        current = fields.get(key)
        if not isinstance(current, dict) or current is fact:
            continue
        ids = current.get("source_ids", [])
        added = [i for i in fact.get("source_ids", []) if i in explicit and i not in ids]
        if added:
            fields[key] = {**current, "source_ids": [*ids, *added]}
    return fields


def _keep_skus(parsed, stored):
    """SKU rows an edit left as they were keep the sources and revision the page stores."""

    def bare(row):
        return {k: v for k, v in row.items() if k not in {"source_ids", "hardware_revision"}}

    kept = []
    for row in parsed:
        match = next((s for s in stored if bare(s) == bare(row)), None)
        kept.append(deepcopy(match) if match is not None else row)
    return kept


def _sku_revision_errors(skus, key):
    """A SKU row may name only the revision of the infobox it is in."""
    if any(revision_key(row.get("hardware_revision") or "") not in {"", key} for row in skus):
        return [
            issue(
                "sku_revision_mismatch",
                "SKU 행의 hardware_revision이 그 인포박스의 `버전`과 다릅니다. 그 버전의 인포박스에 적으세요.",
                field=SKU_PARAM,
            )
        ]
    return []


def _revision_product(code, page, identity, sources, conflicts, baseline, old_page):
    """A page with one complete infobox per hardware revision. Each infobox is read as a
    single-infobox page would be, with its own sources and against its own revision's retained
    facts. What every infobox states identically becomes a common fact and the rest stays with
    the revision that states it, so no spec is attributed to another revision.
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
        names = [str(p.name).strip() for p in box.node.params]
        if len(set(names)) != len(names):
            errors.append(
                _in_box(
                    issue("duplicate_infobox_parameter", "중복 인포박스 칸을 정리하세요."),
                    box.label,
                )
            )
        else:
            lay_out(box.node, category)
    identity = dict(identity or {})
    retained, preserve_projection, sources, kept_conflicts = _retained_metadata(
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
                "어느 제조사·모델·버전을 작성할까요?",
            )
        )
        return None, errors, questions, warnings
    preserved_id = _preserved_product_id(baseline, identity, errors)
    if identity_key(_plain(params_of(page.boxes[0].node).get("이름", ""))) != identity_key(
        page_identity.full_name(identity)
    ):
        questions.append(
            ask(
                "product_identity_conflict",
                "인포박스 이름과 대상 모델이 다릅니다.",
                "어느 모델이 실제 작성 대상인지 확인해 주세요.",
                field="이름",
            )
        )
    # A hardware revision is named by the compared wiki revision, else by the candidate's own
    # projection when it is kept; hidden facts, SKUs and conflicts follow the hardware revision.
    # The candidate's JSON never overrides what the compared revision stores.
    compared = bool(baseline and old_page.has_revisions)
    hardware = [_hardware_revision(box, baseline, retained) for box in page.boxes]
    keys = [revision_key(h) for h in hardware]
    known = baseline if compared else retained
    moves = _moves(known.get("revisions") or [], keys)
    if compared:
        kept_conflicts = deepcopy(baseline.get("source_conflicts") or [])
    conflicts = deepcopy(conflicts)
    for conflict in _readdress(kept_conflicts, moves):
        if conflict not in conflicts:
            conflicts.append(conflict)
    old_boxes = (
        {revision_key(_hardware_revision(box, baseline)): box for box in old_page.boxes}
        if old_page.has_revisions
        else {}
    )
    per_box, skus_per_box, normalized_conflicts = [], [], []
    for position, (box, key) in enumerate(zip(page.boxes, keys, strict=True)):
        params = params_of(box.node)
        box_errors: list[dict[str, Any]] = []
        box_questions: list[dict[str, Any]] = []
        box_warnings: list[dict[str, Any]] = []
        own_sources = _box_sources(sources, box.label)
        fields, configs, box_conflicts = _read_rows(
            box.node,
            category,
            params,
            own_sources,
            conflicts,
            box_errors,
            box_questions,
            box_warnings,
        )
        parsed = dict(fields)
        parsed_configs = {scope: dict(config) for scope, config in configs.items()}
        if position == 0:
            normalized_conflicts = box_conflicts
        else:
            # The conflicts belong to the page: a malformed one is reported once.
            box_errors = [e for e in box_errors if e["code"] != "invalid_conflict"]
        skus = _parse_skus(
            params,
            own_sources,
            deepcopy(
                revision_skus(
                    (baseline if compared else retained).get("skus", []), hardware[position]
                )
            ),
            box_errors,
        )
        box_errors.extend(_sku_revision_errors(skus, key))
        skus_per_box.append(skus)
        old = old_boxes.get(key) if old_page.has_revisions else old_page.first
        if preserve_projection and not compared:
            known_fields, known_configs = _box_view(retained, key)
            fields = _keep_retained(category, params, fields, known_fields)
            if not configs or _same_configurations(known_configs, configs):
                configs = {(c["name"], c.get("condition", "")): deepcopy(c) for c in known_configs}
        elif compared and old is not None:
            known_fields, known_configs = _box_view(deepcopy(baseline), key)
            fields = _keep_unchanged(
                category, params, old.params, fields, configs, known_fields, known_configs
            )
        fields = _with_new_sources(fields, parsed, own_sources)
        for scope, config in configs.items():
            if scope in parsed_configs:
                configs[scope] = _with_new_sources(config, parsed_configs[scope], own_sources)
        if compared and old is not None and old.params.get(SKU_PARAM) == params.get(SKU_PARAM):
            skus = _keep_skus(skus, revision_skus(baseline.get("skus", []), hardware[position]))
            skus_per_box[-1] = skus
        if baseline:
            known_fields, known_configs = _box_view(deepcopy(baseline), key)
            _inherit_hidden(
                category,
                params,
                old.params if old else {},
                known_fields,
                known_configs,
                fields,
                configs,
                whole_configs=True,
            )
        per_box.append((fields, configs))
        errors.extend(_in_box(item, box.label) for item in box_errors)
        questions.extend(_in_box(item, box.label) for item in box_questions)
        warnings.extend(_in_box(item, box.label) for item in box_warnings)
    scoped = scoped_source_ids(sources)
    common_fields, own_fields = split_common([fields for fields, _ in per_box], scoped)
    common_configs, own_configs = split_common([configs for _, configs in per_box], scoped)
    revisions = [
        {
            "name": box.label,
            "hardware_revision": hardware_revision,
            "fields": fields,
            "configurations": list(configs.values()),
        }
        for box, hardware_revision, fields, configs in zip(
            page.boxes, hardware, own_fields, own_configs, strict=True
        )
    ]
    skus = merge_skus(skus_per_box, hardware)
    _repoint([common_fields, common_configs, revisions], moves)
    record = {
        **identity,
        "category": category,
        "product_id": preserved_id
        or canonical_product_id(category, identity["manufacturer"], identity["model"]),
        "fields": common_fields,
        "configurations": list(common_configs.values()),
        "revisions": revisions,
        "skus": skus,
        "sources": sources,
        "source_conflicts": normalized_conflicts,
    }
    if baseline:
        _merge_baseline_sources(record, deepcopy(baseline), errors)
    normalized, e, q, w = _normalized_issues(record, revision_infoboxes=True)
    errors.extend(e)
    questions.extend(q)
    warnings.extend(w)
    if not errors and not questions:
        _embed_projection(
            [box.node for box in page.boxes],
            category,
            normalized,
            [params_of(box.node) for box in page.boxes],
            identity,
            skus,
            retained,
            labels=[box.label for box in page.boxes],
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
        "현재 후보를 게시하지 않고 제조사·모델·버전을 다시 지정해 새로 준비합니다.",
        "change_target",
        target="제조사·모델·버전",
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
                        "같은 이름·제조사에 서로 다른 `버전`을 붙인 인포박스로 다시 검증합니다.",
                        "revision_infoboxes",
                    ),
                    choice(
                        "한 제품 문서",
                        "인포박스 하나만 남긴 후보를 다시 검증합니다.",
                        "single_product",
                    ),
                    choice(
                        "비교·안내 문서",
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


def _baseline_for(snapshot, code, before, node, category, old_box, errors, candidate_page):
    """The current wiki Record to compare against, or None when it cannot be trusted."""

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
    if not (prior["projection_valid"] and old_category == category):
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


def _prose_evidence(text, snapshot, evidence, errors):
    """Changed prose requires observed evidence or trusted user data. Unchanged old text is
    not reasserted.
    """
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
                _ids(evidence, "section:" + heading)
                + _ids(evidence, "body")
                + _cited(section, evidence)
            )
        )
        if not ids:
            errors.append(
                issue(
                    "body_evidence_required",
                    "변경한 본문에 실제 자료 또는 사용자 제공 근거를 연결하세요.",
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
                        "외부 이미지의 권리·출처 기록을 먼저 완료하세요.",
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


def _removed_revisions(old_page, page, edit_policy, errors, baseline=None, record=None):
    """A revision's infobox holds its specs: dropping one drops them, which only a replacement
    the user asked for may do. Revisions compare by hardware revision, so a renamed `버전` that
    keeps its hardware revision removes nothing.
    """
    if not old_page.has_revisions or edit_policy == "replace":
        return
    kept = (
        {revision_key(r["hardware_revision"]) for r in record["revisions"]}
        if record and page.has_revisions
        else set(page.by_key())
        if page.has_revisions
        else set()
    )
    removed = [
        box.label
        for box in old_page.boxes
        if revision_key(_hardware_revision(box, baseline)) not in kept
    ]
    if removed:
        errors.append(
            issue(
                "revision_infobox_removed",
                "기존 버전의 인포박스가 사라짐. 버전을 지우려면 edit_policy=replace로 준비하세요.",
                field=", ".join(removed),
            )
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
):
    mainspace(snapshot, title)
    text = text or ""
    if all(_plain_names(node) for node, _ in product_boxes(mwparserfromhell.parse(text))):
        text = reflect_empty_photo(text, image_selection)
    code = mwparserfromhell.parse(text)
    before = mwparserfromhell.parse(snapshot.wikitext or "")
    boxes, old_boxes = product_boxes(code), product_boxes(before)
    page, old_page = classify_boxes(boxes), classify_boxes(old_boxes)
    errors: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    _scope_questions(code, page, old_boxes, product, errors, questions)
    is_product = bool(boxes or old_boxes or product)
    identity = product or {}
    evidence, source_errors = _sources(
        sources or [], identity if is_product and identity else None, evidence_date
    )
    errors.extend(source_errors)
    if not is_product:
        _general_conflicts(conflicts, evidence, errors, questions)
    record = identity_resolution = baseline = None
    template = image_param = templatedata = None
    if page.kind in {BoxKind.SINGLE, BoxKind.REVISIONS}:
        node, category = boxes[0]
        template = CATEGORIES[category]["template"]
        templatedata = get_template_data(template)
        image_param = find_representative_image_param(templatedata)
        old_usable = old_page.kind in {BoxKind.SINGLE, BoxKind.REVISIONS}
        baseline = (
            _baseline_for(snapshot, code, before, node, category, old_boxes[0], errors, page)
            if old_usable and identity
            else None
        )
        if page.kind is BoxKind.REVISIONS:
            record, e, q, w = _revision_product(
                code, page, identity, evidence, conflicts or [], baseline, old_page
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
        _removed_revisions(old_page, page, edit_policy, errors, baseline, record)
        identity_resolution = _title_resolution(
            title, record, snapshot, before, category, owner, title_decision, warnings, questions
        )
    if page.kind not in {BoxKind.SINGLE, BoxKind.REVISIONS}:
        _removed_revisions(old_page, page, edit_policy, errors)
    _prose_evidence(text, snapshot, evidence, errors)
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
        removed_sections=removed_sections(before, code) if snapshot.exists else [],
        verification={
            "format": "server_verified" if not errors else "failed",
            # The server checks format and identity only; caller-observed facts stay unverified.
            "claims": "unverified",
            "server_source_verified": False,
        },
        diff="\n".join(
            difflib.unified_diff(snapshot.wikitext.splitlines(), candidate_text.splitlines())
        )[:20000],
    )

"""Validate source identity and provenance without rendering or changing facts."""

from __future__ import annotations

from app.core.errors import issue as _issue
from app.products.contract import source_errors
from app.products.values import UNKNOWN

# A source locator that names no table, section or paragraph. Validation refuses it on a
# source an edit supplies, and the audit reports a page whose sources all carry it.
PLACEHOLDER_LOCATORS = frozenset({"", "본문 근거"})


def _is_unknown(value) -> bool:
    return value is None or (isinstance(value, dict) and value.get("state") == UNKNOWN)


def check_sources(record: dict) -> tuple[dict, list[dict]]:
    errors, sources = [], {}
    for index, source in enumerate(record.get("sources", [])):
        path = f"$.sources[{index}]"
        errors.extend(source_errors(source, path))
        if source["source_id"] in sources:
            errors.append(
                _issue(
                    "duplicate_source",
                    "출처 ID가 중복됩니다.",
                    path=path + ".source_id",
                    expected="unique source_id",
                )
            )
        else:
            sources[source["source_id"]] = source
    return sources, errors


def out_of_scope(source: dict, record: dict, *, revision_names: bool = False) -> list[str]:
    """Which of `record`'s `model`, `hardware_revision` and `variant` the product `source`
    applies to differs in. With `revision_names`, Rev. A and A name one hardware revision.
    """
    from app.products.normalize import identity_key
    from app.products.revision_boxes import revision_key

    target = source["applies_to"]
    keys = ["model"] if identity_key(target["model"]) != identity_key(record["model"]) else []
    for key in ("hardware_revision", "variant"):
        same = revision_key if revision_names and key == "hardware_revision" else identity_key
        if target.get(key) and same(target[key]) != same(record.get(key) or ""):
            keys.append(key)
    return keys


def check_fact(
    name: str, spec: dict, value, sources: dict, record: dict, *, revision_names: bool = False
) -> list[dict]:
    """Problems with one fact's sources. With `revision_names` (a page with one infobox per
    hardware revision), Rev. A and A name one hardware revision; otherwise names compare as
    identities do.
    """
    if _is_unknown(value):
        return []
    path = "$" + (name if name.startswith("[") else "." + name)
    ids = value.get("source_ids", [])
    if spec.get("major") and not ids:
        return [
            _issue(
                "missing_source",
                f"'{name}'에 출처 ID가 없음",
                field=name,
                path=path + ".source_ids",
                expected="non-empty source_ids",
            )
        ]
    problems = []
    for source_id in ids:
        source = sources.get(source_id)
        if source is None:
            problems.append(
                _issue(
                    "unknown_source",
                    f"출처 {source_id}가 sources에 없음",
                    field=name,
                    path=path + ".source_ids",
                    expected="existing source_id",
                )
            )
            continue
        for key in out_of_scope(source, record, revision_names=revision_names):
            if key == "model":
                problems.append(
                    _issue(
                        "model_conflict",
                        "출처의 적용 모델이 기록과 다릅니다.",
                        path=path,
                        expected=record["model"],
                        source_id=source_id,
                    )
                )
            else:
                problems.append(
                    _issue(
                        "revision_conflict",
                        "출처의 제품 버전/변형이 기록과 다릅니다.",
                        path=path,
                        expected=record.get(key),
                        source_id=source_id,
                        field=name,
                    )
                )
        if source.get("read_status") == "failed":
            problems.append(
                _issue(
                    "source_read_failed",
                    "실패한 조회를 사실 근거로 사용할 수 없습니다.",
                    path=path,
                    expected="observed or client_reported source",
                )
            )
    if spec["kind"] == "list":
        for index, item in enumerate(value.get("items", [])):
            if isinstance(item, dict):
                problems.extend(
                    check_fact(
                        f"{name}.items[{index}]",
                        spec["item"],
                        {"source_ids": ids, **item},
                        sources,
                        record,
                        revision_names=revision_names,
                    )
                )
    return problems

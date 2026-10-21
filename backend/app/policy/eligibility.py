"""SFF 대상 판정. 애매하면 eligible이 아니라 review로 보낸다."""

from __future__ import annotations

import math

# 표기 부피와 외형 치수로 계산한 부피가 이만큼 넘게 다르면 사람이 확인한다
VOLUME_MISMATCH_RATIO = 0.05


def case_eligibility(
    volume_l: float | None, method: str | None, dims_mm: tuple | None = None
) -> dict:
    if volume_l is not None and (
        isinstance(volume_l, bool)
        or not isinstance(volume_l, (int, float))
        or not math.isfinite(volume_l)
        or volume_l <= 0
    ):
        return {"status": "review", "reason": "유효한 양수 부피가 필요함"}
    if volume_l is None:
        return {"status": "review", "reason": "부피가 없음"}
    if method not in {"manufacturer_stated", "external_box", "internal"}:
        return {"status": "review", "reason": "부피 산정 방식이 없음"}
    if (
        dims_mm
        and len(dims_mm) == 3
        and all(
            isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0
            for x in dims_mm
        )
    ):
        external = dims_mm[0] * dims_mm[1] * dims_mm[2] / 1_000_000
        if (
            method == "external_box"
            and abs(external - volume_l) / max(volume_l, 0.01) > VOLUME_MISMATCH_RATIO
        ):
            return {
                "status": "review",
                "reason": f"외형 치수로 계산한 {external:.2f} L와 표기 {volume_l} L가 다름",
            }
    return {
        "status": "eligible",
        "reason": f"부피 {volume_l} L 확인 ({method}); 부피 크기만으로 제외하지 않음",
    }


def component_eligibility(category: str, *, sff_build_posts: int, official_sff_use: bool) -> dict:
    """부품은 SFF 용도이거나 실제 SFF 빌드 근거가 있어야 한다. GPU를 슬롯 수만으로 빼지 않는다."""
    if official_sff_use or sff_build_posts > 0:
        return {"status": "eligible", "reason": "SFF 용도 표기 또는 실제 빌드 근거"}
    return {"status": "review", "reason": f"{category}: SFF 사용 근거 없음"}


def case_record_eligibility(record: dict) -> dict:
    shared = record.get("fields", {})
    versions = record.get("revisions") or [{"name": record["model"], "fields": {}}]
    checks = []
    for version in versions:
        fields = {**shared, **version.get("fields", {})}
        volume = fields.get("volume") or {}
        method = (fields.get("volume_method") or {}).get("value")
        checks.append(
            {
                "version": version["name"],
                **case_eligibility(float(volume["value"]) if "value" in volume else None, method),
            }
        )
    return {
        "status": "eligible" if all(c["status"] == "eligible" for c in checks) else "review",
        "versions": checks,
    }


def eligibility_document():
    return {
        "case_volume_limit_l": None,
        "volume_conflict_requires_same_measurement_basis": True,
        "revision_missing_blocks": False,
        "color_sku_requires_separate_document": False,
        "case_evidence": "Record sourced volume and measurement method; distinguish feet/configuration conditions.",
        "component_evidence": "Sourced official form factor/fit, or an actual SFF build; record client review evidence.",
        "identity_conflict": "Keep one page for the overall model and describe confirmed hardware versions in separate sections. Only a conflict between distinct product models remains ambiguous.",
        "official_spec_conflicts": "Conflicting official values for the same version and measurement conditions require review.",
    }

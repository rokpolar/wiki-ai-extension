"""SFF 대상 판정. 애매하면 eligible이 아니라 review로 보낸다."""

from __future__ import annotations

CASE_MAX_LITERS = 15.0
# 표기 부피와 외형 치수로 계산한 부피가 이만큼 넘게 다르면 사람이 확인한다
VOLUME_MISMATCH_RATIO = 0.05


def case_eligibility(
    volume_l: float | None, method: str | None, dims_mm: tuple | None = None
) -> dict:
    if volume_l is None:
        return {"status": "review", "reason": "부피가 없음"}
    if not method:
        return {"status": "review", "reason": "부피 산정 방식이 없음"}
    if dims_mm and len(dims_mm) == 3:
        external = dims_mm[0] * dims_mm[1] * dims_mm[2] / 1_000_000
        if (
            method == "external_box"
            and abs(external - volume_l) / max(volume_l, 0.01) > VOLUME_MISMATCH_RATIO
        ):
            return {
                "status": "review",
                "reason": f"외형 치수로 계산한 {external:.2f} L와 표기 {volume_l} L가 다름",
            }
    if volume_l <= CASE_MAX_LITERS:
        return {"status": "eligible", "reason": f"{volume_l} L ≤ {CASE_MAX_LITERS} L ({method})"}
    return {"status": "ineligible", "reason": f"{volume_l} L > {CASE_MAX_LITERS} L"}


def component_eligibility(category: str, *, sff_build_posts: int, official_sff_use: bool) -> dict:
    """부품은 SFF 용도이거나 실제 SFF 빌드 근거가 있어야 한다. GPU를 슬롯 수만으로 빼지 않는다."""
    if official_sff_use or sff_build_posts > 0:
        return {"status": "eligible", "reason": "SFF 용도 표기 또는 실제 빌드 근거"}
    return {"status": "review", "reason": f"{category}: 갤러리 언급만 있고 SFF 사용 근거 없음"}

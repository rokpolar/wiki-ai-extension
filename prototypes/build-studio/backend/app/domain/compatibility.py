"""Case-aware, SFFWiki-spec-based reference compatibility (not mesh collision)."""
from __future__ import annotations

from typing import Optional

from .models import (CaseSpec, CompatibilityNotice, CompatibilityRequest,
                     CompatibilityResponse, HardwarePartSpec, SpineModeLimits)

DISCLAIMER = "※ SFFWiki DB 스펙 수치 기반 참고용 안내이며, 1~2mm 실물 제조 공차나 케이블 굽힘 간섭을 보장하지 않습니다."
DEFAULT_SPINE = 3.0


def _fmt(v: float) -> str:
    return f"{v:g}"


def _slot(v: float) -> str:
    t = f"{v:g}"
    return t if "." in t else t + ".0"


def _spine_for(case: CaseSpec, mode: Optional[float]) -> Optional[SpineModeLimits]:
    if not case.spineModes:
        return None
    want = mode if mode is not None else (case.defaultSpineSlot or DEFAULT_SPINE)
    for m in case.spineModes:
        if m.spineSlot == want:
            return m
    return next((m for m in case.spineModes if m.spineSlot == DEFAULT_SPINE), case.spineModes[0])


def default_spine_limits(case: CaseSpec) -> Optional[SpineModeLimits]:
    """The limits a case with a movable spine opens with; None for every other case."""
    return _spine_for(case, None)


def _suggest_spine(case: CaseSpec, cooler_h: Optional[float], gpu_slots: Optional[float],
                   gpu_thick: Optional[float]) -> Optional[SpineModeLimits]:
    """Spine mode satisfying both cooler height and GPU thickness (most GPU room wins)."""
    fits = []
    for m in case.spineModes or []:
        if cooler_h is not None and cooler_h > m.maxCoolerHeightMm:
            continue
        if gpu_slots is not None and gpu_slots > m.maxGpuSlots:
            continue
        if gpu_thick is not None and gpu_thick > m.maxGpuThicknessMm:
            continue
        fits.append(m)
    return min(fits, key=lambda m: m.spineSlot) if fits else None


def evaluate(req: CompatibilityRequest, case: CaseSpec,
             parts: dict[str, HardwarePartSpec]) -> CompatibilityResponse:
    notices: list[CompatibilityNotice] = []

    def add(level: str, msg: str) -> None:
        notices.append(CompatibilityNotice(level=level, message=msg))  # type: ignore[arg-type]

    spine = _spine_for(case, req.spineSlotMode)
    max_cooler = spine.maxCoolerHeightMm if spine else case.maxCoolerHeightMm
    max_slots = spine.maxGpuSlots if spine else case.maxGpuSlots
    spine_label = f"{_slot(spine.spineSlot)}슬롯 스파인" if spine else case.name

    chosen: dict[str, HardwarePartSpec] = {}
    for cat, pid in req.selection.items():
        if not pid:
            continue
        part = parts.get(pid)
        if part is None:
            add("warn", f"알 수 없는 부품 ID: {pid}")
        elif part.category != cat:
            add("warn", f"{pid}은(는) {cat} 카테고리 부품이 아닙니다 ({part.category})")
        elif cat not in case.supportedCategories:
            add("info", f"{case.name}은(는) {cat} 슬롯이 없어 {part.name} 선택은 무시됩니다")
        else:
            chosen[cat] = part

    board = chosen.get("mobo")
    if board:
        ff = board.specs.formFactor
        if ff and ff not in case.supportedMotherboards:
            add("warn", f"{ff} 메인보드 미지원 - {case.name}")

    cooler, gpu, psu = chosen.get("cooler"), chosen.get("gpu"), chosen.get("psu")
    fan_top, fan_rear = chosen.get("fan_top"), chosen.get("fan_rear")
    cooler_h = cooler.specs.heightMm if cooler else None
    is_aio = bool(cooler and cooler.specs.coolerStyle == "aio")
    gpu_slots = gpu.specs.slots if gpu else None
    gpu_thick = gpu.specs.heightMm if gpu else None

    # --- cooler / AIO pump height
    cooler_bad = cooler_h is not None and cooler_h > max_cooler
    cooler_label = "AIO 펌프 높이" if is_aio else "CPU 쿨러 높이"
    if cooler and cooler_h is not None and max_cooler > 0:
        if cooler_bad:
            msg = (f"{cooler_label} {_fmt(cooler_h - max_cooler)}mm 초과 "
                   f"({spine_label} 지원 {_fmt(max_cooler)}mm / 선택 {_fmt(cooler_h)}mm)")
            if spine:
                alt = _suggest_spine(case, cooler_h, gpu_slots, gpu_thick)
                if alt:
                    msg += f" → 스파인을 {_slot(alt.spineSlot)}슬롯으로 변경하면 장착 가능 (쿨러 {_fmt(alt.maxCoolerHeightMm)}mm / GPU {_slot(alt.maxGpuSlots)}슬롯)"
                else:
                    msg += " → 어떤 스파인 위치에서도 현재 쿨러+GPU 조합은 장착 불가"
            add("warn", msg)
        else:
            ok_prefix = "AIO 펌프 높이" if is_aio else "CPU 쿨러"
            add("ok", f"{ok_prefix} 여유 {_fmt(max_cooler - cooler_h)}mm ({_fmt(cooler_h)} / {_fmt(max_cooler)}mm)")
    elif is_aio and cooler is not None:
        add("info", f"AIO 펌프 높이 스펙 미상 (3D는 52mm 가정, {spine_label} 한도 {_fmt(max_cooler)}mm 확인 필요)")

    # --- AIO radiator size & rad+fan total stack thickness (2nd compatibility axis)
    if is_aio and cooler is not None:
        raw_rad = cooler.specs.radiatorSizeMm
        rad_size = round(raw_rad) if raw_rad is not None else None
        rad_thk = float(cooler.specs.radiatorThicknessMm or 27.0)
        if rad_size is None:
            sup_str = "/".join(f"{r}mm" for r in case.radSupportMm) if case.radSupportMm else "케이스 사양"
            add("info", f"AIO 라디에이터 규격 스펙 미상 ({case.name} 지원: {sup_str} 확인 필요)")
        elif case.radSupportMm and rad_size not in case.radSupportMm:
            sup_str = "/".join(f"{r}mm" for r in case.radSupportMm)
            add("warn", f"{rad_size}mm 라디에이터는 {case.name}에서 미지원 (지원: {sup_str})")
        elif case.radSupportMm:
            add("ok", f"{rad_size}mm 라디에이터 {case.name} 장착 규격 일치")

        if fan_top is not None:
            fan_thk = float(fan_top.specs.fanThicknessMm or fan_top.specs.heightMm or 25.0)
            fan_sz = fan_top.specs.fanSizeMm
            if rad_size is not None and fan_sz is not None:
                expected_fan = 140 if rad_size in (140, 280, 420) else 120
                if round(fan_sz) != expected_fan:
                    add("warn", f"{rad_size}mm 라디에이터에는 {expected_fan}mm 팬이 필요합니다 (현재 선택: {_fmt(fan_sz)}mm)")
        else:
            fan_thk = 15.0 if case.id == "formd-t1" else 25.0
        # Fans that come with the cooler are the ones mounted on its radiator.
        fan_thk = float(cooler.specs.fanThicknessMm or fan_thk)

        total_stack = rad_thk + fan_thk
        if case.maxRadiatorStackMm is not None:
            rad_note = "가정 27" if cooler.specs.radiatorThicknessMm is None else _fmt(rad_thk)
            if total_stack > case.maxRadiatorStackMm:
                hint = "15mm 슬림 팬(NF-A12x15 등) 또는 20mm 슬림 라디에이터 권장" if fan_thk > 15 else "20mm 초슬림 라디에이터(TX240 등) 필요"
                add(
                    "warn",
                    f"AIO 라디+팬 총 두께 {_fmt(total_stack - case.maxRadiatorStackMm)}mm 초과 "
                    f"(라디 {rad_note}mm + 팬 {_fmt(fan_thk)}mm = {_fmt(total_stack)}mm > {case.name} 한도 {_fmt(case.maxRadiatorStackMm)}mm - {hint})",
                )
            else:
                add(
                    "ok",
                    f"AIO 라디+팬 스택 여유 {_fmt(case.maxRadiatorStackMm - total_stack)}mm "
                    f"({rad_note}+{_fmt(fan_thk)} / {_fmt(case.maxRadiatorStackMm)}mm)",
                )

    # --- GPU length / thickness
    if gpu:
        limits = case.specs
        max_length = case.maxGpuLengthMm
        if psu and psu.specs.formFactor == "ATX":
            max_length = limits.get("maxGpuLengthWithAtxMm", max_length)
        max_height = limits.get("maxGpuHeightMm")
        if fan_top:
            max_height = limits.get("maxGpuHeightWithTopFanMm", max_height)
        card_height = gpu.specs.widthMm or 0
        if max_height and card_height > max_height:
            add("warn", f"GPU 높이 {_fmt(card_height)}mm 초과 (지원 {max_height}mm)")
        gl = gpu.specs.lengthMm
        if gl is not None and max_length > 0:
            if gl > max_length:
                add("warn", f"GPU 길이 {_fmt(gl - max_length)}mm 초과 (지원 {_fmt(max_length)}mm / 선택 {_fmt(gl)}mm)")
            else:
                add("ok", f"GPU 길이 여유 {_fmt(max_length - gl)}mm ({_fmt(gl)} / {_fmt(max_length)}mm)")
        thickness_limit = spine.maxGpuThicknessMm if spine else case.maxGpuThicknessMm
        if thickness_limit and "combinedCoolerGpuMm" in limits:
            thickness_limit = min(thickness_limit, limits["combinedCoolerGpuMm"] - (cooler_h or 0))
            tall_from = limits.get("tallGpuThresholdMm")
            if tall_from is not None and card_height >= tall_from:
                thickness_limit -= limits.get("tallGpuPenaltyMm") or 0
        slots_bad = (max_slots > 0 and gpu_slots is not None and gpu_slots > max_slots) or \
                    (thickness_limit is not None and gpu_thick is not None and gpu_thick > thickness_limit)
        if slots_bad:
            eff_slots = (
                gpu_slots
                if gpu_slots is not None
                else round((gpu_thick or 0.0) / 20.0, 1)
            )
            msg = f"GPU 두께 {_slot(eff_slots)}슬롯 (최대 {_slot(max_slots)}슬롯, {spine_label})"
            if thickness_limit and gpu_thick and gpu_thick > thickness_limit:
                msg += f" ({_fmt(gpu_thick)}mm > {_fmt(thickness_limit)}mm)"
            if spine:
                alt = _suggest_spine(case, cooler_h, gpu_slots, gpu_thick)
                if alt:
                    msg += f" → 스파인을 {_slot(alt.spineSlot)}슬롯으로 변경 권장"
                elif _suggest_spine(case, None, gpu_slots, gpu_thick) is None:
                    msg += " → 어떤 스파인 위치에서도 장착 불가"
            add("warn", msg)
        elif gpu_slots is not None and max_slots > 0:
            add("ok", f"GPU 두께 {_slot(gpu_slots)}슬롯 장착 가능 (최대 {_slot(max_slots)}슬롯)")

    # --- PSU
    if psu:
        ff = psu.specs.formFactor
        iface = psu.mountInterface
        if iface and case.supportedPsuInterfaces and iface not in case.supportedPsuInterfaces:
            # Mechanical Datum Contract v2: the PSU's mountInterface must match one of the case's socket_psu_* interfaces.
            add("warn", f"{ff or 'SFX'} 파워({iface})는 {case.name}의 PSU 소켓과 인터페이스가 맞지 않아 장착되지 않습니다 "
                        f"(지원: {', '.join(case.supportedPsuInterfaces)})")
        elif ff == "ATX" and (psu.specs.lengthMm or 0) > case.specs.get("maxAtxPsuLengthMm", float("inf")):
            add("warn", f"ATX 파워 길이 초과 (지원 {case.specs['maxAtxPsuLengthMm']}mm)")
        elif ff and ff not in case.supportedPsuFormFactors:
            add("warn", f"{ff} 파워는 {case.name}에서 지원되지 않습니다 (지원: {', '.join(case.supportedPsuFormFactors)})")
        else:
            add("ok", f"{ff or 'SFX'} 파워 장착 가능 ({_fmt(psu.specs.wattage or 0)}W)")
        if ff == "SFX-L":
            add("warn", f"SFX-L 파워는 {case.name}에서 케이블 굽힘 공간이 빠듯합니다 (길이 {_fmt(psu.specs.lengthMm or 125)}mm)")
        rec = gpu.specs.recommendedPsuW if gpu else None
        if rec and psu.specs.wattage:
            if psu.specs.wattage < rec:
                add("warn", f"파워 {_fmt(psu.specs.wattage)}W < GPU 권장 {_fmt(rec)}W")
            else:
                add("ok", f"파워 {_fmt(psu.specs.wattage)}W ≥ GPU 권장 {_fmt(rec)}W")

    # --- case-specific structural notes
    if case.id == "lp-p8":
        if fan_top and fan_top.id == "nf-a14x25":
            add("warn", "상단 140mm 팬은 Mini-ITX 상단 방열판/커넥터와 근접 간섭 가능 (120mm 권장)")
        if fan_rear and fan_rear.id == "dual-nf-a9x25":
            add("warn", "후면 상단 92×25mm 팬은 상판 및 상단 팬 레일(S04)과 간섭 가능 (단일 슬림 권장)")
    if case.id == "formd-t1" and fan_top and fan_top.id == "phanteks-t30":
        add("warn", "30mm T30 팬은 라디에이터/PSU 브라켓과 간격이 매우 빠듯합니다 (25mm 이하 권장)")

    if not notices:
        add("info", "부품을 선택하면 위키 스펙 기준 참고 호환성이 표시됩니다.")

    return CompatibilityResponse(
        caseId=req.caseId,  # type: ignore[arg-type]
        spineSlotMode=spine.spineSlot if spine else None,
        effectiveMaxCoolerMm=max_cooler,
        effectiveMaxGpuSlots=max_slots,
        notices=notices,
        disclaimer=DISCLAIMER,
    )

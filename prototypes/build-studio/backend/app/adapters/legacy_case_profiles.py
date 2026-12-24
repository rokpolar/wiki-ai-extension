"""Frozen profiles of the community cases published before GLB socket metadata was recorded.

Their stored validation has only node names, which do not say what the sockets accept. Do NOT add cases
here: a new or re-validated model carries ``socketMetadata`` and is derived by ``case_derivation``.
An entry can be deleted once its model has been published again with that metadata.
"""
from __future__ import annotations

import copy
import json
from collections.abc import Collection
from typing import Any

from ..config import SEED_PATH
from ..domain.models import PSU_INTERFACE_BY_FORM_FACTOR, CaseFinishSpec, CaseSpec
from .sffwiki_parser import _norm

_DUAL = [120, 140]
_A3_MATX: dict[str, Any] = {
    "maxGpuLengthMm": 415, "maxGpuSlots": 4, "maxCoolerHeightMm": 165, "volumeL": 26.3,
    "subtitle": "Micro-ATX / 26.3 L",
    "conditions": "280 mm 라디에이터는 측면 전용. 파워 브래킷 위치에 따라 GPU와 상단 라디에이터 공간이 달라집니다.",
}
_PROFILES: dict[str, dict[str, Any]] = {
    "velkasevelka3": {
        # Its socket is named socket_psu_sfx but takes Flex ATX only.
        "layout": "sandwich", "supportedPsuFormFactors": ["Flex ATX"], "maxGpuThicknessMm": 43,
        "subtitle": "Mini-ITX / Flex ATX / 3.99 L",
        "conditions": "PCIe 라이저 필요. GPU 길이 175 mm까지 두께 43 mm, 179 mm까지 두께 41 mm. 파워 길이 최대 165 mm.",
    },
    "coolermastermasterboxnr200p": {
        "radSupportMm": [240, 280], "maxGpuSlots": 3, "maxGpuLengthMm": 330, "maxGpuThicknessMm": 60,
        "maxCoolerHeightMm": 155,
        "fanSupport": {"top": [120, 120], "bottom": [120, 120], "rear": [92], "side": [_DUAL, _DUAL]},
        "subtitle": "Mini-ITX / 18.25 L",
        "conditions": "통풍 패널과 수평 GPU 구성. 280 mm 라디에이터는 측면 전용. 2.5슬롯 초과 GPU에는 하단 슬림 팬 권장.",
    },
    "ssupdmeshroomsv2": {
        # The page also lists Micro-ATX and ATX, which need a different arrangement than the modelled one.
        "layout": "sandwich", "supportedMotherboards": ["Mini-ITX"], "radSupportMm": [240, 280],
        "maxGpuSlots": 3, "maxGpuLengthMm": 332, "maxGpuThicknessMm": 63, "maxCoolerHeightMm": 74,
        "fanSupport": {"front": [_DUAL, _DUAL]}, "subtitle": "Mini-ITX / 14.92 L",
        "conditions": "3슬롯 모드, 수직 GPU와 하단 SFX 구성. 전면 라디에이터와 팬 두께 합계 최대 63 mm.",
    },
    "fractaldesignera2": {
        "layout": "sandwich", "radSupportMm": [240, 280], "maxGpuSlots": 3, "maxGpuLengthMm": 326,
        "maxGpuThicknessMm": 63, "maxCoolerHeightMm": 55,
        "fanSupport": {"top": [_DUAL, _DUAL], "bottom": [120, 120]}, "subtitle": "Mini-ITX / SFX · SFX-L",
        "conditions": "출고 시 중앙판 3번 기준. GPU 높이 최대 137 mm, 두께 최대 63 mm, CPU 쿨러 최대 55 mm. 파워 길이 최대 130 mm.",
    },
    "lianlia3matx": _A3_MATX,
    "lianlia3matxwood": _A3_MATX,
    "lianlia3matxwoodedition": _A3_MATX,
    "mcprueapolloseair": {
        "dimensionsMm": [171.8, 357.6, 252.7], "volumeL": 15.6, "maxGpuLengthMm": 330, "maxGpuThicknessMm": 65,
        "maxCoolerHeightMm": 148, "supportedMotherboards": ["Mini-ITX", "Mini-DTX"], "radSupportMm": [240, 280],
        "fanSupport": {"top": [_DUAL, _DUAL], "side": [_DUAL, _DUAL], "front": [_DUAL], "rear": [92]},
        "subtitle": "Inverted / 15.6L / Mini-ITX",
        "conditions": ("GPU 폭 145 mm 이하 권장. GPU 두께 60 mm 사용 시 상단 슬림 팬 필요. "
                       "측면 라디에이터 사용 시 펌프 높이 최대 60 mm."),
    },
}
_NEEDS_SFX_SOCKET = frozenset({
    "velkasevelka3", "coolermastermasterboxnr200p", "ssupdmeshroomsv2", "fractaldesignera2",
})
_TAKES_SFX_L = frozenset(_PROFILES) - {"velkasevelka3", "mcprueapolloseair"}


def legacy_profile(case: CaseSpec, wiki_title: str, sockets: Collection[str]) -> dict[str, Any]:
    """The curated fields of an already published case; empty for every other one."""
    key = _norm(wiki_title)
    if key not in _PROFILES or (key in _NEEDS_SFX_SOCKET and "SFX" not in case.supportedPsuFormFactors):
        return {}
    profile = copy.deepcopy(_PROFILES[key])
    factors = profile.get("supportedPsuFormFactors", case.supportedPsuFormFactors)
    if key in _TAKES_SFX_L and "SFX" in factors and "SFX-L" not in factors:
        factors = [*factors, "SFX-L"]
    profile["supportedPsuFormFactors"] = factors
    profile["supportedPsuInterfaces"] = sorted({PSU_INTERFACE_BY_FORM_FACTOR[factor] for factor in factors})
    if _PROFILES[key] is _A3_MATX:
        if "socket_rad_top" in sockets:
            profile["radSupportMm"] = [240, 280, 360] if "socket_rad_side" in sockets else [240, 360]
        if len(case.fanSupport.get("side", [])) == 3:
            profile["fanSupport"] = {**case.fanSupport, "side": [[*_DUAL], [*_DUAL], 120]}
    if key == "mcprueapolloseair":
        # SE Air uses the Apollo S v5 satin palette on a smaller chassis.
        with open(SEED_PATH, encoding="utf-8") as fh:
            apollo = next(c for c in json.load(fh)["cases"] if c["id"] == "mcprue-apollo-s-v5")
        profile |= {"finishes": [CaseFinishSpec.model_validate(finish) for finish in apollo["finishes"]],
                    "defaultFinish": apollo["defaultFinish"], "appearanceSource": "seed"}
    return profile

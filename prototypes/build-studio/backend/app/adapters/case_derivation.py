"""Derive a case's compatibility profile from what its GLB sockets declare and what its wiki page states.

``sockets`` are the node names found in the GLB; ``metadata`` is ``GlbValidationMetrics.socketMetadata``,
which is empty for models validated before it was recorded. No function here may depend on a product name.
"""
from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from typing import Any, Optional

from ..domain.glb_validator import FAN_INTERFACES
from ..domain.models import (
    FAN_ZONES,
    MAX_FAN_SLOT_KEY_LEN,
    PSU_INTERFACE_BY_FORM_FACTOR,
    RADIATOR_SIZES_MM,
    SocketMetadata,
)
from .sffwiki_parser import CASE_MOBO_FACTORS

Metadata = Mapping[str, SocketMetadata]

GENERIC_SUBTITLES = frozenset({"", "Community", "SFFWiki Community"})
_DEFAULT_FAN_MM = 120
_BOARD_BY_TOKEN = {"itx": "Mini-ITX", "dtx": "Mini-DTX", "matx": "Micro-ATX", "atx": "ATX", "eatx": "E-ATX"}
_BOARD_SOCKET = re.compile(r"socket_mobo_([a-z]+)")
# mobo.atx_family.v1 is the shared datum of every board size, so it says nothing about the size.
_BOARD_INTERFACE = re.compile(r"mobo\.([a-z]+)\.v1")


def _interfaces(meta: SocketMetadata) -> list[str]:
    return [i for i in (meta.get("mountInterface"), *meta.get("compatibleInterfaces", ())) if i]


def _sizes(meta: SocketMetadata, family: str) -> set[int]:
    """Sizes in mm of the ``fan.<size>.v1`` or ``rad.<size>.v1`` interfaces a socket accepts."""
    matches = (re.fullmatch(rf"{family}\.(\d+)\.v1", interface) for interface in _interfaces(meta)
               if family != "fan" or interface in FAN_INTERFACES)
    return {int(match[1]) for match in matches if match}


def _slot_order(name: str) -> list[tuple[int, str]]:
    """Sort key that puts ``socket_fan_top_10`` after ``socket_fan_top_2``."""
    return [(int(bit), "") if bit.isdigit() else (-1, bit) for bit in re.split(r"(\d+)", name)]


def psu_form_factors(sockets: Collection[str], metadata: Metadata, wiki: Iterable[str] = ()) -> list[str]:
    """Form factors a PSU socket takes. The wiki can add variants of a mounted interface, never a new mount."""
    factors: set[str] = set()
    declared: set[str] = set()
    plain = {interface: factor for factor, interface in reversed(PSU_INTERFACE_BY_FORM_FACTOR.items())}
    for name in sockets:
        if not name.startswith("socket_psu_"):
            continue
        interfaces = set(_interfaces(metadata.get(name, {}))) & plain.keys()
        named = set()
        for factor in PSU_INTERFACE_BY_FORM_FACTOR:
            prefix = "socket_psu_" + factor.lower().replace(" ", "_")
            if name == prefix or name.startswith(prefix + "_"):
                named.add(factor)
        # Only override the name of the socket carrying the declaration.
        if not interfaces:
            interfaces = {PSU_INTERFACE_BY_FORM_FACTOR[factor] for factor in named}
        declared.update(interfaces)
        factors.update(plain[interface] for interface in interfaces)
        factors.update(factor for factor in named if PSU_INTERFACE_BY_FORM_FACTOR[factor] in interfaces)
    factors.update(factor for factor in wiki if PSU_INTERFACE_BY_FORM_FACTOR.get(factor) in declared)
    return [factor for factor in PSU_INTERFACE_BY_FORM_FACTOR if factor in factors]


def motherboards(sockets: Collection[str], metadata: Metadata, wiki: Iterable[str] = ()) -> list[str]:
    tokens = [match[1] for name in sockets if (match := _BOARD_SOCKET.match(name))]
    tokens += [match[1] for name, meta in metadata.items() if name.startswith("socket_mobo_")
               for interface in _interfaces(meta) if (match := _BOARD_INTERFACE.fullmatch(interface))]
    boards = {_BOARD_BY_TOKEN[token] for token in tokens if token in _BOARD_BY_TOKEN} | set(wiki)
    return [board for board in CASE_MOBO_FACTORS if board in boards] or ["Mini-ITX"]


def fan_support(sockets: Collection[str], metadata: Metadata) -> dict[str, list[int | list[int]]]:
    """Fan sizes per slot of each zone, in slot order; 120 mm where a socket states none."""
    support: dict[str, list[int | list[int]]] = {}
    for zone in FAN_ZONES:
        # Studio mounts a fan on every socket with this prefix, whatever follows it.
        names = (n for n in sockets if n.startswith(f"socket_fan_{zone}_") and len(n) <= MAX_FAN_SLOT_KEY_LEN)
        for name in sorted(names, key=_slot_order):
            meta = metadata.get(name, {})
            sizes = sorted(set(meta.get("sizes_mm", ())) or _sizes(meta, "fan")) or [_DEFAULT_FAN_MM]
            support.setdefault(zone, []).append(sizes if len(sizes) > 1 else sizes[0])
    return support


def radiator_sizes(metadata: Metadata, wiki: Iterable[int] = ()) -> list[int]:
    sizes = set(wiki)
    for name, meta in metadata.items():
        if name.startswith(("socket_rad_", "socket_fan_")):
            sizes |= _sizes(meta, "rad") | {meta.get("rad_support_mm", 0)}
    return sorted(sizes & set(RADIATOR_SIZES_MM))


def max_radiator_stack(metadata: Metadata) -> Optional[float]:
    """Radiator plus fan depth of the roomiest zone. Within a zone the tightest slot decides."""
    zones: dict[str, float] = {}
    for name, meta in metadata.items():
        stack = meta.get("rad_max_stack_mm")
        if stack and name.startswith(("socket_rad_", "socket_fan_")):
            zone = name.split("_")[2]
            zones[zone] = min(stack, zones.get(zone, stack))
    return max(zones.values(), default=None)


def subtitle(boards: list[str], psus: list[str], volume_l: Optional[float]) -> str:
    """For example "Micro-ATX / SFX · SFX-L / 26.3 L", naming the largest board."""
    # Mini-DTX is a slightly longer Mini-ITX, which is what such cases are known as.
    board = next((name for name in reversed(boards) if name != "Mini-DTX"), "")
    bits = [board, " · ".join(psus), f"{round(volume_l, 2):g} L" if volume_l else ""]
    return " / ".join(filter(None, bits))


def case_profile(metrics: Any, live: Mapping[str, Any]) -> dict[str, Any]:
    """The ``CaseSpec`` fields that follow from a validated GLB and its wiki record."""
    sockets = set(metrics.detectedNodes)
    metadata: Metadata = getattr(metrics, "socketMetadata", None) or {}
    psus = psu_form_factors(sockets, metadata, live.get("supportedPsuFormFactors") or ())
    return {
        "layout": getattr(metrics, "chassisLayout", None) or live.get("layout") or "direct",
        "supportedMotherboards": motherboards(sockets, metadata, live.get("supportedMotherboards") or ()),
        "supportedPsuFormFactors": psus,
        "supportedPsuInterfaces": sorted({PSU_INTERFACE_BY_FORM_FACTOR[factor] for factor in psus}),
        "fanSupport": dict(live.get("fanSupport") or {}) or fan_support(sockets, metadata),
        "radSupportMm": radiator_sizes(metadata, live.get("radSupportMm") or ()),
        "maxRadiatorStackMm": max_radiator_stack(metadata),
        "maxGpuThicknessMm": live.get("maxGpuThicknessMm"),
    }

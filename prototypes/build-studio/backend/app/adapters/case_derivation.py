"""Derive a case's compatibility profile from what its GLB sockets declare and what its wiki page states.

``sockets`` are the node names found in the GLB; ``metadata`` is ``GlbValidationMetrics.socketMetadata``,
which is empty for models validated before it was recorded. No function here may depend on a product name.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Any, Optional

from ..domain.compatibility import default_spine_limits
from ..domain.glb_validator import FAN_INTERFACES, GPU_SOCKET_INTERFACES, MOUNT_INTERFACE_ALIASES
from ..domain.models import (
    CaseSpec,
    FAN_ZONES,
    HardwarePartSpec,
    MAX_FAN_SLOT_KEY_LEN,
    PSU_INTERFACE_BY_FORM_FACTOR,
    RADIATOR_SIZES_MM,
    SocketMetadata,
)
from .sffwiki_parser import CASE_MOBO_FACTORS

Metadata = Mapping[str, SocketMetadata]

GENERIC_SUBTITLES = frozenset({"", "Community", "SFFWiki Community"})
CORE_SLOTS = ("mobo", "ram", "gpu", "cooler", "psu")
SELECTION_SLOTS = ("mobo", "ram", "gpu", "cooler", "psu", "fan_top", "fan_rear")
_DEFAULT_FAN_MM = 120
_BOARD_BY_TOKEN = {"itx": "Mini-ITX", "dtx": "Mini-DTX", "matx": "Micro-ATX", "atx": "ATX", "eatx": "E-ATX"}
_BOARD_INTERFACE_BY_TOKEN = {
    "itx": "mobo.atx_family.v1", "dtx": "mobo.atx_family.v1", "matx": "mobo.matx.v1", "atx": "mobo.atx.v1",
    "eatx": "mobo.atx.v1",
}
_BOARD_SOCKET = re.compile(r"socket_mobo_([a-z]+)")
# mobo.atx_family.v1 is the shared datum of every board size, so it says nothing about the size.
_BOARD_INTERFACE = re.compile(r"mobo\.([a-z]+)\.v1")
_MOBO_FORM_RANK = {"ATX": 0, "Micro-ATX": 1, "Mini-DTX": 2, "Mini-ITX": 3}
_PREF_MOBO = ("atx-x870e", "matx-b850m", "rog-b850i")
_PREF_RAM = ("trident-z5-rgb", "tcreate-expert-black", "tcreate-expert-white", "trident-z5-royal-silver")
_PREF_PSU = (
    "sf1000", "seasonic-focus-gx-1000", "seasonic-focus-gx-850", "seasonic-focus-gx-750",
    "enhance-enp-7660l", "tfx-500w", "loki-1000-sfxl",
)
_PREF_GPU = (
    "rtx-5090-fe", "msi-rtx-5080-inspire-3x-oc", "proart-4080s", "msi-rtx-5060-ventus-2x-oc",
    "sapphire-rx-9060-xt-pulse-oc", "emtek-rtx-3050-storm-x-nano", "rtx-4000-sff-ada",
    "radeon-pro-w7500", "gainward-rtx-5070-ti-phoenix-s", "sapphire-rx-9070-xt-pulse",
    "rog-astral-5090",
)
_PREF_AIR_TOWER = (
    "pa120-mini", "nh-u12a-chromax-black", "nh-d12l", "axp90-x47-cu",
    "nh-l12s", "axp120-x67", "is-55-black", "axp90-x53-black", "nh-l9a-am5",
)
_PREF_AIR_ATX = (
    "nh-u12a-chromax-black", "pa120-mini", "nh-d12l", "axp90-x47-cu",
    "nh-l12s", "axp120-x67", "is-55-black", "axp90-x53-black", "nh-l9a-am5",
)
_PREF_AIR_COMPACT = (
    "axp90-x47-cu", "nh-l9a-am5", "axp90-x53-black", "is-55-black",
    "axp120-x67", "nh-l12s", "pa120-mini", "nh-u12a-chromax-black",
)
_PREF_AIO = ("cm-atmos-240", "cm-atmos-240-white", "krakencore240")
_PREF_FAN = ("nf-a12x25-brown", "nf-a14x25", "nf-a12x15-slim", "phanteks-t30")


def _canonical(interface: Optional[str]) -> str:
    return MOUNT_INTERFACE_ALIASES.get(interface or "", interface or "")


def _pref_rank(part_id: str, preferred: tuple[str, ...]) -> int:
    try:
        return preferred.index(part_id)
    except ValueError:
        return len(preferred)


def _prefer(parts: list[HardwarePartSpec], fits: Callable[[HardwarePartSpec], bool],
            sockets_known: bool) -> list[HardwarePartSpec]:
    """The parts the wiki specs allow; when those contradict what the GLB sockets take, the sockets decide."""
    return [part for part in parts if fits(part)] or (parts if sockets_known else [])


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
    # Of the modelled boards only Mini-ITX ones mount on the shared datum itself.
    if any(_canonical(interface) == "mobo.atx_family.v1" for name, meta in metadata.items()
           if name.startswith("socket_mobo_") for interface in _interfaces(meta)):
        boards.add("Mini-ITX")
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


def _mobo_socket_interfaces(sockets: Collection[str], metadata: Metadata) -> Optional[set[str]]:
    board_sockets = {n for n in (*sockets, *metadata) if n.startswith("socket_mobo_")}
    if not board_sockets:
        return None
    accepted: set[str] = set()
    for name in board_sockets:
        declared = {_canonical(i) for i in _interfaces(metadata.get(name, {}))}
        if declared:
            accepted.update(declared)
        else:
            # Studio reads the size from the name too (`boardInterfaceByName`), else takes it for the shared datum.
            # Without any metadata the model may still declare something that was never recorded.
            match = _BOARD_SOCKET.match(name)
            iface = _BOARD_INTERFACE_BY_TOKEN.get(match[1]) if match else None
            if iface or metadata:
                accepted.add(iface or "mobo.atx_family.v1")
    return accepted or None


def _pick_mobo(
    case: CaseSpec,
    by_category: Mapping[str, list[HardwarePartSpec]],
    sockets: Collection[str],
    metadata: Metadata,
) -> Optional[HardwarePartSpec]:
    if "mobo" not in case.supportedCategories:
        return None
    accepted = _mobo_socket_interfaces(sockets, metadata)
    candidates = _prefer(
        [p for p in by_category.get("mobo", ()) if accepted is None or _canonical(p.mountInterface) in accepted],
        lambda p: not case.supportedMotherboards or not p.specs.formFactor
        or p.specs.formFactor in case.supportedMotherboards,
        sockets_known=accepted is not None,
    )
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda p: (
            _MOBO_FORM_RANK.get(p.specs.formFactor or "", 99),
            _pref_rank(p.id, _PREF_MOBO),
            p.id,
        ),
    )


def _pick_ram(
    case: CaseSpec,
    by_category: Mapping[str, list[HardwarePartSpec]],
    mobo: Optional[HardwarePartSpec],
) -> Optional[HardwarePartSpec]:
    if "ram" not in case.supportedCategories or mobo is None:
        return None
    candidates = by_category.get("ram", ())
    if not candidates:
        return None
    return min(candidates, key=lambda p: (_pref_rank(p.id, _PREF_RAM), p.id))


def _pick_psu(
    case: CaseSpec,
    by_category: Mapping[str, list[HardwarePartSpec]],
    mobo: Optional[HardwarePartSpec],
    gpu: Optional[HardwarePartSpec],
    sockets: Collection[str],
    metadata: Metadata,
) -> Optional[HardwarePartSpec]:
    if "psu" not in case.supportedCategories:
        return None
    max_atx_len = case.specs.get("maxAtxPsuLengthMm")
    # Only a declared interface overrules the profile: old models have socket names that say something else.
    accepted = set(case.supportedPsuInterfaces)
    declared = any(name.startswith("socket_psu_") and _interfaces(meta) for name, meta in metadata.items())
    if declared:
        accepted = {PSU_INTERFACE_BY_FORM_FACTOR[f] for f in psu_form_factors({*sockets, *metadata}, metadata)} or accepted
    candidates = _prefer(
        [
            p for p in by_category.get("psu", ())
            if (not accepted or not p.mountInterface or _canonical(p.mountInterface) in accepted)
            and not (p.specs.formFactor == "ATX" and max_atx_len and (p.specs.lengthMm or 0) > max_atx_len)
        ],
        lambda p: not case.supportedPsuFormFactors or not p.specs.formFactor
        or p.specs.formFactor in case.supportedPsuFormFactors,
        sockets_known=declared,
    )
    if gpu:
        # A card that is already chosen needs its power, and the length an ATX unit may take from it.
        length, power = gpu.specs.lengthMm or 0, gpu.specs.recommendedPsuW or 0
        too_long = length > case.specs.get("maxGpuLengthWithAtxMm", float("inf"))
        candidates = [p for p in candidates if (p.specs.wattage or power) >= power
                      and not (too_long and p.specs.formFactor == "ATX")] or candidates
    if not candidates:
        return None
    order = ("ATX", "SFX", "Flex ATX", "TFX", "SFX-L") if (mobo and mobo.specs.formFactor == "ATX") else (
        "SFX", "ATX", "Flex ATX", "TFX", "SFX-L"
    )
    ff_rank = {ff: idx for idx, ff in enumerate(order)}
    return min(
        candidates,
        key=lambda p: (
            ff_rank.get(p.specs.formFactor or "", 99),
            _pref_rank(p.id, _PREF_PSU),
            -(p.specs.wattage or 0),
            p.id,
        ),
    )


def _gpu_socket_interfaces(names: Iterable[str], metadata: Metadata) -> set[str]:
    declared = {_canonical(i) for n in names if n.startswith("socket_gpu_") for i in _interfaces(metadata.get(n, {}))}
    # A vertical bracket takes ordinary cards through its riser.
    return {_canonical(i) for i in GPU_SOCKET_INTERFACES} if "gpu.vertical.v1" in declared else declared


def _pick_gpu(
    case: CaseSpec,
    by_category: Mapping[str, list[HardwarePartSpec]],
    mobo: Optional[HardwarePartSpec],
    psu: Optional[HardwarePartSpec],
    cooler: Optional[HardwarePartSpec],
    sockets: Collection[str],
    metadata: Metadata,
) -> Optional[HardwarePartSpec]:
    if "gpu" not in case.supportedCategories:
        return None
    gpu_sockets = [n for n in sockets if n.startswith("socket_gpu_")]
    if mobo is None and sockets and not gpu_sockets:
        return None
    accepted = _gpu_socket_interfaces(gpu_sockets, metadata)
    max_length = case.maxGpuLengthMm
    if psu and psu.specs.formFactor == "ATX" and "maxGpuLengthWithAtxMm" in case.specs:
        max_length = case.specs["maxGpuLengthWithAtxMm"]
    if max_length <= 0 and len(case.dimensionsMm) == 3 and max(case.dimensionsMm) > 0:
        max_length = max(case.dimensionsMm) - 10
    max_slots = case.maxGpuSlots
    max_thickness = case.maxGpuThicknessMm
    max_height = case.specs.get("maxGpuHeightMm")
    psu_wattage = psu.specs.wattage if psu else None
    # A cooler that is already chosen takes its share of a shared cooler and GPU depth.
    shared_depth = case.specs.get("combinedCoolerGpuMm")
    left = shared_depth - cooler.specs.heightMm if shared_depth and cooler and cooler.specs.heightMm else None
    candidates = []
    for p in by_category.get("gpu", ()):
        if accepted and p.mountInterface and _canonical(p.mountInterface) not in accepted:
            continue
        if left is not None and p.specs.heightMm is not None:
            tall = (p.specs.widthMm or 0) >= case.specs.get("tallGpuThresholdMm", float("inf"))
            if p.specs.heightMm > left - (case.specs.get("tallGpuPenaltyMm", 0) if tall else 0):
                continue
        if max_length > 0 and p.specs.lengthMm is not None and p.specs.lengthMm > max_length:
            continue
        if max_slots > 0 and p.specs.slots is not None and p.specs.slots > max_slots:
            continue
        if max_thickness is not None and p.specs.heightMm is not None and p.specs.heightMm > max_thickness:
            continue
        if max_height and p.specs.widthMm is not None and p.specs.widthMm > max_height:
            continue
        if psu_wattage and p.specs.recommendedPsuW and p.specs.recommendedPsuW > psu_wattage:
            continue
        candidates.append(p)
    if not candidates:
        return None
    return min(candidates, key=lambda p: (_pref_rank(p.id, _PREF_GPU), p.specs.lengthMm or 999.0, p.id))


def _radiator_stack(part: HardwarePartSpec) -> float:
    return float(part.specs.radiatorThicknessMm or 27.0) + float(part.specs.fanThicknessMm or 25.0)


def _fan_size(part: HardwarePartSpec) -> tuple[int, float]:
    """Frame size and thickness in mm."""
    specs = part.specs
    return round(specs.fanSizeMm or specs.widthMm or _DEFAULT_FAN_MM), float(specs.fanThicknessMm or specs.heightMm or 25.0)


def _pick_cooler(
    case: CaseSpec,
    by_category: Mapping[str, list[HardwarePartSpec]],
    mobo: Optional[HardwarePartSpec],
    gpu: Optional[HardwarePartSpec],
    sockets: Collection[str],
    metadata: Metadata,
) -> Optional[HardwarePartSpec]:
    if "cooler" not in case.supportedCategories or mobo is None:
        return None
    max_cooler = case.maxCoolerHeightMm
    if gpu and "combinedCoolerGpuMm" in case.specs and gpu.specs.heightMm:
        combined = case.specs["combinedCoolerGpuMm"] - gpu.specs.heightMm
        max_cooler = min(max_cooler, combined) if max_cooler > 0 else combined
    coolers = by_category.get("cooler", ())
    air = [p for p in coolers if p.specs.coolerStyle != "aio"]
    pref: tuple[str, ...]
    if max_cooler > 0:
        fitting_air = [p for p in air if p.specs.heightMm is not None and p.specs.heightMm <= max_cooler]
        if fitting_air:
            pref = _PREF_AIR_ATX if mobo.specs.formFactor == "ATX" else _PREF_AIR_TOWER
            return min(fitting_air, key=lambda p: (_pref_rank(p.id, pref), -(p.specs.heightMm or 0.0), p.id))
    elif air:
        narrow = len(case.dimensionsMm) == 3 and 0 < case.dimensionsMm[0] < 155
        if case.layout == "sandwich" or narrow:
            pref = _PREF_AIR_COMPACT
        elif mobo.specs.formFactor == "ATX":
            pref = _PREF_AIR_ATX
        else:
            pref = _PREF_AIR_TOWER
        return min(air, key=lambda p: (_pref_rank(p.id, pref), p.specs.heightMm or 999.0, p.id))

    # Fall back to an AIO only when no air cooler fits and the chassis exposes a radiator socket.
    # Fan sockets that state a radiator size are radiator sockets too, and stated sizes overrule the wiki.
    socket_sizes = radiator_sizes(metadata)
    if sockets and not socket_sizes and not any(n.startswith("socket_rad_") for n in sockets):
        return None
    fitting_aio = []
    for p in coolers:
        if p.specs.coolerStyle != "aio" or not p.radiatorGlbUrl:
            continue
        if max_cooler > 0 and p.specs.heightMm is not None and p.specs.heightMm > max_cooler:
            continue
        rad = round(p.specs.radiatorSizeMm) if p.specs.radiatorSizeMm is not None else None
        sizes = socket_sizes or case.radSupportMm
        if sizes and rad not in sizes:
            continue
        if case.maxRadiatorStackMm is not None and _radiator_stack(p) > case.maxRadiatorStackMm:
            continue
        fitting_aio.append(p)
    if not fitting_aio:
        return None
    return min(fitting_aio, key=lambda p: (_pref_rank(p.id, _PREF_AIO), p.id))


def _pick_fan_top(
    case: CaseSpec,
    by_category: Mapping[str, list[HardwarePartSpec]],
    cooler: Optional[HardwarePartSpec],
    gpu: Optional[HardwarePartSpec],
    sockets: Collection[str],
    metadata: Metadata,
) -> Optional[HardwarePartSpec]:
    if "fan_top" not in case.supportedCategories:
        return None
    if cooler and cooler.specs.coolerStyle == "aio":
        return None
    max_gpu_h = case.specs.get("maxGpuHeightWithTopFanMm")
    if gpu and max_gpu_h and (gpu.specs.widthMm or 0) > max_gpu_h:
        return None
    top_sockets = [n for n in sockets if n.startswith("socket_fan_top_")]
    max_thk_by_size: dict[int, Optional[float]] = {}
    if metadata and top_sockets:
        for name in top_sockets:
            meta = metadata.get(name, {})
            slot_sizes = set(meta.get("sizes_mm", ())) | _sizes(meta, "fan")
            thk = meta.get("max_thickness_mm")
            for sz in slot_sizes:
                prev = max_thk_by_size.get(sz)
                if thk is None:
                    max_thk_by_size.setdefault(sz, prev)
                else:
                    max_thk_by_size[sz] = min(prev, thk) if prev is not None else float(thk)
    elif not metadata:
        for entry in case.fanSupport.get("top", ()):
            for sz in (entry if isinstance(entry, list) else (entry,)):
                max_thk_by_size.setdefault(int(sz), None)
    if not max_thk_by_size:
        return None
    candidates = []
    for p in by_category.get("fan_top", ()):
        sz, thk = _fan_size(p)
        if sz not in max_thk_by_size:
            continue
        limit = max_thk_by_size[sz]
        if limit is not None and thk > limit:
            continue
        candidates.append(p)
    if not candidates:
        return None
    return min(candidates, key=lambda p: (_pref_rank(p.id, _PREF_FAN), p.id))


def default_selection(
    case: CaseSpec,
    parts: Iterable[HardwarePartSpec],
    sockets: Collection[str] = (),
    metadata: Metadata = {},
) -> dict[str, Optional[str]]:
    """Derive a compatible, 3D-modeled default build for a community case from its profile and catalog parts."""
    empty = case.model_copy(update={"defaultSelection": {}})
    return fill_default_selection(empty, parts, sockets, metadata)


def _takes_curated(slot: str, part: HardwarePartSpec, sockets: Collection[str], metadata: Metadata) -> bool:
    """False when the sockets of the case's own GLB rule a curated part out.

    A socket that declares no interface proves nothing, because the names in old models can be misleading. A board
    socket is the exception once metadata is recorded: Studio then mounts by its name.
    """
    interface = _canonical(part.mountInterface)
    declared = {name: accepted for name, meta in metadata.items()
                if (accepted := {_canonical(i) for i in _interfaces(meta)})}

    def declares(family: str) -> bool:
        return any(name.startswith(family) for name in declared)

    if slot == "mobo" and interface and metadata:
        accepted_boards = _mobo_socket_interfaces(sockets, metadata)
        return accepted_boards is None or interface in accepted_boards
    if slot == "psu" and interface and declares("socket_psu_"):
        factors = psu_form_factors({*sockets, *metadata}, metadata)
        return not factors or interface in {PSU_INTERFACE_BY_FORM_FACTOR[factor] for factor in factors}
    if slot == "gpu" and interface and declares("socket_gpu_"):
        return interface in _gpu_socket_interfaces(metadata, metadata)
    if slot == "cooler" and part.specs.coolerStyle == "aio" and sockets:
        sizes = radiator_sizes(metadata)
        if not sizes:
            return any(name.startswith("socket_rad_") for name in sockets)
        return (part.specs.radiatorSizeMm is None or round(part.specs.radiatorSizeMm) in sizes) and (
            _radiator_stack(part) <= (max_radiator_stack(metadata) or float("inf")))
    if slot in ("fan_top", "fan_rear") and sockets:
        size, depth = _fan_size(part)
        for name in sockets:
            if name.startswith(f"socket_{slot}_"):
                meta = metadata.get(name, {})
                sizes_mm = set(meta.get("sizes_mm", ())) | _sizes(meta, "fan")
                if (not sizes_mm or size in sizes_mm) and depth <= (meta.get("max_thickness_mm") or float("inf")):
                    return True
        return False
    return True


def fill_default_selection(
    case: CaseSpec,
    parts: Iterable[HardwarePartSpec],
    sockets: Collection[str] = (),
    metadata: Metadata = {},
) -> dict[str, Optional[str]]:
    """The case's default build with every core slot that is empty, or whose part has no model, filled in.

    Curated parts that can still be shown stay unless the sockets of a revised GLB rule them out, and the added
    ones are chosen to fit them.
    """
    by_category: dict[str, list[HardwarePartSpec]] = {}
    for part in parts:
        if part.glbUrl:
            by_category.setdefault(part.category, []).append(part)
    kept: dict[str, HardwarePartSpec] = {}
    rejected: set[str] = set()
    for slot, part_id in case.defaultSelection.items():
        # Either fan category fits either fan slot.
        categories = ("fan_top", "fan_rear") if slot in ("fan_top", "fan_rear") else (slot,)
        curated = next((p for c in categories for p in by_category.get(c, ()) if p.id == part_id), None)
        if curated is None:
            continue
        if _takes_curated(slot, curated, sockets, metadata):
            kept[slot] = curated
        else:
            rejected.add(slot)
    if limits := default_spine_limits(case):
        case = case.model_copy(update={
            "maxCoolerHeightMm": limits.maxCoolerHeightMm, "maxGpuSlots": limits.maxGpuSlots,
            "maxGpuThicknessMm": limits.maxGpuThicknessMm,
        })
    mobo = kept.get("mobo") or _pick_mobo(case, by_category, sockets, metadata)
    if mobo is None and "mobo" in rejected:
        # Memory and a cooler cannot be mounted without a board.
        kept.pop("ram", None)
        kept.pop("cooler", None)
    ram = kept.get("ram") or _pick_ram(case, by_category, mobo)
    psu = kept.get("psu") or _pick_psu(case, by_category, mobo, kept.get("gpu"), sockets, metadata)
    gpu = kept.get("gpu") or _pick_gpu(case, by_category, mobo, psu, kept.get("cooler"), sockets, metadata)
    cooler = kept.get("cooler") or _pick_cooler(case, by_category, mobo, gpu, sockets, metadata)
    fan_top = kept.get("fan_top")
    # An empty fan slot of a curated build is a choice, not a gap.
    if fan_top is None and ("fan_top" in rejected or not (kept.keys() | rejected) & set(CORE_SLOTS)):
        fan_top = _pick_fan_top(case, by_category, cooler, gpu, sockets, metadata)
    chosen = {"mobo": mobo, "ram": ram, "gpu": gpu, "cooler": cooler, "psu": psu, "fan_top": fan_top,
              "fan_rear": kept.get("fan_rear")}
    return {slot: pick.id if (pick := chosen[slot]) else None for slot in SELECTION_SLOTS}

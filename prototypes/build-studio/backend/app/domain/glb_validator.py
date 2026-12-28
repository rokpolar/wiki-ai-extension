"""Read glTF metadata without fetching resources; only small uncompressed meshes are decoded, for a hint."""

from __future__ import annotations

import base64
import json
import math
import re
import struct
from itertools import permutations, product
from pathlib import Path
from typing import Any, cast, get_args

from .models import (
    RADIATOR_SIZES_MM,
    CaseFinishSpec,
    CaseFixedPartSpec,
    ChassisLayout,
    GlbValidationCheck,
    GlbValidationMetrics,
    GlbValidationResult,
    SocketMetadata,
    normalize_case_finishes,
    normalize_case_fixed_parts,
)

RULES_PATH = Path(__file__).resolve().parents[2] / "data" / "asset_compat_rules.json"
RULES = json.loads(RULES_PATH.read_text(encoding="utf-8"))
MAX_BYTES = 50 * 1024 * 1024
NORMALIZED_UNIT = {5120: 127, 5121: 255, 5122: 32767, 5123: 65535}
MIME = {
    "images": {"image/png", "image/jpeg", "image/webp", "image/ktx2", "image/avif"},
    "buffers": {"application/octet-stream", "application/gltf-buffer"},
}


class GlbParseError(ValueError):
    pass


def _require(condition, message):
    if not condition:
        raise GlbParseError(message)


def _document(data, max_bytes):
    _require(20 <= len(data) <= max_bytes, "Invalid GLB size")
    magic, version, length, size, kind = struct.unpack_from("<4sIIII", data)
    _require(
        magic == b"glTF" and version == 2 and 20 + size <= length <= len(data), "Invalid GLB header"
    )
    _require(kind == 0x4E4F534A, "Expected JSON chunk")
    end = 20 + size
    if end < length:
        _require(end + 8 <= length, "Truncated BIN header")
        binary, kind = struct.unpack_from("<II", data, end)
        _require(kind == 0x004E4942 and end + 8 + binary == length, "Invalid BIN chunk")
    doc = json.loads(data[20:end].decode("utf-8"))
    _require(doc["asset"]["version"] == "2.0", "Expected glTF 2.0")
    for key in ("meshes", "nodes", "accessors", "scenes", "images", "buffers", "materials", "textures"):
        _require(
            isinstance(doc.get(key, []), list) and all(isinstance(x, dict) for x in doc.get(key, [])),
            f"Invalid {key}",
        )
    for key, allowed in MIME.items():
        for resource in doc.get(key, []):
            if "uri" not in resource:
                continue
            header, _, payload = resource["uri"].partition(",")
            _require(
                header.lower() in {f"data:{m};base64" for m in allowed} and payload,
                "External or invalid URI",
            )
            _require(
                len(base64.b64decode(payload, validate=True)) <= max_bytes,
                "Oversized embedded resource",
            )
    total = 0
    for acc in doc.get("accessors", []):
        count = acc["count"]
        _require(type(count) is int and count > 0, "Invalid accessor count")
        total += count
    _require(total <= 5_000_000, "Accessor count exceeds limit")
    return doc


def _vector(values, n=3):
    _require(
        isinstance(values, list)
        and len(values) == n
        and all(type(x) in (float, int) and math.isfinite(x) for x in values),
        "Invalid vector",
    )
    return values


def _at(array, index):
    _require(type(index) is int and 0 <= index < len(array), "Invalid glTF index")
    return array[index]


# Column-major glTF matrices, applied to column vectors.
IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def _multiply(a, b):
    return _vector(
        [sum(a[4 * k + i] * b[4 * j + k] for k in range(4)) for j in range(4) for i in range(4)], 16
    )


def _local(node):
    if "matrix" in node:
        m = _vector(node["matrix"], 16)
        _require(m[3::4] == [0, 0, 0, 1], "Invalid affine transform")
        return m
    x, y, z, w = _vector(node.get("rotation", [0, 0, 0, 1]), 4)
    sx, sy, sz = _vector(node.get("scale", [1, 1, 1]))
    return [
        (1 - 2 * (y * y + z * z)) * sx,
        2 * (x * y + w * z) * sx,
        2 * (x * z - w * y) * sx,
        0,
        2 * (x * y - w * z) * sy,
        (1 - 2 * (x * x + z * z)) * sy,
        2 * (y * z + w * x) * sy,
        0,
        2 * (x * z + w * y) * sz,
        2 * (y * z - w * x) * sz,
        (1 - 2 * (x * x + y * y)) * sz,
        0,
        *_vector(node.get("translation", [0, 0, 0])),
        1,
    ]


def _det(m):
    a, b, c, _, d, e, f, _, g, h, i = m[:11]
    return a * (e * i - f * h) - d * (b * i - c * h) + g * (b * f - c * e)


def _scene(doc):
    nodes = doc["nodes"]
    accessors = doc["accessors"]
    roots = _at(doc["scenes"], doc.get("scene", 0))["nodes"]
    seen = set()
    positions = {}
    extras = {}
    worlds = {}
    low = [math.inf] * 3
    high = [-math.inf] * 3
    body_low = [math.inf] * 3
    body_high = [-math.inf] * 3
    negative = False
    scaled = triangles = meshes = primitives = 0

    def visit(index, parent, depth, in_body=True):
        nonlocal negative, scaled, triangles, meshes, primitives
        node = _at(nodes, index)
        _require(index not in seen and depth <= 64, "Repeated or deeply nested scene node")
        seen.add(index)
        local = _local(node)
        world = _multiply(parent, local)
        negative |= min(_vector(node.get("scale", [1] * 3))) < 0 or _det(local) < 0 or _det(world) < 0
        scaled += any(abs(math.hypot(*local[i : i + 3]) - 1) > 1e-4 for i in (0, 4, 8))
        name = node.get("name", "")
        _require(isinstance(name, str), "Invalid node name")
        name.encode("utf-8")
        if name:
            positions[name] = _vector([v * 1000 for v in world[12:15]])
            worlds[name] = world
        if "extras" in node:
            extras[name or index] = node["extras"]
            if isinstance(node["extras"], dict) and node["extras"].get("excludeFromBodyBounds") is True:
                in_body = False
        if "mesh" in node:
            meshes += 1
            mesh = _at(doc["meshes"], node["mesh"])
            for prim in mesh["primitives"]:
                primitives += 1
                _require(primitives <= 100_000, "Too many primitive instances")
                pos = prim["attributes"]["POSITION"]
                acc = _at(accessors, pos)
                triangles += _at(accessors, prim.get("indices", pos))["count"] // 3
                # KHR_mesh_quantization: normalized integer POSITIONs store min/max in integer units
                unit = NORMALIZED_UNIT.get(acc.get("componentType")) if acc.get("normalized") else None
                bounds = [
                    (a / unit, b / unit) if unit else (a, b)
                    for a, b in zip(_vector(acc["min"]), _vector(acc["max"]))
                ]
                _require(all(a <= b for a, b in bounds), "Invalid POSITION bounds")
                for x, y, z in product(*bounds):
                    for i in range(3):
                        v = 1000 * (world[i] * x + world[i + 4] * y + world[i + 8] * z + world[i + 12])
                        _require(math.isfinite(v), "Invalid world bounds")
                        low[i] = min(low[i], v)
                        high[i] = max(high[i], v)
                        if in_body:
                            body_low[i] = min(body_low[i], v)
                            body_high[i] = max(body_high[i], v)
        for child in node.get("children", []):
            visit(child, world, depth + 1, in_body)

    for index in roots:
        visit(index, IDENTITY, 1)
    _require(primitives, "No active mesh primitives")
    if body_low[0] == math.inf:  # everything is excluded
        body_low, body_high = low, high
    return (
        dict(
            meshes=meshes,
            triangles=triangles,
            hasNegativeScale=negative,
            nonUnitScaleNodes=scaled,
            bboxMinMm=low,
            bboxMaxMm=high,
            dimensionsMm=[b - a for a, b in zip(low, high)],
            detectedNodes=list(positions),
        ),
        positions,
        extras,
        worlds,
        tuple(b - a for a, b in zip(body_low, body_high)),
    )


MAX_FACE_CHECK_TRIANGLES = 40_000  # about 20 ms
_INDEX_FORMAT = {5121: "B", 5123: "H", 5125: "I"}
_COMPONENT_BYTES = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5126: 4}


def _view(doc, data, accessor, item_bytes):
    """(bytes from the accessor's first item on, stride), or None unless it is plain data in the BIN chunk."""
    if "sparse" in accessor or "bufferView" not in accessor:
        return None
    view = doc["bufferViews"][accessor["bufferView"]]
    if view.get("extensions") or view["buffer"] != 0 or "uri" in doc["buffers"][0]:
        return None
    stride = view.get("byteStride") or item_bytes
    start = 28 + struct.unpack_from("<I", data, 12)[0] + view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    return data[start : start + accessor["count"] * stride], stride


def _opposing_faces(doc, data) -> int:
    """Triangles lying on another one of the same mesh with the opposite winding.

    Only a hint: compressed meshes are skipped, and so are those that no longer fit in
    MAX_FACE_CHECK_TRIANGLES, smallest first.
    """
    accessors = doc["accessors"]
    meshes = []
    for mesh in doc["meshes"]:
        prims = [p for p in mesh["primitives"] if p.get("mode", 4) == 4]
        corners = sum(accessors[p.get("indices", p["attributes"]["POSITION"])]["count"] for p in prims)
        # Few triangles may still index a huge vertex buffer.
        vertices = sum(accessors[p["attributes"]["POSITION"]]["count"] for p in prims)
        meshes.append((max(corners, vertices), prims))
    found, left = 0, MAX_FACE_CHECK_TRIANGLES * 3
    for cost, prims in sorted(meshes, key=lambda entry: entry[0]):
        if cost > left:
            break
        left -= cost
        found += _opposing_faces_in(doc, data, prims)
    return found


def _opposing_faces_in(doc, data, prims) -> int:
    welded: dict[bytes, int] = {}  # exporters split vertices by normal, so compare positions
    seen: set[tuple[int, int, int]] = set()
    found = 0
    for prim in prims:
        position = doc["accessors"][prim["attributes"]["POSITION"]]
        size = 3 * _COMPONENT_BYTES[position["componentType"]]
        source = _view(doc, data, position, size)
        if source is None:
            continue
        raw, stride = source
        ids = [welded.setdefault(raw[i * stride : i * stride + size], len(welded)) for i in range(position["count"])]
        if "indices" in prim:
            indices = doc["accessors"][prim["indices"]]
            index_format = _INDEX_FORMAT[indices["componentType"]]
            source = _view(doc, data, indices, struct.calcsize(index_format))
            if source is None:
                continue
            ids = [ids[i] for i in struct.unpack(f"<{indices['count']}{index_format}", source[0])]
        for a, b, c in zip(ids[::3], ids[1::3], ids[2::3]):
            if a == b or b == c or a == c:
                continue
            # Start at the smallest vertex, which keeps the winding.
            if b < a and b < c:
                a, b, c = b, c, a
            elif c < a and c < b:
                a, b, c = c, a, b
            found += (a, c, b) in seen
            seen.add((a, b, c))
    return found


def _materials(doc):
    names = []
    issues = []
    for mat in doc.get("materials", []):
        name = mat.get("name", "")
        name.encode("utf-8")
        names.append(name)
        pbr = mat.get("pbrMetallicRoughness", {})
        if pbr.get("baseColorFactor", [1] * 4)[:3] == [0, 0, 0]:
            issues.append("pure-black")
        if pbr.get("roughnessFactor", 1) < 0.04 and "glass" not in name.lower():
            issues.append("mirror")
        if mat.get("doubleSided"):
            issues.append("DoubleSide")
    standard = sum(n.startswith(tuple(RULES["standardMaterialPrefixes"])) for n in names)
    return dict(
        materialNames=names,
        materialIssues=issues,
        standardMaterialCount=standard,
        materialCount=len(names),
        textureCount=len(doc.get("textures", [])),
    )


def _inside(point, m, margin):
    return all(a - margin <= v <= b + margin for a, v, b in zip(m.bboxMinMm, point, m.bboxMaxMm))


def _axis_value(m, axis, bound):
    i = "xyz".index(axis)
    low, high = m.bboxMinMm[i], m.bboxMaxMm[i]
    return {"min": low, "max": high, "center": (low + high) / 2, "size": high - low}[bound]


def _origin(rule, m):
    """Mechanical Datum Contract v2: every check is a [lo, hi] window (None = open) on the datum-frame AABB."""
    if rule["type"] != "datumBounds":
        raise GlbParseError(f"Unknown originCheck type {rule['type']}")
    for check in rule["checks"]:
        lo, hi = check["rangeMm"]
        value = _axis_value(m, check["axis"], check["bound"])
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            return False
    return True


MATE = RULES["datumNodes"]["mate"]
FAN_INTERFACES = {f"fan.{mm}.v1" for mm in RULES["socketFanExtrasSchema"]["sizesMm"]}
RAD_INTERFACES = {f"rad.{mm}.v1" for mm in RULES["socketFanExtrasSchema"]["radSupportMm"]}
MOBO_SOCKET_INTERFACES = set(RULES["datumNodes"]["moboSocketInterfaces"])
GPU_SOCKET_INTERFACES = set(RULES["datumNodes"]["gpuSocketInterfaces"])
INTERFACES = (
    set(RULES["mountInterfaces"].values())
    | set(RULES["datumNodes"]["extraSocketInterfaces"])
    | FAN_INTERFACES
    | RAD_INTERFACES
)


# Older names of the same physical mount. They apply to a model's own datum; the interfaces a case
# socket may declare are the separate lists above.
MOUNT_INTERFACE_ALIASES = RULES["mountInterfaceAliases"]


def _mate_interface(extras) -> str | None:
    """The current name of the interface a model declares on its primary datum, if any."""
    mate = extras.get(MATE)
    interface = mate.get("mountInterface") if isinstance(mate, dict) else None
    return MOUNT_INTERFACE_ALIASES.get(interface, interface) if isinstance(interface, str) else None


def _accepted_interfaces(rule) -> list[str]:
    return rule.get("mountInterfaces") or [rule["mountInterface"]]


def _datum(rule, positions, extras, worlds):
    """(severity, detail) for the `mate_primary` identity + `mountInterface` contract."""
    if MATE not in worlds:
        return "fail", f"{MATE} 누락"
    w = worlds[MATE]
    identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    problems = []
    if any(abs(a - b) > 1e-6 for a, b in zip(w[:3] + w[4:7] + w[8:11], [1, 0, 0, 0, 1, 0, 0, 0, 1])):
        problems.append("회전/스케일이 단위가 아님")
    if any(abs(v) > 1e-6 for v in w[12:15]):
        problems.append("원점 (0,0,0)이 아님")
    del identity
    mate = extras.get(MATE) if isinstance(extras.get(MATE), dict) else {}
    accepted = _accepted_interfaces(rule)
    if _mate_interface(extras) not in accepted:
        problems.append(f"mountInterface {mate.get('mountInterface')!r} ∉ {accepted}")
    if mate.get("assetSpecVersion") != RULES["datumNodes"]["assetSpecVersion"]:
        problems.append("assetSpecVersion != 2.0")
    unknown = [
        n
        for n, e in extras.items()
        if isinstance(n, str)
        and n.startswith("socket_")
        and (not isinstance(e, dict) or _interface(e.get("mountInterface")) not in INTERFACES)
        # A board socket is known by its name; only a wrong declaration is worth a warning.
        and not (n.startswith("socket_mobo_") and isinstance(e, dict) and "mountInterface" not in e)
    ]
    if problems:
        return "fail", "; ".join(problems)
    if unknown:
        return "warn", "소켓 extras.mountInterface 누락/미등록: " + ", ".join(unknown)
    return "pass", f"{MATE} 원점 일치 / {mate['mountInterface']}"


def _fan(e, name=""):
    """Fan socket extras: mountInterface fan.<size>.v1 (or sizes_mm) is enough; optional fields are checked only if present."""
    s = RULES["socketFanExtrasSchema"]
    if not isinstance(e, dict):
        return False
    has_iface = _interface(e.get("mountInterface")) in FAN_INTERFACES
    has_sizes = "sizes_mm" in e
    if not has_iface and not has_sizes:
        return False
    if "zone" in e:
        zone = e["zone"]
        if zone not in s["zones"]:
            return False
        if name.startswith("socket_fan_"):
            parts = name.split("_")
            if len(parts) >= 4 and parts[2] in s["zones"] and zone != parts[2]:
                return False
    if has_sizes:
        sizes = e["sizes_mm"]
        if not (isinstance(sizes, list) and sizes and all(v in s["sizesMm"] for v in sizes)):
            return False
    if "default_dir" in e and e["default_dir"] not in s["defaultDirs"]:
        return False
    if "max_thickness_mm" in e:
        thickness = e["max_thickness_mm"]
        if not (type(thickness) in (int, float) and 0 < thickness < math.inf):
            return False
    if "rad_support_mm" in e and e["rad_support_mm"] not in s["radSupportMm"]:
        return False
    return True


_PROFILE_SOCKET = re.compile(r"socket_(?:psu|mobo|fan|rad|gpu)_[A-Za-z0-9_.-]{1,64}")
_INTERFACE = re.compile(r"[a-z0-9_]+(?:\.[a-z0-9_]+){1,4}")
_GROUP = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MAX_PROFILE_SOCKETS = 64
MAX_SOCKET_INTERFACES = 16


def _positive(value) -> float | None:
    ok = type(value) in (int, float) and 0 < value <= 1000
    return value if ok else None


def _one_of(value, allowed):
    """``value`` as spelled in ``allowed``, so that 120.0 becomes 120; None for anything else."""
    return next((a for a in allowed if type(value) in (str, int, float) and a == value), None)


def _interface(value) -> str | None:
    return value if isinstance(value, str) and len(value) <= 64 and _INTERFACE.fullmatch(value) else None


def _socket_metadata(extras) -> dict[str, SocketMetadata]:
    """The compatibility facts case sockets declare. Values outside the contract are dropped, not repaired."""
    schema = RULES["socketFanExtrasSchema"]
    found: dict[str, SocketMetadata] = {}
    for name, e in extras.items():
        if not (isinstance(name, str) and isinstance(e, dict) and _PROFILE_SOCKET.fullmatch(name)):
            continue
        compatible = e.get("compatibleInterfaces")
        if isinstance(compatible, str):  # shape-based designs cannot carry lists of strings
            compatible = re.split(r"[,\s]+", compatible, maxsplit=MAX_SOCKET_INTERFACES)
        sizes = e.get("sizes_mm")
        group = e.get("exclusiveGroup")
        values = {
            "mountInterface": _interface(e.get("mountInterface")),
            "compatibleInterfaces": list(dict.fromkeys(
                filter(None, map(_interface, compatible[:MAX_SOCKET_INTERFACES] if isinstance(compatible, list) else ())),
            ))[:MAX_SOCKET_INTERFACES],
            "zone": _one_of(e.get("zone"), schema["zones"]),
            "sizes_mm": [mm for mm in schema["sizesMm"] if mm in sizes] if isinstance(sizes, list) else None,
            "rad_support_mm": _one_of(e.get("rad_support_mm"), RADIATOR_SIZES_MM),
            "rad_max_stack_mm": _positive(e.get("rad_max_stack_mm")),
            "max_thickness_mm": _positive(e.get("max_thickness_mm")),
            "default_dir": _one_of(e.get("default_dir"), schema["defaultDirs"]),
            "exclusiveGroup": group if isinstance(group, str) and _GROUP.fullmatch(group) else None,
        }
        if known := {key: value for key, value in values.items() if value}:
            found[name] = cast(SocketMetadata, known)
        if len(found) == MAX_PROFILE_SOCKETS:
            break
    return found


def _chassis_layout(extras) -> ChassisLayout | None:
    """The layout stated on ``mate_primary``, else the one its sockets agree on.

    Older shape-based designs may state it on a socket marker.
    """
    def stated(e, *keys):
        for key in keys:
            value = e.get(key) if isinstance(e, dict) else None
            if isinstance(value, str) and value.strip().lower() in get_args(ChassisLayout):
                return value.strip().lower()
        return None

    if layout := stated(extras.get(MATE), "chassisLayout", "layout"):
        return layout
    layouts = {stated(e, "chassisLayout") for n, e in extras.items() if isinstance(n, str) and n.startswith("socket_")}
    layouts.discard(None)
    return layouts.pop() if len(layouts) == 1 else None


def _case_gpu_sockets_check(positions, extras):
    gpu_nodes = sorted(n for n in positions if isinstance(n, str) and n.startswith("socket_gpu_"))
    if not gpu_nodes:
        return (
            "fail",
            "그래픽카드 장착 소켓(socket_gpu_*, mountInterface: pcie.x16.v1) 1개 이상 필수 - 슬롯 위치와 장착 방향을 지정하세요",
        )
    bad = [
        n
        for n in gpu_nodes
        if not isinstance(extras.get(n), dict) or _interface(extras[n].get("mountInterface")) not in GPU_SOCKET_INTERFACES
    ]
    if bad:
        return "fail", "GPU 소켓 extras.mountInterface 확인 필요: " + ", ".join(bad)
    return "pass", f"GPU 장착 위치 {len(gpu_nodes)}개 ({', '.join(gpu_nodes)})"


def _case_motion_check(extras):
    """Check independent panel groups in glTF axes, including the Blender travel convention."""
    axes = {"shell": (1, 1), "left": (0, -1), "right": (0, 1), "front": (2, 1), "rear": (2, -1),
            "top": (1, 1), "bottom": (1, -1)}
    roles = {}
    vectors = {}
    invalid = 0
    for e in extras:
        if not isinstance(e, dict) or not {"part", "panelRole", "travel", "travelSpace"}.intersection(e):
            continue
        part, role, travel = e.get("part"), e.get("panelRole"), e.get("travel")
        if (type(part) is not int or part < 0 or not isinstance(role, str)
                or not isinstance(e.get("label"), str) or not e["label"].strip()
                or not isinstance(travel, list) or len(travel) != 3
                or not all(type(v) in (int, float) and math.isfinite(v) for v in travel)
                or e.get("travelSpace") not in ("gltf", "blender")):
            invalid += 1
            continue
        if (not part or part > 9007199254740991 or roles.setdefault(part, role) != role
                or any(abs(v) > 5000 for v in travel)
                or vectors.setdefault(part, (travel, e["travelSpace"])) != (travel, e["travelSpace"])):
            invalid += 1
        elif role in axes:
            axis, sign = axes[role]
            x, y, z = travel
            vector = (x, z, -y) if e["travelSpace"] == "blender" else travel
            if vector[axis] * sign <= 1 or any(v for i, v in enumerate(vector) if i != axis):
                invalid += 1
        elif role != "internal" and (role != "fixed" or any(travel)):
            invalid += 1
    if invalid:
        return "fail", f"패널 그룹과 분해 방향 확인 필요 - {invalid}개 노드 (part, label, panelRole, travelSpace, travel)"
    if "shell" in roles.values():
        if roles.get(4) != "shell" or roles.get(5) != "rear" or {"left", "right"}.intersection(roles.values()):
            return "fail", "일체형 외피는 shell 4, rear 5 그룹을 지정하세요"
    elif not {"left", "right"}.issubset(roles.values()):
        return "fail", "독립된 좌우 측판이 필요합니다 (part, label, panelRole, travelSpace, travel)"
    return "pass", f"패널 역할과 분해 방향 확인 - {len(roles)}개 그룹"


def _case_scene_check(doc):
    # _scene has already checked reachability, cycles and depth. Do not key by node name.
    groups = []

    def visit(index, inherited=False):
        node = doc["nodes"][index]
        e = node.get("extras")
        owns = isinstance(e, dict) and bool({"part", "panelRole", "travel", "travelSpace"}.intersection(e))
        if owns and inherited:
            raise GlbParseError("Nested panel groups")
        if owns:
            groups.append(e)
        has_mesh = "mesh" in node
        if has_mesh and not (owns or inherited):
            raise GlbParseError("Case mesh missing panel motion group")
        for child in node.get("children", []):
            has_mesh |= visit(child, owns or inherited)
        if owns and not has_mesh:
            raise GlbParseError("Empty case motion group")
        return has_mesh

    try:
        for index in doc["scenes"][doc.get("scene", 0)]["nodes"]:
            visit(index)
    except GlbParseError as exc:
        return "fail", str(exc)
    return _case_motion_check(groups)


def dimension_error(dims, targets) -> float:
    """Largest deviation in mm between a model and one to three stated dimensions, in the best axis order."""
    _require(1 <= len(targets) <= 3, "Expected one to three dimensions")
    return min(max(abs(a - b) for a, b in zip(axes, targets)) for axes in permutations(dims, len(targets)))


DIMENSION_TOLERANCE_MM = 5
# Low-profile brackets, handles and dials stick out of the stated body size, so only a gross mismatch fails.
DIMENSION_FAIL_MM = 60
SOCKET_OUTSIDE_MM = 15
_RGB_TITLE = re.compile(r"(?<![a-z0-9])(?<!non[- ])[ad]?rgb(?![a-z0-9])", re.IGNORECASE)


def _budget(value, target, maximum):
    return "pass" if value <= target else "warn" if value <= maximum else "fail"


def _case_finishes_from_extras(
    extras: dict[str, Any],
) -> tuple[list[CaseFinishSpec], list[CaseFixedPartSpec], tuple[str, str] | None]:
    """Extract optional case finishes & fixedParts declared in mate_primary.extras."""
    mate = extras.get(MATE)
    if not isinstance(mate, dict):
        return [], [], None
    has_finishes = "finishes" in mate and mate["finishes"] is not None
    has_fixed = "fixedParts" in mate and mate["fixedParts"] is not None
    if not has_finishes and not has_fixed:
        return [], [], None
    try:
        finishes = normalize_case_finishes(mate["finishes"]) if has_finishes else []
        fixed = normalize_case_fixed_parts(mate["fixedParts"]) if has_fixed else []
    except ValueError as exc:
        return [], [], ("fail", str(exc))
    summary = []
    if finishes:
        labels = ", ".join(f.label for f in finishes[:4]) + ("…" if len(finishes) > 4 else "")
        summary.append(f"{len(finishes)}종 ({labels})")
    if fixed:
        summary.append(f"고정 파츠 {len(fixed)}개")
    return finishes, fixed, ("pass", " / ".join(summary))


def _has_required_node(pattern: str, positions: dict[str, Any], extras: dict[str, Any]) -> bool:
    """An exact node name, or a family such as ``socket_mobo_*``. A board socket may not declare another interface."""
    if not pattern.endswith("*"):
        return pattern in positions
    family = re.compile(re.escape(pattern[:-1]) + r"[a-z0-9_]+")
    return any(
        family.fullmatch(name) and (
            pattern != "socket_mobo_*" or "mountInterface" not in (e := extras.get(name) or {})
            or _interface(e["mountInterface"]) in MOBO_SOCKET_INTERFACES)
        for name in positions
    )


def _validate(data, category, target_dims, max_bytes, file_name, wiki_title):
    rule = RULES["categories"][category]
    budget = rule["budgets"]
    doc = _document(data, min(max_bytes, budget["maxUploadBytes"]))
    scene, positions, extras, worlds, body_dims = _scene(doc)
    interface = _mate_interface(extras)
    case_finishes, case_fixed_parts, finishes_check = (
        _case_finishes_from_extras(extras) if category == "case" else ([], [], None)
    )
    m = GlbValidationMetrics(
        fileName=file_name, fileBytes=len(data), **scene, **_materials(doc),
        mountInterface=interface if interface in _accepted_interfaces(rule) else None,
        chassisLayout=_chassis_layout(extras) if category == "case" else None,
        socketMetadata=_socket_metadata(extras) if category == "case" else {},
        finishes=case_finishes,
        fixedParts=case_fixed_parts,
    )
    checks = []

    def add(key, label, severity, detail):
        checks.append(GlbValidationCheck(id=key, label=label, severity=severity, detail=detail))

    dims = m.dimensionsMm
    units = 5 <= max(dims) <= 2000 and min(dims) > 0
    add("units", "단위", "pass" if units else "fail", " × ".join(f"{v:g}" for v in dims) + " mm")
    if target_dims:
        targets = list(target_dims.values()) if isinstance(target_dims, dict) else target_dims
        error = dimension_error(body_dims, targets)
        add("db-dims", "DB 치수", _budget(error, DIMENSION_TOLERANCE_MM, DIMENSION_FAIL_MM), f"최대 오차 {error:g} mm")
    add(
        "scale",
        "스케일",
        "fail" if m.hasNegativeScale else "warn" if m.nonUnitScaleNodes else "pass",
        f"음수 {m.hasNegativeScale}, 비단위 노드 {m.nonUnitScaleNodes}개",
    )
    add(
        "origin",
        "원점",
        "pass" if _origin(rule["originCheck"], m) else "warn",
        rule["originSummary"] + ", " + rule["orientationSummary"],
    )
    severity, detail = _datum(rule, positions, extras, worlds)
    add("datum", "메카니컬 데이텀 v2", severity, detail)
    missing = [n for n in rule["requiredNodes"] if not _has_required_node(n, positions, extras)]
    stray = [
        n
        for n, p in positions.items()
        if n.startswith(("socket_", "mate_", "port_")) and not _inside(p, m, 80)
    ]
    notes = []
    if missing:
        notes.append("누락: " + ", ".join(missing))
    if stray:
        notes.append("범위 밖: " + ", ".join(stray))
    ports = {"aio": ("port_tube_1", "port_tube_2"), "aio_rad": ("port_rad_1", "port_rad_2")}.get(category)
    if ports and not missing and math.dist(positions[ports[0]], positions[ports[1]]) < 2:
        notes.append("튜브 포트 간격 2mm 미만")
    add(
        "nodes",
        "결착 노드",
        "fail" if missing else "warn" if notes else "pass",
        ", ".join(notes) or "정상",
    )
    if category == "case":
        add("gpu-sockets", "GPU 소켓", *_case_gpu_sockets_check(positions, extras))
        fans = [n for n in extras if isinstance(n, str) and n.startswith("socket_fan_")]
        if fans:
            bad = [n for n in fans if not _fan(extras[n], n)]
            add("fan-sockets", "팬 소켓", "warn" if bad else "pass", ", ".join(bad) or f"정상 ({len(fans)}개)")
        add("case-extras", "분해도", *_case_scene_check(doc))
        outside = [n for n, p in positions.items()
                   if n.startswith(("socket_psu_", "socket_mobo_")) and not _inside(p, m, SOCKET_OUTSIDE_MM)]
        if outside:
            add("socket-bounds", "소켓 위치", "warn",
                f"섀시 범위를 {SOCKET_OUTSIDE_MM}mm 넘게 벗어남, 개구부와 맞는지 확인하세요: " + ", ".join(outside))
        if finishes_check is not None:
            add("finishes", "색상 팔레트", *finishes_check)
    add("tris", "삼각형", _budget(m.triangles, budget["recTris"], budget["maxTris"]), str(m.triangles))
    add(
        "size",
        "용량",
        _budget(len(data), budget["targetBytes"], budget["warnBytes"]),
        f"{len(data)} bytes",
    )
    standard = m.standardMaterialCount == m.materialCount
    add(
        "materials",
        "재질",
        "info" if not m.materialCount else "pass" if standard and not m.materialIssues else "warn",
        f"SFF {m.standardMaterialCount}/{m.materialCount} " + ", ".join(sorted(set(m.materialIssues))),
    )
    try:
        opposing = _opposing_faces(doc, data)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, struct.error):
        opposing = 0  # mesh data was never a reason to reject a file
    if opposing:
        add("opposing-faces", "겹친 면", "warn",
            f"같은 위치에 방향만 반대인 삼각형 {opposing}개 - 음영이 깨질 수 있습니다. 한쪽을 지우거나 두께를 주세요")
    if wiki_title and _RGB_TITLE.search(wiki_title) and not any(n.startswith("SFF_LED_") for n in m.materialNames):
        add("led-material", "RGB 재질", "warn",
            "RGB 제품이지만 SFF_LED_* 재질이 없습니다. 이 모델에 조명이 있으면 발광부에 SFF_LED_ARGB를 쓰세요")
    levels = {c.severity for c in checks}
    verdict = "fail" if "fail" in levels else "warn" if "warn" in levels else "pass"
    result = GlbValidationResult(
        category=category,
        metrics=m,
        checks=checks,
        verdict=verdict,
        eligibleForSubmission=verdict != "fail",
    )
    result._body_dimensions_mm = body_dims
    return result


def validate_glb_bytes(
    data: bytes, category: str, target_dims=None, max_bytes=MAX_BYTES, file_name="model.glb",
    wiki_title: str | None = None,
) -> GlbValidationResult:
    try:
        return _validate(data, category, target_dims, max_bytes, file_name, wiki_title)
    except GlbParseError:
        raise
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        ArithmeticError,
        RecursionError,
    ) as exc:
        raise GlbParseError("Malformed glTF metadata") from exc

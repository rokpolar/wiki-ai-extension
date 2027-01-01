#!/usr/bin/env python3
"""SFFWiki "Studio Photo" rig: any Build Studio GLB / GLB assembly / .blend -> photographic Cycles still.

    BLENDER=/Applications/Blender.app/Contents/MacOS/Blender
    $BLENDER --background --factory-startup --python cycles_studio_rig_xplat.py -- MODEL.glb --out shot.png

    # Socket assembly (sandwich case lying open on a table, the reference-photo set-up)
    $BLENDER -b --factory-startup --python cycles_studio_rig_xplat.py -- T1.glb \
        --mount GPU.glb@socket_gpu_pcie --mount RAD.glb@socket_rad_top \
        --view flat-open-studio --finish primary=#b9a2ee --out flat.png

    # The same from a manifest (see `load_manifest`), several views, one scene build
    $BLENDER -b --factory-startup --python cycles_studio_rig_xplat.py -- --assembly build.json \
        --view flat-open-studio,hero-34,close-up --out shot.png

    # Change exposure / look / white balance without rendering again
    $BLENDER -b --factory-startup --python cycles_studio_rig_xplat.py -- --regrade shot.exr --look "AgX - Punchy" --out b.png

Pipeline: import -> mount on `socket_*` -> pose -> rebuild perforations as solid sheet metal -> upgrade
materials -> studio -> camera fit -> Cycles (Metal/OptiX/CUDA/HIP, OIDN) -> scene-linear EXR -> optical finish
and paper-metered exposure -> AgX PNG.

Distances are metres unless a name ends in _mm. "glTF" axes are +Y up, +Z front, -X window/GPU side;
Blender imports them as (x, -z, y).
"""
from __future__ import annotations

import argparse
import subprocess
import json
import math
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.geometry import delaunay_2d_cdt

import hashlib, gc
PRESETS = {"preview": (32,.06,4), "fast-photo": (64,.035,8),
           "studio-photo": (112,.025,16), "ultra": (224,.02,32)}
ASSETS = {}
HASHES = {}
MM = 0.001
T0 = time.time()


def log(message: str) -> None:
    print(f"[rig {time.time() - T0:6.1f}s] {message}", flush=True)


# ---------------------------------------------------------------------------------------------------------
# Presets
# ---------------------------------------------------------------------------------------------------------

# `azimuth`: compass direction the camera stands in, 0 = in front of the table (-Y), positive = to the right.
# `elevation` above the table. `roll` turns the camera clockwise-negative like a hand-held shot.
VIEWS = {
    # Solved from six T1 corners in the reference photo (1.6 px RMS): 26 mm equivalent, 61.6 deg down,
    # 21.3 deg yaw, 4.9 deg roll. Longer lenses do not fit it: 50 mm leaves 11 px RMS.
    "flat-open-studio": dict(azimuth=-21.3, elevation=61.6, roll=4.9, lens=26, fstop=8.0, fill=0.93,
                             pose="flat", open=["left"], light="overhead"),
    # The same set-up as a product photographer would frame it, from further away.
    "flat-open-50": dict(azimuth=-24.0, elevation=52.0, roll=3.0, lens=50, fstop=8.0, fill=0.84,
                         pose="flat", open=["left"], light="overhead"),
    "hero-34": dict(azimuth=-44.0, elevation=24.0, roll=0.0, lens=50, fstop=8.0, fill=0.76,
                    pose="upright", open=[], light="hero"),
    "rear-34": dict(azimuth=138.0, elevation=24.0, roll=0.0, lens=50, fstop=8.0, fill=0.76,
                    pose="upright", open=[], light="hero"),
    "front": dict(azimuth=0.0, elevation=9.0, roll=0.0, lens=70, fstop=8.0, fill=0.72,
                  pose="upright", open=[], light="hero"),
    "close-up": dict(azimuth=-32.0, elevation=40.0, roll=4.0, lens=85, fstop=8.0, fill=1.0,
                     pose="flat", open=["left"], light="overhead", target=r"impeller|axial fan|rotor|hub", crop=1.5),
}

# Object frame (glTF) of each pose as (axis pointing right, axis pointing away from the camera, axis up).
POSES = {
    "upright": ((1, 0, 0), (0, 0, -1), (0, 1, 0)),
    "flat": ((0, 0, -1), (0, -1, 0), (-1, 0, 0)),         # case on its +X side, GPU side up
    "flat-board": ((0, 0, 1), (0, -1, 0), (1, 0, 0)),     # case on its -X side, motherboard side up
    "fans-up": ((0, 0, -1), (1, 0, 0), (0, -1, 0)),       # bare graphics card, fans up
}

QUALITY = {  # samples, adaptive threshold, longest edge
    "draft": (48, 0.06, 960),
    "standard": (192, 0.02, 1700),
    "final": (512, 0.008, 2560),
}

# Camera profile: scene-linear white balance gains, saturation to offset how AgX bleaches bright colours, and a
# lift in stops. Applied when the picture is developed, so `--regrade` can change them. `reference` was fitted to
# the photo, where white paper reads sRGB (205, 214, 254) and the black shroud up to (55, 63, 105).
TINTS = {
    "neutral": ((1.0, 1.0, 1.0), 1.08, 0.0),
    "cool": ((0.94, 0.985, 1.12), 1.12, 0.0),
    "reference": ((0.88, 0.85, 1.9), 1.30, 0.15),
}


# ---------------------------------------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------------------------------------

sys.path.insert(0,str(Path(__file__).resolve().parent))
import hw_profile as hw
import _cycles

def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(prog="cycles_studio_rig", description="Photographic Cycles stills of GLB builds.")
    p.add_argument("inputs", nargs="*", help="one .glb/.gltf/.blend, or several GLBs that share an origin")
    p.add_argument("--assembly", type=Path, help="JSON manifest (base, mounts, finish, paint, cables, open, hide)")
    p.add_argument("--mount", action="append", default=[], metavar="GLB@SOCKET",
                   help="attach a part to a socket_* empty; GLB@STEM/SOCKET picks the model that owns the socket")
    p.add_argument("--open", help="panelRole values to remove, comma separated, or 'none'")
    p.add_argument("--hide", action="append", default=[], metavar="REGEX", help="remove matching objects")
    p.add_argument("--finish", action="append", default=[], metavar="ZONE=#HEX", help="primary / secondary / rail")
    p.add_argument("--paint", action="append", default=[], metavar="REGEX=#HEX[,metallic,roughness]",
                   help="repaint objects or materials whose name matches")
    p.add_argument("--led", type=float, default=0.0, help="LED emission multiplier; 0 is powered off")
    p.add_argument("--view", default="hero-34", help="comma separated: " + ", ".join(VIEWS))
    p.add_argument("--pose", choices=[*POSES, "auto"], help="overrides the pose of the view")
    p.add_argument("--camera", type=Path, help="JSON {position, target, fovDeg} in glTF space (Build Studio camera)")
    p.add_argument("--lens", type=float, help="full-frame equivalent focal length in mm")
    p.add_argument("--fstop", type=float, help="aperture on the full-frame sensor; 0 disables depth of field")
    p.add_argument("--azimuth", type=float)
    p.add_argument("--elevation", type=float)
    p.add_argument("--roll", type=float)
    p.add_argument("--fill", type=float, help="fraction of the frame the subject fills")
    p.add_argument("--target", help="regex of the object a close-up looks at")
    p.add_argument("--quality", choices=QUALITY, default="standard")
    p.add_argument("--samples", type=int)
    p.add_argument("--size", help="WIDTHxHEIGHT; default 16:9 at the quality's size")
    p.add_argument("--guiding",choices=["auto","on","off"],default="auto")
    p.add_argument("--print-profile",action="store_true")
    p.add_argument("--device",choices=hw.BACKENDS, default="auto", help="auto, cpu, metal, optix, cuda, hip, oneapi")
    p.add_argument("--threads", type=int, default=0, help="CPU threads; 0 uses the profile default")
    p.add_argument("--no-perf3d", action="store_true", help="keep alpha-mapped perforations")
    p.add_argument("--no-enhance", action="store_true", help="keep the imported materials (for A/B tests)")
    p.add_argument("--crevice", type=float, default=0.35, help="strength of grime in seams, 0..1")
    p.add_argument("--wear", type=float, default=0.5, help="roughness variation from handling, 0..1")
    p.add_argument("--tint", choices=TINTS, default="cool", help="white balance")
    p.add_argument("--saturation", type=float, help="overrides the saturation of the tint")
    p.add_argument("--look", default="AgX - High Contrast")
    p.add_argument("--exposure", type=float, default=0.0, help="stops relative to the metered exposure")
    p.add_argument("--paper", type=float, default=1.0, help="scene-linear value the metered paper is placed at")
    p.add_argument("--no-finish", action="store_true", help="no lens softness, fringing, bloom, vignette or grain")
    p.add_argument("--regrade", type=Path, help="scene-linear EXR written by an earlier run")
    p.add_argument("--save-blend", action="store_true")
    p.add_argument("--out", type=Path, default=Path("studio_photo.png"))
    p.add_argument("--azimuths", help="comma-separated azimuths for one view")
    p.add_argument("--preset", choices=PRESETS, default="fast-photo")
    p.add_argument("--threshold", type=float)
    p.add_argument("--min-samples", type=int)
    p.add_argument("--save-exr", action="store_true")
    p.add_argument("--cache-dir", type=Path)
    p.add_argument("--full-geometry", action="store_true")
    a = p.parse_args(argv)
    if a.print_profile:
        print(json.dumps(hw.detect(a.device)),flush=True)
        if not (a.inputs or a.assembly or a.regrade):
            p.exit()
    if not (a.inputs or a.assembly or a.regrade):
        p.error("give a model, --assembly or --regrade")
    unknown = [v for v in a.view.split(",") if v not in VIEWS]
    if unknown:
        p.error(f"unknown view {unknown}; choose from {', '.join(VIEWS)}")
    return a


def load_manifest(args: argparse.Namespace) -> dict:
    """Manifest and command line in one dict. Relative GLB paths are resolved against the manifest.

    {"base": "T1.glb",
     "mounts": [{"glb": "GPU.glb", "socket": "socket_gpu_pcie", "from": "T1"}],
     "finish": {"primary": "#b9a2ee"}, "paint": {"F01": "#f2f2f4"}, "open": ["left"], "hide": ["regex"],
     "cables": [{"points_mm": [[x, y, z], ...], "strands": 8, "radius_mm": 1.2, "spread_mm": 5}]}
    """
    build = dict(base=list(args.inputs), mounts=[], finish={}, paint={}, open=None, hide=[], cables=[])
    if args.assembly:
        data = json.loads(args.assembly.read_text())
        root = args.assembly.resolve().parent

        def resolve(path: str) -> str:
            return str((root / path).resolve())

        base = data.get("base", [])
        build["base"] += [resolve(b) for b in ([base] if isinstance(base, str) else base)]
        build["mounts"] += [{**m, "glb": resolve(m["glb"])} for m in data.get("mounts", [])]
        for key in ("finish", "paint"):
            build[key].update(data.get(key, {}))
        build["hide"] += data.get("hide", [])
        build["cables"] = data.get("cables", [])
        build["open"] = data.get("open")
        if build["cables"] == "auto":
            build["cableStyle"] = data.get("cableStyle", "carbon-black")
            if "cableStudy" in data:
                if not isinstance(data["cableStudy"], bool):
                    raise ValueError("Expected a boolean cableStudy")
                build["cableStudy"] = data["cableStudy"]
            if "cableLengthsMm" in data:
                build["cableLengthsMm"] = data["cableLengthsMm"]
            build["cableDensity"] = data.get("cableDensity", "full")
            if build["cableDensity"] not in ("essential", "full", "off"):
                raise ValueError("Unknown cableDensity")
    for spec in args.mount:
        glb, _, socket = spec.rpartition("@")
        owner, _, socket = socket.rpartition("/")
        build["mounts"].append(dict(glb=glb, socket=socket, **({"from": owner} if owner else {})))
    build["finish"].update(s.split("=", 1) for s in args.finish)
    build["paint"].update(s.rsplit("=", 1) for s in args.paint)
    build["hide"] += args.hide
    if args.open is not None:
        build["open"] = [] if args.open == "none" else args.open.split(",")
    return build


# ---------------------------------------------------------------------------------------------------------
# Import and assembly
# ---------------------------------------------------------------------------------------------------------

def meshes() -> list:
    return [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.get("rig_studio")]


def import_model(path: str) -> list:
    """Import one file and return its objects."""
    file = Path(path)
    if not file.is_file():
        raise SystemExit(f"model not found: {file}")
    if file in ASSETS:
        copies = {o:o.copy() for o in ASSETS[file]}
        for src, ob in copies.items():
            bpy.context.scene.collection.objects.link(ob)
            ob.parent = copies.get(src.parent)
            ob.matrix_basis = src.matrix_basis
        log(f"linked {file.name}")
        bpy.context.view_layer.update()
        return list(copies.values())
    before = set(bpy.data.objects)
    if file.suffix.lower() == ".blend":
        with bpy.data.libraries.load(str(file)) as (source, target):
            target.objects = source.objects
        for ob in target.objects:
            if ob and ob.type in {"MESH", "EMPTY", "CURVE"}:
                bpy.context.scene.collection.objects.link(ob)
    else:
        bpy.ops.import_scene.gltf(filepath=str(file))
    # Cameras and lights of the source would fight the studio.
    for ob in [o for o in bpy.data.objects if o not in before and o.type in {"CAMERA", "LIGHT"}]:
        bpy.data.objects.remove(ob, do_unlink=True)
    created = [o for o in bpy.data.objects if o not in before]
    if file.suffix.lower()==".glb" and all(o.type in {"EMPTY","MESH"} and not o.modifiers and not o.constraints and not o.animation_data for o in created):
        ASSETS[file] = created
    for ob in created:
        ob["rig_path"] = str(file)
        ob["rig_model"] = file.stem
    bpy.context.view_layer.update()
    log(f"imported {file.name}: {len(created)} objects")
    return created


def base_name(name: str) -> str:
    return re.sub(r"\.\d{3}$", "", name)


def find_socket(name: str, owner: str | None):
    """First imported socket wins, so the case beats a motherboard that has a socket of the same name."""
    for ob in bpy.context.scene.objects:
        if ob.type == "EMPTY" and base_name(ob.name) == name and owner in (None, ob.get("rig_model")):
            return ob
    known = sorted({f"{o.get('rig_model')}/{base_name(o.name)}" for o in bpy.context.scene.objects
                    if o.name.startswith("socket_")})
    raise SystemExit(f"socket {name!r} not found; available: {', '.join(known) or 'none'}")


def assemble(build: dict) -> str:
    """Import everything. Returns the category of the base model ('' if it has no mate_primary)."""
    category = ""
    for path in build["base"]:
        for ob in import_model(path):
            category = category or str(ob.get("category", ""))
    for mount in build["mounts"]:
        socket = find_socket(mount["socket"], mount.get("from"))
        parts = import_model(mount["glb"])
        # Datum contract v2: the part's origin is its mate, so the socket frame is the whole transform.
        for ob in parts:
            if ob.parent is None:
                local = ob.matrix_basis.copy()
                ob.parent = socket
                ob.matrix_parent_inverse = Matrix.Identity(4)
                ob.matrix_basis = local
    bpy.context.view_layer.update()
    return category


def remove_objects(objects) -> None:
    for ob in objects:
        bpy.data.objects.remove(ob, do_unlink=True)


def panel_role(ob):
    """panelRole of the object or of the group it belongs to."""
    while ob and "panelRole" not in ob:
        ob = ob.parent
    return ob["panelRole"] if ob else None


def strip(build: dict, roles: list) -> None:
    hidden = [o for o in meshes() if any(re.search(rx, o.name, re.I) for rx in build["hide"])]
    remove_objects(hidden)
    # Mounted parts have panelRole values of their own; only the base model's panels open.
    bases = {Path(b).stem for b in build["base"]}
    panels = [o for o in meshes() if o.get("rig_model") in bases and panel_role(o) in roles]
    if roles and not panels:
        log(f"no panel has a panelRole in {roles}; nothing was opened")
    if panels or hidden:
        log(f"removed {len(panels)} panel objects {roles} and {len(hidden)} hidden objects")
    remove_objects(panels)


def gltf_vec(v) -> Vector:
    return Vector((v[0], -v[2], v[1]))


def apply_pose(root, pose: str) -> None:
    """Rotate the assembly into `pose`, centre it on the table and rest its lowest vertex at z = 0."""
    right, away, up = (gltf_vec(axis) for axis in POSES[pose])
    root.matrix_world = Matrix((right, away, up)).to_4x4()
    bpy.context.view_layer.update()
    pts = world_points()
    low, high = pts.min(0), pts.max(0)
    root.location = (-(low[0] + high[0]) / 2, -(low[1] + high[1]) / 2, -low[2])
    bpy.context.view_layer.update()


def world_points(objects=None, limit: int = 4000) -> np.ndarray:
    """World-space vertices, thinned per object but always including its extremes."""
    chunks = []
    for ob in objects if objects is not None else meshes():
        n = len(ob.data.vertices)
        if not n:
            continue
        co = np.empty(n * 3, np.float32)
        ob.data.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        if n > limit:
            ends = np.r_[co.argmin(0), co.argmax(0)]
            co = np.r_[co[:: n // limit + 1], co[ends]]
        m = np.array(ob.matrix_world)
        chunks.append(co @ m[:3, :3].T + m[:3, 3])
    if not chunks:
        raise SystemExit("the scene has no meshes")
    return np.concatenate(chunks)


def route_cables(build: dict) -> None:
    """Use the web router before stripping panels. Keep the imported GLB in case space."""
    if build["cableDensity"] == "off":
        return
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "wiring.glb"
        cmd = ["node", str(Path(__file__).with_name("route-cables.mjs")), str(path)]
        result = subprocess.run(cmd, input=json.dumps(build), text=True, stdout=subprocess.PIPE, check=True)
        report = json.loads(result.stdout.strip().splitlines()[-1])
        log(f"cable runs (mm) {report['leads']}, omitted {report['omitted']}")
        if report.get("powerReport"):
            log(f"power cable routes {report['powerReport']}")
        if report.get("folded") or report.get("tied"):
            log(f"storage folds {report.get('storage', report['folded'])}, ties {report['tied']}")
        if not path.exists():
            return
        chassis = Path(build["base"][0]).stem
        for name in report["replace"]:
            matches = [o for o in meshes() if o.get("rig_model") == chassis and o.name == name]
            if len(matches) != 1:
                raise ValueError(f"Cannot identify riser placeholder {name}")
            remove_objects(matches)
        for ob in import_model(str(path)):
            del ob["rig_path"]
            ob["rig_model"] = "wiring"


def add_cables(specs: list, root) -> None:
    """Sleeved cable bundles through glTF-space way points; strands wander and cross like real ones."""
    rng = np.random.default_rng(7)
    for index, spec in enumerate(specs):
        way = np.array([gltf_vec(p) for p in spec["points_mm"]]) * MM
        count = int(spec.get("strands", 6))
        spread = float(spec.get("spread_mm", 5)) * MM
        radius = float(spec.get("radius_mm", 1.2)) * MM
        curve = bpy.data.curves.new(f"Cable bundle {index}", "CURVE")
        curve.dimensions = "3D"
        curve.bevel_depth = radius
        curve.bevel_resolution = 4
        curve.resolution_u = 14
        for strand in range(count):
            angle = 2.399963 * strand
            slot = spread * math.sqrt((strand + 0.5) / count)
            spline = curve.splines.new("BEZIER")
            spline.bezier_points.add(len(way) - 1)
            for i, point in enumerate(spline.bezier_points):
                direction = Vector(way[min(i + 1, len(way) - 1)] - way[max(i - 1, 0)]).normalized()
                side = direction.orthogonal().normalized()
                other = direction.cross(side)
                turn = angle + 0.5 * i + rng.normal(0, 0.25)
                reach = slot * (0.85 + 0.3 * rng.random())
                point.co = Vector(way[i]) + (side * math.cos(turn) + other * math.sin(turn)) * reach
                point.handle_left_type = point.handle_right_type = "AUTO"
        ob = bpy.data.objects.new(curve.name, curve)
        bpy.context.scene.collection.objects.link(ob)
        mesh = bpy.data.meshes.new_from_object(ob.evaluated_get(bpy.context.evaluated_depsgraph_get()))
        remove_objects([ob])
        ob = bpy.data.objects.new(f"Cable bundle {index}", mesh)
        ob["rig_model"] = "cables"
        bpy.context.scene.collection.objects.link(ob)
        mesh.polygons.foreach_set("use_smooth", np.ones(len(mesh.polygons), bool))
        mat = bpy.data.materials.new("SFF_Cable_Sleeve")
        mat.use_nodes = True
        set_input(principled(mat), "Base Color", srgb(spec.get("color", "#17181b")))
        set_input(principled(mat), "Roughness", 0.55)
        mesh.materials.clear()
        mesh.materials.append(mat)
        ob.parent = root


# ---------------------------------------------------------------------------------------------------------
# Node helpers
# ---------------------------------------------------------------------------------------------------------

def srgb(value: str) -> tuple:
    """'#rrggbb' to scene-linear RGBA."""
    value = value.lstrip("#")
    channels = [int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels) + (1.0,)


def luminance(c) -> float:
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def principled(mat):
    if not mat or not mat.node_tree:
        return None
    return next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def set_input(node, name: str, value) -> None:
    """Set a socket to a constant and drop whatever was linked to it."""
    socket = node.inputs[name]
    for link in list(socket.links):
        node.id_data.links.remove(link)
    socket.default_value = value


class Graph:
    """Terse builder for shader nodes. Arguments may be constants or output sockets."""

    def __init__(self, mat):
        self.tree = mat.node_tree

    def plug(self, socket, value) -> None:
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, socket)
        else:
            socket.default_value = value

    def node(self, kind: str, inputs: dict | None = None, **props):
        n = self.tree.nodes.new("ShaderNode" + kind)
        for key, value in props.items():
            setattr(n, key, value)
        for key, value in (inputs or {}).items():
            self.plug(n.inputs[key], value)
        return n

    def math(self, op: str, a, b=0.0, c=0.0, clamp=False):
        n = self.node("Math", {0: a, 1: b, 2: c}, operation=op)
        n.use_clamp = clamp
        return n.outputs[0]

    def vmath(self, op: str, a, b=(0, 0, 0)):
        n = self.node("VectorMath", {0: a, 1: b}, operation=op)
        return n.outputs["Value" if op in {"LENGTH", "DOT_PRODUCT", "DISTANCE"} else "Vector"]

    def mix_rgb(self, blend: str, factor, a, b):
        n = self.node("Mix", data_type="RGBA", blend_type=blend, clamp_factor=True)
        colour = [s for s in n.inputs if s.type == "RGBA"]
        self.plug(n.inputs[0], factor)
        self.plug(colour[0], a)
        self.plug(colour[1], b)
        return next(s for s in n.outputs if s.type == "RGBA")

    def noise(self, vector, size_mm: float, detail=0.0, rough=0.5):
        """Value noise in 0..1 whose features are about `size_mm` wide."""
        return self.node("TexNoise", {"Vector": vector, "Scale": 1 / (size_mm * MM), "Detail": detail,
                                      "Roughness": rough}).outputs[0]


# ---------------------------------------------------------------------------------------------------------
# Perforated sheet metal: alpha mask -> real holes with thickness and deburred rims
# ---------------------------------------------------------------------------------------------------------

PERF_NAME = re.compile(r"^SFF_Perf_Mesh|^SFF_Case_Fixed_Mesh|^T1 Perf", re.I)
MAX_HOLES = 60_000


def upstream_image(socket):
    """The image texture feeding a socket, through any chain of math / mix nodes."""
    stack, seen = [link.from_node for link in socket.links], set()
    while stack:
        node = stack.pop()
        if node.name in seen:
            continue
        seen.add(node.name)
        if node.type == "TEX_IMAGE" and node.image:
            return node
        stack += [link.from_node for s in node.inputs for link in s.links]
    return None


def alpha_source(mat):
    shader = principled(mat)
    node = upstream_image(shader.inputs["Alpha"]) if shader else None
    return node if node and node.image.channels == 4 else None


def trace_holes(alpha: np.ndarray, wrap: bool) -> list:
    """Marching squares. Hole outlines (counter-clockwise, UV units) of an alpha image; `wrap` for tiles."""
    height, width = alpha.shape
    pad = min(width, height) // 3 if wrap else 1
    field = np.pad(alpha, pad, mode="wrap") if wrap else np.pad(alpha, pad, constant_values=1.0)
    solid = field >= 0.5
    h, w = field.shape
    case = (solid[:-1, :-1] * 1 + solid[:-1, 1:] * 2 + solid[1:, 1:] * 4 + solid[1:, :-1] * 8)
    # Cell edges 0 bottom, 1 right, 2 top, 3 left; every segment keeps the metal on its right.
    table = {1: [(3, 0)], 2: [(0, 1)], 3: [(3, 1)], 4: [(1, 2)], 5: [(3, 0), (1, 2)], 6: [(0, 2)], 7: [(3, 2)],
             8: [(2, 3)], 9: [(2, 0)], 10: [(0, 1), (2, 3)], 11: [(2, 1)], 12: [(1, 3)], 13: [(1, 0)], 14: [(0, 3)]}

    def edge_id(edge, y, x):
        return ((y + (edge == 2)) * w + x + (edge == 1)) * 2 + (edge in (1, 3))

    starts, ends = [], []
    for value, segments in table.items():
        y, x = np.nonzero(case == value)
        for a, b in segments:
            starts.append(edge_id(a, y, x))
            ends.append(edge_id(b, y, x))
    starts, ends = np.concatenate(starts), np.concatenate(ends)
    y, x = np.divmod(starts // 2, w)
    vertical = starts % 2
    a, b = field[y, x], field[y + vertical, x + 1 - vertical]
    t = np.clip((0.5 - a) / np.where(np.abs(b - a) < 1e-6, 1, b - a), 0, 1)
    points = np.c_[x + t * (1 - vertical), y + t * vertical]
    follow = dict(zip(starts.tolist(), zip(ends.tolist(), range(len(starts)))))
    loops = []
    while follow:
        first, (key, row) = follow.popitem()
        rows = [row]
        while key != first and key in follow:
            key, row = follow.pop(key)
            rows.append(row)
        loop = points[rows]
        if key != first or len(loop) < 6 or polygon_area(loop) < 3:
            continue  # open at the padding, noise, or an island of metal
        centre = loop.mean(0) - pad
        if wrap and not (0 <= centre[0] < width and 0 <= centre[1] < height):
            continue  # the copy inside the tile stands for all of them
        loops.append((simplify(loop, 0.35) - pad + 0.5) / (width, height))
    return loops


def polygon_area(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def simplify(loop: np.ndarray, tolerance: float) -> np.ndarray:
    """Douglas-Peucker on a closed loop, never below 8 points."""
    keep = np.zeros(len(loop), bool)
    far = int(np.argmax(((loop - loop[0]) ** 2).sum(1)))
    keep[[0, far]] = True
    closed = np.r_[loop, loop[:1]]
    stack = [(0, far), (far, len(loop))]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        chord = closed[b] - closed[a]
        rel = closed[a + 1:b] - closed[a]
        dist = np.abs(chord[0] * rel[:, 1] - chord[1] * rel[:, 0]) / max(np.hypot(*chord), 1e-9)
        i = int(np.argmax(dist))
        if dist[i] > tolerance:
            keep[a + 1 + i] = True
            stack += [(a, a + 1 + i), (a + 1 + i, b)]
    result = loop[keep]
    return result if len(result) >= 8 else loop[np.linspace(0, len(loop), 8, endpoint=False).astype(int)]


def default_holes(name: str) -> list:
    """The engine's built-in patterns for perforations without a texture (pbrTextures.ts), one UV tile."""
    if "side" in name.lower():
        turn = np.arange(6) * math.pi / 3
        hexagon = np.c_[np.cos(turn) * 1.05 / 36, np.sin(turn) * 1.05 / 36.4]
        return [hexagon + ((i + (0.25 if j % 2 == 0 else -0.25)) / 12 % 1, j / 14) for j in range(14) for i in range(12)]
    turn = np.arange(16) * math.pi / 8
    circle = np.c_[np.cos(turn), np.sin(turn)] * (2.38 / 6 / 8)
    return [circle + (i / 8, j / 8) for j in range(8) for i in range(8)]


def inside(points: np.ndarray, loop: np.ndarray) -> np.ndarray:
    """Even-odd test of many points against one polygon."""
    result = np.zeros(len(points), bool)
    for a, b in zip(loop, np.roll(loop, -1, 0)):
        if a[1] == b[1]:
            continue
        crosses = (a[1] > points[:, 1]) != (b[1] > points[:, 1])
        result ^= crosses & (points[:, 0] < (b[0] - a[0]) * (points[:, 1] - a[1]) / (b[1] - a[1]) + a[0])
    return result


def boundary_loops(triangles: np.ndarray, points: np.ndarray) -> list:
    """Closed outlines of a flat triangle set, as rows of `points`. Duplicate vertices are welded first."""
    _, first, weld = np.unique(np.round(points / 2e-6).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    tri = weld.reshape(-1)[triangles]
    edges = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    known = set(map(tuple, edges.tolist()))
    follow = {a: b for a, b in known if (b, a) not in known}
    loops = []
    while follow:
        start, key = follow.popitem()
        loop = [start]
        while key != start and key in follow:
            loop.append(key)
            key = follow.pop(key)
        if key == start and len(loop) > 2:
            loops.append(first[loop])
    return loops


def solidify_perforation(ob, slot: int, mat) -> int:
    """Replace the faces of one perforated material by solid punched sheet metal. Returns the hole count."""
    mesh = ob.data
    if mesh.users > 1:
        ob.data = mesh = mesh.copy()
    path = ob.get("rig_path","")
    cache = None
    if CACHE and path.lower().endswith(".glb"):
        if path not in HASHES:
            with open(path,"rb") as f:
                HASHES[path] = hashlib.file_digest(f,"sha256").hexdigest()
        key = (3,HASHES[path],ob.name,mat.name,slot,LOD)
        cache = CACHE / (hashlib.sha256(repr(key).encode()).hexdigest()+".npz")
        if cache.exists():
            try:
                with np.load(cache,allow_pickle=False) as data:
                    payload = dict(data)
            except (OSError, ValueError, EOFError):
                log("cache read failed, rebuilding")
            else:
                log(f"cache hit {ob.name}")
                return install_sheet(ob,slot,mat,**payload)
    mesh.calc_loop_triangles()
    count = len(mesh.loop_triangles)
    corners, loop_ids = np.empty(count * 3, np.int32), np.empty(count * 3, np.int32)
    normals, material, poly = np.empty(count * 3, np.float32), np.empty(count, np.int32), np.empty(count, np.int32)
    mesh.loop_triangles.foreach_get("vertices", corners)
    mesh.loop_triangles.foreach_get("loops", loop_ids)
    mesh.loop_triangles.foreach_get("normal", normals)
    mesh.loop_triangles.foreach_get("material_index", material)
    mesh.loop_triangles.foreach_get("polygon_index", poly)
    mine = material == slot
    tri, tri_loops, normals = corners.reshape(-1, 3)[mine], loop_ids.reshape(-1, 3)[mine], normals.reshape(-1, 3)[mine]
    co = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(float)
    if not len(tri) or not mesh.uv_layers:
        raise ValueError("no UVs")

    # Front face: the largest set of triangles that share a normal.
    a, b, c = (co[tri[:, i]] for i in range(3))
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
    n = normals[area.argmax()].astype(float)
    n /= np.linalg.norm(n)
    facing = normals @ n
    offset = a @ n
    plane = offset[area.argmax()]
    front = (facing > 0.999) & (np.abs(offset - plane) < 5e-5)
    back = (facing < -0.999) & (offset < plane - 2e-4) & (offset > plane - 6e-3)
    covered = area[front].sum() + area[back].sum()
    if covered < 0.8 * area.sum():
        raise ValueError("not a flat sheet")
    thickness = float(plane - np.median(offset[back])) if back.any() else 1.2 * MM

    # Plane coordinates in millimetres and the affine map from UV to them.
    e1 = np.cross(n, [0, 0, 1] if abs(n[2]) < 0.9 else [1, 0, 0])
    e1 /= np.linalg.norm(e1)
    basis = np.array([e1, np.cross(n, e1)])
    origin = n * plane
    uv = np.empty(len(mesh.loops) * 2, np.float32)
    mesh.uv_layers.active.data.foreach_get("uv", uv)
    ids, idx = tri_loops[front].ravel(), tri[front].ravel()
    tex = uv.reshape(-1, 2)[ids].astype(float)
    image = alpha_source(mat)
    if image:
        tex = texture_transform(image, tex)
    flat = (co[idx] - origin) @ basis.T / MM
    design = np.c_[tex, np.ones(len(tex))]
    affine, *_ = np.linalg.lstsq(design, flat, rcond=None)
    if np.abs(design @ affine - flat).max() > 0.1:
        raise ValueError("UVs are not affine")

    # Hole outlines of one tile, repeated over the sheet.
    low, high = tex.min(0), tex.max(0)
    if image:
        w, h = image.image.size
        pixels = np.empty(w * h * 4, np.float32)
        image.image.pixels.foreach_get(pixels)
        tiled = bool((high - low).max() > 1.02)
        tile = trace_holes(pixels.reshape(h, w, 4)[:, :, 3], tiled)
    else:
        tile, tiled = default_holes(mat.name), True
    if not tile:
        raise ValueError("no holes in the mask")
    shifts = [np.zeros(2)]
    if tiled:
        spans = [range(int(math.floor(low[i])) - 1, int(math.ceil(high[i])) + 1) for i in (0, 1)]
        shifts = [np.array((i, j), float) for i in spans[0] for j in spans[1]]
    if len(shifts) * len(tile) > 4 * MAX_HOLES:
        raise ValueError("too many holes")

    outlines = [(co[loop] - origin) @ basis.T / MM for loop in boundary_loops(tri[front], co)]
    if not outlines:
        raise ValueError("no outline")
    outlines.sort(key=lambda loop: -abs(polygon_area(loop)))
    chamfer = min(0.14, thickness / MM * 0.15)
    rims, bores = [], []
    for hole in tile:
        bore = hole @ affine[:2] + affine[2]
        if LOD and len(bore)>=12 and np.ptp(bore,axis=0).max()*LOD < 6:
            bore = simplify(bore, .08/LOD)
        if polygon_area(bore) < 0:
            bore = bore[::-1]
        centre = bore.mean(0)
        reach = np.linalg.norm(bore - centre, axis=1).mean()
        rim = centre + (bore - centre) * (1 + chamfer / reach)
        rims.append(rim)
        bores.append(bore)
    move = np.array(shifts) @ affine[:2]
    box = outlines[0].min(0) + 0.1, outlines[0].max(0) - 0.1
    placed_rims, placed_bores = [], []
    for rim, bore in zip(rims, bores):
        fits = ((rim.min(0) + move > box[0]) & (rim.max(0) + move < box[1])).all(1)
        for m in move[fits]:
            placed_rims.append(rim + m)
            placed_bores.append(bore + m)
    if len(outlines) > 1 or len(outlines[0]) > 4:  # screw holes, notches: test every rim point
        sizes = np.array([len(r) for r in placed_rims])
        points = np.concatenate(placed_rims)
        ok = inside(points, outlines[0])
        for cut in outlines[1:]:
            ok &= ~inside(points, cut)
        whole = np.logical_and.reduceat(ok, np.r_[0, sizes.cumsum()[:-1]])
        placed_rims = [r for r, good in zip(placed_rims, whole) if good]
        placed_bores = [r for r, good in zip(placed_bores, whole) if good]
    if not 0 < len(placed_rims) <= MAX_HOLES:
        raise ValueError(f"{len(placed_rims)} holes")

    loops = outlines + placed_rims
    sizes = np.array([len(loop) for loop in loops])
    starts = np.r_[0, sizes.cumsum()[:-1]]
    points = np.concatenate(loops)
    owner = np.repeat(np.arange(len(loops)), sizes)
    index = np.arange(len(points))
    following = index + 1
    following[starts + sizes - 1] = starts
    result = delaunay_2d_cdt([Vector(p) for p in points], np.c_[index, following].tolist(), [], 0, 1e-5, True)
    source = np.array([ids[0] if ids else -1 for ids in result[3]])
    faces = source[np.array(result[2])]
    if (faces < 0).any():
        raise ValueError("overlapping holes")
    loop_of = owner[faces]
    single = (loop_of[:, 0] == loop_of[:, 1]) & (loop_of[:, 1] == loop_of[:, 2])
    faces = faces[~(single & (loop_of[:, 0] >= len(outlines)))]
    loop_of = owner[faces]
    doubtful = (loop_of < len(outlines)).all(1)
    if doubtful.any():
        middle = points[faces[doubtful]].mean(1)
        ok = inside(middle, outlines[0])
        for cut in outlines[1:]:
            ok &= ~inside(middle, cut)
        faces = np.concatenate([faces[~doubtful], faces[doubtful][ok]])
    p, q, r = (points[faces[:, i]] for i in range(3))
    flip = np.cross(q - p, r - p) < 0
    faces[flip] = faces[flip][:, ::-1]

    # Four rings: front rim, front bore, back bore, back rim.
    total, edge = len(points), sizes[:len(outlines)].sum()
    bore_points = points.copy()
    bore_points[edge:] = np.concatenate(placed_bores)
    depth = thickness / MM
    rings = [(points, 0.0), (bore_points, -chamfer), (bore_points, chamfer - depth), (points, -depth)]
    vertices = np.concatenate([origin + (ring @ basis + z * n) * MM for ring, z in rings])
    holes = index >= edge
    walls = []
    for ring in range(3):
        a0, a1 = index[holes] + ring * total, following[holes] + ring * total
        walls.append(np.c_[a0, a1, a1 + total, a0 + total])
    rim0, rim1 = index[~holes], following[~holes]
    side = np.c_[rim0, rim0 + 3 * total, rim1 + 3 * total, rim1]
    if polygon_area(outlines[0]) < 0:
        side = side[:, ::-1]
    quads = np.concatenate([*walls, side])
    # Bores are wound so that the visible side of the wall faces the middle of the hole.
    corner = np.concatenate([faces.ravel(), (faces[:, ::-1] + 3 * total).ravel(), quads.ravel()])
    counts = np.r_[np.full(2 * len(faces), 3), np.full(len(quads), 4)]
    smooth = np.zeros(len(counts), bool)
    smooth[2 * len(faces):2 * len(faces) + sum(map(len, walls))] = True

    payload = dict(vertices=vertices.astype(np.float32), corner=corner.astype(np.int32),
                   counts=counts.astype(np.int32), smooth=smooth,total=total,holes=len(placed_rims))
    if cache:
        cache.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as f:
            np.savez_compressed(f,**payload)
        os.replace(f.name,cache)
    return install_sheet(ob,slot,mat,**payload)


def install_sheet(ob,slot,mat,vertices,corner,counts,smooth,total,holes):
    mesh = ob.data
    sheet = bpy.data.meshes.new(ob.name + " punched")
    sheet.vertices.add(len(vertices))
    sheet.vertices.foreach_set("co", vertices.astype(np.float32).ravel())
    sheet.loops.add(len(corner))
    sheet.loops.foreach_set("vertex_index", corner.astype(np.int32))
    sheet.polygons.add(len(counts))
    sheet.polygons.foreach_set("loop_start", np.r_[0, counts.cumsum()[:-1]].astype(np.int32))
    sheet.polygons.foreach_set("use_smooth", smooth)
    sheet.update(calc_edges=True)
    # Smooth around the bore only: sharp bore edges keep the wall straight and the deburred rim a crisp line.
    ends = np.empty(len(sheet.edges) * 2, np.int32)
    sheet.edges.foreach_get("vertices", ends)
    ring = ends.reshape(-1, 2) // total
    sharp = (ring[:, 0] == ring[:, 1]) & ((ring[:, 0] == 1) | (ring[:, 0] == 2))
    sheet.attributes.new("sharp_edge", "BOOLEAN", "EDGE").data.foreach_set("value", sharp)
    solid = mat.get("rig_solid")
    if not solid or solid not in bpy.data.materials:
        solid = make_solid_copy(mat).name
        mat["rig_solid"] = solid
    sheet.materials.append(bpy.data.materials[solid])
    new = bpy.data.objects.new(ob.name + " punched", sheet)
    new["rig_model"] = ob.get("rig_model", "")
    bpy.context.scene.collection.objects.link(new)
    new.parent = ob.parent
    new.matrix_world = ob.matrix_world.copy()

    # Drop the replaced faces from the source object.
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index == slot], context="FACES")
    bm.to_mesh(mesh)
    bm.free()
    if not len(mesh.polygons):
        remove_objects([ob])
    return int(holes)


def texture_transform(image_node, uv: np.ndarray) -> np.ndarray:
    """Apply the Mapping node the glTF importer adds for KHR_texture_transform."""
    links = image_node.inputs["Vector"].links
    node = links[0].from_node if links else None
    if not node or node.type != "MAPPING":
        return uv
    scale, turn, shift = (node.inputs[k].default_value for k in ("Scale", "Rotation", "Location"))
    u, v = uv[:, 0] * scale[0], uv[:, 1] * scale[1]
    cos, sin = math.cos(turn[2]), math.sin(turn[2])
    return np.c_[u * cos - v * sin + shift[0], u * sin + v * cos + shift[1]]


def make_solid_copy(mat):
    """The same metal without the mask: the texture also bakes a fake rim, which the geometry now supplies."""
    copy = mat.copy()
    copy.name = mat.name + " solid"
    shader = principled(copy)
    factor = mat.get("rig_colour")
    set_input(shader, "Alpha", 1.0)
    if factor is None:
        factor = base_colour(mat)
    set_input(shader, "Base Color", (*factor[:3], 1.0))
    return copy


def rebuild_perforations() -> None:
    for ob in list(meshes()):
        for slot, mat in reversed(list(enumerate(ob.data.materials))):
            if not mat or not (PERF_NAME.search(mat.name)
                               or (alpha_source(mat) and re.search(r"6061_Top|grille|perf|mesh", mat.name, re.I))):
                continue
            name = ob.name
            if CULL:
                z = [(ob.matrix_world @ Vector(p)).z for p in ob.bound_box]
                if max(z)<.008 and max(z)-min(z)<.004 and alpha_source(mat):
                    log(f"floor panel kept as alpha {name}")
                    continue
            try:
                holes = solidify_perforation(ob, slot, mat)
                log(f"punched {holes} real holes in {name!r}")
            except ValueError as reason:
                log(f"kept the alpha mask of {name!r}: {reason}")
            if name not in bpy.data.objects:
                break


# ---------------------------------------------------------------------------------------------------------
# Materials
# ---------------------------------------------------------------------------------------------------------

# First match wins. Names follow the SFFWiki asset spec plus the free-form names of the published GLBs.
CLASSES = [
    ("glass", r"glass|acrylic|window"),
    ("led", r"(^|_)led(_|$)|argb|glow|diffuser"),
    ("cable", r"cable|sleev"),
    ("hub", r"turned|(^|_)hub|medallion|spun"),
    ("print", r"print|(^|_)ink|label|logo|(^|_)mark|silk|decal"),
    ("rubber", r"rubber|silicone|elastomer|(^|_)pads?(_|$)"),
    ("void", r"void|recess|cavity|aperture"),
    ("copper", r"copper"),
    ("gold", r"^au\b|brass|gold_?finger"),
    ("fin", r"(^|_)fins?(_|$)|heatsink"),
    ("pcb", r"pcb|laminate|(^|_)ic(_|$)|(^|_)mask|lga|ceramic"),
    ("blade", r"impeller|blade|rotor|(^|_)lcp|sterrox"),
    ("powder", r"powder|chassis"),
    ("bare", r"^ni\b|nickel|^tin\b|chrome|(^|_)steel|fastener|screw"),
    ("anodized", r"anodi|alu|case_primary|case_secondary|perf_mesh|titanium|satin|gun|alloy|metal"),
    ("plastic", r"plastic|pps|nylon|polymer|shell|shroud|frame|ivory|abs|black|carbon|graphite|slate"),
]

# grain / peel: (feature size mm, height um). rough: clamp range. floor: darkest linear albedo.
SURFACES = {
    #            bevel_mm  grain          peel        rough         floor   smudge
    "anodized": (0.30, (0.18, 5.0), None,            (0.36, 0.60), 0.022, 0.10),
    "powder":   (0.35, (0.45, 7.0), (2.6, 5.0),      (0.42, 0.75), 0.020, 0.07),
    "plastic":  (0.22, (0.34, 6.0), None,            (0.40, 0.70), 0.016, 0.10),
    "blade":    (0.15, (0.22, 1.6), (9.0, 6.0),      (0.33, 0.52), 0.016, 0.09),
    "bare":     (0.10, (0.30, 1.0), None,            (0.18, 0.42), 0.0, 0.12),
    "copper":   (0.10, (0.30, 0.8), None,            (0.18, 0.36), 0.0, 0.14),
    "gold":     (0.0,  None,        None,            (0.20, 0.36), 0.0, 0.08),
    "fin":      (0.0,  None,        None,            (0.26, 0.46), 0.018, 0.10),
    "hub":      (0.12, None,        None,            (0.20, 0.34), 0.03, 0.05),
    "pcb":      (0.0,  (0.25, 2.0), None,            (0.42, 0.72), 0.012, 0.06),
    "rubber":   (0.25, (0.30, 5.0), None,            (0.65, 0.90), 0.012, 0.05),
    "print":    (0.0,  None,        None,            (0.34, 0.60), 0.0, 0.03),
    "cable":    (0.0,  None,        None,            (0.50, 0.70), 0.012, 0.0),
    "void":     (0.0,  None,        None,            (0.70, 1.00), 0.0, 0.0),
}


def base_colour(mat) -> tuple:
    """Constant base colour, or the multiplier next to its texture."""
    socket = principled(mat).inputs["Base Color"]
    if not socket.links:
        return tuple(socket.default_value)
    node = socket.links[0].from_node
    if node.type in {"MIX", "MIX_RGB"}:
        for s in node.inputs:
            if s.type == "RGBA" and not s.links:
                return tuple(s.default_value)
    return (1.0, 1.0, 1.0, 1.0)


def classify(mat, objects: list) -> str:
    shader = principled(mat)
    colour, metallic = base_colour(mat), shader.inputs["Metallic"].default_value
    text = re.sub(r"([a-z])([A-Z])", r"\1_\2", mat.name).lower().replace(" ", "_").replace("-", "_")
    text = re.sub(r"\.\d+$", "", text)
    found = next((kind for kind, rx in CLASSES if re.search(rx, text)), "")
    if found == "led" and shader.inputs["Emission Strength"].default_value == 0:
        found = "plastic"
    # The spec's names are sometimes used for other surfaces: trust the authored PBR values there.
    if found == "anodized" and metallic < 0.3:
        found = "powder"
    if found == "powder" and metallic > 0.6 and luminance(colour) > 0.3:
        found = "bare"
    if found in {"plastic", "anodized"} and objects and all(re.search(r"impeller|blade|rotor", o, re.I) for o in objects):
        found = "blade"
    if not found:
        found = "anodized" if metallic > 0.5 else "plastic"
    return found


def scaled_clamp(g: Graph, source, low: float, high: float, wobble):
    value = g.math("ADD", source, wobble) if wobble is not None else source
    return g.math("MINIMUM", g.math("MAXIMUM", value, low), high)


def upgrade_material(mat, kind: str, args) -> None:
    shader = principled(mat)
    g = Graph(mat)
    if kind == "glass":
        set_input(shader, "Transmission Weight", 1.0)
        set_input(shader, "Roughness", 0.02)
        set_input(shader, "Alpha", 1.0)
        tint = base_colour(mat)
        set_input(shader, "Base Color", tuple(0.35 + 0.65 * c for c in tint[:3]) + (1.0,))
        return
    if kind == "led":
        emission = shader.inputs["Emission Strength"]
        emission.default_value *= args.led
        if args.led == 0:  # an unpowered diffuser is milky plastic, not a white emitter
            set_input(shader, "Emission Strength", 0.0)
            set_input(shader, "Base Color", (0.60, 0.60, 0.61, 1))
        set_input(shader, "Roughness", 0.38)
        return

    bevel_mm, grain, peel, (low, high), floor, smudge = SURFACES[kind]
    colour = base_colour(mat)
    metallic = shader.inputs["Metallic"]
    dark = luminance(colour) < 0.09
    if kind == "anodized" and not metallic.links:
        # Dyed black oxide reflects like a dielectric over metal; light dyes keep the metal's tinted reflection.
        metallic.default_value = 0.35 if dark else 0.82
        shader.inputs["IOR"].default_value = 1.62
        if not dark:  # blasted before dyeing: broad highlights that keep the dye's colour
            low = max(low, 0.47)
    elif kind in {"plastic", "blade", "powder", "rubber", "pcb", "print", "cable"} and not metallic.links:
        metallic.default_value = min(metallic.default_value, 0.05)
        shader.inputs["IOR"].default_value = 1.53
    elif kind in {"bare", "copper", "gold"} and not metallic.links:
        metallic.default_value = 1.0

    position = g.node("NewGeometry").outputs["Position"]

    # Roughness: keep the authored value, clamp it to the material, add broad handling marks.
    rough = shader.inputs["Roughness"]
    source = rough.links[0].from_socket if rough.links else rough.default_value
    wobble = None
    if smudge and args.wear:
        broad = g.noise(position, 38, detail=3, rough=0.62)
        wobble = g.math("MULTIPLY", g.math("SUBTRACT", broad, 0.5), 2.4 * smudge * args.wear)
    g.plug(rough, scaled_clamp(g, source, low, high, wobble))

    # Albedo: lift crushed blacks to what real dark materials reflect, then let grime settle in seams.
    base = shader.inputs["Base Color"]
    albedo = base.links[0].from_socket if base.links else tuple(base.default_value)
    if kind == "hub" and base.links:
        albedo = (0.56, 0.56, 0.57, 1)  # the authored texture is a painted highlight
    if floor:
        albedo = g.mix_rgb("LIGHTEN", 1.0, albedo, (floor, floor, floor * 1.08, 1))
    path = g.node("LightPath")
    direct_path = g.math("SUBTRACT",1.,g.math("ADD",path.outputs["Diffuse Depth"],path.outputs["Glossy Depth"]),clamp=True) if args.preset!="ultra" else 1.
    if args.crevice and kind in {"anodized", "powder", "plastic", "bare"} and "solid" not in mat.name:
        ao = g.node("AmbientOcclusion", {"Distance": g.math("MULTIPLY",direct_path,2.2 * MM)}, samples=4 if args.preset=="ultra" else 2, only_local=True).outputs["AO"]
        dirt = g.math("MULTIPLY", g.math("SUBTRACT", 1.0, ao, clamp=True), args.crevice)
        albedo = g.mix_rgb("MULTIPLY", dirt, albedo, (0.10, 0.10, 0.11, 1))
    g.plug(base, albedo)

    # Normal: authored map -> rounded edges -> surface relief.
    socket = shader.inputs["Normal"]
    normal = socket.links[0].from_socket if socket.links else None
    if bevel_mm and "solid" not in mat.name:
        node = g.node("Bevel", {"Radius": g.math("MULTIPLY",direct_path,bevel_mm * MM)}, samples=6 if args.preset=="ultra" else 3)
        if normal:
            g.plug(node.inputs["Normal"], normal)
        normal = node.outputs[0]
    for relief, detail in ((peel, 1.0), (grain, 1.0)):
        if relief:
            size, height = relief
            node = g.node("Bump", {"Strength": 1.0, "Distance": height * 1e-6,
                                   "Height": g.noise(position, size, detail=detail)})
            if normal:
                g.plug(node.inputs["Normal"], normal)
            normal = node.outputs[0]
    if kind == "cable":
        braid = g.node("TexWave", {"Vector": position, "Scale": 420.0, "Distortion": 1.2}, bands_direction="DIAGONAL")
        normal = g.node("Bump", {"Strength": 0.6, "Distance": 0.12 * MM, "Height": braid.outputs[1]}).outputs[0]
    if normal:
        g.plug(socket, normal)
    if kind == "hub":
        spun_metal(g, shader)


def spun_metal(g: Graph, shader) -> None:
    """Turned face: circular grooves around the hub centre stored by `mark_hubs` stretch highlights into a bow tie."""
    centre = g.node("Attribute", attribute_name="sff_spin_centre").outputs["Vector"]
    axis = g.node("Attribute", attribute_name="sff_spin_axis").outputs["Vector"]
    place = g.node("TexCoord").outputs["Object"]
    arm = g.vmath("SUBTRACT", place, centre)
    tangent = g.node("VectorTransform", {"Vector": g.vmath("CROSS_PRODUCT", axis, arm)}, vector_type="VECTOR",
                     convert_from="OBJECT", convert_to="WORLD").outputs[0]
    radius = g.vmath("LENGTH", arm)
    groove = g.node("TexNoise", {"W": radius, "Scale": 1 / (0.16 * MM), "Detail": 2.0}, noise_dimensions="1D").outputs[0]
    rough = shader.inputs["Roughness"].links[0].from_socket
    g.plug(shader.inputs["Roughness"], g.math("ADD", rough, g.math("MULTIPLY", g.math("SUBTRACT", groove, 0.5), 0.12)))
    set_input(shader, "Metallic", 1.0)
    set_input(shader, "Anisotropic", 0.82)
    g.plug(shader.inputs["Tangent"], g.vmath("NORMALIZE", tangent))


def mark_hubs(hub_materials: set) -> int:
    """Store centre and axis of every turned disc on its vertices. Several discs may share one mesh."""
    total = 0
    for ob in meshes():
        slots = {i for i, m in enumerate(ob.data.materials) if m and m.name in hub_materials}
        if not slots:
            continue
        mesh = ob.data
        co = np.array([v.co for v in mesh.vertices])
        polygons = [p for p in mesh.polygons if p.material_index in slots]
        # Single linkage: wedges and rims of one disc chain together, neighbouring fans are far apart.
        reach = 20 * MM / max(ob.matrix_world.median_scale, 1e-9)
        clusters: list[tuple[np.ndarray, list]] = []
        for p in polygons:
            corners = co[list(p.vertices)]
            near = [c for c in clusters if np.linalg.norm(c[0] - corners.mean(0), axis=1).min() < reach]
            merged = (np.concatenate([corners.mean(0)[None], *(c[0] for c in near)]), [p, *(f for c in near for f in c[1])])
            clusters = [c for c in clusters if not any(c is n for n in near)] + [merged]
        centres, axes = np.zeros((len(co), 3), np.float32), np.zeros((len(co), 3), np.float32)
        for _, faces in clusters:
            ids = np.unique(np.concatenate([list(p.vertices) for p in faces]))
            moments = sum((np.outer(p.normal, p.normal) * p.area for p in faces), np.zeros((3, 3)))
            centres[ids] = (co[ids].min(0) + co[ids].max(0)) / 2
            axes[ids] = np.linalg.eigh(moments)[1][:, -1]
        for name, data in (("sff_spin_centre", centres), ("sff_spin_axis", axes)):
            mesh.attributes.new(name, "FLOAT_VECTOR", "POINT").data.foreach_set("vector", data.ravel())
        total += len(clusters)
    return total


def finish_zone(name: str) -> str | None:
    """Same zones as caseMaterials.ts `paintZoneOf`."""
    if name.startswith("SFF_Case_Fixed_"):
        return None
    if name.startswith("SFF_Case_Secondary"):
        return "secondary"
    if PERF_NAME.search(name):
        return "secondary"
    if name.startswith("SFF_Case_Primary") or "6061" in name:
        return "primary"
    return "rail" if "Satin graphite" in name else None


def repaint(mat, spec: str) -> None:
    value, *surface = spec.split(",")
    shader = principled(mat)
    socket = shader.inputs["Base Color"]
    colour = srgb(value)
    mat["rig_colour"] = colour
    node = socket.links[0].from_node if socket.links else None
    tinted = [s for s in node.inputs if s.type == "RGBA" and not s.links] if node and node.type in {"MIX", "MIX_RGB"} else []
    if tinted:
        tinted[0].default_value = colour
    else:
        set_input(shader, "Base Color", colour)
    set_input(shader, "Emission Strength", 0.0)
    for key, number in zip(("Metallic", "Roughness"), surface):
        set_input(shader, key, float(number))


def apply_paint(build: dict) -> None:
    bases = {Path(b).stem for b in build["base"]}
    finish = build["finish"]
    if finish:
        # As in the Studio, one colour paints a single-tone shell unless the other zones are given.
        zones = {"primary": finish.get("primary"), "secondary": finish.get("secondary"),
                 "rail": finish.get("rail", finish.get("primary"))}
        done = set()
        for ob in meshes():
            for mat in ob.data.materials if ob.get("rig_model") in bases else ():
                zone = finish_zone(mat.name) if mat and mat.name not in done else None
                if zone and zones[zone]:
                    repaint(mat, zones[zone])
                    done.add(mat.name)
    for pattern, spec in build["paint"].items():
        rx, hits = re.compile(pattern, re.I), 0
        for mat in list(bpy.data.materials):
            if principled(mat) and rx.search(mat.name):
                repaint(mat, spec)
                hits += 1
        for ob in meshes():
            if not rx.search(ob.name):
                continue
            for i, mat in enumerate(ob.data.materials):  # a part-specific colour needs its own copy
                if mat and finish_zone(mat.name):
                    ob.data.materials[i] = mat.copy()
                    repaint(ob.data.materials[i], spec)
                    hits += 1
        log(f"painted {pattern!r}: {hits} materials")


def enhance_materials(args) -> dict:
    users: dict = {}
    for ob in meshes():
        for mat in ob.data.materials:
            if principled(mat):
                users.setdefault(mat, []).append(ob.name)
    kinds = {mat: classify(mat, names) for mat, names in users.items()}
    hubs = mark_hubs({m.name for m, kind in kinds.items() if kind == "hub"})
    for mat, kind in kinds.items():
        upgrade_material(mat, kind, args)
    summary: dict = {}
    for mat, kind in kinds.items():
        summary.setdefault(kind, []).append(mat.name)
    for kind, names in sorted(summary.items()):
        log(f"  {kind:9} {', '.join(sorted(names))[:150]}")
    log(f"upgraded {len(kinds)} materials, {hubs} turned discs")
    return summary


# ---------------------------------------------------------------------------------------------------------
# Studio
# ---------------------------------------------------------------------------------------------------------

def studio_object(name: str, data):
    ob = bpy.data.objects.new(name, data)
    ob["rig_studio"] = True
    bpy.context.scene.collection.objects.link(ob)
    return ob


def aim(ob, target: Vector) -> None:
    ob.rotation_euler = (target - ob.location).to_track_quat("-Z", "Y").to_euler()


def build_cyclorama(radius: float, camera_azimuth: float) -> None:
    """Seamless table: flat paper, a large-radius sweep behind the subject and a wall, turned to the camera."""
    curve, back = 3.2 * radius, 6.0 * radius
    profile = [(-14 * radius, 0.0), (0.0, 0.0), (back, 0.0)]
    profile += [(back + curve * math.sin(t), curve * (1 - math.cos(t))) for t in np.linspace(0, math.pi / 2, 33)[1:]]
    profile.append((back + curve, 16 * radius))
    half = 16 * radius
    vertices = [(x, y, z) for y, z in profile for x in (-half, half)]
    faces = [(2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2) for i in range(len(profile) - 1)]
    mesh = bpy.data.meshes.new("Cyclorama")
    mesh.from_pydata(vertices, [], faces)
    mesh.polygons.foreach_set("use_smooth", np.ones(len(faces), bool))
    ob = studio_object("Cyclorama", mesh)
    ob.rotation_euler.z = math.radians(camera_azimuth)
    mat = bpy.data.materials.new("Studio paper")
    mat.use_nodes = True
    g, shader = Graph(mat), principled(mat)
    position = g.node("NewGeometry").outputs["Position"]
    set_input(shader, "Base Color", (0.80, 0.80, 0.80, 1))
    set_input(shader, "Specular IOR Level", 0.35)
    cloud = g.math("SUBTRACT", g.noise(position, 90, detail=3), 0.5)
    g.plug(shader.inputs["Roughness"], g.math("ADD", 0.58, g.math("MULTIPLY", cloud, 0.10)))
    fibre = g.node("Bump", {"Strength": 1.0, "Distance": 12e-6, "Height": g.noise(position, 0.5, detail=2)})
    g.plug(shader.inputs["Normal"], fibre.outputs[0])
    mesh.materials.append(mat)


# name: (azimuth from the camera, elevation, distance, width, height, irradiance, colour) in subject radii.
# Irradiance is relative: it stays the same for a memory module and a full tower.
LIGHTS = {
    "overhead": [  # case lying on a table: broad light from behind-left, shadow falls to the lower right
        ("Key softbox", -118, 46, 5.4, 3.2, 2.8, 1.00, (1.0, 1.0, 1.0)),
        ("Overhead bank", 10, 80, 5.0, 4.0, 2.6, 0.34, (0.98, 0.99, 1.0)),
        ("Cool fill", -40, 30, 6.4, 4.0, 2.4, 0.16, (0.90, 0.96, 1.0)),
        ("Edge strip", 112, 26, 4.8, 0.5, 3.4, 0.10, (1.0, 0.99, 0.97)),
    ],
    "hero": [  # case standing up: key from camera left, strip behind it for the far edges
        ("Key softbox", -66, 40, 5.0, 2.8, 2.8, 1.00, (1.0, 1.0, 1.0)),
        ("Overhead bank", 172, 78, 4.8, 4.6, 3.0, 0.58, (0.98, 0.99, 1.0)),
        ("Cool fill", 40, 18, 7.0, 3.6, 3.0, 0.07, (0.90, 0.96, 1.0)),
        ("Edge strip", 138, 34, 4.4, 0.6, 3.6, 0.45, (1.0, 0.99, 0.97)),
        ("Backdrop wash", 180, 70, 5.0, 9.0, 2.0, 0.45, (0.97, 0.99, 1.0)),
    ],
}


# Black flags (azimuth, elevation, distance, width, height). The overhead one sits in the mirror direction of a
# camera that looks down on flat dark surfaces: without it they reflect the ceiling and turn grey.
FLAGS = {
    "overhead": [(180, 62, 3.4, 3.4, 2.6), (72, 18, 3.4, 2.4, 1.8)],
    "hero": [(74, 16, 3.0, 2.6, 2.4)],
}
AMBIENT = {"overhead": 0.30, "hero": 0.26}


def build_lights(style: str, centre: Vector, radius: float, camera_azimuth: float) -> None:
    def spot(azimuth, elevation, distance) -> Vector:
        angle, rise = math.radians(camera_azimuth + azimuth), math.radians(elevation)
        flat = Vector((math.sin(angle), -math.cos(angle), 0)) * math.cos(rise)
        return centre + (flat + Vector((0, 0, math.sin(rise)))) * distance * radius

    for name, azimuth, elevation, distance, width, height, irradiance, colour in LIGHTS[style]:
        light = bpy.data.lights.new(name, "AREA")
        light.shape = "RECTANGLE"
        light.size, light.size_y = width * radius, height * radius
        # A Lambertian panel gives E = P / (pi d^2) on axis, so power follows the distance.
        light.energy = irradiance * 10 * math.pi * (distance * radius) ** 2
        light.color = colour
        light.spread = math.radians(160)
        ob = studio_object(name, light)
        ob.location = spot(azimuth, elevation, distance)
        aim(ob, centre)
        ob.visible_camera = False
        # The strip only models the subject's edges and the wash only lights the paper. On set, grids and flags do
        # this; here light linking does, without a visible pool of light on the sweep.
        if name in {"Edge strip", "Backdrop wash"}:
            paper = bpy.data.objects["Cyclorama"]
            receivers = bpy.data.collections.new(name + " receivers")
            for target in [paper] if name == "Backdrop wash" else meshes():
                receivers.objects.link(target)
            ob.light_linking.receiver_collection = receivers
        if name == "Backdrop wash":
            aim(ob, spot(180, 14, 9.0))

    # Negative fill: black flags on the shadow side keep crevices and dark plastics from washing out.
    black = bpy.data.materials.new("Black flag")
    black.use_nodes = True
    set_input(principled(black), "Base Color", (0.004, 0.004, 0.004, 1))
    set_input(principled(black), "Roughness", 1.0)
    for i, (azimuth, elevation, distance, width, height) in enumerate(FLAGS[style]):
        mesh = bpy.data.meshes.new(f"Flag {i}")
        w, h = width * radius / 2, height * radius / 2
        mesh.from_pydata([(-w, -h, 0), (w, -h, 0), (w, h, 0), (-w, h, 0)], [], [(0, 1, 2, 3)])
        mesh.materials.append(black)
        ob = studio_object(mesh.name, mesh)
        ob.location = spot(azimuth, elevation, distance)
        aim(ob, centre)
        ob.visible_camera = ob.visible_shadow = False

    world = bpy.data.worlds.new("Studio room")
    world.use_nodes = True
    background = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    background.inputs["Color"].default_value = (0.93, 0.97, 1.0, 1)
    background.inputs["Strength"].default_value = AMBIENT[style]
    bpy.context.scene.world = world


def clear_studio() -> None:
    remove_objects([o for o in bpy.context.scene.objects if o.get("rig_studio")])
    for group in [c for c in bpy.data.collections if c.name.endswith("receivers")]:
        bpy.data.collections.remove(group)


# ---------------------------------------------------------------------------------------------------------
# Camera
# ---------------------------------------------------------------------------------------------------------

def make_camera(view: dict, args, size: tuple):
    """Place the camera so the subject fills `fill` of the frame at the requested focal length."""
    data = bpy.data.cameras.new("Studio camera")
    data.sensor_width, data.sensor_fit = 36.0, "HORIZONTAL"
    data.lens = view["lens"]
    data.clip_start, data.clip_end = 0.002, 200
    camera = studio_object("Studio camera", data)
    bpy.context.scene.camera = camera

    if args.camera:
        shot = json.loads(args.camera.read_text())
        root = bpy.data.objects["SFF rig root"]
        eye, target = (root.matrix_world @ gltf_vec(shot[k]) for k in ("position", "target"))
        camera.location = eye
        aim(camera, target)
        data.lens = 18 / (math.tan(math.radians(shot["fovDeg"]) / 2) * size[0] / size[1])
    else:
        angle, rise, roll = (math.radians(view[k]) for k in ("azimuth", "elevation", "roll"))
        forward = -Vector((math.sin(angle) * math.cos(rise), -math.cos(angle) * math.cos(rise), math.sin(rise)))
        level = forward.cross(Vector((0, 0, 1))).normalized()
        up = level.cross(forward)
        right = level * math.cos(roll) + up * math.sin(roll)
        up = up * math.cos(roll) - level * math.sin(roll)
        axes = np.array([right, up, -forward])
        objects = None
        if view.get("target"):
            objects = pick_target(view["target"], forward)
        pts = world_points(objects)
        half = np.array((18.0, 18.0 * size[1] / size[0])) / data.lens
        look = (pts.min(0) + pts.max(0)) / 2
        distance = float(np.linalg.norm(np.ptp(pts, axis=0))) * data.lens / 36 + 0.05
        reach = view["fill"] / view.get("crop", 1.0)
        for _ in range(40):  # centre the projection, then set the distance; converges in a few rounds
            local = (pts - look) @ axes.T
            depth = np.maximum(distance - local[:, 2], 0.01)
            screen = local[:, :2] / depth[:, None] / half
            low, high = screen.min(0), screen.max(0)
            look = look + ((low + high) / 2 * half * distance) @ axes[:2]
            distance *= 1 + 0.7 * (max((high - low) / 2) / reach - 1)
        camera.matrix_world = Matrix.Translation(Vector(look + axes[2] * distance)) @ Matrix(axes.T.tolist()).to_4x4()
    bpy.context.view_layer.update()

    if view["fstop"]:
        origin = camera.matrix_world.translation
        direction = camera.matrix_world.to_quaternion() @ Vector((0, 0, -1))
        hit, point, *_ = bpy.context.scene.ray_cast(bpy.context.evaluated_depsgraph_get(), origin, direction)
        data.dof.use_dof = True
        data.dof.focus_distance = (point - origin).length if hit else 1.0
        data.dof.aperture_fstop = view["fstop"]
        data.dof.aperture_blades = 9
    return camera


def pick_target(pattern: str, forward: Vector):
    """Matching objects that are nearest to the camera: one fan rather than all of them."""
    found = [o for o in meshes() if re.search(pattern, o.name + " " + (o.parent.name if o.parent else ""), re.I)]
    if not found:
        return None
    middle = {o: Vector(world_points([o]).mean(0)) for o in found}
    everything = Vector(world_points().mean(0))
    best = min(found, key=lambda o: (middle[o] - everything).dot(forward) * 3 + (middle[o] - everything).length)
    return [o for o in found if (middle[o] - middle[best]).length < 0.03]


# ---------------------------------------------------------------------------------------------------------
# Render and photographic finish
# ---------------------------------------------------------------------------------------------------------

def configure_cycles(args) -> None:
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    cycles = scene.cycles
    samples, threshold, minimum = PRESETS[args.preset]
    prefs = bpy.context.preferences.addons["cycles"].preferences
    profile = json.loads(os.environ.get("XPLAT_PROFILE","null")) or hw.detect(args.device)
    backend = profile["backend"].upper()
    cycles.device = "CPU"
    if backend != "CPU":
        prefs.compute_device_type = backend
        entries = _cycles.available_devices(backend)
        info = hw.usable_devices(entries, backend)
        prefs.update_device_entries(entries)
        candidates = [d for d in prefs.devices if d.type==backend and d.id in info]
        def matches(d):
            test = hw.solve(hw.platform.system(),[(d.name,0)],16,1,backend.lower())
            return test["backend"]!="cpu" and test["shared"]==profile["shared"]
        valid = [d for d in candidates if matches(d)]
        if not valid:
            raise RuntimeError("XPLAT unavailable device")
        chosen = max(valid,key=lambda d: d.name.lower() in profile["name"].lower() or profile["name"].lower() in d.name.lower())
        for d in prefs.devices:
            d.use = d.id == chosen.id and d.type==backend
        capabilities = info[chosen.id]
        profile["rt"] &= len(capabilities) > 4 and bool(capabilities[4])
        if backend=="METAL":
            prefs.metalrt = "AUTO"
        elif backend=="HIP":
            prefs.use_hiprt = profile["rt"]
        elif backend=="ONEAPI":
            prefs.use_oneapirt = profile["rt"] and _cycles.with_embree_gpu
        cycles.device = "GPU"
        cycles.tile_size = profile["tile"]
        log(f"Cycles on {backend}: {chosen.name}")
    else:
        args.threads = args.threads or profile["threads"]
    cycles.use_guiding = hw.guiding_enabled(backend, _cycles.with_path_guiding, args.guiding, args.samples or samples)
    if args.guiding=="on" and not cycles.use_guiding:
        raise RuntimeError("Guiding requires CPU and OpenPGL")
    log(f"Profile {profile} guiding={cycles.use_guiding} glass gate=diffuse+glossy")
    cycles.samples = args.samples or samples
    cycles.use_adaptive_sampling = True
    cycles.adaptive_threshold = args.threshold or threshold
    cycles.adaptive_min_samples = min(args.min_samples or minimum, cycles.samples)
    cycles.use_denoising = True
    cycles.denoiser = "OPENIMAGEDENOISE"
    cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    cycles.denoising_prefilter = "ACCURATE"
    cycles.denoising_quality = "HIGH"
    cycles.denoising_use_gpu = cycles.device == "GPU" and len(capabilities) > 5 and bool(capabilities[5]) and not os.getenv("XPLAT_RETRY")
    cycles.max_bounces, cycles.diffuse_bounces, cycles.glossy_bounces = 10, 5, 5
    cycles.transmission_bounces, cycles.transparent_max_bounces = 8, 24
    cycles.sample_clamp_direct, cycles.sample_clamp_indirect = 0.0, 8.0
    cycles.blur_glossy = 0.6
    cycles.caustics_reflective = cycles.caustics_refractive = False
    cycles.use_light_tree = True
    cycles.pixel_filter_type, cycles.filter_width = "BLACKMAN_HARRIS", 1.5
    scene.render.use_persistent_data = bool(args.azimuths or "," in args.view)
    if hasattr(cycles,"auto_scrambling_distance") and args.preset!="ultra":
        cycles.auto_scrambling_distance = True
    if args.threads:
        scene.render.threads_mode, scene.render.threads = "FIXED", args.threads


def resample(channel: np.ndarray, scale: float) -> np.ndarray:
    """Bilinear zoom around the centre."""
    h, w = channel.shape
    y = np.clip((np.arange(h) - (h - 1) / 2) * scale + (h - 1) / 2, 0, h - 1.001)
    x = np.clip((np.arange(w) - (w - 1) / 2) * scale + (w - 1) / 2, 0, w - 1.001)
    yi, xi = y.astype(int), x.astype(int)
    fy, fx = (y - yi)[:, None], (x - xi)[None]
    top = channel[yi][:, xi] * (1 - fx) + channel[yi][:, xi + 1] * fx
    bottom = channel[yi + 1][:, xi] * (1 - fx) + channel[yi + 1][:, xi + 1] * fx
    return top * (1 - fy) + bottom * fy


def blur(image: np.ndarray, sigma: float) -> np.ndarray:
    """Separable Gaussian with clamped borders."""
    reach = max(1, int(3 * sigma))
    kernel = np.exp(-0.5 * (np.arange(-reach, reach + 1) / sigma) ** 2)
    kernel /= kernel.sum()
    for axis in (0, 1):
        padded = np.pad(image, [(reach, reach) if a == axis else (0, 0) for a in range(3)], mode="edge")
        image = np.zeros_like(image)
        for i,k in enumerate(kernel.astype(image.dtype)):
            region = [slice(None)]*3
            region[axis] = slice(i,i+image.shape[axis])
            image += padded[tuple(region)] * k
    return image


def glow(image: np.ndarray, sigma: float) -> np.ndarray:
    """Wide blur on a reduced copy."""
    step = max(1, int(sigma / 3))
    h, w = (d // step * step for d in image.shape[:2])
    small = image[:h, :w].reshape(h // step, step, w // step, step, 3).mean((1, 3))
    small = blur(small, sigma / step)
    y = np.clip((np.arange(image.shape[0]) + 0.5) / step - 0.5, 0, small.shape[0] - 1.001)
    x = np.clip((np.arange(image.shape[1]) + 0.5) / step - 0.5, 0, small.shape[1] - 1.001)
    yi, xi = y.astype(int), x.astype(int)
    fy, fx = (y - yi)[:, None, None], (x - xi)[None, :, None]
    fy,fx = fy.astype(np.float32),fx.astype(np.float32)
    top = small[yi][:, xi] * (1 - fx) + small[yi][:, xi + 1] * fx
    return top * (1 - fy) + (small[yi + 1][:, xi] * (1 - fx) + small[yi + 1][:, xi + 1] * fx) * fy


def develop(exr: Path, out: Path, args) -> dict:
    """Scene-linear EXR -> lens -> metered exposure -> sensor -> AgX PNG."""
    source = bpy.data.images.load(str(exr), check_existing=False)
    w, h = source.size
    pixels = np.empty(w * h * 4, np.float32)
    source.pixels.foreach_get(pixels)
    image = np.nan_to_num(pixels.reshape(h, w, 4)[:, :, :3], copy=False, posinf=64.0).clip(0, 64)

    # Meter for the white paper, as one would with a handheld meter: it is the brightest broad area.
    light = image @ np.array((0.2126, 0.7152, 0.0722),np.float32)
    paper = float(np.percentile(light, 88))
    gain = args.paper / max(paper, 1e-6)
    gains, saturation, lift = TINTS[args.tint]
    balance, saturation = np.array(gains), saturation if args.saturation is None else args.saturation
    image *= gain * 2 ** (args.exposure + lift) * balance / luminance(balance)
    del light
    grey = (image @ np.array((0.2126, 0.7152, 0.0722),np.float32))[:, :, None]
    image = (grey + (image - grey) * saturation).clip(0, None)

    if not args.no_finish:
        # Lens: under half a pixel of lateral fringing at the corners, slight softness, halation, natural falloff.
        fringe = 0.45 / (math.hypot(w, h) / 2)
        image[:, :, 0] = resample(image[:, :, 0], 1 - fringe)
        image[:, :, 2] = resample(image[:, :, 2], 1 + fringe)
        image = 0.72 * image + 0.28 * blur(image, 0.8 * w / 1700)
        image = 0.970 * image + 0.020 * glow(image, 0.008 * w) + 0.010 * glow(image, 0.035 * w)
        y, x = np.ogrid[0:h, 0:w]
        off = ((x - w / 2) ** 2 + (y - h / 2) ** 2) / (w * w / 4 + h * h / 4)
        image *= (1 - 0.13 * off)[:, :, None]
        # Sensor: shot noise grows with the root of the signal, read noise keeps shadows from going digital-clean.
        rng = np.random.default_rng(1)
        grain = rng.normal(0, 1, (h, w, 1)) * 0.75 + rng.normal(0, 1, (h, w, 3)) * 0.35
        grain = grain.astype(np.float32)
        grain = 0.55 * grain + 0.45 * blur(grain, 0.7) * 2.0
        image += grain * np.sqrt(image * 6e-5 + 6e-7)

    scene = bpy.context.scene
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = args.look
    except TypeError:
        log(f"unknown look {args.look!r}; using AgX base")
        scene.view_settings.look = "None"
    scene.view_settings.exposure, scene.view_settings.gamma = 0.0, 1.0
    result = bpy.data.images.new("Developed", w, h, float_buffer=True, is_data=False)
    result.colorspace_settings.name = source.colorspace_settings.name
    rgba = pixels.reshape(h,w,4)
    np.maximum(image,0,out=rgba[:,:,:3])
    rgba[:,:,3] = 1
    result.pixels.foreach_set(pixels)
    settings = scene.render.image_settings
    settings.file_format, settings.color_mode, settings.color_depth = "PNG", "RGB", "8"
    result.save_render(str(out), scene=scene)
    bpy.data.images.remove(result)
    bpy.data.images.remove(source)
    log(f"developed {out.name}: paper metered at {paper:.3f}, gain {gain:.3f}")
    return dict(paper=paper, gain=gain)


@contextmanager
def captured_output():
    """Collect what native code prints. Cycles reports a lost GPU command buffer only there: the render operator
    still succeeds and saves a noisy or half-finished picture."""
    lines: list = []
    sys.stdout.flush()
    saved = os.dup(1), os.dup(2)
    with tempfile.TemporaryFile() as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
        try:
            yield lines
        finally:
            sys.stdout.flush()
            for fd, copy in zip((1, 2), saved):
                os.dup2(copy, fd)
                os.close(copy)
            sink.seek(0)
            lines += sink.read().decode(errors="replace").splitlines()


def render_checked():
    with captured_output() as lines:
        result = bpy.ops.render.render(write_still=True)
    for line in lines:
        if hw.FAILURE.search(line):
            raise RuntimeError(line)
    if "FINISHED" not in result:
        raise RuntimeError("render cancelled")


def render(out: Path, size: tuple) -> Path:
    scene = bpy.context.scene
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    settings = scene.render.image_settings
    settings.file_format, settings.color_mode, settings.color_depth = "OPEN_EXR", "RGB", "16"
    exr = out.with_suffix(".exr")
    scene.render.filepath = str(exr)
    start = time.time()
    render_checked()
    log(f"rendered {size[0]}x{size[1]} in {time.time() - start:.1f}s")
    return exr


# ---------------------------------------------------------------------------------------------------------

def auto_pose(view_pose: str, category: str) -> str:
    """Views are written for cases. A lone graphics card lies fans-up and small parts stay upright."""
    if view_pose == "upright" or category == "case":
        return view_pose
    return "fans-up" if category == "gpu" else "upright"


def main() -> None:
    args = parse_args()
    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.regrade:
        develop(args.regrade.resolve(), out, args)
        return

    bpy.ops.wm.read_factory_settings(use_empty=True)
    configure_cycles(args)
    build = load_manifest(args)
    category = assemble(build)
    if build["cables"] == "auto":
        route_cables(build)
        build["cables"] = []
    names = args.view.split(",")
    angles = [None] * len(names)
    if args.azimuths:
        if len(names)!=1:
            raise SystemExit("--azimuths requires a single view")
        angles = list(map(float,args.azimuths.split(",")))
        names *= len(angles)
    # Panels are removed once, so views that need them closed cannot share a run with open ones.
    roles = build["open"] if build["open"] is not None else VIEWS[names[0]]["open"]
    strip(build, roles)

    root = bpy.data.objects.new("SFF rig root", None)
    bpy.context.scene.collection.objects.link(root)
    for ob in [o for o in bpy.context.scene.objects if o.parent is None and o is not root]:
        ob.parent = root
    add_cables(build["cables"], root)
    bpy.context.view_layer.update()
    apply_paint(build)
    global CACHE, LOD, CULL
    CACHE = args.cache_dir
    edge = QUALITY[args.quality][2]
    width = int(args.size.lower().split("x")[0]) if args.size else edge
    LOD = 0 if args.full_geometry or args.preset=="ultra" or args.camera or "close-up" in names else round(width/300,2)
    CULL = LOD and not args.camera and all((args.pose or auto_pose(VIEWS[n]["pose"],category))=="flat" for n in names)
    if CULL:
        apply_pose(root,"flat")
    perf = time.time()
    if not args.no_perf3d:
        rebuild_perforations()
    log(f"perf3d {time.time()-perf:.3f}s")
    summary = {} if args.no_enhance else enhance_materials(args)

    edge = QUALITY[args.quality][2]
    size = tuple(int(v) for v in args.size.lower().split("x")) if args.size else (edge, round(edge * 9 / 32) * 2)
    c = bpy.context.scene.cycles
    mats = {m for o in meshes() for m in o.data.materials if m and m.node_tree}
    glass = any(n.type in {"BSDF_GLASS","BSDF_REFRACTION","GROUP"} or
                (n.type=="BSDF_PRINCIPLED" and (n.inputs["Transmission Weight"].is_linked or
                 n.inputs["Transmission Weight"].default_value>0)) for m in mats for n in m.node_tree.nodes)
    if not glass and args.preset!="ultra":
        c.max_bounces,c.diffuse_bounces,c.glossy_bounces = 6,3,3
        c.transmission_bounces = 0
        if not any(n.type=="OUTPUT_MATERIAL" and n.inputs["Volume"].is_linked for m in mats for n in m.node_tree.nodes):
            c.volume_bounces = 0
        c.transparent_max_bounces = 12 if any(alpha_source(m) for m in mats) or args.no_perf3d else 4
    log(f"glass={glass} spp={c.samples} threshold={c.adaptive_threshold} min={c.adaptive_min_samples}")
    report = []
    for index,(name,angle) in enumerate(zip(names,angles)):
        view = {**VIEWS[name], **{k: v for k in ("lens", "fstop", "azimuth", "elevation", "roll", "fill", "target")
                                  if (v := getattr(args, k)) is not None}}
        if angle is not None:
            view["azimuth"] = angle
        clear_studio()
        pose = args.pose if args.pose and args.pose != "auto" else auto_pose(view["pose"], category)
        apply_pose(root, pose)
        pts = world_points()
        low, high = pts.min(0), pts.max(0)
        radius = float(np.linalg.norm(high - low)) / 2
        camera = make_camera(view, args, size)
        back = camera.matrix_world.to_quaternion() @ Vector((0, 0, 1))
        azimuth = math.degrees(math.atan2(back.x, -back.y))
        build_cyclorama(radius, azimuth)
        build_lights(view["light"], Vector((low + high) / 2), radius, azimuth)
        shot = out if len(names) == 1 else out.with_stem(f"{out.stem}_{name}")
        if args.azimuths:
            shot = out.with_stem(f"{out.stem}_{index}")
        start = time.time()
        log(f"start {name}")
        with tempfile.TemporaryDirectory(dir=shot.parent) as tmp:
            exr = render(shot if args.save_exr else Path(tmp)/shot.name, size)
            dev = time.time()
            metered = develop(exr, shot, args)
            gc.collect()
            log(f"develop {time.time()-dev:.3f}s")
        if args.save_blend:
            bpy.ops.wm.save_as_mainfile(filepath=str(shot.with_suffix(".blend")), copy=True)
        report.append(dict(view=name, pose=pose, file=str(shot), size=size, seconds=round(time.time() - start, 1),
                           lens_mm=round(camera.data.lens, 1), camera_distance_m=round(
                               (camera.matrix_world.translation - Vector((low + high) / 2)).length, 3), **metered))
    triangles = sum(len(o.data.loop_triangles) or len(o.data.polygons) for o in meshes())
    print("RIG_REPORT " + json.dumps(dict(shots=report, faces=triangles, total_seconds=round(time.time() - T0, 1),
                                          materials={k: len(v) for k, v in summary.items()})), flush=True)


if __name__ == "__main__":
    if os.environ.get("XPLAT_PROFILE"):
        main()
    else:
        with hw.lock():
            main()

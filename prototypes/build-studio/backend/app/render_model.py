"""Blender entry point for rendering a shape design into GLB + hero & 4-view WebP previews."""
import json
import math
import os
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

# Blender runs this file as a script, so the backend directory is not on its path yet.
sys.path.append(str(Path(__file__).resolve().parents[1]))
from app.cycles_device import configure_cycles_device  # noqa: E402

job = Path(sys.argv[-1])
design = json.loads((job / "design.json").read_text())
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
materials: dict[tuple, bpy.types.Material] = {}
material_name_counts: dict[str, int] = {}
PERF_TILE_PX = (128, 256)
DEFAULT_PERF_PITCH_MM = 4.0
DEFAULT_PERF_OPEN_RATIO = 0.32
LOFT_SMOOTH_ANGLE = math.radians(40)
basis = Euler((math.pi / 2, 0, 0)).to_matrix()


def srgb_to_linear(channel: float) -> float:
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4


def hex_to_linear_rgb(hex_color: str, *, preserve_dark_hue: bool = False) -> tuple[float, float, float]:
    r, g, b = (v / 255.0 for v in bytes.fromhex(hex_color))
    if not preserve_dark_hue:
        # Hue-preserving AgX minimum brightness floor (~#14161a -> 20/255)
        floor = 20.0 / 255.0
        peak = max(r, g, b)
        if peak < floor:
            if peak <= 1e-6:
                r, g, b = floor, floor, floor
            else:
                scale = floor / peak
                r, g, b = min(1.0, r * scale), min(1.0, g * scale), min(1.0, b * scale)
    return (srgb_to_linear(r), srgb_to_linear(g), srgb_to_linear(b))


def material_defaults(name: str) -> dict[str, float]:
    if name.startswith("SFF_Alu_Anodized_"):
        return {"metallic": 0.90, "roughness": 0.28, "opacity": 1.0, "emissive": 0.0, "ior": 1.45, "coat": 0.0}
    if name in ("SFF_Case_Primary", "SFF_Case_Secondary") or name.startswith(("SFF_Case_Primary_", "SFF_Case_Secondary_")):
        return {"metallic": 0.82, "roughness": 0.30, "opacity": 1.0, "emissive": 0.0, "ior": 1.45, "coat": 0.0}
    if name.startswith("SFF_Heatsink_Fin_"):
        return {"metallic": 0.92, "roughness": 0.24, "opacity": 1.0, "emissive": 0.0, "ior": 1.45, "coat": 0.0}
    if name.startswith("SFF_Copper_Pipe"):
        return {"metallic": 0.95, "roughness": 0.25, "opacity": 1.0, "emissive": 0.0, "ior": 1.45, "coat": 0.0}
    if name.startswith(("SFF_Perf_Mesh", "SFF_Case_Fixed_Mesh")):
        return {"metallic": 0.72, "roughness": 0.42, "opacity": 1.0, "emissive": 0.0, "ior": 1.45, "coat": 0.0}
    if name.startswith("SFF_Steel_Powder_"):
        return {"metallic": 0.22, "roughness": 0.55, "opacity": 1.0, "emissive": 0.0, "ior": 1.45, "coat": 0.0}
    if name.startswith("SFF_PCB_Matte"):
        return {"metallic": 0.05, "roughness": 0.62, "opacity": 1.0, "emissive": 0.0, "ior": 1.45, "coat": 0.0}
    if name.startswith("SFF_Plastic_Matte_"):
        return {"metallic": 0.0, "roughness": 0.54, "opacity": 1.0, "emissive": 0.0, "ior": 1.45, "coat": 0.0}
    if name.startswith("SFF_Glass_Smoke"):
        return {"metallic": 0.0, "roughness": 0.05, "opacity": 0.22, "emissive": 0.0, "ior": 1.52, "coat": 1.0}
    if name.startswith(("SFF_LED_Fixed_", "SFF_LED_ARGB", "SFF_LED_RGB_")):
        return {"metallic": 0.0, "roughness": 0.20, "opacity": 1.0, "emissive": 2.5, "ior": 1.45, "coat": 0.0}
    if name.startswith("SFF_Case_Fixed_"):
        low = name.lower()
        if any(tok in low for tok in ("wood", "walnut", "oak", "rubber", "fabric")):
            return {"metallic": 0.0, "roughness": 0.65, "opacity": 1.0, "emissive": 0.0, "ior": 1.45, "coat": 0.0}
        if any(tok in low for tok in ("alu", "metal", "chrome", "nickel", "brass", "copper")):
            return {"metallic": 0.88, "roughness": 0.30, "opacity": 1.0, "emissive": 0.0, "ior": 1.45, "coat": 0.0}
        return {"metallic": 0.18, "roughness": 0.50, "opacity": 1.0, "emissive": 0.0, "ior": 1.45, "coat": 0.0}
    return {"metallic": 0.10, "roughness": 0.45, "opacity": 1.0, "emissive": 0.0, "ior": 1.45, "coat": 0.0}


def perf_params(shape: dict) -> tuple[str, float, float] | None:
    """(pattern, pitch in mm, open-area ratio) of a perforated shape."""
    pattern = shape.get("perf_pattern")
    if not pattern:
        return None
    pitch, ratio = shape.get("perf_pitch_mm"), shape.get("perf_open_ratio")
    return (pattern, DEFAULT_PERF_PITCH_MM if pitch is None else pitch,
            DEFAULT_PERF_OPEN_RATIO if ratio is None else ratio)


def perf_tile_pitches(pattern: str) -> tuple[float, float]:
    """Tile width and height in units of the pitch (hole centre to centre). A tile holds two staggered holes."""
    return (2.0, 3.0) if pattern == "slot" else (1.0, math.sqrt(3.0))


def perf_alpha_tile(pattern: str, open_ratio: float) -> np.ndarray:
    """Repeating metal mask, bottom row first: 1 = metal, 0 = hole, with one-texel soft edges."""
    width, height = perf_tile_pitches(pattern)
    cols, rows = PERF_TILE_PX
    x, y = np.meshgrid((np.arange(cols) + 0.5) / cols * width, (np.arange(rows) + 0.5) / rows * height)
    edge = np.full_like(x, np.inf)  # signed distance to the nearest hole outline, negative inside a hole
    for cx, cy in ((0.0, 0.0), (width / 2, height / 2)):
        dx = np.abs((x - cx + width / 2) % width - width / 2)
        dy = np.abs((y - cy + height / 2) % height - height / 2)
        if pattern == "hex":
            distance = np.maximum(dx, dx * 0.5 + dy * math.sqrt(0.75)) - math.sqrt(open_ratio) / 2
        elif pattern == "round":
            distance = np.hypot(dx, dy) - math.sqrt(open_ratio * math.sqrt(3.0) / (2.0 * math.pi))
        else:  # vertical slots, one pitch apart, with a cell three pitches long
            slot = (math.sqrt(4.0 + 3.0 * math.pi * open_ratio) - 2.0) / (math.pi / 2)
            distance = np.hypot(dx, np.maximum(dy - 1.0, 0.0)) - slot / 2
        edge = np.minimum(edge, distance)
    return np.clip(0.5 + edge / max(width / cols, height / rows), 0.0, 1.0)


def add_perforation(mat: bpy.types.Material, bsdf: bpy.types.Node, perf: tuple[str, float, float],
                    opacity: float) -> None:
    """Cut holes through the texture's alpha. Its color stays white, so baseColorFactor alone tints the sheet
    and Studio can recolor it."""
    pattern, pitch, ratio = perf
    cols, rows = PERF_TILE_PX
    pixels = np.ones((rows, cols, 4), dtype=np.float32)
    pixels[:, :, 3] = perf_alpha_tile(pattern, ratio) * opacity
    image = bpy.data.images.new(f"Perf_{pattern}_{pitch:g}mm_{ratio:g}", width=cols, height=rows, alpha=True)
    image.pixels.foreach_set(pixels.ravel())
    image.update()
    image.pack()

    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    alpha = texture.outputs["Alpha"]
    if opacity >= 0.999:
        # The glTF exporter reads a rounded alpha as alphaMode MASK.
        clip = nodes.new("ShaderNodeMath")
        clip.operation = "ROUND"
        links.new(alpha, clip.inputs[0])
        alpha = clip.outputs[0]
    links.new(alpha, bsdf.inputs["Alpha"])


def project_perf_uvs(mesh: bpy.types.Mesh, perf: tuple[str, float, float]) -> None:
    """Box-project UVs in the shape's own axes so one tile covers its real size; hole centres start at the origin.

    Each face uses the plane it faces most, so holes stay continuous over a curve but stretch where it slopes."""
    pattern, pitch, _ = perf
    tile = np.array(perf_tile_pitches(pattern)) * pitch * 0.001
    coords = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", coords)
    corner_verts = np.empty(len(mesh.loops), dtype=np.int32)
    mesh.loops.foreach_get("vertex_index", corner_verts)
    normals = np.empty(len(mesh.polygons) * 3, dtype=np.float32)
    mesh.polygons.foreach_get("normal", normals)
    corner_counts = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get("loop_total", corner_counts)

    facing = np.abs(normals.reshape(-1, 3)).round(4).argmax(axis=1)
    planes = np.array([(1, 2), (0, 2), (0, 1)])[np.repeat(facing, corner_counts)]
    points = coords.reshape(-1, 3)[corner_verts]
    uvs = np.take_along_axis(points, planes, axis=1) / tile
    while mesh.uv_layers:
        mesh.uv_layers.remove(mesh.uv_layers[0])
    mesh.uv_layers.new(name="UVMap").data.foreach_set("uv", uvs.astype(np.float32).ravel())


def get_material(shape: dict) -> bpy.types.Material:
    name = shape["material"]
    color = shape["color"].lower()
    defaults = material_defaults(name)
    metallic = shape["metallic"] if shape.get("metallic") is not None else defaults["metallic"]
    roughness = shape["roughness"] if shape.get("roughness") is not None else defaults["roughness"]
    opacity = shape["opacity"] if shape.get("opacity") is not None else defaults["opacity"]
    emissive = shape["emissive_strength"] if shape.get("emissive_strength") is not None else defaults["emissive"]
    perf = perf_params(shape)
    key = (name, color, round(metallic, 3), round(roughness, 3), opacity, round(emissive, 3), perf)
    if key in materials:
        return materials[key]

    variant_index = material_name_counts.get(name, 0) + 1
    material_name_counts[name] = variant_index
    mat_name = name if variant_index == 1 else f"{name}__{variant_index}"

    mat = bpy.data.materials.new(mat_name)
    if not mat.node_tree:
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    rgb = hex_to_linear_rgb(color, preserve_dark_hue=(emissive > 0))
    mat.diffuse_color = (*rgb, opacity)
    if bsdf is not None:
        if "Base Color" in bsdf.inputs:
            bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
        if "Metallic" in bsdf.inputs:
            bsdf.inputs["Metallic"].default_value = metallic
        if "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = roughness
        if "Alpha" in bsdf.inputs:
            bsdf.inputs["Alpha"].default_value = opacity
        if "IOR" in bsdf.inputs:
            bsdf.inputs["IOR"].default_value = defaults["ior"]
        if defaults["coat"] > 0 and "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = defaults["coat"]
        if emissive > 0:
            if "Emission Color" in bsdf.inputs:
                bsdf.inputs["Emission Color"].default_value = (*rgb, 1.0)
            if "Emission Strength" in bsdf.inputs:
                bsdf.inputs["Emission Strength"].default_value = emissive
        if perf:
            add_perforation(mat, bsdf, perf, opacity)
    if opacity < 0.999:
        if hasattr(mat, "blend_method"):
            mat.blend_method = "BLEND"
        if hasattr(mat, "surface_render_method"):
            mat.surface_render_method = "BLENDED"
    if hasattr(mat, "use_backface_culling"):
        mat.use_backface_culling = True
    materials[key] = mat
    return mat


def _build_loft_bmesh(shape: dict) -> bmesh.types.BMesh:
    bm = bmesh.new()
    rings = [
        [bm.verts.new((px * 0.001, -pz * 0.001, section["y_mm"] * 0.001)) for px, pz in section["profile"]]
        for section in shape["sections"]
    ]
    count = len(rings[0])
    sides = [
        bm.faces.new((low[i], low[(i + 1) % count], high[(i + 1) % count], high[i]))
        for low, high in zip(rings, rings[1:])
        for i in range(count)
    ]
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if shape.get("operation", "add") != "subtract":
        # Smooth curved walls, but keep the caps and real corners crisp.
        for face in sides:
            face.smooth = True
        for edge in bm.edges:
            edge.smooth = edge.calc_face_angle(0.0) < LOFT_SMOOTH_ANGLE
    return bm


def _build_bmesh_primitive(shape: dict) -> bmesh.types.BMesh:
    kind = shape["kind"]
    if kind == "loft":
        return _build_loft_bmesh(shape)
    width, height, depth = shape["size"]
    bm = bmesh.new()
    if kind == "extrude":
        if height <= 0:
            bm.free()
            raise ValueError("non-positive extrude height")
        half_h = height * 0.0005
        verts = [bm.verts.new((px * 0.001, -pz * 0.001, -half_h)) for px, pz in shape["profile"]]
        face = bm.faces.new(verts)
        res = bmesh.ops.extrude_face_region(bm, geom=[face])
        top_verts = [elem for elem in res["geom"] if isinstance(elem, bmesh.types.BMVert)]
        bmesh.ops.translate(bm, vec=Vector((0.0, 0.0, half_h * 2.0)), verts=top_verts)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        return bm

    if min(width, height, depth) <= 0:
        bm.free()
        raise ValueError("non-positive size")
    scale_mat = Matrix.Diagonal((width * 0.001, depth * 0.001, height * 0.001, 1.0))
    if kind == "box":
        bmesh.ops.create_cube(bm, size=1.0, matrix=scale_mat)
    elif kind == "cone":
        top_ratio = shape.get("top_ratio")
        r2 = 0.5 * (0.0 if top_ratio is None else float(top_ratio))
        bmesh.ops.create_cone(
            bm, cap_ends=True, cap_tris=False, segments=40, radius1=0.5, radius2=r2, depth=1.0, matrix=scale_mat
        )
    elif kind == "cylinder":
        bmesh.ops.create_cone(
            bm, cap_ends=True, cap_tris=False, segments=40, radius1=0.5, radius2=0.5, depth=1.0, matrix=scale_mat
        )
    else:
        bm.free()
        raise ValueError(f"unsupported bmesh primitive: {kind}")
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def create_mesh_object(shape: dict) -> bpy.types.Object:
    kind = shape["kind"]
    if kind == "torus":
        width, height, depth = shape["size"]
        if min(width, height, depth) <= 0:
            raise ValueError("non-positive size")
        tube = shape.get("tube_mm")
        section = tube / (width - tube) if tube and width > tube else 0.06
        bpy.ops.mesh.primitive_torus_add(major_segments=40, minor_segments=10, minor_radius=section)
        obj = bpy.context.object
        obj.dimensions = Vector((width, depth, height)) * 0.001
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    else:
        bm = _build_bmesh_primitive(shape)
        mesh = bpy.data.meshes.new(shape["name"])
        bm.to_mesh(mesh)
        bm.free()
        obj = bpy.data.objects.new(shape["name"], mesh)
        scene.collection.objects.link(obj)

    if shape.get("operation", "add") != "subtract":
        obj.data.materials.append(get_material(shape))
    if shape.get("bevel"):
        modifier = obj.modifiers.new("Edge", "BEVEL")
        modifier.width = shape["bevel"] * 0.001
        modifier.segments = 2
        modifier.limit_method = "ANGLE"
    if perf_params(shape):
        # UVs are projected onto the final mesh, so nothing may still change it at export.
        apply_all_modifiers(obj)
    return obj


def _instance_transforms(shape: dict) -> list[tuple[Vector, Euler]]:
    center = Vector(shape["center"])
    rotation = Euler(tuple(map(math.radians, shape["rotation"]))).to_matrix()
    pivot = Vector(shape["pivot"])
    step = Vector(shape["step"])
    out: list[tuple[Vector, Euler]] = []
    for index in range(shape["repeat"]):
        if index == 0:
            loc = basis @ center * 0.001
            rot = (basis @ rotation @ basis.transposed()).to_euler()
        else:
            angle = Euler(tuple(math.radians(v * index) for v in shape["angular_step"])).to_matrix()
            offset = angle @ (center - pivot)
            loc = basis @ (pivot + offset + step * index) * 0.001
            rot = (basis @ angle @ rotation @ basis.transposed()).to_euler()
        out.append((loc, rot))
    return out


def build_shape_instances(shape: dict, *, unique_mesh_data: bool = False) -> list[bpy.types.Object]:
    transforms = _instance_transforms(shape)
    if shape["kind"] == "marker":
        obj = bpy.data.objects.new(shape["name"], None)
        scene.collection.objects.link(obj)
        obj.location, obj.rotation_euler = transforms[0]
        for key, value in shape.get("extras", {}).items():
            obj[key] = value
        return [obj]

    obj = create_mesh_object(shape)
    obj.name = shape["name"]
    obj.location, obj.rotation_euler = transforms[0]
    instances = [obj]
    for loc, rot in transforms[1:]:
        clone = obj.copy()
        if unique_mesh_data and obj.data is not None:
            clone.data = obj.data.copy()
        clone.location = loc
        clone.rotation_euler = rot
        scene.collection.objects.link(clone)
        instances.append(clone)
    return instances


def build_merged_cutter(shape: dict) -> bpy.types.Object:
    """Merge all repeat instances of a subtract shape into a single world-space cutter mesh."""
    transforms = _instance_transforms(shape)
    if shape["kind"] == "torus" and len(transforms) == 1:
        obj = create_mesh_object(shape)
        obj.name = f"_cut_{shape['name']}"
        obj.location, obj.rotation_euler = transforms[0]
        apply_all_modifiers(obj)
        return obj

    merged = bmesh.new()
    if shape["kind"] == "torus":
        proto = create_mesh_object(shape)
        apply_all_modifiers(proto)
        proto_bm = bmesh.new()
        proto_bm.from_mesh(proto.data)
        proto_mesh = proto.data
        bpy.data.objects.remove(proto, do_unlink=True)
        if proto_mesh is not None and proto_mesh.users == 0:
            bpy.data.meshes.remove(proto_mesh)
        for loc, rot in transforms:
            tmp = proto_bm.copy()
            xform = Matrix.Translation(loc) @ rot.to_matrix().to_4x4()
            bmesh.ops.transform(tmp, matrix=xform, verts=tmp.verts)
            tmp_mesh = bpy.data.meshes.new("_tmp_cut")
            tmp.to_mesh(tmp_mesh)
            tmp.free()
            merged.from_mesh(tmp_mesh)
            bpy.data.meshes.remove(tmp_mesh)
        proto_bm.free()
    else:
        base_bm = _build_bmesh_primitive(shape)
        for loc, rot in transforms:
            tmp = base_bm.copy()
            xform = Matrix.Translation(loc) @ rot.to_matrix().to_4x4()
            bmesh.ops.transform(tmp, matrix=xform, verts=tmp.verts)
            tmp_mesh = bpy.data.meshes.new("_tmp_cut")
            tmp.to_mesh(tmp_mesh)
            tmp.free()
            merged.from_mesh(tmp_mesh)
            bpy.data.meshes.remove(tmp_mesh)
        base_bm.free()

    mesh = bpy.data.meshes.new(f"_cut_{shape['name']}")
    merged.to_mesh(mesh)
    merged.free()
    obj = bpy.data.objects.new(f"_cut_{shape['name']}", mesh)
    scene.collection.objects.link(obj)
    return obj


def apply_all_modifiers(obj: bpy.types.Object) -> None:
    if obj.type != "MESH" or not obj.modifiers:
        return
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    for mod in list(obj.modifiers):
        bpy.ops.object.modifier_apply(modifier=mod.name)


def world_aabb(obj: bpy.types.Object) -> tuple[Vector, Vector]:
    corners = [obj.matrix_world @ Vector(v) for v in obj.bound_box]
    return (
        Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners))),
        Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners))),
    )


def aabbs_overlap(a: tuple[Vector, Vector], b: tuple[Vector, Vector], eps: float = 1e-5) -> bool:
    return (
        a[0].x <= b[1].x + eps and a[1].x >= b[0].x - eps
        and a[0].y <= b[1].y + eps and a[1].y >= b[0].y - eps
        and a[0].z <= b[1].z + eps and a[1].z >= b[0].z - eps
    )


def apply_boolean_cut(target_obj: bpy.types.Object, cutter_obj: bpy.types.Object) -> bool:
    apply_all_modifiers(target_obj)
    bpy.context.view_layer.update()
    if not aabbs_overlap(world_aabb(target_obj), world_aabb(cutter_obj)):
        return True

    backup = target_obj.data.copy()
    bpy.ops.object.select_all(action="DESELECT")
    target_obj.select_set(True)
    bpy.context.view_layer.objects.active = target_obj

    probe = target_obj.modifiers.new("_Probe", "BOOLEAN")
    available = {item.identifier for item in probe.bl_rna.properties["solver"].enum_items}
    target_obj.modifiers.remove(probe)
    solvers: list[str | None] = [s for s in ("EXACT", "FLOAT", "FAST") if s in available] or [None]

    for solver in solvers:
        mod = target_obj.modifiers.new("Cut", "BOOLEAN")
        mod.operation = "DIFFERENCE"
        mod.object = cutter_obj
        if solver is not None:
            mod.solver = solver
        try:
            bpy.ops.object.modifier_apply(modifier=mod.name)
            if len(target_obj.data.vertices) > 0:
                bpy.data.meshes.remove(backup)
                return True
        except RuntimeError:
            if mod.name in target_obj.modifiers:
                target_obj.modifiers.remove(mod)
        # Restore backup mesh before trying next solver
        broken = target_obj.data
        target_obj.data = backup.copy()
        if broken.users == 0:
            bpy.data.meshes.remove(broken)

    bpy.data.meshes.remove(backup)
    return False


subtract_targets = {s.get("target") for s in design["shapes"] if s.get("operation") == "subtract" and s.get("target")}
additive_objects: dict[str, list[bpy.types.Object]] = {}
subtract_shapes: list[dict] = []
perforated: list[tuple[bpy.types.Object, tuple[str, float, float]]] = []

# The exported Empty owns all trim and repeated meshes, so a panel detaches as one.
panel_groups = {}
for shape in design["shapes"]:
    if shape.get("operation") == "subtract":
        subtract_shapes.append(shape)
        continue
    needs_unique = shape["name"] in subtract_targets
    instances = build_shape_instances(shape, unique_mesh_data=needs_unique)
    if shape["kind"] != "marker":
        additive_objects.setdefault(shape["name"], []).extend(instances)
        if perf := perf_params(shape):
            perforated.extend((instance, perf) for instance in instances)
        extras = shape.get("extras", {})
        if design["category"] == "case" and "part" in extras:
            metadata = {k: extras[k] for k in ("part", "panelRole", "travel", "travelSpace", "label")}
            part = metadata["part"]
            if part not in panel_groups:
                group = bpy.data.objects.new(f"Panel_{part}", None)
                scene.collection.objects.link(group)
                for key, value in metadata.items():
                    group[key] = value
                panel_groups[part] = (group, metadata)
            group, first = panel_groups[part]
            if any(first[k] != metadata[k] for k in ("panelRole", "travel", "travelSpace")):
                raise ValueError(f"Conflicting panel motion for part {part}")
            for instance in instances:
                instance.parent = group

bpy.context.view_layer.update()

failed_cuts: list[str] = []
for shape in subtract_shapes:
    targets = additive_objects.get(shape.get("target") or "", [])
    if not targets:
        continue
    cutter_obj = build_merged_cutter(shape)
    bpy.context.view_layer.update()
    for target_obj in targets:
        if not apply_boolean_cut(target_obj, cutter_obj):
            failed_cuts.append(f"{shape['name']}->{target_obj.name}")
    mesh_data = cutter_obj.data if cutter_obj.type == "MESH" else None
    bpy.data.objects.remove(cutter_obj, do_unlink=True)
    if mesh_data is not None and mesh_data.users == 0:
        bpy.data.meshes.remove(mesh_data)

# After the cuts, which add faces without UVs. Repeated shapes share one mesh.
for mesh_data, perf in {obj.data: perf for obj, perf in perforated}.items():
    project_perf_uvs(mesh_data, perf)

bpy.context.view_layer.update()

DEFAULT_INTERFACES = {
    "case": "case.chassis.v1",
    "mobo": "mobo.atx_family.v1",
    "gpu": "pcie.x16.v1",
    "cooler": "cooler.cpu.v1",
    "aio": "cooler.cpu.v1",
    "aio_rad": "rad.240.v1",
    "psu": "psu.sfx.v1",
    "ram": "dimm.ddr5.v1",
    "fan_top": "fan.120.v1",
    "fan_rear": "fan.120.v1",
}
mate = bpy.data.objects.get("mate_primary")
if mate is None or mate.type != "EMPTY":
    mate = bpy.data.objects.new("mate_primary", None)
    scene.collection.objects.link(mate)
    mate.location = (0.0, 0.0, 0.0)
if "role" not in mate:
    mate["role"] = "mate"
if "mountInterface" not in mate or not mate["mountInterface"]:
    mate["mountInterface"] = design.get("mount_interface") or DEFAULT_INTERFACES.get(design["category"], "")
if "assetSpecVersion" not in mate:
    mate["assetSpecVersion"] = "2.0"
if design.get("chassis_layout"):
    mate["chassisLayout"] = design["chassis_layout"]
if design.get("finishes"):
    mate["finishes"] = design["finishes"]
if design.get("fixed_parts"):
    mate["fixedParts"] = design["fixed_parts"]

bpy.context.view_layer.update()

# Collect accurate glTF-space bounds & triangle counts from evaluated vertices
depsgraph = bpy.context.evaluated_depsgraph_get()
mesh_objects = [o for o in scene.objects if o.type == "MESH"]
triangle_count = 0
min_world = np.array([np.inf, np.inf, np.inf], dtype=np.float64)
max_world = np.array([-np.inf, -np.inf, -np.inf], dtype=np.float64)

for obj in mesh_objects:
    eval_obj = obj.evaluated_get(depsgraph)
    eval_mesh = eval_obj.to_mesh()
    eval_mesh.calc_loop_triangles()
    triangle_count += len(eval_mesh.loop_triangles)
    vert_count = len(eval_mesh.vertices)
    if vert_count > 0:
        coords = np.empty(vert_count * 3, dtype=np.float64)
        eval_mesh.vertices.foreach_get("co", coords)
        pts = coords.reshape((vert_count, 3))
        mat = np.array(eval_obj.matrix_world, dtype=np.float64)
        world_pts = pts @ mat[:3, :3].T + mat[:3, 3]
        min_world = np.minimum(min_world, world_pts.min(axis=0))
        max_world = np.maximum(max_world, world_pts.max(axis=0))
    eval_obj.to_mesh_clear()

if not np.all(np.isfinite(min_world)):
    raise RuntimeError("rendered design has no mesh geometry")

low = Vector(min_world.tolist())
high = Vector(max_world.tolist())
center = (high + low) / 2
span = max((high - low).length, 0.01)

# Blender (bx, by, bz) -> glTF (bx, bz, -by)
gltf_min = [round(float(min_world[0]) * 1000.0, 2), round(float(min_world[2]) * 1000.0, 2), round(float(-max_world[1]) * 1000.0, 2)]
gltf_max = [round(float(max_world[0]) * 1000.0, 2), round(float(max_world[2]) * 1000.0, 2), round(float(-min_world[1]) * 1000.0, 2)]
dimensions_mm = [round(gltf_max[i] - gltf_min[i], 2) for i in range(3)]

marker_names = sorted(o.name for o in scene.objects if o.type == "EMPTY")
material_names = sorted({m.name for o in mesh_objects for m in o.data.materials if m is not None})
metrics_payload = {
    "dimensions_mm": dimensions_mm,
    "bounds_mm": {"min": gltf_min, "max": gltf_max},
    "mesh_count": len(mesh_objects),
    "triangle_count": triangle_count,
    "marker_names": marker_names,
    "materials": material_names,
}
if failed_cuts:
    metrics_payload["failed_cuts"] = failed_cuts
(job / "metrics.json").write_text(json.dumps(metrics_payload, ensure_ascii=False))

bpy.ops.export_scene.gltf(
    filepath=str(job / "model.glb"),
    export_format="GLB",
    export_yup=True,
    export_apply=True,
    export_extras=True,
)

# Cap render threads to avoid oversubscribing CPU-limited containers
scene.render.threads_mode = "FIXED"
try:
    avail_cpus = len(getattr(os, "sched_getaffinity")(0))
except AttributeError:
    avail_cpus = os.cpu_count() or 2
scene.render.threads = max(1, min(avail_cpus, int(os.getenv("STUDIO_RENDER_THREADS", "4"))))

# Studio environment so metallic PBR surfaces reflect realistic light while keeping film transparent
world = bpy.data.worlds.new("StudioWorld")
scene.world = world
if not world.node_tree:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
if bg is not None:
    bg.inputs["Color"].default_value = (0.14, 0.16, 0.19, 1.0)
    bg.inputs["Strength"].default_value = 0.75

cam_data = bpy.data.cameras.new("StudioCam")
cam_data.type = "ORTHO"
cam_data.sensor_fit = "HORIZONTAL"
cam_data.ortho_scale = 1.38 * span
cam_data.clip_start = 0.0001
cam_data.clip_end = max(100.0, span * 50.0)
camera = bpy.data.objects.new("StudioCam", cam_data)
scene.collection.objects.link(camera)
scene.camera = camera

bbox_corners = [
    Vector((x, y, z))
    for x in (low.x, high.x)
    for y in (low.y, high.y)
    for z in (low.z, high.z)
]


def aim_camera(direction: tuple[float, float, float], pad: float = 1.16) -> None:
    d = Vector(direction)
    d = d.normalized() if d.length > 1e-6 else Vector((0.0, -1.0, 0.0))
    camera.location = center + d * (span * 2.5)
    rot = (center - camera.location).to_track_quat("-Z", "Y")
    camera.rotation_euler = rot.to_euler()
    rot_mat = rot.to_matrix()
    right_axis = rot_mat @ Vector((1.0, 0.0, 0.0))
    up_axis = rot_mat @ Vector((0.0, 1.0, 0.0))
    proj_w = max(abs((c - center).dot(right_axis)) for c in bbox_corners) * 2.0
    proj_h = max(abs((c - center).dot(up_axis)) for c in bbox_corners) * 2.0
    aspect = scene.render.resolution_x / max(1, scene.render.resolution_y)
    camera.data.ortho_scale = max(proj_w, proj_h * aspect, 0.01) * pad


for idx, (direction, power) in enumerate([
    ((-1.6, -2.2, 2.6), 150),
    ((2.2, -1.0, 1.2), 95),
    ((0.4, 2.4, 2.0), 150),
    ((-0.8, -1.4, -2.4), 110),
]):
    light_data = bpy.data.lights.new(f"StudioLight_{idx}", type="AREA")
    light_data.energy = power * span**2
    light_data.size = 2.4 * span
    light = bpy.data.objects.new(f"StudioLight_{idx}", light_data)
    light.location = center + Vector(direction) * span
    light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(light)

scene.render.engine = "CYCLES"
configure_cycles_device(scene)
scene.cycles.samples = 12
scene.cycles.use_denoising = False
scene.render.film_transparent = True
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "WEBP"
scene.render.image_settings.color_mode = "RGBA"
scene.render.image_settings.quality = 82

# 1. Clean single hero view for catalog/wiki thumbnail
scene.render.resolution_x = 800
scene.render.resolution_y = 600
hero_dir = (-1.25, -1.55, -1.15) if design.get("category") == "gpu" else (-1.25, -1.75, 0.95)
aim_camera(hero_dir, 1.22)
scene.render.filepath = str(job / "preview.webp")
bpy.ops.render.render(write_still=True)

# 2. Multi-angle 3x2 inspection contact sheet for visual QA (448x336 tiles @ 12 samples, tight per-view framing)
tile_w, tile_h = 448, 336
scene.render.resolution_x = tile_w
scene.render.resolution_y = tile_h
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"

if design.get("category") in ("gpu", "psu"):
    views = [
        ("fan_3q", (-1.25, -1.55, -1.15), 1.15),      # Row 1 Col 1: Bottom-Left 3/4 (-Y fan/shroud)
        ("top_3q", (-1.25, -1.75, 0.95), 1.15),       # Row 1 Col 2: Top-Left 3/4 (+Y backplate/top)
        ("rear_3q", (1.35, 1.65, 0.75), 1.15),        # Row 1 Col 3: Rear-Right 3/4 (-Z I/O / AC inlet)
        ("front", (0.0, -2.0, 0.02), 1.14),           # Row 2 Col 1: Straight Front (+Z)
        ("rear", (0.0, 2.0, 0.02), 1.14),             # Row 2 Col 2: Straight Rear (-Z)
        ("side_window", (-2.0, 0.0, 0.02), 1.14),     # Row 2 Col 3: Straight Side (-X)
    ]
else:
    views = [
        ("front_left", (-1.25, -1.75, 0.95), 1.15),   # Row 1 Col 1: Front-Left 3/4 (+Z front, -X window)
        ("rear_right", (1.35, 1.65, 0.95), 1.15),     # Row 1 Col 2: Rear-Right 3/4 (-Z rear, +X right)
        ("top_front", (-0.35, -1.15, 2.05), 1.15),    # Row 1 Col 3: Top-Front elevated (+Y top/I/O)
        ("front", (0.0, -2.0, 0.02), 1.14),           # Row 2 Col 1: Straight Front (+Z)
        ("rear", (0.0, 2.0, 0.02), 1.14),             # Row 2 Col 2: Straight Rear (-Z)
        ("side_window", (-2.0, 0.0, 0.02), 1.14),     # Row 2 Col 3: Straight Side (-X window)
    ]

# Medium-slate sRGB backdrop so dark anodized hardware silhouettes stay clearly readable
backdrop_rgb = np.array([0.20, 0.23, 0.28], dtype=np.float32)
divider_rgb = np.array([0.36, 0.40, 0.48], dtype=np.float32)
tiles: list[np.ndarray] = []

for label, direction, pad in views:
    aim_camera(direction, pad)
    tile_path = job / f"_tile_{label}.png"
    scene.render.filepath = str(tile_path)
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(str(tile_path))
    img.colorspace_settings.name = "Non-Color"
    arr = np.empty(tile_w * tile_h * 4, dtype=np.float32)
    img.pixels.foreach_get(arr)
    bpy.data.images.remove(img)
    tile_path.unlink(missing_ok=True)
    rgba = arr.reshape((tile_h, tile_w, 4))
    alpha = rgba[:, :, 3:4]
    comp = rgba[:, :, :3] * alpha + backdrop_rgb * (1.0 - alpha)
    out = np.concatenate([comp, np.ones((tile_h, tile_w, 1), dtype=np.float32)], axis=2)
    tiles.append(out)

cols, rows = 3, 2
sheet = np.zeros((tile_h * rows, tile_w * cols, 4), dtype=np.float32)
# Blender image pixels are bottom-to-top
for idx, tile in enumerate(tiles):
    row = 1 - (idx // cols)
    col = idx % cols
    sheet[row * tile_h : (row + 1) * tile_h, col * tile_w : (col + 1) * tile_w] = tile
sheet[tile_h - 1 : tile_h + 1, :, :3] = divider_rgb
sheet[:, tile_w - 1 : tile_w + 1, :3] = divider_rgb
sheet[:, tile_w * 2 - 1 : tile_w * 2 + 1, :3] = divider_rgb

sheet_img = bpy.data.images.new(
    "InspectionSheet", width=tile_w * cols, height=tile_h * rows, alpha=False
)
sheet_img.colorspace_settings.name = "Non-Color"
sheet_img.pixels.foreach_set(sheet.ravel())
sheet_img.filepath_raw = str(job / "sheet.webp")
sheet_img.file_format = "WEBP"
sheet_img.save()
bpy.data.images.remove(sheet_img)

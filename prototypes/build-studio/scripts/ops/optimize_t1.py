"""Optimize FormD T1 (T1.blend) into a lightweight web-ready GLB while keeping
all 50 parts, exact CNC border frames, materials, and extras intact.

Replaces the 967k-tri boolean perforation interiors of P01-P04 with exact
solid CNC border frames + 2-triangle planar-UV perforated sheet quads driven
by T1 Perf Top / T1 Perf Bottom / T1 Perf Side materials in StudioEngine.
"""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

import bpy as b
import bmesh
import manifold3d as md
import numpy as np
from mathutils import Vector

M = md.Manifold

SOURCE_BLEND = Path("/Users/rokpolar/Documents/ChatGPT/wiki plugin/T1/T1.blend")
OUT_RAW_GLB = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(".tmp-t1-raw.glb").resolve()


def cube(x: float, y: float, z: float, w: float, d: float, h: float) -> md.Manifold:
    return M.cube((w, d, h), True).translate((x, y, z))


def circle(x: float, y: float, r: float, k: int = 24) -> np.ndarray:
    a = np.arange(k) * (-2.0 * math.pi / k)
    return np.column_stack([x + r * np.cos(a), y + r * np.sin(a)])


def rect_hole(w: float, d: float) -> np.ndarray:
    """Clockwise hole winding inside outer CCW rect of CrossSection."""
    hw = w * 0.5
    hd = d * 0.5
    return np.array([[-hw, hd], [hw, hd], [hw, -hd], [-hw, -hd]], dtype=np.float64)


def sheet_with_holes(w: float, d: float, t: float, holes: list[np.ndarray]) -> md.Manifold:
    outer = np.array([[-w, -d], [w, -d], [w, d], [-w, d]], dtype=np.float64) * 0.5
    return md.CrossSection([outer, *holes]).extrude(t)


def get_or_create_perf_material(name: str, template_mat_name: str) -> b.types.Material:
    mat = b.data.materials.get(name)
    if mat is None:
        src = b.data.materials[template_mat_name]
        mat = src.copy()
        mat.name = name
    return mat


def replace_panel_with_perf_inset(
    obj_name: str,
    frame_manifold: md.Manifold,
    frame_mat_name: str,
    perf_mat_name: str,
    quad_verts_mm: list[tuple[float, float, float]],
    quad_uvs: list[tuple[float, float]],
) -> None:
    orig = b.data.objects[obj_name]
    col = orig.users_collection[0]
    part_group = orig.get("part")
    label = orig.get("label", obj_name)
    vents = orig.get("vents")
    orig_loc_mm = tuple(v * 1000.0 for v in orig.location)

    assert frame_manifold.status() == md.Error.NoError and frame_manifold.volume() > 0
    mesh_out = frame_manifold.to_mesh()
    verts_mm = mesh_out.vert_properties[:, :3]
    tris = mesh_out.tri_verts.tolist()

    # Keep the exact center / node position so travel and transforms remain identical
    cx, cy, cz = orig_loc_mm

    old_mesh = orig.data
    b.data.objects.remove(orig, do_unlink=True)
    if old_mesh and old_mesh.users == 0:
        b.data.meshes.remove(old_mesh)

    me = b.data.meshes.new(obj_name)
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")

    # Add solid border frame geometry (material_index = 0)
    frame_bm_verts = [
        bm.verts.new(((float(v[0]) - cx) * 0.001, (float(v[1]) - cy) * 0.001, (float(v[2]) - cz) * 0.001))
        for v in verts_mm
    ]
    for f_idx in tris:
        try:
            face = bm.faces.new((frame_bm_verts[f_idx[0]], frame_bm_verts[f_idx[1]], frame_bm_verts[f_idx[2]]))
            face.material_index = 0
            face.smooth = True
        except ValueError:
            pass

    # Add 2-triangle UV-mapped perforated inset quad (material_index = 1)
    q_verts = [
        bm.verts.new(((vx - cx) * 0.001, (vy - cy) * 0.001, (vz - cz) * 0.001))
        for (vx, vy, vz) in quad_verts_mm
    ]
    for tri in ((0, 1, 2), (0, 2, 3)):
        f = bm.faces.new((q_verts[tri[0]], q_verts[tri[1]], q_verts[tri[2]]))
        f.material_index = 1
        f.smooth = False
        for loop, v_idx in zip(f.loops, tri):
            loop[uv_layer].uv = quad_uvs[v_idx]

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.faces.ensure_lookup_table()
    for f in bm.faces:
        if f.material_index == 0:
            n = f.normal
            ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
            for loop in f.loops:
                co = loop.vert.co
                if ax >= ay and ax >= az:
                    loop[uv_layer].uv = (co.y / 0.14 + 2.0, co.z / 0.14 + 2.0)
                elif ay >= ax and ay >= az:
                    loop[uv_layer].uv = (co.x / 0.14 + 2.0, co.z / 0.14 + 2.0)
                else:
                    loop[uv_layer].uv = (co.x / 0.14 + 2.0, co.y / 0.14 + 2.0)
    bm.to_mesh(me)
    bm.free()
    me.update()

    me.materials.append(b.data.materials[frame_mat_name])
    me.materials.append(get_or_create_perf_material(perf_mat_name, frame_mat_name))

    new_obj = b.data.objects.new(obj_name, me)
    col.objects.link(new_obj)
    new_obj.location = (cx * 0.001, cy * 0.001, cz * 0.001)
    new_obj["part"] = part_group
    new_obj["label"] = label
    if vents is not None:
        new_obj["vents"] = vents

    tri_count = sum(len(p.vertices) - 2 for p in me.polygons)
    print(f"Optimized {obj_name}: {tri_count} tris (materials={[m.name for m in me.materials]})", flush=True)


def main() -> None:
    b.ops.wm.open_mainfile(filepath=str(SOURCE_BLEND))
    scene = b.context.scene
    cols = list(scene.collection.children)

    # P01 Top / P02 Bottom horizontal perforated panels (113 x 305 mm aperture, 6mm pitch -> 48mm UV tile)
    for z, sign, name, mat_name, perf_name in [
        (218.0, -1.0, "P01 상판", "Frost • anodized", "T1 Perf Top"),
        (0.0, 1.0, "P02 하판", "Carbon", "T1 Perf Bottom"),
    ]:
        holes = [rect_hole(113.0, 305.0)]
        for x in (-61.0, 61.0):
            for y in (-147.0, 147.0):
                holes.append(circle(x, y, 1.75, 24))
        p = sheet_with_holes(135.0, 319.4, 2.0, holes).translate((0.0, 4.0, z))
        for x in (-66.5, 66.5):
            p += cube(x, 4.0, z + 1.0 + sign * 3.9, 2.0, 319.4, 6.2)
            for y in (-130.0, 138.0):
                p -= cube(x, y, z + 1.0 + sign * 6.5, 4.0, 12.4, 3.2)

        mid_z = z + 1.0
        x0, x1 = -56.6, 56.6
        y0, y1 = 4.0 - 152.6, 4.0 + 152.6
        verts = [(x0, y0, mid_z), (x1, y0, mid_z), (x1, y1, mid_z), (x0, y1, mid_z)]
        uvs = [
            (x0 / 48.0 + 2.0, (y0 - 4.0) / 48.0 + 4.0),
            (x1 / 48.0 + 2.0, (y0 - 4.0) / 48.0 + 4.0),
            (x1 / 48.0 + 2.0, (y1 - 4.0) / 48.0 + 4.0),
            (x0 / 48.0 + 2.0, (y1 - 4.0) / 48.0 + 4.0),
        ]
        replace_panel_with_perf_inset(name, p, mat_name, perf_name, verts, uvs)

    # P03 GPU side / P04 Board side perforated panels (310 x 195 mm aperture, 3mm x 2.6mm hex -> 36x36.4mm UV tile)
    side_base = sheet_with_holes(319.4, 203.5, 0.65, [rect_hole(310.0, 195.0)]).rotate((90.0, 0.0, 90.0))
    for sign, name in [(-1.0, "P03 GPU 옆판"), (1.0, "P04 보드 옆판")]:
        a = side_base.translate((67.5 * sign - (0.65 if sign > 0 else 0.0), 4.0, 110.0))
        for zz in (9.6, 210.4):
            a += cube(66.6 * sign, 4.0, zz, 1.8, 319.4, 2.7)
            for yy in (-130.0, 138.0):
                a += cube(66.6 * sign, yy, 7.3 if zz < 100.0 else 212.7, 1.8, 12.0, 2.2)
        for yy in (-154.4, 162.4):
            a += cube(66.6 * sign, yy, 110.0, 1.8, 2.6, 198.2)

        mid_x = 67.5 * sign - (0.325 if sign > 0 else -0.325)
        y0, y1 = 4.0 - 155.1, 4.0 + 155.1
        z0, z1 = 110.0 - 97.6, 110.0 + 97.6
        if sign < 0:
            # Outward normal -X
            verts = [(mid_x, y1, z0), (mid_x, y0, z0), (mid_x, y0, z1), (mid_x, y1, z1)]
        else:
            # Outward normal +X
            verts = [(mid_x, y0, z0), (mid_x, y1, z0), (mid_x, y1, z1), (mid_x, y0, z1)]
        uvs = [((vy - 4.0) / 36.0 + 5.0, (vz - 110.0) / 36.4 + 3.0) for (_, vy, vz) in verts]
        replace_panel_with_perf_inset(name, a, "Carbon", "T1 Perf Side", verts, uvs)

    b.context.view_layer.update()
    b.ops.object.select_all(action="DESELECT")
    parts = [o for g in cols[:10] for o in g.objects]
    for o in parts:
        o["label"] = o.get("label", o.name)
        o.data.name = o.name
        o.select_set(True)

    # Verify outer chassis dimensions excluding rubber feet
    pts = [o.matrix_world @ Vector(q) for o in parts if not o.name.startswith("B") for q in o.bound_box]
    extents_mm = np.ptp(pts, axis=0) * 1000.0
    print(f"Exporting {len(parts)} parts, extents mm = {extents_mm.round(2).tolist()}", flush=True)
    assert np.allclose(extents_mm, [135.0, 335.0, 220.0], atol=0.05), f"Unexpected extents: {extents_mm}"

    OUT_RAW_GLB.parent.mkdir(parents=True, exist_ok=True)
    b.ops.export_scene.gltf(
        filepath=str(OUT_RAW_GLB),
        use_selection=True,
        export_apply=True,
        export_extras=True,
    )
    print(f"Wrote raw optimized GLB: {OUT_RAW_GLB} ({OUT_RAW_GLB.stat().st_size} bytes)", flush=True)


if __name__ == "__main__":
    main()

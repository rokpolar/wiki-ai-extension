"""Blender entry point: convert a community modeling file to a Datum v2 friendly GLB.

blender -b --factory-startup --disable-autoexec --python app/convert_model.py -- \
    <input_path> <output_glb_path> <category> <mount_interface>

Security: always launched with --factory-startup --disable-autoexec and .blend files are
opened with use_scripts=False, so embedded Python never runs. The renderer container has
no network, a read-only root filesystem, and no capabilities.
"""

import json
import sys
from pathlib import Path

import bmesh
import bpy

MESH_ONLY = {".obj", ".stl", ".ply"}
DROP_TYPES = {"CAMERA", "LIGHT", "LIGHT_PROBE", "SPEAKER"}
# Blender units are metres; mesh-only exports are usually millimetres.
MAX_PLAUSIBLE_METRES = 5.0


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) < 3:
        raise SystemExit("usage: convert_model.py -- <input> <output.glb> <category> [mount_interface]")
    return Path(argv[0]), Path(argv[1]), argv[2], argv[3] if len(argv) > 3 else ""


def call(candidates, **kwargs):
    last = None
    for module, name in candidates:
        try:
            return getattr(getattr(bpy.ops, module), name)(**kwargs)
        except (AttributeError, RuntimeError, TypeError) as exc:
            last = exc
    raise RuntimeError(f"import failed: {last}")


def load(src: Path):
    ext = src.suffix.lower()
    if ext == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(src), load_ui=False, use_scripts=False)
        if bpy.data.libraries:
            raise RuntimeError("external blend libraries are unsupported")
        return
    bpy.ops.wm.read_factory_settings(use_empty=True)
    path = str(src)
    if ext == ".fbx":
        call([("import_scene", "fbx")], filepath=path)
    elif ext == ".obj":
        # Only the OBJ itself was uploaded. Drop material-library references before import.
        geometry = src.with_name("geometry.obj")
        with src.open("rb") as source, geometry.open("wb") as destination:
            for line in source:
                if line.lstrip().split(None, 1)[:1] != [b"mtllib"]:
                    destination.write(line)
        call([("wm", "obj_import"), ("import_scene", "obj")], filepath=str(geometry))
    elif ext == ".stl":
        call([("wm", "stl_import"), ("import_mesh", "stl")], filepath=path)
    elif ext == ".ply":
        call([("wm", "ply_import"), ("import_mesh", "ply")], filepath=path)
    elif ext == ".gltf":
        call([("import_scene", "gltf")], filepath=path)
    else:
        raise RuntimeError(f"unsupported extension {ext}")


def world_bounds(meshes):
    count = sum(len(obj.data.vertices) for obj in meshes)
    if not 0 < count <= 500_000:
        raise RuntimeError("model must contain 1 to 500000 vertices")
    low, high = [float("inf")] * 3, [float("-inf")] * 3
    for obj in meshes:
        matrix = obj.matrix_world
        for vertex in obj.data.vertices:
            for axis, value in enumerate(matrix @ vertex.co):
                low[axis] = min(low[axis], value)
                high[axis] = max(high[axis], value)
    return low, high


def main():
    src, out, category, mount_interface = args()
    load(src)
    scene = bpy.context.scene
    for obj in list(bpy.data.objects):
        if obj.type in DROP_TYPES:
            bpy.data.objects.remove(obj, do_unlink=True)
    meshes = [o for o in scene.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError("no mesh objects found")

    low, high = world_bounds(meshes)
    report = {"negativeScaleFixed": 0, "scaledFromMm": False, "autoMatePrimary": False}
    view_layer = bpy.context.view_layer
    for obj in scene.objects:
        obj.hide_set(False)
        obj.hide_select = False
    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
    view_layer.objects.active = meshes[0]
    bpy.ops.object.make_single_user(object=True, obdata=True)

    ext = src.suffix.lower()
    if ext in MESH_ONLY and max(h - lo for lo, h in zip(low, high)) > MAX_PLAUSIBLE_METRES:
        for obj in meshes:
            if obj.parent is None:
                obj.scale = [s * 0.001 for s in obj.scale]
                obj.location = [c * 0.001 for c in obj.location]
        report["scaledFromMm"] = True
        view_layer.update()

    flipped = [obj for obj in meshes if obj.matrix_world.determinant() < 0]
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    for obj in flipped:
        # Applying a mirrored transform turns faces inside out; recompute outward normals.
        mesh = bmesh.new()
        mesh.from_mesh(obj.data)
        bmesh.ops.recalc_face_normals(mesh, faces=mesh.faces)
        mesh.to_mesh(obj.data)
        mesh.free()
        report["negativeScaleFixed"] += 1

    if "mate_primary" not in bpy.data.objects:
        empty = bpy.data.objects.new("mate_primary", None)
        scene.collection.objects.link(empty)
        empty.location = (0.0, 0.0, 0.0)
        empty["role"] = "mate"
        if mount_interface:
            empty["mountInterface"] = mount_interface
        empty["assetSpecVersion"] = "2.0"
        report["autoMatePrimary"] = True
        report["mateFromMeshOnlyFormat"] = ext in MESH_ONLY

    low, high = world_bounds([o for o in scene.objects if o.type == "MESH"])
    report["dimensionsMm"] = [round((h - lo) * 1000, 1) for lo, h in zip(low, high)]
    report["category"] = category

    out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(out),
        export_format="GLB",
        export_yup=True,
        export_extras=True,
        export_apply=True,
    )
    out.with_name("convert-report.json").write_text(json.dumps(report))


if __name__ == "__main__":
    main()

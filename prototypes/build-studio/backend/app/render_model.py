"""Blender entry point for rendering a shape design into GLB + single WebP preview."""
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Euler, Vector

job = Path(sys.argv[-1])
design = json.loads((job / "design.json").read_text())
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
materials = {}
basis = Euler((math.pi / 2, 0, 0)).to_matrix()

for shape in design["shapes"]:
    kind = shape["kind"]
    position = basis @ Vector(shape["center"]) * 0.001
    if kind == "marker":
        bpy.ops.object.empty_add(location=position)
        for key, value in shape.get("extras", {}).items():
            bpy.context.object[key] = value
    else:
        if kind == "box":
            bpy.ops.mesh.primitive_cube_add(size=1)
        elif kind == "torus":
            tube = shape.get("tube_mm")
            section = tube / (shape["size"][0] - tube) if tube else 0.06
            bpy.ops.mesh.primitive_torus_add(major_segments=40, minor_segments=8, minor_radius=section)
        else:
            bpy.ops.mesh.primitive_cylinder_add(vertices=40)
        obj = bpy.context.object
        width, height, depth = shape["size"]
        if min(width, height, depth) <= 0:
            raise ValueError("non-positive size")
        obj.dimensions = Vector((width, depth, height)) * 0.001
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        obj.location = position
        key = (shape["material"], shape["color"])
        if key not in materials:
            mat = bpy.data.materials.new(key[0])
            mat.diffuse_color = tuple((max(v, 22) / 255) ** 2.2 for v in bytes.fromhex(key[1])) + (1,)
            mat.metallic = 0.7 if key[0].startswith(("SFF_Steel", "SFF_Alu")) else 0.1
            mat.roughness = 0.36
            materials[key] = mat
        obj.data.materials.append(materials[key])
        if shape.get("bevel"):
            modifier = obj.modifiers.new("Edge", "BEVEL")
            modifier.width = shape["bevel"] * 0.001
            modifier.segments = 2

    obj = bpy.context.object
    obj.name = shape["name"]
    rotation = Euler(tuple(map(math.radians, shape["rotation"]))).to_matrix()
    obj.rotation_euler = (basis @ rotation @ basis.transposed()).to_euler()
    pivot = Vector(shape["pivot"])
    for index in range(1, shape["repeat"]):
        clone = obj.copy()
        scene.collection.objects.link(clone)
        angle = Euler(tuple(math.radians(v * index) for v in shape["angular_step"])).to_matrix()
        offset = angle @ (Vector(shape["center"]) - pivot)
        clone.location = basis @ (pivot + offset + Vector(shape["step"]) * index) * 0.001
        clone.rotation_euler = (basis @ angle @ rotation @ basis.transposed()).to_euler()

bpy.context.view_layer.update()

DEFAULT_INTERFACES = {
    "case": "case.chassis.v1",
    "mobo": "mobo.atx_family.v1",
    "gpu": "pcie.x16.v1",
    "cooler": "cooler.cpu.v1",
    "aio": "cooler.cpu.v1",
    "psu": "psu.sfx.v1",
    "ram": "dimm.ddr5.v1",
    "fan_top": "fan.120.v1",
    "fan_rear": "fan.120.v1",
}
if not any(s.get("name") == "mate_primary" for s in design["shapes"]):
    bpy.ops.object.empty_add(location=(0, 0, 0))
    mate = bpy.context.object
    mate.name = "mate_primary"
    mate["role"] = "mate"
    mate["mountInterface"] = design.get("mount_interface") or DEFAULT_INTERFACES.get(design["category"], "")
    mate["assetSpecVersion"] = "2.0"

points = [o.matrix_world @ Vector(v) for o in scene.objects if o.type == "MESH" for v in o.bound_box]
low = Vector(map(min, zip(*points)))
high = Vector(map(max, zip(*points)))
center = (high + low) / 2
span = max((high - low).length, 0.01)

bpy.ops.export_scene.gltf(
    filepath=str(job / "model.glb"),
    export_format="GLB",
    export_yup=True,
    export_apply=True,
    export_extras=True,
)

bpy.ops.object.camera_add(location=center + Vector((1.2, -1.8, 1.1)) * span)
camera = scene.camera = bpy.context.object
camera.data.type = "ORTHO"
camera.data.ortho_scale = 1.46 * span
camera.data.clip_start = 0.0001
camera.rotation_euler = (center - camera.location).to_track_quat("-Z", "Y").to_euler()

for direction, power in [((1, -2, 3), 120), ((-2, -1, 1), 70), ((0, 2, 2), 160)]:
    bpy.ops.object.light_add(type="AREA", location=center + Vector(direction) * span)
    light = bpy.context.object
    light.data.energy = power * span**2
    light.data.size = 2 * span
    light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()

scene.render.engine = "CYCLES"
scene.cycles.samples = 8
scene.cycles.use_denoising = False
scene.render.film_transparent = True
scene.render.resolution_x = 800
scene.render.resolution_y = 600
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "WEBP"
scene.render.image_settings.color_mode = "RGBA"
scene.render.image_settings.quality = 80
scene.render.filepath = str(job / "preview.webp")
bpy.ops.render.render(write_still=True)

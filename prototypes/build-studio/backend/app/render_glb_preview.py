"""Blender entry point for a static isometric turntable preview."""

import os
import sys
from pathlib import Path

import bpy
from mathutils import Vector

# Blender runs this file as a script, so the backend directory is not on its path yet.
sys.path.append(str(Path(__file__).resolve().parents[1]))
from app.cycles_device import configure_cycles_device  # noqa: E402

job = Path(sys.argv[-1])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(job / "preview-input.glb"))
bpy.context.view_layer.update()
scene = bpy.context.scene

points = [
    obj.matrix_world @ Vector(corner)
    for obj in scene.objects if obj.type == "MESH"
    for corner in obj.bound_box
]
low = Vector(map(min, zip(*points)))
high = Vector(map(max, zip(*points)))
center = (low + high) / 2
span = max((high - low).length, 0.01)

bpy.ops.object.camera_add(location=center + Vector((1, -1, 1)) * span)
camera = scene.camera = bpy.context.object
camera.rotation_euler = (center - camera.location).to_track_quat("-Z", "Y").to_euler()
camera.data.type = "ORTHO"
camera.data.clip_start = 0.0001
view = camera.rotation_euler.to_matrix().transposed()
projected = [view @ (point - center) for point in points]
camera.data.ortho_scale = max(2.4 * max(abs(point[axis]) for point in projected for axis in (0, 1)), 0.01)

for direction, power in [((1, -2, 3), 120), ((-2, -1, 1), 65), ((0, 2, 2), 160)]:
    bpy.ops.object.light_add(type="AREA", location=center + Vector(direction) * span)
    light = bpy.context.object
    light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()
    light.data.energy = power * span**2
    light.data.size = 1.5 * span

scene.world = bpy.data.worlds.new("Studio")
scene.world.use_nodes = True
background = scene.world.node_tree.nodes.get("Background")
background.inputs["Color"].default_value = (0.035, 0.04, 0.05, 1)

scene.render.engine = "CYCLES"
configure_cycles_device(scene)
scene.cycles.samples = 16
scene.cycles.use_denoising = False
scene.render.resolution_x = 640
scene.render.resolution_y = 640
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "WEBP"
scene.render.image_settings.color_mode = "RGB"
scene.render.image_settings.quality = 85
scene.render.filepath = str(job / "preview.webp")

# Cap render threads to avoid oversubscribing CPU-limited containers
scene.render.threads_mode = "FIXED"
try:
    avail_cpus = len(getattr(os, "sched_getaffinity")(0))
except AttributeError:
    avail_cpus = os.cpu_count() or 2
scene.render.threads = max(1, min(avail_cpus, int(os.getenv("STUDIO_RENDER_THREADS", "4"))))

bpy.ops.render.render(write_still=True)

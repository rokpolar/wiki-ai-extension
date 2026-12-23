"""Render a static isometric GLB preview. Invoked by render-previews.mjs."""

import sys

import bpy
from mathutils import Vector

WIDTH, HEIGHT = 1024, 768


def srgb_to_linear(channel):
    return ((channel / 255 + 0.055) / 1.055) ** 2.4


def add_studio_world(scene):
    world = scene.world = bpy.data.worlds.new("Studio")
    world.use_nodes = True
    nodes = world.node_tree.nodes
    links = world.node_tree.links
    ambient = nodes.get("Background")
    ambient.inputs["Color"].default_value = (0.32, 0.34, 0.38, 1)

    backdrop = nodes.new("ShaderNodeBackground")
    backdrop.inputs["Color"].default_value = (
        *(srgb_to_linear(channel) for channel in (14, 17, 22)), 1
    )
    camera_ray = nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"]
    mix = nodes.new("ShaderNodeMixShader")
    links.new(camera_ray, mix.inputs[0])
    links.new(ambient.outputs[0], mix.inputs[1])
    links.new(backdrop.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], nodes.get("World Output").inputs["Surface"])


def render(source, output):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=source)
    bpy.context.view_layer.update()
    scene = bpy.context.scene
    bounds = [
        obj.matrix_world @ Vector(corner)
        for obj in scene.objects if obj.type == "MESH"
        for corner in obj.bound_box
    ]
    if not bounds:
        raise ValueError("GLB contains no mesh geometry")

    # Frame the extrema in camera space so offset and elongated meshes are centered.
    # Show the removable window on direct ATX towers.
    window = scene.objects.get("P04_Window_Glass")
    side = 1 if window and scene.objects.get("C05_ATX_Tray") else -1
    rotation = Vector((0.68, 1, -0.37) if scene.objects.get("P04_SidePanel_Left") and scene.objects.get("C05_ATX_Tray") else (side, 1, -0.85)).to_track_quat("-Z", "Y")
    view = rotation.inverted()
    projected = [view @ point for point in bounds]
    low = Vector(tuple(map(min, zip(*projected))))
    high = Vector(tuple(map(max, zip(*projected))))
    extent = high - low
    span = max(extent.length, 0.001)
    center = rotation @ ((low + high) / 2)

    bpy.ops.object.camera_add(location=center + rotation @ Vector((0, 0, 2 * span)))
    camera = scene.camera = bpy.context.object
    camera.rotation_euler = rotation.to_euler()
    camera.data.type = "ORTHO"
    camera.data.clip_start = span / 1000
    camera.data.clip_end = span * 10
    camera.data.ortho_scale = 1.16 * max(extent.x, extent.y * WIDTH / HEIGHT)

    for direction, power, size in [
        ((1, -2, 3), 125, 1.35),
        ((-2, -1, 1), 65, 1.55),
        ((0, 2, 2), 165, 1.15),
    ]:
        bpy.ops.object.light_add(type="AREA", location=center + Vector(direction) * span)
        light = bpy.context.object
        light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()
        light.data.energy = power * span**2
        light.data.size = size * span

    add_studio_world(scene)
    scene.view_settings.view_transform = "Standard"
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 16
    scene.cycles.use_denoising = True
    scene.render.resolution_x, scene.render.resolution_y = WIDTH, HEIGHT
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "WEBP"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.quality = 87
    scene.render.filepath = output
    bpy.ops.render.render(write_still=True)


render(*sys.argv[sys.argv.index("--") + 1:])

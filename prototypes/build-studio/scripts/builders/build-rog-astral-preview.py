"""Run with Blender -b -P scripts/builders/build-rog-astral-preview.py from build-studio."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import os
import bpy
from mathutils import Vector, Matrix

bpy.ops.wm.read_factory_settings(use_empty=True)
base = Path.cwd() / 'public'
stem = 'ROG-Astral-RTX-5090-OC'
bpy.ops.import_scene.gltf(filepath=str(base / 'models' / (stem + '.glb')))
scene = bpy.context.scene
# Match the engine's perforated material with a procedural tile for the offline preview.
m = bpy.data.materials['SFF_Perf_Mesh']
nodes = m.node_tree.nodes
links = m.node_tree.links
uv = nodes.new('ShaderNodeTexCoord')
def vector(op, source, value):
    node = nodes.new('ShaderNodeVectorMath')
    node.operation = op
    links.new(source, node.inputs[0])
    node.inputs[1].default_value = value
    return node.outputs[0]

tile = vector('MULTIPLY', uv.outputs['UV'], (5, 5, 1))
cell = vector('FRACTION', tile, (0, 0, 0))
mask = nodes.new('ShaderNodeVectorMath')
mask.operation = 'DISTANCE'
links.new(cell, mask.inputs[0])
mask.inputs[1].default_value = (.5, .5, 0)
grid = nodes.new('ShaderNodeValToRGB')
for stop, pos, shade in zip(grid.color_ramp.elements, (.38,.404), (.006,.32)):
    stop.position = pos
    stop.color = (shade,shade,shade,1)
links.new(mask.outputs['Value'], grid.inputs[0])
links.new(grid.outputs[0], next(n for n in nodes if n.type=='BSDF_PRINCIPLED').inputs['Base Color'])
# Simulate the fine anodizing grain added by the Studio material normalizer.
for m in bpy.data.materials:
    if not m.name.startswith('SFF_Alu_Anodized_'):
        continue
    nodes, links = m.node_tree.nodes, m.node_tree.links
    noise = nodes.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = 520
    noise.inputs['Detail'].default_value = 2
    bump = nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = .15
    bump.inputs['Distance'].default_value = .00008
    links.new(noise.outputs['Fac'], bump.inputs['Height'])
    links.new(bump.outputs['Normal'], next(n for n in nodes if n.type=='BSDF_PRINCIPLED').inputs['Normal'])

# Named collections allow individual inspection and isolation of assemblies.
for obj in list(scene.objects):
    group = obj.name.split('-')[0]
    if group in ('Astral', 'Fan'):
        group = 'Cooling fans'
    elif group in ('PCIe', 'Decoupling'):
        group = 'PCB'
    elif group == 'Fins':
        group = 'Heatsink'
    elif group == 'port_12v2x6':
        group = 'Power'
    collection = bpy.data.collections.get(group)
    if not collection:
        collection = bpy.data.collections.new(group)
        scene.collection.children.link(collection)
    for old in list(obj.users_collection):
        old.objects.unlink(obj)
    collection.objects.link(obj)
scene.unit_settings.length_unit = 'MILLIMETERS'
scene.world = bpy.data.worlds.new('Studio')
scene.world.color = (.29, .29, .30)
center = Vector((-.07195, -.0913, -.034))
for pos, power in [((-.28,.07,-.34),4.4),((.19,.22,-.1),1.75),((-.15,-.29,.11),3.2)]:
    bpy.ops.object.light_add(type='AREA', location=pos)
    light = bpy.context.object
    light.data.energy = power
    light.data.size = .24
    light.rotation_euler = (center-light.location).to_track_quat('-Z','Y').to_euler()
bpy.ops.object.camera_add()
camera = scene.camera = bpy.context.object
back = Vector((-.465,-.47,-1)).normalized()
right = Vector((-1,0,0)).cross(back).normalized()
up = back.cross(right)
camera.rotation_euler = Matrix((right,up,back)).transposed().to_euler()
camera.location = center + back*.5
camera.data.type = 'ORTHO'
camera.data.ortho_scale = .405
scene.render.engine = 'CYCLES'
scene.cycles.samples = 24
scene.cycles.use_denoising = True
scene.render.film_transparent = True
scene.render.resolution_x, scene.render.resolution_y = 1024,768
dest = base / 'previews' / (stem+'.webp')
dest.parent.mkdir(exist_ok=True)
if os.getenv('ASTRAL_BLEND'):
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                view = area.spaces.active
                view.clip_start = .0005
                view.overlay.show_overlays = False
                view.region_3d.view_perspective = 'CAMERA'
                view.shading.color_type = 'MATERIAL'
    scene.render.filepath = '//Astral.png'
    bpy.ops.wm.save_as_mainfile(filepath=os.environ['ASTRAL_BLEND'])
with TemporaryDirectory() as tmp:
    scene.render.filepath = tmp+'/preview.png'
    bpy.ops.render.render(write_still=True)
    subprocess.run(['cwebp','-quiet','-q','96',scene.render.filepath,'-o',str(dest)],check=True)
print(dest, dest.stat().st_size)
# Optional I/O-side inspection render.
if os.getenv('ASTRAL_IO'):
    back = Vector((-.62,.85,-1)).normalized()
    right = Vector((-1,0,0)).cross(back).normalized()
    camera.rotation_euler = Matrix((right,back.cross(right),back)).transposed().to_euler()
    camera.location = center + back*.5
    scene.render.filepath = os.environ['ASTRAL_IO']
    bpy.ops.render.render(write_still=True)
# Optional rear inspection render outside public/.
if os.getenv('ASTRAL_REAR'):
    back = Vector((-.22,.18,1)).normalized()
    right = Vector((1,0,0)).cross(back).normalized()
    camera.rotation_euler = Matrix((right,back.cross(right),back)).transposed().to_euler()
    camera.location = center + back*.5
    scene.render.filepath = os.environ['ASTRAL_REAR']
    bpy.ops.render.render(write_still=True)

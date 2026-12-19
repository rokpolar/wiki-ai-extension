"""Run with Blender -b -P scripts/builders/build-msi-inspire-preview.py from build-studio."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import bpy
from mathutils import Vector, Matrix

bpy.ops.wm.read_factory_settings(use_empty=True)
base = Path.cwd() / 'public'
stem = 'MSI-RTX-5080-INSPIRE-3X-OC'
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
scene.world = bpy.data.worlds.new('Studio')
scene.world.color = (.48, .49, .52)
center = Vector((-.0533, -.0565, -.02194))
for pos, power in [((-.16,.05,-.19),2.2),((.12,.18,-.06),.85),((-.08,-.18,.08),1.2)]:
    bpy.ops.object.light_add(type='AREA', location=pos)
    light = bpy.context.object
    light.data.energy = power
    light.data.size = .16
    light.rotation_euler = (center-light.location).to_track_quat('-Z','Y').to_euler()
bpy.ops.object.camera_add()
camera = scene.camera = bpy.context.object
back = Vector((-.52,.56,-1)).normalized()
right = Vector((-1,0,0)).cross(back).normalized()
up = back.cross(right)
camera.rotation_euler = Matrix((right,up,back)).transposed().to_euler()
camera.location = center + back*.5
camera.data.type = 'ORTHO'
camera.data.ortho_scale = .324
scene.render.engine = 'CYCLES'
scene.cycles.samples = 12
scene.cycles.use_denoising = True
scene.render.film_transparent = True
scene.render.resolution_x, scene.render.resolution_y = 1024,768
dest = base / 'previews' / (stem+'.webp')
dest.parent.mkdir(exist_ok=True)
with TemporaryDirectory() as tmp:
    scene.render.filepath = tmp+'/preview.png'
    bpy.ops.render.render(write_still=True)
    subprocess.run(['cwebp','-quiet','-q','96',scene.render.filepath,'-o',str(dest)],check=True)
print(dest, dest.stat().st_size)

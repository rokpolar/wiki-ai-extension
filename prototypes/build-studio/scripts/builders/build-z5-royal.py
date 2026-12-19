"""Run in Blender with gltfpack and cwebp on PATH. Dimensions in mm.
"""
import bpy as b
from math import pi, sin, cos, tau
from mathutils import Matrix, Vector
from pathlib import Path
import subprocess, tempfile

b.ops.wm.read_factory_settings(use_empty=True)
s=b.context.scene
base=Path(__file__).resolve().parents[2]/'public'
def material(name,h,m=.65,r=.38):
    a=b.data.materials.new('SFF_'+name)
    a.diffuse_color=tuple((v/255)**2.2 for v in bytes.fromhex(h))+(1,)
    a.use_nodes=True
    a.use_backface_culling=True
    bs=a.node_tree.nodes.get('Principled BSDF')
    for k,v in [('Base Color',a.diffuse_color),('Metallic',m),('Roughness',r)]:
        bs.inputs[k].default_value=v
    return a
def obj(name,m,r=0):
    o=b.context.object;o.name=name;o.data.materials.append(m)
    if r:
        f=o.modifiers.new('Edge','BEVEL');f.width=r;f.segments=2
    return o
def box(name,pt,d,m,r=.4):
    b.ops.mesh.primitive_cube_add(size=1,location=pt)
    o=obj(name,m,r);o.dimensions=d;b.ops.object.transform_apply(location=False,rotation=False,scale=True)
    return o
def cyl(name,pt,r,h,m,n=24):
    b.ops.mesh.primitive_cylinder_add(vertices=n,radius=r,depth=h,location=pt)
    return obj(name,m,.16)
def mesh(name,v,f,m):
    d=b.data.meshes.new(name);d.from_pydata(v,[],f);d.update()
    o=b.data.objects.new(name,d);s.collection.objects.link(o);d.materials.append(m);return o
import os,random
from math import radians
stem='Trident-Z5-Royal-Silver'
out=Path(os.environ.get('ROYAL_OUTPUT',Path.home()/'Royal'))
out.mkdir(parents=True,exist_ok=True)
rng=random.Random(7200)
chrome=material('Alu_Anodized_Mirror_RoyalSilver','fafaff',1,.04001)
mirror=material('Alu_Anodized_Mirror_Polished','f6f8ff',1,.04001)
graphite=material('Alu_Anodized_Engraving','383942',.44,.32)
gold=material('Alu_Anodized_Gold','f4bd55',.82,.21)
pcb=material('PCB_Matte','1b1d22',.08,.55)
ic=material('Plastic_Matte_DRAM','272830',.12,.48)
def shader(m):return m.node_tree.nodes.get('Principled BSDF')
shader(chrome).inputs['Coat Weight'].default_value=.08
shader(chrome).inputs['Coat Roughness'].default_value=.04
# CNC profiles in the XZ plane. Curve extrusion is symmetric about the centre.
def profile(name,p,y,h,m,bevel=0):
    d=b.data.curves.new(name,'CURVE');d.dimensions='2D';d.fill_mode='BOTH'
    d.extrude=h/2;d.bevel_depth=bevel;d.bevel_resolution=2
    o=b.data.objects.new(name,d);s.collection.objects.link(o);o.location.y=y;o.rotation_euler.x=pi/2
    d.materials.append(m)
    def loop(points):
        a=d.splines.new('POLY');a.points.add(len(points)-1);a.use_cyclic_u=True
        for k,(x,z) in enumerate(points):a.points[k].co=(x,z,0,1)
    loop(p);return loop
edge=[(67.5,0),(67.5,7.5),(65.9,7.5),(65.9,10),(67.5,10),(67.5,14),(65.9,14),(65.9,17),(67.5,17),(67.5,30),(66.4,31)]
loop=profile('DDR5 keyed PCB',edge+[(-x,z) for x,z in edge[::-1]]+[(-2.05,0),(-2.05,3.5),(-1.6,4),(-.75,4),(-.3,3.5),(-.3,0)],0,1.28,pcb)
for sign in (-1,1):
    loop([(sign*66.1+.84*cos(a*tau/16),1.72+.84*sin(a*tau/16)) for a in range(16)])
    for i in range(8):box('Memory package',(-53+i*15,sign*1.19,19),(12,1.08,14),ic,.12)
    v=[];f=[]
    for i in range(144):
        x=(-64.55+i*.895 if i<70 else .33+(i-70)*.885)
        q=len(v);f.append(tuple(q+j for j in ([0,1,2,3] if sign<0 else [3,2,1,0])))
        v.extend([(x+a,sign*.66,z) for a,z in [(-.344,.18),(.344,.18),(.344,2.78),(-.344,2.78)]])
    mesh('144 contacts',v,f,gold)
# Smooth transitions at the two ends of each sloping shoulder.
def sweep(a,b,lo,hi):
    from math import log1p,exp
    def ramp(t):return 1.85*log1p(exp(t/1.85))
    return [(-63.5,lo)]+[(x,lo+(hi-lo)*(ramp(x-a)-ramp(x-b))/(b-a)) for x in [a-9+(b-a+18)*i/24 for i in range(25)]]+[(63.5,hi)]
lower=sweep(-27,-9,4.6,10)
upper=sweep(7,44,30.2,43.1)
ridge=sweep(4,22,36.7,43.15)
font=Path('/System/Library/Fonts/Supplemental/Times New Roman Italic.ttf')
face=b.data.fonts.load(str(font)) if font.exists() else b.data.fonts[0]
for side in (-1,1):
    before=set(s.objects)
    profile('Mirror foundation',[(-63.5,4.5),(63.5,4.5)]+ridge[::-1],-2.18,.76,mirror,.24)
    profile('Sculpted silver flank',lower+upper[::-1],-3.02,.57,chrome,.34)
    profile('Upper return',[(x,z+.82) for x,z in upper if x<37]+[(39,42.79)]+[(x,z-.26) for x,z in ridge[::-1] if x<32],-2.94,.42,mirror,.18)
    profile('Lower return',[(-22,4.5),(63.5,4.5)]+[(x,z-1) for x,z in lower[::-1] if x>-21],-2.92,.42,mirror,.18)
    for txt,x,z,h in [('Trident Z5',40,28,7.1),('Royal',49,22.4,6.8)]:
        b.ops.object.text_add(location=(x,-3.678,z),rotation=(pi/2,0,0))
        a=obj(txt,graphite).data;a.body=txt;a.align_x=a.align_y='CENTER';a.font=face;a.size=h;a.resolution_u=5;a.extrude=0
    if side==1:
        b.context.view_layer.update()
        for o in set(s.objects)-before:o.matrix_world=Matrix.Rotation(pi,4,'Z')@o.matrix_world
# Crystalline top with individually cut facets above a segmented diffuser.
glass=material('Glass_Smoke','78deff',.065,.043)
shader(glass).inputs['Transmission Weight'].default_value=.94
shader(glass).inputs['IOR'].default_value=1.58
colors=['7522ff','323bff','006dff','009aff','24ddff','25ffe4','45ffcf','71eaff']
leds=[]
for i,c in enumerate(colors):
    m=material('LED_ARGB',c,.05,.19)
    shader(m).inputs['Emission Color'].default_value=m.diffuse_color
    shader(m).inputs['Emission Strength'].default_value=1.42
    leds.append(m)
    box('ARGB diffuser',(-55.7+i*15.9,0,34),(15.95,4.3,5.8),m,.24)
v=[];f=[]
for i in range(47):
    for j in range(7):
        x=-63.6+127.2*i/46+(rng.uniform(-.87,.87) if 0<i<46 else 0)
        y,z=[(-2.46,35.7),(-2.52,40.3),(-1.7,42.75),(0,43.95),(1.7,42.75),(2.52,40.3),(2.46,35.7)][j]
        v.append((x,y+rng.uniform(-.19,.19),z-rng.uniform(0,1.22)))
        if i and j:
            q=i*7+j
            f.extend([(q-8,q-1,q),(q-8,q,q-7)] if rng.random()<.5 else [(q-8,q-1,q-7),(q-7,q-1,q)])
    if i:f.append((i*7-7,i*7-1,i*7+6,i*7))
f.extend([tuple(range(7)),tuple(range(328,321,-1))])
crystal=mesh('Diamond cut prism',v,f,glass)
for m in leds:crystal.data.materials.append(m)
for p in crystal.data.polygons:
    if rng.random()<.22:p.material_index=1+min(7,int((p.center.x+64)/16))
master=list(s.objects)
for sign in (-1,1):
    col=b.data.collections.new('DIMM A' if sign<0 else 'DIMM B');s.collection.children.link(col)
    for original in master:
        o=original if sign<0 else original.copy()
        if sign<0:s.collection.objects.unlink(o)
        col.objects.link(o)
        o.location.y+=-5 if sign<0 else 10
s.unit_settings.system='METRIC';s.unit_settings.scale_length=.001;s.unit_settings.length_unit='MILLIMETERS'
s.world=b.data.worlds.new('Silver studio');s.world.use_nodes=True
nodes=s.world.node_tree.nodes;links=s.world.node_tree.links
tex=nodes.new('ShaderNodeTexCoord');sep=nodes.new('ShaderNodeSeparateXYZ');ramp=nodes.new('ShaderNodeValToRGB')
rot=nodes.new('ShaderNodeVectorRotate')
rot.rotation_type='Y_AXIS';rot.inputs['Angle'].default_value=.82
links.new(tex.outputs['Normal'],rot.inputs[0]);links.new(rot.outputs[0],sep.inputs[0])
mr=nodes.new('ShaderNodeMapRange');mr.inputs[1].default_value=-1
links.new(sep.outputs['Z'],mr.inputs[0]);links.new(mr.outputs[0],ramp.inputs[0])
ramp.color_ramp.elements[0].color=(.06,.075,.12,1)
for x,y in [(.21,1.4),(.31,.04),(.43,2.6),(.5,.65),(.565,.025),(.59,.05),(.66,2.6),(.72,.035),(.86,1.8)]:
    ramp.color_ramp.elements.new(x).color=(y*.96,y*.98,y,1)
links.new(ramp.outputs[0],nodes.get('Background').inputs[0])
# Physical studio flags reflected by the metal only. Exclude from the product export.
flags=b.data.collections.new('Reflection cards')
s.collection.children.link(flags)
for x,width,brightness in [(-100,15,.025),(-88,5,3.2),(-81,3,.075),(-43,28,2.1),(-18,4,.22)]:
    mat=material('StudioCard', '191b22',0,.95)
    shader(mat).inputs['Emission Color'].default_value=(.94,.97,1,1)
    shader(mat).inputs['Emission Strength'].default_value=brightness
    mat.cycles.emission_sampling='NONE'
    card=box('Strip reflector',(x,-108,-24),(width,.25,160),mat,0)
    card.rotation_euler.y=.61
    card.visible_camera=card.visible_diffuse=card.visible_shadow=card.visible_transmission=False
    card.hide_set(True)
    flags.objects.link(card);s.collection.objects.unlink(card)
def aim(o):o.rotation_euler=(Vector((0,0,22))-o.location).to_track_quat('-Z','Y').to_euler()
for pt,power,width,height in [((-100,-110,115),155000,120,28),((90,45,120),165000,90,14),((65,-125,-24),108000,24,135)]:
    b.ops.object.light_add(type='AREA',location=pt)
    l=b.context.object;l.data.shape='RECTANGLE';l.data.energy=power;l.data.size=width;l.data.size_y=height;aim(l)
b.ops.object.camera_add(location=(160,-325,172));cam=s.camera=b.context.object;aim(cam)
cam.data.type='PERSP';cam.data.lens=93;cam.data.ortho_scale=152;cam.data.clip_end=2000
s.render.engine='CYCLES';s.cycles.samples=24;s.cycles.use_denoising=True
s.render.resolution_x=1024;s.render.resolution_y=768;s.render.film_transparent=True
b.ops.object.select_all(action='DESELECT')
for area in b.context.screen.areas:
    if area.type=='VIEW_3D':
        sp=area.spaces.active;sp.overlay.show_overlays=False;sp.shading.color_type='MATERIAL'
        sp.region_3d.view_location=(0,0,22);sp.region_3d.view_distance=215
        sp.region_3d.view_rotation=cam.rotation_euler.to_quaternion();sp.region_3d.view_perspective='ORTHO'
# Convert the lettering to outlines to keep the file portable.
for o in s.objects:
    if o.type=='FONT':o.select_set(True);b.context.view_layer.objects.active=o
b.ops.object.convert(target='MESH')
b.ops.object.select_all(action='DESELECT')
s.view_settings.look='AgX - Medium High Contrast'
b.ops.wm.save_as_mainfile(filepath=str(out/(stem+'.blend')),compress=True,copy=True)
s.render.filepath=str(out/'Royal.png')
b.ops.render.render(write_still=True)
subprocess.run(['cwebp','-quiet','-q','98',s.render.filepath,'-o',str(base/'previews'/(stem+'.webp'))],check=True)
for o in list(s.objects):
    if o.type in {'LIGHT','CAMERA'} or o.name in flags.objects:b.data.objects.remove(o,do_unlink=True)
s.unit_settings.scale_length=1
# Trim only the tessellation of the GLB bevels. Preserve all prism facets.
for part in s.objects:
    if part.type=='CURVE':part.data.bevel_resolution=1
b.ops.object.select_all(action='SELECT');b.context.view_layer.objects.active=crystal
b.ops.object.convert(target='MESH');b.ops.object.join()
o=b.context.object;o.name=stem
o.data.transform(Matrix.Scale(.001,4));o.location*=.001
with tempfile.TemporaryDirectory() as t:
    raw=t+'/raw.glb'
    b.ops.export_scene.gltf(filepath=raw,export_format='GLB')
    subprocess.run(['gltfpack','-i',raw,'-o',str(base/'models'/(stem+'.glb')),'-cc','-km','-vpf','-vp','16'],check=True)

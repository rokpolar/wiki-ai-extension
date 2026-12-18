"""Run in Blender with gltfpack and cwebp on PATH. Dimensions in mm.
https://www.noctua.at/en/products/nh-d12l-chromax-black/specifications
"""
import bpy as b
from math import pi, sin, cos, tau
from mathutils import Matrix, Vector
from pathlib import Path
import subprocess, tempfile
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from blender_rotor import split_rotor

b.ops.wm.read_factory_settings(use_empty=True)
s=b.context.scene
base=Path(__file__).resolve().parents[2]/'public'
stem='NH-D12L-chromax-black'
def material(name,h,m=.65,r=.38):
    a=b.data.materials.new('SFF_'+name)
    a.diffuse_color=tuple((v/255)**2.2 for v in bytes.fromhex(h))+(1,)
    a.use_nodes=True
    a.use_backface_culling=True
    bs=a.node_tree.nodes.get('Principled BSDF')
    for k,v in [('Base Color',a.diffuse_color),('Metallic',m),('Roughness',r)]:
        bs.inputs[k].default_value=v
    return a
black=material('Heatsink_Fin_Black','303139',.89,.32)
pipe=material('Copper_Pipe','28282b',.79,.33)
steel=material('Steel_Powder_Clip','48484b')
body=material('Plastic_Matte_Charcoal','25252a',.05,.55)
pad=material('Plastic_Matte_Rubber','181b20',0,.72)
nickel=material('Alu_Anodized_Nickel','c5bfb4',.88,.28)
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
def tube(name,pts,r,m,smooth=False):
    d=b.data.curves.new(name,'CURVE');d.dimensions='3D';d.bevel_depth=r;d.bevel_resolution=2;d.resolution_u=6;d.use_fill_caps=True
    a=d.splines.new('BEZIER' if smooth else 'POLY')
    if smooth:
        a.bezier_points.add(len(pts)-1)
        for k,p in zip(a.bezier_points,pts):
            k.co=p;k.handle_left_type=k.handle_right_type='AUTO'
    else:
        a.points.add(len(pts)-1)
        for k,p in zip(a.points,pts):k.co=(*p,1)
    o=b.data.objects.new(name,d);s.collection.objects.link(o);d.materials.append(m)
def mesh(name,v,f,m):
    d=b.data.meshes.new(name);d.from_pydata(v,[],f);d.update()
    o=b.data.objects.new(name,d);s.collection.objects.link(o);d.materials.append(m);return o
box('Cold plate',(0,0,1.5),(38,40,3),nickel,.8)
box('Soldered base',(0,0,6.4),(40,41,7),pipe,1)
box('SecuFirm2 bridge',(0,0,11),(89,13,3),steel)
for side in [-1,1]:
    x=39*side
    cyl('Mounting post',(x,0,11),2.6,17,pipe)
    cyl('Bolt',(x,0,21),4.1,3.4,steel,6)
    tube('Spring',[(x+3.6*cos(j*pi/5),3.6*sin(j*pi/5),12.5+j*.154) for j in range(47)],.63,pipe)
# The 113 mm stack runs from -49 (RAM side) to +64 (rear I/O).
for i in range(-2,3):
    a=i*6.45;x=i*22
    front=-33+(i%2)*5;rear=36+(i%2)*7
    tube('Heatpipe',[(x,front,139),(x,front,45),(.82*x,front+2,24),(a,-16,7),(a,-6,6),(a,6,6),(a,16,7),(.82*x,rear-2,24),(x,rear,45),(x,rear,139)],3,pipe,True)
    for y in (front,rear):
        b.ops.mesh.primitive_cone_add(vertices=20,radius1=3.15,radius2=2.13,depth=5.8,location=(x,y,142.1))
        obj('Pipe cap',pipe,.28)
for y0,y1 in [(-49,-17),(14,64)]:
    # Folded corners, reliefs for clip hooks and stamped edge detail.
    edge=[(-60,0),(-52,0),(-51,1.1),(-47,1.1),(-46,0),(-27,0),(-24,1),(24,1),(27,0),(46,0),(47,1.1),(51,1.1),(52,0),(60,0)]
    outline=[(x,y0+d) for x,d in edge]+[(62, y0+2),(62,y1-2)]+[(-x,y1-d) for x,d in edge]+[(-62,y1-2),(-62,y0+2)]
    n=len(outline)
    v=[(x,y,z) for z in [-.24,.24] for x,y in outline]
    faces=[list(reversed(range(n))),list(range(n,2*n))]+[(i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n)]
    template=mesh('Fin',v,faces,black)
    for i in range(38):
        o=template if not i else template.copy()
        if i:s.collection.objects.link(o)
        o.location.z=39+i*2.72
    for sign in [-1,1]:
        for y in (y0+7,y1-7):
            box('Fin return',(sign*61.3,y,89.3),(1.8,3.2,100.8),black,.26)
    b.ops.object.text_add(location=(0,(y0+y1)/2,139.92))
    o=obj('Noctua mark',steel);o.data.body='noctua';o.data.align_x='CENTER';o.data.align_y='CENTER';o.data.size=6;o.data.extrude=.04
# Round NF-A12x25r. Axial profile in the XY plane rotated into XZ.
def axial(name,r,z,h,m):
    o=cyl(name,(0,z,84),r,h,m,72);o.rotation_euler.x=pi/2
outer=[(60,-14),(60,11),(56,11),(56,-14)]
v=[(r*cos(i*tau/96),y,84+r*sin(i*tau/96)) for r,y in outer for i in range(96)]
faces=[]
for j in range(4):
    for i in range(96):
        a=j*96+i;c=((j+1)%4)*96+i
        faces.append((a,c,c-i+(i+1)%96,a-i+(i+1)%96))
mesh('Circular frame',v,faces,body)
axial('Motor',25,-2,21,body);axial('Bearing',9,-12.8,1,steel);axial('Cap',3,-13.6,.6,nickel)
for j in range(9):
    v=[];f=[]
    for i in range(23):
        t=i/22
        for k in range(13):
            u=k/12;r=24+31*t-1.4*t**8*(2*u-1)**6;a=j*tau/9+.24*t+.55*t*t+(.62-.14*t)*u
            v.append((r*cos(a),-1+(u-.5)*(16-6*t)-7*u*(1-u),84+r*sin(a)))
            q=i*13+k
            if i*k:f.append((q-14,q-1,q,q-13))
    o=mesh('Swept vane',v,f,body)
    for poly in o.data.polygons:poly.use_smooth=True
    o.modifiers.new('Skin','SOLIDIFY').thickness=1.0
for side in [-1,1]:
    for z in [43,125]:
        box('Isolator',(48*side,-1.5,z),(9,26,9),pad,1)
        tube('Stator',[(0,9.5,84),(48*side,9.5,z)],1.65,body)
    tube('Fan clip',[(side*x,y,z) for x,y,z in [(48,-14,43),(56,-14,43),(62,1,45),(62,4,68),(62,25,69),(62,29,77),(62,29,91),(62,25,99),(62,4,100),(62,1,123),(56,-14,125),(48,-14,125)]],.5,steel)
b.ops.object.select_all(action='SELECT');b.context.view_layer.objects.active=o
b.ops.object.convert(target='MESH')
split_rotor(['Motor', 'Bearing', 'Cap', 'Swept vane'], (0, -2, 84))
seen=set()
for o in s.objects:
    if o.data not in seen:
        o.data.transform(Matrix.Scale(.001,4));seen.add(o.data)
    o.location*=.001
s.unit_settings.length_unit='MILLIMETERS'
s.world=b.data.worlds.new('Studio');s.world.color=(.62,.64,.7)
def point(o):o.rotation_euler=(Vector((0,.007,.072))-o.location).to_track_quat('-Z','Y').to_euler()
for loc,power in [((.18,-.15,.24),2.7),((-.14,-.18,.1),1.45),((.1,.15,.18),2.45)]:
    b.ops.object.light_add(type='AREA',location=loc);l=b.context.object;l.data.energy=power;l.data.size=.15;point(l)
b.ops.object.camera_add(location=(.31,-.36,.23));cam=s.camera=b.context.object;point(cam)
cam.data.type='ORTHO';cam.data.ortho_scale=.277
s.render.engine='CYCLES';s.cycles.samples=10;s.cycles.use_denoising=True
s.render.resolution_x=1024;s.render.resolution_y=768;s.render.film_transparent=True
with tempfile.TemporaryDirectory() as t:
    raw=t+'/source.glb'
    b.ops.export_scene.gltf(filepath=raw,export_format='GLB')
    subprocess.run(['gltfpack','-i',raw,'-o',str(base/'models'/(stem+'.glb')),'-cc','-kn','-km','-vpf','-vp','16'],check=True)
    s.render.filepath=t+'/preview.png'
    b.ops.render.render(write_still=True)
    subprocess.run(['cwebp','-quiet','-q','94',s.render.filepath,'-o',str(base/'previews'/(stem+'.webp'))],check=True)

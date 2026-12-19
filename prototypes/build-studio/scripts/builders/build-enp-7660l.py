"""Run in Blender with gltfpack and cwebp on PATH. Dimensions in mm.
"""
import bpy as b
from math import pi, sin, cos, tau
from mathutils import Matrix, Vector
from pathlib import Path
import subprocess, tempfile
import os
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from blender_rotor import split_rotor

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
case=material('Steel_Powder_Graphite','29292d',.38,.64)
dark=material('Plastic_Matte_Black','191b20',.1,.59)
edge=material('Alu_Anodized_Shadow','242529')
blade=material('Plastic_Matte_Rotor','48484c',.25)
ink=material('Steel_Powder_Print','e6e6e8',.18)
metal=material('Alu_Anodized_Silver','929295')
perf=material('Perf_Mesh','16181d',.06)
def label(txt,p,size,rot=(0,0,0),mat=ink):
    b.ops.object.text_add(location=p,rotation=rot)
    a=obj(txt,mat).data;a.body=txt;a.size=size;a.align_x=a.align_y='CENTER';a.resolution_u=3
def mark():
    return set(s.objects)
def group(name,previous,flip=False):
    collection=b.data.collections.new(name)
    s.collection.children.link(collection)
    for o in set(s.objects)-previous:
        if flip:
            o.matrix_world=Matrix.Rotation(pi,4,'Y') @ o.matrix_world
        collection.objects.link(o)
        s.collection.objects.unlink(o)

# Enhance ENP-7660L Rev 3 p.8 and https://www.uenorth.com/power/enp-7660l
stem='Enhance-ENP-7660L'
pcb=material('PCB_Matte','23242b',.12)
cu=material('Copper_Pipe','b36632')
def sheet(name,w,h,p,rot=0,m=case,th=.8):
    global d
    d=b.data.curves.new(name,'CURVE');d.dimensions='2D';d.fill_mode='BOTH';d.extrude=th/2
    o=b.data.objects.new(name,d);s.collection.objects.link(o);o.location=p;o.rotation_euler.x=rot
    d.materials.append(m)
    loop([(-w/2,-h/2),(w/2,-h/2),(w/2,h/2),(-w/2,h/2)])
def loop(points):
    a=d.splines.new('POLY');a.points.add(len(points)-1);a.use_cyclic_u=True
    for k,(x,y) in enumerate(points):a.points[k].co=(x,y,0,1)
def slot(x,y,r,l):
    loop([(x+r*cos(i*pi/6),y+sign*(l/2-r)+r*sin(i*pi/6)) for sign,j in [(1,0),(-1,6)] for i in range(j,j+7)])
def text(t,x,y,z,h,m=ink):label(t,(x,y,z),h,(0,0,-pi/2),m)
def screw(x,y,z):
    cyl('Washer',(x,y,z),3,.6,metal,16)
    cyl('Screw',(x,y,z+.65),2.25,1,edge,16)
    for a in [0,pi/2]:box('Cross',(x,y,z+1.16),(3,.65,.1),metal,0).rotation_euler.z=a
start=mark()
box('Tray',(0,-82.5,-19.75),(81.5,165,1),case)
for side in [-1,1]:
    box('Rail',(40.25*side,-82.5,-15),(1,165,10),case)
    box('Fold',(40.25*side,-71.5,5.25),(1,143,30),case)
    box('Seam',(40.67*side,-71,-10),(.15,140,.4),dark,0)
    box('Tab',(40.6*side,-105,-12),(.3,9,5),case)
    for y,z in [(-105,-12),(-22,10)]:
        cyl('Fastener',(40.55*side,y,z),1.65,.4,edge,16).rotation_euler.y=pi/2
for side in [-1,1]:
    sheet('End lug',19,10,(side*30.75,-164.5,-14.75),pi/2)
    slot(-side*4,1,1.6,3.3)
box('Lip',(0,-164.5,-18.5),(43,1,2),case)
group('Chassis',start)
start=mark()
sheet('Slotted lid',81,142,(0,-71.5,19.85))
for i in range(14):
    for y in [-100,-116,-132]:slot(-33.8+5.2*i,y+71.5,1.32,12)
loop([(-38,51),(-3,51),(-3,69),(-38,69)])
sheet('Vented end',79.4,38.5,(0,-142.5,0),pi/2)
for i in range(14):
    for z in [-5,9]:slot(-33.8+i*5.2,z,1.3,8)
group('Vent panels',start)
start=mark()
# Nameplate and distributor tag
box('Nameplate',(19,-49,20.28),(38,86,.08),dark,0)
for x in [2,8,24,36]:box('Rule',(x,-49,20.34),(.16,82,.03),ink,0)
for y in [-8,-49,-90]:box('Rule',(19,y,20.34),(34,.16,.03),ink,0)
for x,t,h in [(31,'Enhance',6.8),(26,'ELECTRONICS CO., LTD.',1.85),(21,'MODEL NO. ENP-7660L',2.25),(17,'AC INPUT   100-240V   50/60Hz',1.8),(13,'+3.3V    +5V    +12V    -12V    +5VSB',1.65),(10,'TOTAL OUTPUT    600W',1.8),(5,'WARRANTY VOID IF REMOVED',1.65)]:
    text(t,x,-28,20.39,h)
text('CE     CCC    RoHS',30,-69,20.39,3.35)
text('SWITCHING POWER SUPPLY',21,-69,20.39,1.9)
box('Barcode',(13,-69,20.35),(9,36,.05),ink,0)
for i in range(64):
    box('Bar',(14.5,-53-i*.5,20.4),(4,.09+.08*(i*i%5),.04),dark,0)
text('ENP7660L  600W',10.6,-69,20.41,1.8,dark)
box('Distributor',(-8,-46,20.3),(12,44,.08),blade,0)
text('UeNorth',-7,-35,20.39,4)
text('www.uenorth.com',-10,-55,20.39,1.7)
group('Identification',start)
start=mark()
sheet('AC frame',81,40,(0,-.6,0),pi/2)
loop([(-20+17.4*cos(i*tau/64),17.4*sin(i*tau/64)) for i in range(64)])
loop([(7,-10),(33,-10),(33,10),(7,10)])
for x in (-36,-4):
    for z in (-16,16):slot(x,z,1.55,3.2)
for r in [7,11,15]:
    b.ops.mesh.primitive_torus_add(location=(-20,-.4,0),rotation=(pi/2,0,0),major_radius=r,minor_radius=.6,major_segments=40,minor_segments=6)
    obj('Guard',case)
for a in [pi/4,-pi/4]:
    box('Brace',(-20,-.5,0),(37,.9,1.4),case,.1).rotation_euler.y=a
sheet('Fan duct',39,39,(-20,-11,0),pi/2,dark,19)
d.splines.clear()
loop([(-19.5,-19.5),(-19.5,19.5),(-16,19.5)]+[(18*cos(i*tau/48),18*sin(i*tau/48)) for i in range(20,53)]+[(16,19.5),(19.5,19.5),(19.5,-19.5)])
cyl('Motor',(-20,-10,0),8,17,edge,40).rotation_euler.x=pi/2
for j in range(7):
    v=[];f=[]
    for i in range(11):
        for k in range(7):
            t=i/10;u=k/6;r=7.8+9.8*t;a=j*tau/7+.5*t*t+u*.89
            v.append((-20+r*cos(a),-15+10*u-6*u*(1-u),r*sin(a)))
            q=i*7+k
            if i*k:f.append((q-8,q-1,q,q-7))
    mesh('Impeller',v,f,blade).modifiers.new('Skin','SOLIDIFY').thickness=.52
sheet('Inlet collar',32,24,(20,-7,0),pi/2,dark,14)
loop([(-12,-8),(12,-8),(12,4),(8,8),(-8,8),(-12,4)])
box('Inlet back',(20,-15,0),(31,2,23),dark)
for x in (13,20,27):box('AC pin',(x,-9,3 if x==20 else -2),(1.2,11,4),metal,.15)
group('AC and 40mm fan',start)
start=mark()
box('Logic board',(0,-82,-17),(78,117,1.6),pcb)
for x in [-33,5,30]:
    box('Sink',(x,-72,-1),(2,76,33),metal)
    for i in range(14):box('Fin',(x+3,-106+5*i,6),(6,1,18),metal,0)
for x,y,r in [(-16,-44,13),(-16,-75,12),(17,-115,7),(0,-125,6),(-16,-125,6),(-30,-125,6)]:
    cyl('Electrolytic',(x,y,-1),r,30,dark,24)
    cyl('Aluminium cap',(x,y,14),r*.9,.4,metal,24)
    text('105 C',x,y,14.3,2.8,edge)
box('Transformer',(17,-74,-2),(19,28,27),edge,2)
for y in [-48,-94]:
    cyl('Ferrite',(17,y,-5),7,21,dark)
    tube('Winding',[(17+7*cos(i*pi/8),y+7*sin(i*pi/8),-14+i*.1) for i in range(176)],.77,cu)
group('Internal components',start)
start=mark()
box('Breakout',(0,-153,-14.5),(79,21,1.4),pcb)
for x in [-35,35]:screw(x,-160,-13.4)
def header(x,y,n,m,p):
    # Open socket wells, separator walls, recessed contacts
    w=n*p;h=m*p
    box('Floor',(x,y,-12.8),(w,h,2),dark,.15)
    for i in range(n+1):box('Septum',(x-w/2+i*p,y,-6.4),(.6,h+.6,11),edge,.08)
    for j in range(m+1):box('Divider',(x,y-h/2+j*p,-6.4),(w,.6,11),edge,.08)
    for i in range(n):
        for j in range(m):
            box('Contact',(x+(i-(n-1)/2)*p,y+(j-(m-1)/2)*p,-9),(.7,.7,6),metal,.1)
header(0,-149,7,2,4.2)
for x in [-22,22]:header(x,-154,2,6,3)
header(33,-149,2,2,4.2)
header(-34,-147,3,1,2.5)
for x in range(-12,0,2):
    for y in (-157,-160):cyl('Pad',(x,y,-13.72),.56,.2,metal,10)
label('Design by UENORTH',(6,-161,-13.72),1.5)
label('MB',(3,-157,-13.72),1.8)
for x,t in [(-29,'CPU & GPU'),(29,'SATA')]:text(t,x,-157,-13.71,1.4)
group('Modular interface',start)
for name,x in [('port_atx24',0),('port_gpu_pwr',22)]:
    b.ops.object.empty_add(location=(x,-149 if x==0 else -154,-1))
    b.context.object.name=name
    b.context.object.empty_display_size=3
# Native editable master, before mesh conversion and packaging.
s.unit_settings.system='METRIC'
s.unit_settings.scale_length=.001
s.unit_settings.length_unit='MILLIMETERS'
s.world=b.data.worlds.new('Softbox')
s.world.color=(.62,.64,.7)
start=mark()
def aim(o):
    o.rotation_euler=(Vector((0,-82,0))-o.location).to_track_quat('-Z','Y').to_euler()
for loc,power in [((180,-150,240),2.7),((-140,-180,100),1.45),((100,150,180),2.45)]:
    b.ops.object.light_add(type='AREA',location=loc)
    light=b.context.object
    light.data.energy=power*1e6
    light.data.size=150
    aim(light)
for name,loc in [('Exhaust view',(-370,145,310)),('Cable view',(-390,-285,385))]:
    b.ops.object.camera_add(location=loc)
    cam=s.camera=b.context.object
    cam.name=name
    aim(cam)
    cam.data.type='ORTHO'
    cam.data.ortho_scale=218
    cam.data.clip_end=2000
group('Studio',start)
s.render.engine='CYCLES'
s.cycles.samples=24
s.render.resolution_x=1024
s.render.resolution_y=768
s.render.film_transparent=True
b.ops.object.select_all(action='DESELECT')
for area in b.context.screen.areas:
    if area.type=='VIEW_3D':
        sp=area.spaces.active
        sp.overlay.show_overlays=False
        sp.shading.color_type='MATERIAL'
        sp.region_3d.view_location=(0,-82,0)
        sp.region_3d.view_distance=315
        sp.region_3d.view_rotation=cam.rotation_euler.to_quaternion()
        sp.region_3d.view_perspective='ORTHO'
folder=Path(os.environ.get('ENP_OUTPUT',Path.home()/'Enhance'))
folder.mkdir(parents=True,exist_ok=True)
b.ops.wm.save_as_mainfile(filepath=str(folder/(stem+'.blend')),compress=True,copy=True)
for part in list(s.objects):
    if part.type in {'EMPTY','CAMERA','LIGHT'}:
        b.data.objects.remove(part,do_unlink=True)
s.unit_settings.scale_length=1
b.ops.object.select_all(action='SELECT');b.context.view_layer.objects.active=s.objects[0]
b.ops.object.convert(target='MESH')
fan = split_rotor(['Motor', 'Impeller'], (-20, -10, 0))
# Bake the housing envelope including lacquer and switch relief.
b.ops.object.join()
o=b.context.object
b.ops.object.transform_apply(location=True,rotation=True,scale=True)
o.name=stem
lo=[min(v.co[i] for v in o.data.vertices) for i in range(3)]
hi=[max(v.co[i] for v in o.data.vertices) for i in range(3)]
envelope = [(81.5,-40.75),(165,-165),(40.5,-20.25)]
# Fit the shaft location to the housing without stretching the circular rotor.
for i,(width,start) in enumerate(envelope):
    fan.location[i]=start+width*(fan.location[i]-lo[i])/(hi[i]-lo[i])
    for v in o.data.vertices:
        v.co[i]=start+width*(v.co[i]-lo[i])/(hi[i]-lo[i])
seen=set()
for o in s.objects:
    if o.data not in seen:
        o.data.transform(Matrix.Scale(.001,4));seen.add(o.data)
    o.location*=.001
for name,x in [("port_atx24",0),("port_gpu_pwr",22)]:
    b.ops.object.empty_add(location=(x*.001,-.149 if x==0 else -.154,-.001));b.context.object.name=name
s.unit_settings.length_unit='MILLIMETERS'
s.world=b.data.worlds.new('Studio');s.world.color=(.62,.64,.7)
def point(o):o.rotation_euler=(Vector((0,-.082,0))-o.location).to_track_quat('-Z','Y').to_euler()
for loc,power in [((.18,-.15,.24),2.7),((-.14,-.18,.1),1.45),((.1,.15,.18),2.45)]:
    b.ops.object.light_add(type='AREA',location=loc);l=b.context.object;l.data.energy=power;l.data.size=.15;point(l)
b.ops.object.camera_add(location=(-.39,-.285,.385));cam=s.camera=b.context.object;point(cam)
cam.data.type='ORTHO';cam.data.ortho_scale=.218
s.render.engine='CYCLES';s.cycles.samples=10;s.cycles.use_denoising=True
s.render.resolution_x=1024;s.render.resolution_y=768;s.render.film_transparent=True
with tempfile.TemporaryDirectory() as t:
    raw=t+'/source.glb'
    b.ops.export_scene.gltf(filepath=raw,export_format='GLB')
    subprocess.run(['gltfpack','-i',raw,'-o',str(base/'models'/(stem+'.glb')),'-cc',"-kn","-km",'-vpf','-vp','16'],check=True)
    s.render.filepath=t+'/preview.png'
    b.ops.render.render(write_still=True)
    subprocess.run(['cwebp','-quiet','-q','97',s.render.filepath,'-o',str(base/'previews'/(stem+'.webp'))],check=True)

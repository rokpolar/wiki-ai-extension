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
# Reference https://seasonic.com/focus-gx-atx-3/ (black, 2024)
w=int(sys.argv[-1])
assert w in (750,850,1000)
stem=f'Seasonic-Focus-GX-{w}'
case=material('Steel_Powder_Graphite','353538',.42,.54)
dark=material('Plastic_Matte_Black','191b20',.1,.59)
edge=material('Alu_Anodized_Shadow','242529')
blade=material('Plastic_Matte_Rotor','48484c',.25)
ink=material('Steel_Powder_Print','e6e6e8',.18)
metal=material('Alu_Anodized_Silver','929295')
perf=material('Perf_Mesh','16181d',.06)
def label(txt,p,size,rot=(0,0,0),mat=ink):
    b.ops.object.text_add(location=p,rotation=rot)
    a=obj(txt,mat).data;a.body=txt;a.size=size;a.align_x=a.align_y='CENTER';a.resolution_u=3
    if txt in ('FOCUS','Seasonic'):
        a.shear=.24;a.offset=size*.015
front=(pi/2,0,0)
rear=(pi/2,0,pi)

box('Base seam',(0,-70,-42),(149.9,139.8,2),case)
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

for side in [-1,1]:
    side_start=mark()
    box('Folded side',(74*side,-70,0),(2,139.6,85),case,.6)
    def stripe(a,c,r=.17,m=edge):
        tube('Emboss',[(side*74.96,-70+side*y,z) for y,z in (a,c)],r,m)
    for i in range(9):
        y=-54+i*3.9
        stripe((y,-28),(y+67,26),.12+i*.04,blade)
    for a,c in zip([(-17,-28),(48,26),(55,26),(44,-28),(12,-28),(15,-21),(24,-21)],
                   [(48,26),(55,26),(44,-28),(12,-28),(15,-21),(24,-21),(45,20)]):stripe(a,c,.45)
    stripe((-60,-2),(-10,-2),.32,ink)
    stripe((-67,-36),(67,-36),.33)
    for t,y,z,h in [('FOCUS',-37,5,14),('Seasonic',-43,28,6)]:
        label(t,(75.04*side,-70+side*y,z),h,(pi/2,0,side*pi/2))
    for y in (-135,-5):
        cyl('Side bolt',(74.88*side,y,29),2.7,.6,edge,16).rotation_euler.y=pi/2
    b.context.view_layer.update()
    group('Right panel' if side==1 else 'Left panel',side_start,False)
start=mark()
# Spiral grille. Trace each louvre in the orthographic gallery view, repeat at 90 degrees.
d=b.data.curves.new('Stamped grille','CURVE');d.dimensions='2D';d.fill_mode='BOTH';d.extrude=.58
o=b.data.objects.new('Fan cover',d);s.collection.objects.link(o);o.location=(0,-70,42.28);d.materials.append(case)
def loop(points):
    a=d.splines.new('POLY');a.points.add(len(points)-1);a.use_cyclic_u=True
    for k,(x,y) in enumerate(points):a.points[k].co=(x,y,0,1)
loop([(-75,-70),(75,-70),(75,70),(-75,70)])
slots=[[(186,43),(224,43),(224,47),(191,58)],[(195,70),(273,43),(305,43),(305,50),(200,86)],
       [(205,97),(360,43),(393,43),(393,50),(210,113)],[(215,125),(413,57),(426,71),(221,142)],
       [(225,154),(439,81),(449,96),(312,144),(298,141),(284,141),(268,145),(251,155),(237,183)]]
for j in range(4):
    def xy(x,y):
        u,v=(214-y)/2.61,(291-x)/2.61
        return [(u,v),(-v,u),(-u,-v),(v,-u)][j]
    for poly in slots:
        pts=[Vector(xy(*p)) for p in poly]
        loop([p+(q-p).normalized()*.93 for i,p in enumerate(pts) for q in (pts[i-1],pts[(i+1)%len(pts)])])
    for a,c in [((185,67),(238,49)),((197,95),(336,45)),((203,122),(388,58)),((276,36),(300,28)),((364,36),(387,28))]:
        tube('Pinstripe',[(x,y*(.95 if j%2 else 1)-70,42.875) for x,y in (xy(*a),xy(*c))],.115,ink)
    x,y=xy(135,58);y-=70
    for radius,m,z in [(5.5,edge,42.88),(3.35,dark,42.96)]:
        cyl('Countersunk screw',(x,y,z),radius,.11,m)
    for a in (0,pi/2):
        box('Phillips',(x,y,43.03),(4,.75,.05),blade,0).rotation_euler.z=a
for r,z,h,m in [(20,31,19,dark),(18.5,42.9,.12,metal),(18,43,.1,edge)]:
    cyl('Fan hub' if r==20 else 'Bearing',(0,-70,z),r,h,m,64)
label('Seasonic',(0,-70,43.08),6)
for k in (-1,1):
    for i in (0,1):
        tube('S crest',[(k*x,-70+k*(y+4*i),43.08) for x,y in [(-12,6),(-6,3),(6,10),(10,8)]],.7,ink)
group('Stamped cover and badge',start)
start=mark()
for j in range(9):
    v=[];f=[]
    for i in range(13):
        t=i/12
        for k in range(9):
            u=k/8;r=19+47*t-3*t**6*(2*u-1)**4;a=j*tau/9+.6*t*t+(.81-.25*t)*u
            v.append((r*cos(a),-70+r*sin(a),24+14*u-8*u*(1-u)))
            q=i*9+k
            if i*k:f.append((q-10,q-1,q,q-9))
    o=mesh('135 mm rotor',v,f,blade)
    for p in o.data.polygons:p.use_smooth=True
    o.modifiers.new('Skin','SOLIDIFY').thickness=.84
group('Fan and heatsink',start)
# Component layout referenced from the official open chassis view, dimensions estimated.
start=mark()
pcb=material('PCB_Matte','242829',.08)
cu=material('Copper_Pipe','bb6a38',.78)
sleeve=material('Plastic_Matte_Bulk','604445',.14)
fin=material('Heatsink_Fin_Nickel','92999f',.72)
blue=material('Plastic_Matte_Blue','3764ab',.1)
box('Main PCB',(0,-70,-37),(142,129,2),pcb)
box('Output PCB',(0,-128,-10),(138,2,52),pcb)
box('Power stage',(67,-71,-10),(2,102,52),pcb)
box('Control board',(-66,-88,-10),(2,70,49),pcb)
for i in range(24):
    for z in (-26,-22,7,11):
        box('Solder joint',(-58+5*i,-126.5,z),(1.6,1.2,1.6),metal,0)
for i in range(12):
    for z in (-24,3,9):
        box('Solder pad',(-64.8,-118+i*5.4,z),(.9,1.5,1.5),metal,0)
for y in (-94,-48):
    box('Rectifier rail',(62,y,-9),(7,39,44),edge)
    for i in range(13):
        box('OptiSink',(55,y-18+3*i,4),(11,1.2,20),fin,0)
for x in (-19,5):
    box('Thermal tower',(x,-79,-13),(2,27,46),fin)
    for dy in (-10,10):
        box('Fork',(x,-79+dy,14),(2,7,9),fin)
box('Transformer windings',(27,-86,-15),(34,28,41),dark,3)
for z in (-31,3):
    box('Ferrite core',(27,-86,z),(38,24,8),edge,.9)
for x in (10,44):
    box('Ferrite leg',(x,-86,-14),(4,24,34),edge)
label('S E A S O N I C',(27,-86,7.1),3)
def cap(x,y,r,h,m):
    cyl('Capacitor sleeve',(x,y,-36+h/2),r,h,m,32 if r>10 else 12)
    cyl('Vent cap',(x,y,-36+h),r*.88,.6,metal,24 if r>10 else 12)
    for a in (pi/4,-pi/4):
        box('Score',(x,y,h-35.64),(1.27*r,.27,.09),edge,0).rotation_euler.z=a
cap(30,-34,16,54,sleeve)
label('400V 820uF',(30,-17.9,-6),4,rear)
for x in (-49,-37,-25,-13,0,13,26,39,52):
    cap(x,-116,5,40,dark)
for x,y in [(-10,-54),(-26,-57),(-38,-58),(-51,-58),(4,-42)]:
    cap(x,y,5,38,sleeve if x==-26 else ink)
for y in (-78,-99):
    cyl('Choke core',(-43,y,-23),9,23,dark,20)
    tube('Copper winding',[(-43+9*cos(i*tau/16),y+9*sin(i*tau/16),-34+i*.124) for i in range(177)],.96,cu)
for x in (-54,-36,-18):
    box('Input filter',(x,-33,-25),(14,16,21),edge,1)
for i,m in enumerate((blue,dark,edge)):
    tube('Wire loom',[(-51+i*5,-4,-10),(-50+i*5,-19,2),(-60+i*4,-37,1),(-58+i*5,-50,-31)],1.65,m,True)
group('Internal electronics',start)
start=mark()
# The editable sheet has actual through openings. Studio uses a flat perf surface.
d=b.data.curves.new('Perforated sheet','CURVE')
d.dimensions='2D';d.fill_mode='BOTH';d.extrude=.75
sheet=b.data.objects.new('Vented steel',d)
s.collection.objects.link(sheet);sheet.location=(0,-.95,0)
sheet.rotation_euler.x=pi/2;d.materials.append(case)
loop([(-74.85,-42.5),(74.85,-42.5),(74.85,42.5),(-74.85,42.5)])
mounts=[(-69,-37),(69,-37),(-69,37),(45,37)]
for x,z in mounts:
    loop([(x+2*cos(k*tau/20),z+2*sin(k*tau/20)) for k in range(20)])
v=[];f=[]
for j in range(20):
    for i in range(38):
        x=-69+i*3.65+1.825*(j%2);z=-36+j*3.74
        if (x<0 and -24<z<4) or (x<-18 and 1<z<21):continue
        if any((x-u)**2+(z-h)**2<24 for u,h in mounts):continue
        cell=[(x+1.83*sin(k*tau/6),z+2.04*cos(k*tau/6)) for k in range(6)]
        loop(cell)
        f.append(tuple(range(len(v),len(v)+6)))
        v.extend((u,-.16,h) for u,h in cell)
vent_v,vent_f=v,f
box('AC bezel',(-35,-.56,-10),(66,1,23),edge)
box('IEC flange',(-51,-.23,-10),(30,.4,22),case,.18)
mesh('IEC recess',[(x,0,z) for x,z in [(-63,-18),(-63,-6),(-59,-2),(-43,-2),(-39,-6),(-39,-18)]],[(0,1,2,3,4,5)],perf)
for x in [-58,-51,-44]:
    box('Blade contact',(x,.16,-8 if x==-51 else -12),(1,.32,5),metal,.12)
for x in [-27,-10]:
    box('Switch collar',(x,-.16,-10),(14,.42,19),dark,.2)
    box('Switch',(x,-.23,-10),(10,1.26,15 if x==-27 else 10),blade)
label('I',(-27,.43,-7),3,rear)
label('O',(-27,.43,-13),3,rear)
label('HYBRID MODE',(-10,.08,-18),1.6,rear)
box('Name plate',(-44,-.29,10),(48,.6,17),edge,.28)
label('Seasonic',(-44,.04,10),7,rear)
group('AC inlet and exhaust',start)
start=mark()
# Modular face, normal -Y. Keyed receptacles and latches.
box('Modular face',(0,-137.5,0),(149.6,3,85.6),case)
def socket(x,z,n,pitch=4.2):
    box('Header',(x,-139.26,z),(pitch*n+1.3,1.16,10.6),edge,.26)
    box('Lock',(x,-139.48,z-7),(4.4,.92,4.6),dark,.15)
    for i in range(n):
        for j in [-1,1]:
            u=x+pitch*(i-(n-1)/2);h=z+j*pitch/2;r=pitch*.415
            c=r*.6 if (i+j//2)%2 else 0
            mesh('Key',[(u+a,-139.9,h+b) for a,b in [(-r,-r),(r,-r),(r,r-c),(r-c,r),(-r+c,r),(-r,r-c)]],[(0,1,2,3,4,5)],perf)
            box('Terminal',(u,-139.93,h),(.56,.12,.68),metal,0)
socket(-49,18,6,3)
for i in range(4):
    box('Sense contact',(-52+i*2,-139.92,14),(.8,.12,.6),metal,0)
for x,n in [(-28,4),(-9,4),(12,5),(44,9)]:socket(x,18,n)
for x in ([-28,-9,10] if w!=750 else [-9,10]):socket(x,-6,4)
for x in (27,42,57):socket(x,-6,3)
for x,z,t in [(-49,28,'PCIe'),(-19,28,'CPU / PCIe'),(34,28,'MB'),(1 if w==750 else -9,-17,'CPU / PCIe'),(43,-17,'Peripheral - SATA / Molex')]:
    label(t,(x,-139.09,z),3,front)
for z in (24,-13):
    box('Guide',(2 if z==24 else (31 if w==750 else 14),-139.08,z),(126 if z==24 else (66 if w==750 else 101),.08,.27),ink,0)
for x in (-37,24):
    cyl('Panel screw',(x,-139.42,4),2.6,.78,dark).rotation_euler.x=pi/2
label('FOCUS',(41,-139.1,-31),11,front)
label('Seasonic',(-43,-139.1,-31),8,front)
b.context.view_layer.update()
group('Modular sockets',start,True)
for part in b.data.collections['Modular sockets'].objects:
    if part.type=='FONT':
        part.rotation_euler=front
for name,x in [('port_atx24',-34),('port_gpu_pwr',49)]:
    b.ops.object.empty_add(location=(x,-140,-18))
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
    o.rotation_euler=(Vector((0,-70,0))-o.location).to_track_quat('-Z','Y').to_euler()
for loc,power in [((180,-150,240),2.7),((-140,-180,100),1.45),((100,150,180),2.45)]:
    b.ops.object.light_add(type='AREA',location=loc)
    light=b.context.object
    light.data.energy=power*1e6
    light.data.size=150
    aim(light)
for name,loc in [('Exhaust view',(-255,285,280)),('Cable view',(250,-420,320))]:
    b.ops.object.camera_add(location=loc)
    cam=s.camera=b.context.object
    cam.name=name
    aim(cam)
    cam.data.type='ORTHO'
    cam.data.ortho_scale=269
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
        sp.region_3d.view_location=(0,-70,0)
        sp.region_3d.view_distance=315
        sp.region_3d.view_rotation=cam.rotation_euler.to_quaternion()
        sp.region_3d.view_perspective='ORTHO'
folder=Path(os.environ.get('FOCUS_OUTPUT',Path.home()/'Seasonic'))
folder.mkdir(parents=True,exist_ok=True)
b.ops.wm.save_as_mainfile(filepath=str(folder/(stem+'.blend')),compress=True,copy=True)
b.data.objects.remove(sheet,do_unlink=True)
box('Exhaust',(0,-1.2,0),(149.7,2,85),case)
mesh('Honeycomb print',vent_v,vent_f,perf)
for x,z in mounts:
    cyl('Mount',(x,-.2,z),2,.4,dark).rotation_euler.x=pi/2
for part in list(s.objects):
    if part.type in {'EMPTY','CAMERA','LIGHT'}:
        b.data.objects.remove(part,do_unlink=True)
s.unit_settings.scale_length=1
b.ops.object.select_all(action='SELECT');b.context.view_layer.objects.active=s.objects[0]
b.ops.object.convert(target='MESH')
fan = split_rotor(['135 mm rotor', 'Fan hub'], (0, -70, 31))
# Bake the housing envelope including lacquer and switch relief.
b.ops.object.join()
o=b.context.object
b.ops.object.transform_apply(location=True,rotation=True,scale=True)
o.name=stem
lo=[min(v.co[i] for v in o.data.vertices) for i in range(3)]
hi=[max(v.co[i] for v in o.data.vertices) for i in range(3)]
envelope = [(150,-75),(140,-140),(86,-43)]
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
for name,x in [("port_atx24",-34),("port_gpu_pwr",49)]:
    b.ops.object.empty_add(location=(x*.001,-.14,-.018));b.context.object.name=name
s.unit_settings.length_unit='MILLIMETERS'
s.world=b.data.worlds.new('Studio');s.world.color=(.62,.64,.7)
def point(o):o.rotation_euler=(Vector((0,-.07,0))-o.location).to_track_quat('-Z','Y').to_euler()
for loc,power in [((.18,-.15,.24),2.7),((-.14,-.18,.1),1.45),((.1,.15,.18),2.45)]:
    b.ops.object.light_add(type='AREA',location=loc);l=b.context.object;l.data.energy=power;l.data.size=.15;point(l)
b.ops.object.camera_add(location=(.25,-.42,.32));cam=s.camera=b.context.object;point(cam)
cam.data.type='ORTHO';cam.data.ortho_scale=.269
s.render.engine='CYCLES';s.cycles.samples=10;s.cycles.use_denoising=True
s.render.resolution_x=1024;s.render.resolution_y=768;s.render.film_transparent=True
with tempfile.TemporaryDirectory() as t:
    raw=t+'/source.glb'
    b.ops.export_scene.gltf(filepath=raw,export_format='GLB')
    subprocess.run(['gltfpack','-i',raw,'-o',str(base/'models'/(stem+'.glb')),'-cc',"-kn","-km",'-vpf','-vp','16'],check=True)
    s.render.filepath=t+'/preview.png'
    b.ops.render.render(write_still=True)
    subprocess.run(['cwebp','-quiet','-q','97',s.render.filepath,'-o',str(base/'previews'/(stem+'.webp'))],check=True)

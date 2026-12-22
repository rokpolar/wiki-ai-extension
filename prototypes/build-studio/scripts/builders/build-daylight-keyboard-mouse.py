"""Daylight desk inputs. Model in millimetres, bake to metres before export."""
import bpy, bmesh, subprocess, shutil
from math import sin,cos,pi,tan,radians,exp
from mathutils import Vector
from pathlib import Path

root=Path(__file__).resolve().parents[2]
proof=Path('/Users/rokpolar/.paseo-agy-acp/Antigravity 2/antigravity-cli/brain/a555a8dc-159a-4afb-8351-41cbf79d2399/scratch/verify_daylight_inputs')
proof.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene=bpy.context.scene

def material(name,color,rough=.5,metal=0):
    m=bpy.data.materials.new(name)
    m.use_nodes=True
    p=m.node_tree.nodes['Principled BSDF'].inputs
    p['Base Color'].default_value=[((v/255+.055)/1.055)**2.4 for v in bytes.fromhex(color)]+[1]
    p['Roughness'].default_value=rough
    p['Metallic'].default_value=metal
    return m

case=material('Anodized frame','181a1f',.38,.55)
pbt=material('PBT','1c1e24',.56)
ink=material('Double shot ivory','eeeae1')
rubber=material('Elastomer','0c0d10',.72)
shell=material('Satin shell','191c22',.48)
trim=material('Graphite','30343b',.36,.32)
gap=material('Recess','060709',.8)
objects=[]

def mesh(mat,verts,faces,sharp=.75):
    data=bpy.data.meshes.new(mat.name)
    data.from_pydata(verts,[],faces)
    bm=bmesh.new()
    bm.from_mesh(data)
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    for f in bm.faces:f.smooth=True
    for e in bm.edges:e.smooth=e.calc_face_angle(0)<sharp
    bm.to_mesh(data)
    bm.free()
    obj=bpy.data.objects.new(mat.name,data)
    scene.collection.objects.link(obj)
    data.materials.append(mat)
    objects.append(obj)
    return obj

def loft(mat,rings,sharp=.75,loop=False):
    n=len(rings[0])
    total=len(rings)*n
    faces=[]
    for i in range(total if loop else total-n):
        j=i+1 if (i+1)%n else i+1-n
        faces.append((i,j,(j+n)%total,(i+n)%total))
    if not loop:faces.extend([list(range(n)),list(range(total-n,total))])
    return mesh(mat,sum(rings,[]),faces,sharp)

def rect(w,d,r,k=3):
    return [((w/2-r)*sx+r*cos(a),(d/2-r)*sy+r*sin(a))
            for i,(sx,sy) in enumerate([(1,1),(-1,1),(-1,-1),(1,-1)])
            for j in range(k+1) for a in [(i+j/k)*pi/2]]

def pad(mat,x,y,w,d,r,z,h):
    return loft(mat,[[(x+a,y+b,t) for a,b in rect(w,d,r,5)] for t in [z,z+h]])

def active(o):
    bpy.ops.object.select_all(action='DESELECT')
    o.select_set(True)
    bpy.context.view_layer.objects.active=o

def port(body,x,y,z):
    def plug(mat,w,h,r,start,end):
        return loft(mat,[[(x+a,t,z+b) for a,b in rect(w,h,r,6)] for t in [start,end]])
    cutter=plug(gap,10,4.3,2,y-4,y+3)
    active(body)
    mod=body.modifiers.new('Socket','BOOLEAN')
    mod.operation='DIFFERENCE'
    mod.object=cutter
    bpy.ops.object.modifier_apply(modifier=mod.name)
    objects.remove(cutter)
    bpy.data.objects.remove(cutter,do_unlink=True)
    plug(gap,9.99,4.29,2,y-4.1,y-2.3)
    plug(trim,6.7,.82,.37,y-3,y-.85)

font=bpy.data.fonts.load('/System/Library/Fonts/Supplemental/Arial Bold.ttf')
def label(s,x,y,z,angle):
    if not s:return
    c=bpy.data.curves.new('Legend','FONT')
    c.body=s
    c.font=font
    c.align_x=c.align_y='CENTER'
    c.size=5 if len(s)==1 else 3.35
    c.resolution_u=2
    o=bpy.data.objects.new('Legend',c)
    scene.collection.objects.link(o)
    # Allow for meshopt position quantization on both cap and legend.
    o.location=(x,y,z+.18)
    o.rotation_euler.x=angle
    c.materials.append(ink)
    active(o)
    bpy.ops.object.convert(target='MESH')
    objects.append(bpy.context.object)

slope=tan(radians(6.5))
def keyboard():
    for x in [-129,129]:
        for y in [-46,46]:pad(rubber,x,y,34,9,4,0,2)
    def rim(w,d,r,z,m=slope):
        return [(a,b,z+b*m+(4.3 if m else 0)) for a,b in rect(w,d,r,7)]
    body=loft(case,[rim(305,103,5,1.5,0),rim(308,106,6,3,0),
        rim(314,112,6,16.4),rim(313.6,111.6,5.8,17),
        rim(312.4,110.4,5.2,17.4),rim(304,97,3,17.4),
        rim(303,96,2.5,16.9),rim(303,96,2.5,13)],.6)
    port(body,-119,55,19.3)
    loft(gap,[rim(302,95,2,12.9),rim(302,95,2,13.2)])
    rows=[
    ['Esc',*'1234567890-=',('Backspace',2),'Del'],
    [('Tab',1.5),*'QWERTYUIOP[]',('\\',1.5),'PgUp'],
    [('Caps',1.75),*"ASDFGHJKL;'",('Enter',2.25),'PgDn'],
    [('Shift',2.25),*'ZXCVBNM,./',('Shift',1.75),'↑'],
    [('Ctrl',1.25),('Mod',1.25),'Alt',('',6.25),'Alt','Fn','Ctrl','←','↓','→']]
    assert sum(map(len,rows))==67
    for i,row in enumerate(rows):
        y=(2-i)*19
        pos=-8
        for key in row:
            s,u=key if isinstance(key,tuple) else (key,1)
            if s=='←':pos=5
            x=(pos+u/2)*18.75
            pos+=u
            w=u*18.75-1
            angle=radians([.5,3,7,11,12][i])
            top=29.2+y*slope+[.4,0,-.25,0,.35][i]
            rings=[]
            for inset,h,r in [(0,None,1.6),(1.85,-.85,1.65),(2.12,-.26,1.45),(2.65,0,1.15)]:
                rings.append([(x+a,y+b,18.3+(y+b)*slope if h is None else top+h+b*tan(angle))
                              for a,b in rect(w-2*inset,18-2*inset,r)])
            loft(pbt,rings,.87)
            label(s,x,y,top,angle)

def mouse():
    # Transverse stations from tail to nose. Narrow the waist under the thumb.
    stations=[(-61.03515625,3,6),(-60,10,10),(-58,16,15),(-55,21,20),
        (-50,26,26),(-44,29.4,31.2),(-37,31,35.3),(-30,31.5,38),
        (-22,31.2,39.6),(-15,30.5,40),(-8,29.6,39.6),(0,28.8,38.3),
        (8,28.35,36.1),(16,28.3,33.5),(24,28.7,30.7),(32,29.3,28.2),
        (40,29.7,26),(47,29.4,24.3),(52,28,23),(56,25.3,21.8),
        (58.5,21.7,20.5),(60,16,19),(60.8,10,17),(61.03515625,7,15)]
    rings=[]
    for y,w,h in stations:
        a=h-1
        half=[(0,1),(.28,.996),(.5,.981),(.66,.958),(.78,.92),(.87,.863),
              (.94,.78),(.98,.68),(1,.56),(.997,.44),(.981,.31),
              (.967,.18),(.95,.095),(.92,.04),(.86,0)]
        ring=[(x*w,y,1+z*a) for x,z in half]
        rings.append(ring+[(-x,b,z) for x,b,z in ring[:0:-1]])
    body=loft(shell,rings,1.25)
    # Keep the original continuous shell normals across the boolean boundaries.
    source=body.copy()
    source.data=body.data.copy()
    scene.collection.objects.link(source)
    port(body,0,61,8)
    def cut(tool):
        active(body)
        m=body.modifiers.new('Panel split','BOOLEAN')
        m.operation='DIFFERENCE'
        m.object=tool
        bpy.ops.object.modifier_apply(modifier=m.name)
        objects.remove(tool)
        bpy.data.objects.remove(tool,do_unlink=True)
    cut(pad(gap,0,35,.82,66,.39,13,33))
    cut(pad(gap,0,33,8.4,23,4,18,28))
    cut(pad(gap,0,2,70,.58,.25,19,25))
    bm=bmesh.new()
    bm.from_mesh(body.data)
    for e in bm.edges:e.smooth=e.calc_face_angle(0)<.72
    for f in bm.faces:f.smooth=True
    bm.to_mesh(body.data)
    bm.free()
    # Transfer only to exterior vertices, preserving sharp socket walls.
    from mathutils.bvhtree import BVHTree
    from mathutils.geometry import barycentric_transform
    ref=source.data
    ref.calc_loop_triangles()
    coords=[v.co for v in ref.vertices]
    tris=[t.vertices[:] for t in ref.loop_triangles]
    tree=BVHTree.FromPolygons(coords,tris,all_triangles=True)
    normals=[]
    for loop in body.data.loops:
        co=body.data.vertices[loop.vertex_index].co
        pt,n,index,d=tree.find_nearest(co)
        normal=body.data.corner_normals[loop.index].vector.copy()
        if d<.12 and normal.dot(n)>.7:
            normal=barycentric_transform(pt,*[coords[i] for i in tris[index]],
                *[ref.vertices[i].normal for i in tris[index]]).normalized()
        normals.append(normal)
    body.data.normals_split_custom_set(normals)
    bpy.data.objects.remove(source,do_unlink=True)
    # Dark floor visible through the button gaps
    pad(gap,0,32,.8,55,.35,13.1,2)
    pad(gap,0,33,8.38,22.98,4,18.1,2)
    ptfe=material("Dark PTFE","15161a",.29)
    for y in [-37,39]:pad(ptfe,0,y,43,13,6,0,1.15)
    for y in [0,15]:
        loft(trim,[[(-x,y+b,18+a-b*.21) for a,b in rect(4.3,14,2,5)]
                   for x in [25,29.7,30.1]])
    def wheel(mat,profile,n=48):
        loft(mat,[[(x,33+r*cos(i*2*pi/n),24+r*sin(i*2*pi/n))
                   for i in range(n)] for x,r in profile])
    wheel(trim,[(-3.5,6.6),(3.5,6.6)])
    wheel(rubber,[(-3.25,7),(-2.7,7.8),(2.7,7.8),(3.25,7)])
    for i in range(36):
        a=i*pi/18
        loft(rubber,[[(x,33+r*cos(a+t),24+r*sin(a+t)) for t,r in
            [(-.05,7.72),(-.03,8.02),(.03,8.02),(.05,7.72)]] for x in [-2.55,2.55]])

def export(name):
    groups={}
    for o in objects:groups.setdefault(o.data.materials[0],[]).append(o)
    for mat,group in groups.items():
        active(group[0])
        for o in group:o.select_set(True)
        if len(group)>1:bpy.ops.object.join()
        obj=bpy.context.object
        bpy.ops.object.transform_apply(location=True,rotation=True,scale=True)
        obj.scale=(.001,)*3
        bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
        obj.name=obj.data.name="DL_"+mat.name.replace(" ","_")
    objects.clear()
    path=root/'public/models'/('Daylight-'+name+'.glb')
    bpy.ops.export_scene.gltf(filepath=str(path),export_yup=True,
        export_meshopt_compression_enable=True,export_materials='EXPORT')
    subprocess.run([shutil.which('node') or '/opt/homebrew/bin/node','--input-type=module','-e',"""
import fs from 'node:fs'
import {MeshoptDecoder} from 'meshoptimizer'
import {GLTFLoader} from 'three/examples/jsm/loaders/GLTFLoader.js'
import {Box3} from 'three'
const buf=fs.readFileSync(process.argv[1])
const g=await new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).parseAsync(buf.buffer.slice(buf.byteOffset,buf.byteOffset+buf.length),'')
let count=0
g.scene.traverse(o=>{if(o.isMesh){count+=o.geometry.index.count/3;console.log(o.name)}})
console.log(buf.length,count,g.parser.json.extensionsRequired,new Box3().setFromObject(g.scene,true))
""",str(path)],cwd=root,check=True)

def render(name,eye,width,z):
    def point(obj):
        obj.rotation_euler=(Vector((0,0,z))-obj.location).to_track_quat('-Z','Y').to_euler()
    bpy.ops.object.camera_add(location=eye)
    cam=scene.camera=bpy.context.object
    point(cam)
    cam.data.type='ORTHO'
    cam.data.ortho_scale=width
    cam.data.clip_start=.001
    scene.render.filepath=str(proof/(name+'.png'))
    bpy.ops.render.render(write_still=True)

def studio():
    bpy.ops.mesh.primitive_plane_add(size=10)
    bpy.context.object.data.materials.append(material('Stone','bcb8b1',.9))
    scene.world=bpy.data.worlds.new('Day')
    scene.world.color=(.38,.4,.44)
    for pos,size,power in [((-.31,.12,.36),.32,5),((.25,.3,.19),.19,3),((.03,-.35,.32),.4,2)]:
        bpy.ops.object.light_add(type='AREA',location=pos)
        o=bpy.context.object
        o.data.energy=power
        o.data.size=size
        o.rotation_euler=(-Vector(pos)).to_track_quat('-Z','Y').to_euler()
    scene.render.engine='CYCLES'
    scene.cycles.samples=6
    scene.cycles.use_denoising=True
    scene.render.resolution_percentage=100
    scene.render.resolution_x=1440
    scene.render.resolution_y=850

keyboard()
export('Compact-Keyboard')
studio()
render('keyboard_front_34',(.26,-.47,.32),.38,.016)
render('keyboard_top',(0,0,.55),.35,.016)
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete()
for data in list(bpy.data.meshes):
    if not data.users:bpy.data.meshes.remove(data)
mouse()
export('Wireless-Mouse')
studio()
render('mouse_front_34',(-.34,.37,.27),.172,.018)

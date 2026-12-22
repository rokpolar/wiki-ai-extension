"""Daylight controller. Local coordinates in mm, X right, Y up the face, Z outward."""
import bpy, bmesh, subprocess, random
from math import sin, cos, pi, radians
from mathutils import Vector
from pathlib import Path

root=Path(__file__).resolve().parents[2]
output=root/'public/models/Daylight-Gamepad-Dock.glb'
views=Path('/Users/rokpolar/.paseo-agy-acp/Antigravity 2/antigravity-cli/brain/a555a8dc-159a-4afb-8351-41cbf79d2399/scratch/verify_daylight_gamepad')
views.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene=bpy.context.scene

def finish(name,h,r,metal=0):
    m=bpy.data.materials.new(name)
    m.use_backface_culling=True
    p=m.node_tree.nodes['Principled BSDF'].inputs
    rgb=[int(h[i:i+2],16)/255 for i in (0,2,4)]
    p['Base Color'].default_value=(*[((v+.055)/1.055)**2.4 for v in rgb],1)
    p['Roughness'].default_value=r
    p['Metallic'].default_value=metal
    if name=='Pilot':
        p['Emission Color'].default_value=(1,.79,.52,1)
        p['Emission Strength'].default_value=3
    return m

ivory=finish('Porcelain','e8e9e6',.44)
grip=finish('Graphite grain','232730',.62)
dock=finish('Carbon','1b1e25',.56)
rubber=finish('Elastomer','15171b',.76)
key=finish('Obsidian','20232a',.21)
slate=finish('Basalt','383d45',.39)
alloy=finish('Satin nickel','989fa7',.34,.84)
black=finish('Shadow','090a0d',.52)
pilot=finish('Pilot','ffebcd',.32)

c,s=cos(radians(25)),sin(radians(25))
def face(x,y,z):
    return x,9+s*y-c*z,91+c*y+s*z

def loft(name,m,rows,transform=face,sub=False,smooth=True):
    n=len(rows[0])
    vertices=[tuple(t*.001 for t in transform(*p)) for row in rows for p in row]
    end=len(vertices)-n
    faces=[(i+j,i+(j+1)%n,i+n+(j+1)%n,i+n+j) for i in range(0,end,n) for j in range(n)]
    faces.extend([tuple(reversed(range(n))),tuple(range(end,end+n))])
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(vertices,[],faces)
    obj=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    mesh.materials.append(m)
    bm=bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    bm.to_mesh(mesh)
    bm.free()
    for f in mesh.polygons:
        f.use_smooth=smooth and (sub or len(f.vertices)==4)
    if sub:
        obj.modifiers.new('Fairing','SUBSURF').levels=1
        obj.modifiers[0].render_levels=1
    return obj

# Sections run across the bridge and roll backwards into the palm lobes.
stations=[(0,32,-29,1),(20,32,-29,1),(30,33,-31,1),(37,33,-42,1),
 (46,32,-69,1),(54,29,-77,1),(61,23,-78,.97),(68,13,-75,.86),
 (73,-5,-68,.69),(77,-26,-60,.4),(78,-36,-51,.16)]
stations=[(-x,a,b,w) for x,a,b,w in stations[:0:-1]]+stations
for front in (True,False):
    rows=[]
    for x,a,b,w in stations:
        h=a-b
        profile=[(0,0),(.005,4),(.04,11),(.115,15),(.24,16.5),(.5,16.5),
                 (.76,16.5),(.89,15),(.96,11),(.995,4),(1,0)]
        row=[]
        for t,z in profile:
            y=a-t*h
            sweep=max(0,-y-24)**1.4*.084
            depth=(z if front else -z*(1.08+.32*t)) * w
            row.append((x,y,depth-sweep+(.12 if front else -.12)))
        row.extend([(x,b+1,-max(0,-b-24)**1.4*.084),(x,a-1,0)])
        rows.append(row)
    loft('Faceplate' if front else 'Palm shell',ivory if front else grip,rows,sub=True)

def dial(name,m,x,y,profile,n=24,transform=face):
    loft(name,m,[[(x+r*cos(2*pi*i/n),y+r*sin(2*pi*i/n),z) for i in range(n)] for r,z in profile],transform)

for side,x,y in [('Left',-42,6),('Right',23,-11)]:
    dial(side+' socket',black,x,y,[(13,12),(13,16.6),(12.4,17.3),(10,17.5),(9,17)],32)
    dial(side+' pivot',slate,x,y,[(9.9,16),(9.5,18),(7,20.6),(5,21.5),(4.7,26)],28)
    dial(side+' stick',rubber,x,y,[(5,24),(8.7,25.6),(9.3,26.6),(9.5,29.4),(9,30.3),(7.6,30.5),(6.5,29.6),(4,29),(1,28.8)],32)
for i in range(4):
    x,y=43+12*cos(i*pi/2),6+12*sin(i*pi/2)
    dial('Key bezel',black,x,y,[(5.6,12),(5.6,16.6),(5.2,17)])
    dial('Action',key,x,y,[(4.85,16),(4.85,19.3),(4.45,20.4),(3.6,20.9),(1,21.2)])
for x in (-12,12):
    dial('Utility',slate,x,6,[(3.4,15),(3.4,17.3),(2.9,18),(2,18)],20)
dial('Home bezel',alloy,0,18,[(6,14),(6,16.7),(5.6,17.5),(4.9,17.5)],32)
dial('Home',dock,0,18,[(4.8,16),(4.8,17.7),(4.4,18.2),(2,18.3)],32)
dial('Navigation well',black,-22,-11,[(13,11),(13,16.4),(12.6,16.9)],32)
cross=[(x*cos(a)-y*sin(a),x*sin(a)+y*cos(a)) for a in [0,pi/2,pi,3*pi/2] for x,y in [(4,4),(4,10.6),(3,11.6),(-3,11.6),(-4,10.6)]]
loft('Directional rocker',slate,[[(-22+x*k,-11+y*k,z+max(0,abs(x)-4,abs(y)-4)*lift) for x,y in cross] for k,z,lift in [(1,16,0),(1,19,.25),(.91,19.6,.25),(.70,19.6,0)]],smooth=False)

def rounded(x,y,w,h,r,z,n=5):
    return [(x+u*(w-r)+r*cos(a),y+v*(h-r)+r*sin(a),z)
            for j,(u,v) in enumerate([(1,1),(-1,1),(-1,-1),(1,-1)])
            for i in range(n) for a in [(j+i/(n-1))*pi/2]]
for sign in [-1,1]:
    def shoulder(x,y,z):
        return face(sign*(40+x),y-.27*x,z)
    loft('Bumper',dock,[rounded(0,y,w,h,3,z,3) for y,w,h,z in [(28,15,5,8),(29,16,6,6),(29,16,6,-3),(28,15,5,-5)]],shoulder,True)
    loft('Trigger',slate,[rounded(0,y,w,h,4,z,3) for y,w,h,z in [(23,13,9,-4),(23,14,11,-7),(23,14,11,-20),(24,12,9,-29),(27,10,6,-34),(27,9,5,-35)]],shoulder,True)

def world(x,y,z): return x,y,z
def base(name,m,levels):
    loft(name,m,[rounded(0,y,w,h,r,z,8) for z,y,w,h,r in levels],world)
base('Non-slip sole',rubber,[(0,0,53,54,17),(1.8,0,53,54,17)])
base('Charging saddle',dock,[(1.6,0,54,55,17),(2.4,0,56,57,18),(4,0,56.5,57.5,18),
 (9,0,56,57,18),(13,-1,53,55,18),(20,-4,46,49,16),(46,-12,32,35,13),
 (60,-17,26,27,11),(64,-18,24,24,10),(66,-18,21,21,9)])
dial('Pilot light',pilot,0,7,[(1.25,56),(1.25,57.6),(.9,57.95)],16,lambda x,y,z:(x,-z,y))
for name,m,w,h,d in [('USB surround',slate,5.7,2.4,57.65),('USB cavity',black,5.1,1.93,57.8),('USB tongue',dock,3.6,.58,57.95)]:
    loft(name,m,[rounded(0,7,w,h,h*.95,z) for z in (55,d)],lambda x,y,z:(x,z,y))

# A small seamless repeating tangent normal tile gives the ABS a fine stipple.
mesh=bpy.data.objects['Palm shell'].data
uv=mesh.uv_layers.new(name='Grain')
for loop in mesh.loops:
    x,y,z=mesh.vertices[loop.vertex_index].co
    uv.data[loop.index].uv=(x/.016,(s*y+c*z)/.016)
rng=random.Random(831)
grain=bpy.data.images.new('Grip grain',width=64,height=64,alpha=False)
grain.colorspace_settings.name='Non-Color'
pixels=[]
for _ in range(4096):
    u,v=rng.uniform(-.13,.13),rng.uniform(-.13,.13)
    pixels.extend([.5+.5*u,.5+.5*v,.5+.5*(1-u*u-v*v)**.5,1])
grain.pixels[:]=pixels
grain.pack()
tree=grip.node_tree
tex=tree.nodes.new('ShaderNodeTexImage')
tex.image=grain
normal=tree.nodes.new('ShaderNodeNormalMap')
tree.links.new(tex.outputs['Color'],normal.inputs['Color'])
tree.links.new(normal.outputs['Normal'],tree.nodes['Principled BSDF'].inputs['Normal'])

bpy.ops.export_scene.gltf(filepath=str(output),export_apply=True,export_yup=True,export_texcoords=True)
# Encode Blender's tightly packed vertex and triangle views in place.
subprocess.run(['node','--input-type=module','-e',r"""
import fs from 'node:fs';
import {MeshoptEncoder as enc,MeshoptDecoder as dec} from 'meshoptimizer';
import {GLTFLoader} from 'three/examples/jsm/loaders/GLTFLoader.js';
import {Box3} from 'three';
await Promise.all([enc.ready,dec.ready]);
const path=process.argv[1], raw=fs.readFileSync(path), end=20+raw.readUInt32LE(12);
const doc=JSON.parse(raw.toString('utf8',20,end)), data=raw.subarray(end+8);
const ext='EXT_meshopt_compression', chunks=[];
let offset=0;
function uint(v){let b=Buffer.alloc(4); b.writeUInt32LE(v); return b}
function pad(n){return (4-n%4)%4}
for(const [i,v] of doc.bufferViews.entries()){
    const a=doc.accessors.find(a=>a.bufferView===i);
    if(!a){
        const start=v.byteOffset??0;
        chunks.push(data.subarray(start,start+v.byteLength),Buffer.alloc(pad(v.byteLength)));
        v.byteOffset=offset;
        offset+=v.byteLength+pad(v.byteLength);
        continue;
    }
    const mode=a.type==='SCALAR'?'TRIANGLES':'ATTRIBUTES';
    const stride=v.byteStride??v.byteLength/a.count;
    const start=v.byteOffset??0;
    const bytes=enc.encodeGltfBuffer(new Uint8Array(data.subarray(start,start+v.byteLength)),a.count,stride,mode);
    v.buffer=1;
    v.extensions={[ext]:{buffer:0,byteOffset:offset,byteLength:bytes.length,byteStride:stride,count:a.count,mode}};
    chunks.push(bytes,Buffer.alloc(pad(bytes.length)));
    offset+=bytes.length+pad(bytes.length);
}
doc.buffers[0].extensions={[ext]:{fallback:true}};
doc.buffers.unshift({byteLength:offset});
(doc.extensionsUsed??=[]).push(ext);
(doc.extensionsRequired??=[]).push(ext);
let json=Buffer.from(JSON.stringify(doc));
json=Buffer.concat([json,Buffer.alloc(pad(json.length),32)]);
const out=Buffer.concat([raw.subarray(0,8),uint(28+json.length+offset),uint(json.length),Buffer.from('JSON'),json,uint(offset),uint(0x004e4942),...chunks]);
fs.writeFileSync(path,out);
const file=fs.readFileSync(path);
// The Node geometry check has no browser image decoder.
globalThis.self=globalThis;
globalThis.createImageBitmap=async blob=>({width:64,height:64});
const {scene}=await new GLTFLoader().setMeshoptDecoder(dec).parseAsync(new Uint8Array(file).buffer,'');
const box=new Box3().setFromObject(scene,true);
let tris=0, names=[];
scene.traverse(o=>{if(o.isMesh){tris+=o.geometry.index.count/3;names.push(o.name)}});
console.log('RESULT',JSON.stringify({box,tris,names,size:file.length}));
const {min,max}=box;
if(Math.abs(min.y)>.001 || Math.abs(min.x+max.x)>.004 || Math.abs(min.z+max.z)>.006 ||
   Math.abs(max.y-.125)>.005 || tris>14000 || tris<4000 || file.length>=300000)
    throw Error('Outside asset budget or placement tolerance');
""",str(output)],cwd=root,check=True)

scene.world=bpy.data.worlds.new('Softbox')
scene.world.color=(.35,.36,.39)
scene.render.engine='CYCLES'
scene.cycles.samples=8
scene.cycles.use_denoising=True
scene.render.resolution_x=960
scene.render.resolution_y=840
scene.render.resolution_percentage=100
scene.render.image_settings.file_format='PNG'
bpy.ops.mesh.primitive_plane_add(size=10,location=(0,0,-.00002))
bpy.context.object.data.materials.append(finish('Studio','a39f99',.8))
def aim(o):
    o.rotation_euler=(Vector((0,0,.061))-o.location).to_track_quat('-Z','Y').to_euler()
for pos,power,size in [((-.22,-.24,.4),4,.26),((.24,-.16,.2),1.3,.2),((.09,.24,.32),5,.19)]:
    bpy.ops.object.light_add(type='AREA',location=pos)
    light=bpy.context.object
    light.data.energy=power
    light.data.size=size
    aim(light)
bpy.ops.object.camera_add()
cam=scene.camera=bpy.context.object
cam.data.clip_start=.002
cam.data.lens=65
for name,pos in [('front_34',(.174,-.314,.222)),('side_profile',(.36,-.018,.12)),('rear_34',(-.21,.308,.203))]:
    cam.location=pos
    aim(cam)
    scene.render.filepath=str(views/(name+'.png'))
    bpy.ops.render.render(write_still=True)

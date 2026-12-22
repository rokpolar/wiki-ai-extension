"""Daylight display. Model in mm, bake to metres before export."""
import bpy
import numpy as np
import subprocess
from pathlib import Path
from math import pi, sin, cos
from mathutils import Vector, Matrix

root = Path(__file__).resolve().parents[2]
out = root / 'public/models/Daylight-Creator-Monitor.glb'
verify = Path('/Users/rokpolar/.paseo-agy-acp/Antigravity 2/antigravity-cli/brain/a555a8dc-159a-4afb-8351-41cbf79d2399/scratch/verify_daylight_monitor')
verify.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

def material(name, color, metal=0, rough=.4):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes.get('Principled BSDF').inputs
    p['Base Color'].default_value = (*color, 1)
    p['Metallic'].default_value = metal
    p['Roughness'].default_value = rough
    return m

silver = material('Satin aluminium', (.64,.66,.69), .85,.28)
rim = material('Diamond cut', (.78,.79,.81), .91,.19)
black = material('Glass mask', (.005,.006,.009), .04,.29)
ink = material('Graphite', (.021,.024,.029), .42,.42)
dark = material('Shadow', (.002,.003,.004), 0,.8)
screen = material('Daylight silk', (1,1,1), .02,.24)

# Layer curved folds with a narrow sunlit edge and a broad shaded underside.
y,x = np.mgrid[0:1:360j,0:1:640j]
def mix(a,b,t):
    return a + (np.array(b)-a)*np.clip(t,0,1)[...,None]

rgb = mix(np.array([255,197,88]), [65,139,197], (y+.35*x-.91)*3)
for curve,top,low,light in [
    (.96-.49*x+.15*np.sin(5*x), [255,202,80],[158,48,29],.25),
    (.84-1.65*x+.95*x*x, [255,225,125],[206,68,26],.1),
    (.14+.77*x**3+.06*np.sin(6*x), [255,171,53],[163,45,35],.88),
    (.45-.4*np.sin(3.7*x+.12), [255,215,101],[196,60,27],.62),
    (.22-.39*np.sin(4*x+.2), [255,174,68],[172,54,38],.94)]:
    d = curve-y
    fold = mix(np.array(top),low,1-np.exp(-3.8*np.maximum(d,0)-4*(x-light)**2))
    fold += 32*np.exp(-abs(d[...,None])*120)
    rgb = mix(rgb,fold,d*280+.5)
img = bpy.data.images.new('Amber Silk',640,360,alpha=False)
img.pixels.foreach_set(np.dstack((np.clip(rgb/255,0,1),np.ones_like(x))).astype('f').ravel())
img.pack()
tree = screen.node_tree
tex = tree.nodes.new('ShaderNodeTexImage')
tex.image = img
p = tree.nodes['Principled BSDF'].inputs
for socket in ['Base Color','Emission Color']:
    tree.links.new(tex.outputs['Color'],p[socket])
p['Emission Strength'].default_value = .55

groups = {}
def mesh(group, verts, faces, mat):
    data = bpy.data.meshes.new(group)
    data.from_pydata(verts,[],faces)
    data.update()
    obj = bpy.data.objects.new(group,data)
    scene.collection.objects.link(obj)
    if mat:
        data.materials.append(mat)
        groups.setdefault(group,[]).append(obj)
    return obj

def apply(obj, mod):
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=mod.name)

def finish(obj, width):
    if width:
        b = obj.modifiers.new('Fillet','BEVEL')
        b.width, b.segments, b.angle_limit = width, 3, .6
        b.harden_normals = True
        apply(obj,b)
    for f in obj.data.polygons:
        f.use_smooth = True
    apply(obj,obj.modifiers.new('Flat lands','WEIGHTED_NORMAL'))
    return obj

def slab(group, center, size, r, mat=silver, edge=0, axis=1, steps=6):
    # Extrude a rounded outline along the chosen axis.
    i,j = (axis+1)%3,(axis+2)%3
    verts = []
    for side in (-1,1):
        for k,(u,v) in enumerate(((1,1),(-1,1),(-1,-1),(1,-1))):
            for t in range(steps+1 if r else 1):
                a = (k+t/steps)*pi/2
                pt = list(center)
                pt[i] += u*(size[i]/2-r)+r*cos(a)
                pt[j] += v*(size[j]/2-r)+r*sin(a)
                pt[axis] += side*size[axis]/2
                verts.append(pt)
    n = len(verts)//2
    faces = [tuple(reversed(range(n))),tuple(range(n,2*n))]
    faces.extend((k,(k+1)%n,n+(k+1)%n,n+k) for k in range(n))
    obj = mesh(group,verts,faces,mat)
    return finish(obj,edge) if edge else obj

def pocket(obj,center,size,r):
    tool = slab('Cut',center,size,r,None)
    mod = obj.modifiers.new('Mill','BOOLEAN')
    mod.operation, mod.object = 'DIFFERENCE',tool
    apply(obj,mod)
    bpy.data.objects.remove(tool,do_unlink=True)

body = slab('Housing',(0,0,316),(638,15,376),5)
pocket(body,(0,8,315),(116,6,48),5)
pocket(body,(-176,7,161),(112,7,20),4)
pocket(body,(0,8,492),(416,4,2.6),1.25)
finish(body,.55)
bezel = slab('Bezel',(0,-7.96,316),(636.6,1,374.6),4.4,black,.21)
pocket(bezel,(0,-7.96,316),(621.6,4,359.6),0)
display = mesh('Monitor_Screen',[(x,-8.38,z) for x,z in
               [(-311,136),(311,136),(311,496),(-311,496)]],[(0,1,2,3)],screen)
uv = display.data.uv_layers.new()
for loop,coord in zip(uv.data,[(0,0),(1,0),(1,1),(0,1)]):
    loop.uv = coord

slab('Exhaust',(0,6.2,492),(415.8,.3,2.5),1.2,dark)
for x in range(-192,193,24):
    slab('Exhaust',(x,6.8,492),(1,1.3,2.62),0,ink)
for sign in (-1,1):
    for k in range(40):
        slab('Speakers',(sign*(88+5*k),-1,127.96),(1.6,6,.12),.7,dark,axis=2,steps=2)

slab('Foot',(0,0,.55),(191,181,1.1),5,ink,.23,2)
slab('Base',(0,0,4.1),(195,185,6),6,silver,.7,2)
arm = slab('Arm',(0,41,163),(105,8,312),2)
pocket(arm,(0,41,86),(55,16,29),14.45)
finish(arm,1.15)
slab('Hinge',(0,5.5,315),(115,1,47),4.7,ink)
slab('Hinge',(0,15,315),(109,19,41),4,silver,1)
slab('Hinge',(0,32,315),(111,32,32),15.9,silver,.8,0,10)
for s in (-1,1):
    slab('Hinge',(s*55.6,32,315),(.4,26,26),12.95,ink,axis=0)
    slab('Hinge',(s*56,32,315),(.8,24,24),11.95,rim,.25,0)

slab('IO',(-176,4,161),(111.8,.9,19.8),3.9,ink)
for x,w,h,r in [(-214,10,10,4.99),(-184,16,6,1),(-158,10,4,1.95),(-138,10,4,1.95)]:
    slab('IO',(x,4.6,161),(w,.6,h),r,rim)
    slab('IO',(x,4.94,161),(w-.8,.15,h-.8),r-.4,dark)
    a,b = (2,2) if x==-214 else (w-3,1)
    slab('IO',(x,5.15,161),(a,.4,b),.48,rim if x==-214 else ink)

for name,parts in groups.items():
    bpy.ops.object.select_all(action='DESELECT')
    for obj in parts:
        obj.select_set(True)
    obj = parts[0]
    bpy.context.view_layer.objects.active = obj
    if len(parts)>1:
        bpy.ops.object.join()
    obj.data.transform(Matrix.Scale(.001,4))
    obj.name = obj.data.name = name

bpy.ops.export_scene.gltf(filepath=str(out),export_yup=True,export_tangents=False,
                          export_image_format='JPEG',export_jpeg_quality=95)

# Blender writes separate, tightly packed attribute and index streams.
subprocess.run(['node','--input-type=module','-e',r"""
import fs from 'node:fs';
import {MeshoptEncoder as E, MeshoptDecoder as D} from 'meshoptimizer';
await Promise.all([E.ready,D.ready]);
const file=process.argv[1], src=fs.readFileSync(file), end=20+src.readUInt32LE(12);
const g=JSON.parse(src.subarray(20,end)), bin=src.subarray(end+8);
const ext='EXT_meshopt_compression', chunks=[];
let pos=0;
function append(bytes){
    const pad=Buffer.alloc((-bytes.length)&3);
    chunks.push(bytes,pad);
    pos+=bytes.length+pad.length;
}
g.extensionsRequired=[...(g.extensionsRequired||[]),ext];
g.extensionsUsed=[...(g.extensionsUsed||[]),ext];
g.buffers=[{byteLength:0},{byteLength:bin.length,extensions:{[ext]:{fallback:true}}}];
for(const [i,v] of g.bufferViews.entries()){
    const start=v.byteOffset||0, raw=bin.subarray(start,start+v.byteLength);
    const a=g.accessors.find(a=>a.bufferView===i);
    if(!a){ v.byteOffset=pos; append(raw); continue; }
    const stride=raw.length/a.count, mode=a.type==='SCALAR'?'TRIANGLES':'ATTRIBUTES';
    const data=E.encodeGltfBuffer(raw,a.count,stride,mode);
    v.buffer=1;
    v.extensions={[ext]:{buffer:0,byteOffset:pos,byteLength:data.length,
                         byteStride:stride,count:a.count,mode}};
    append(data);
}
g.buffers[0].byteLength=pos;
const json=JSON.stringify(g), j=Buffer.from(json+' '.repeat((-json.length)&3));
const header=(...values)=>Buffer.from(new Uint32Array(values).buffer);
fs.writeFileSync(file,Buffer.concat([header(0x46546c67,2,28+j.length+pos,j.length,0x4e4f534a),
                                     j,header(pos,0x004e4942),...chunks]));
const saved=fs.readFileSync(file), offset=20+saved.readUInt32LE(12);
const doc=JSON.parse(saved.subarray(20,offset)), lo=[Infinity,Infinity,Infinity],hi=lo.map(x=>-x);
function decode(index){
    const a=doc.accessors[index], v=doc.bufferViews[a.bufferView], e=v.extensions[ext];
    const raw=new Uint8Array(v.byteLength), start=offset+8+e.byteOffset;
    D.decodeGltfBuffer(raw,e.count,e.byteStride,saved.subarray(start,start+e.byteLength),e.mode);
    return raw.buffer;
}
let triangles=0;
for(const m of doc.meshes) for(const p of m.primitives){
    const points=new Float32Array(decode(p.attributes.POSITION));
    const indices=new Uint16Array(decode(p.indices));
    triangles+=indices.length/3;
    for(const k of indices) for(let i=0;i<3;i++){
        lo[i]=Math.min(lo[i],points[3*k+i]);
        hi[i]=Math.max(hi[i],points[3*k+i]);
    }
    if(m.name==='Monitor_Screen' && new Float32Array(decode(p.attributes.NORMAL))[2]<.99)
        throw Error('Screen orientation');
}
console.log(saved.length,triangles,lo,hi,doc.meshes.map(m=>m.name));
if(saved.length>=350000 || triangles>12000 || Math.abs(lo[1])>.001 ||
   Math.abs(lo[0]+hi[0])>.004 || lo[2]<-.1 || hi[2]>.1) throw Error('Asset budget');
""",str(out)],cwd=root,check=True)

# Studio rig is created only after export.
scene.render.engine = 'CYCLES'
scene.cycles.samples = 8
scene.cycles.use_denoising = True
scene.render.resolution_x,scene.render.resolution_y = 960,800
scene.render.resolution_percentage = 100
scene.world = bpy.data.worlds.new('Studio')
scene.world.color = (.42,.45,.5)
bpy.ops.mesh.primitive_plane_add(size=200)
bpy.context.object.data.materials.append(material('Sweep',(.38,.37,.35)))
def aim(obj):
    obj.rotation_euler = (Vector((0,0,.25))-obj.location).to_track_quat('-Z','Y').to_euler()

for loc,power,width,height in [((-.6,-.45,1),14,.65,.85),((.65,.5,.84),18,.32,1),
                               ((-.7,.6,.42),6,.45,.8)]:
    bpy.ops.object.light_add(type='AREA',location=loc)
    lamp = bpy.context.object
    lamp.data.shape='RECTANGLE'
    lamp.data.energy, lamp.data.size, lamp.data.size_y = power,width,height
    aim(lamp)
bpy.ops.object.camera_add()
cam = scene.camera = bpy.context.object
cam.data.lens = 70
for name,loc in [('front_34',(.78,-1.52,.68)),('rear_34',(-.84,1.47,.71)),
                 ('side_profile',(1.5,0,.25))]:
    if name == "side_profile":
        cam.data.type = "ORTHO"
        cam.data.ortho_scale = .74
    cam.location=loc
    aim(cam)
    scene.render.filepath=str(verify/(name+'.png'))
    bpy.ops.render.render(write_still=True)

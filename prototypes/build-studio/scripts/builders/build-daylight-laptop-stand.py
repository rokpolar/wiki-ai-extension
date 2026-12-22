"""Build in millimetres, bake into metres, then compress and verify with meshoptimizer."""
import bpy, numpy as np, subprocess
from math import sin, cos, pi, radians
from mathutils import Matrix, Vector
from pathlib import Path

root = Path(__file__).resolve().parents[2]
output = root/'public/models/Daylight-Laptop-Stand.glb'
verify = Path('/Users/rokpolar/.paseo-agy-acp/Antigravity 2/antigravity-cli/brain/a555a8dc-159a-4afb-8351-41cbf79d2399/scratch/verify_daylight_laptop')
verify.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

def material(name, color, metal=0, rough=.36):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes.get('Principled BSDF')
    for key,value in [('Base Color',(*color,1)),('Metallic',metal),('Roughness',rough)]:
        p.inputs[key].default_value = value
    return m

silver = material('Satin alloy',(.69,.71,.74),.81,.32)
stand = material('Blasted aluminium',(.61,.64,.68),.76,.39)
glass = material('Etched glass',(.48,.51,.55),.35,.31)
rubber = material('Graphite silicone',(.039,.043,.049),0,.62)
black = material('Obsidian',(.006,.007,.01),0,.33)
key = material('Charcoal',(.023,.025,.031),0,.46)
lens = material('Optical coating',(.025,.071,.13),.42,.13)
trim = material('Machined edge',(.35,.38,.42),.93,.2)
wall = material('Saffron silk',(1,1,1),0,.24)
# Curved ribbons with soft shadow falloff and a fine illuminated selvedge.
y,x = np.mgrid[0:600:600j,0:960:960j]/600
def blend(a,b,t):
    return np.array(a)+(np.array(b)-a)*np.clip(t,0,1)[...,None]
rgb = blend([114,31,25],[255,193,71],y+.15*np.sin(4*x))
for curve,scale,low,high in [
    (.95-.42*x+.13*np.cos(4*x),.53,[131,38,21],[255,160,44]),
    (.76-.55*x+.11*np.sin(4*x),.33,[174,54,18],[255,202,88]),
    (.12+.72*(x-.59)**2,.44,[150,39,26],[245,113,38]),
    (.47-.42*np.sin(2.35*x),.34,[189,58,19],[255,179,55]),
    (.21+.2*np.cos(3*x+.65),.29,[98,25,30],[238,104,36])]:
    d=curve-y
    layer=blend(high,low,d/scale+.13*np.sin(x*5))+34*np.exp(-abs(d[...,None])*230)
    rgb=np.where((d>=0)[...,None],layer,rgb)
img=bpy.data.images.new('Saffron',960,600)
img.pixels.foreach_set(np.dstack((np.clip(rgb/255,0,1),np.ones_like(x))).astype('f').ravel())
img.pack()
tree=wall.node_tree
tex=tree.nodes.new('ShaderNodeTexImage')
tex.image=img
shader=tree.nodes.get('Principled BSDF')
for socket in ['Base Color','Emission Color']:
    tree.links.new(tex.outputs[0],shader.inputs[socket])
shader.inputs['Emission Strength'].default_value=.5

T=Matrix.Translation
def rx(deg):
    return Matrix.Rotation(radians(deg),4,'X')
world=Matrix.Identity(4)
deck=T((0,-102,90))@rx(22)
lid=deck@T((0,211,12))@rx(78)
parts={}
def ring(w,h,r,z,n=5,x=0,y=0):
    return [(x+sx*(w/2-r)+r*cos(a),y+sy*(h/2-r)+r*sin(a),z)
            for i,(sx,sy) in enumerate([(1,1),(-1,1),(-1,-1),(1,-1)])
            for a in [(i+j/n)*pi/2 for j in range(n+1)]]

def solid(name,frame,m,rings):
    verts,faces,mats=parts.setdefault(name,([],[],[]))
    k=len(verts)
    count=len(rings[0])
    def face(indices):
        faces.append(tuple(indices))
        mats.append(m)
    face(reversed(range(k,k+count)))
    for i,row in enumerate(rings):
        verts.extend((frame@Vector(v))*.001 for v in row)
        if i:
            for j in range(count):
                a=k+j
                b=k+(j+1)%count
                face([a-count,b-count,b,a])
        k+=count
    face(range(k-count,k))

def plate(name,f,m,x,y,z,w,h,t,r,b=.3,n=5):
    rows=[(0,0),(0,t)] if not b else [(b,0),(0,b),(0,t-b),(b,t)]
    solid(name,f,m,[ring(w-2*s,h-2*s,r-s,z+dz,n,x,y) for s,dz in rows])

plate('Foot',world,stand,0,3,1.5,235,210,5,15,.75,8)
for s in (-1,1):
    for y0 in (-83,89):
        plate('Foot',world,rubber,96*s,y0,0,28,14,1.5,6,.22)
# Rearward foot to forward tray contact
plate('Spine',T((0,82,3))@rx(116),stand,0,72.5, -4,128,145,8,4,.8)
plate('Cradle',deck,stand,0,99,-6,230,198,4.5,10,.6)
for s in (-1,1):
    plate('Cradle',deck,rubber,87*s,100,-1.5,25,180,1.5,6,.18)
    plate('Cradle',deck,stand,60*s,3,-5.95,39,16,4.4,4,.5)
    plate('Cradle',deck@rx(90),stand,60*s,3,1.4,39,17,3.6,4,.5)
    plate('Cradle',deck@rx(90),rubber,60*s,5,0,36,12,1.4,3,.2)

# Nested perimeter loops cut a shallow keyboard pocket into the top.
solid('Unibody',deck,silver,[ring(w,h,r,z,8,0,c) for w,h,r,z,c in [
    (300,211,11,0,107.5),(304,215,13,2,107.5),(304,215,13,10.4,107.5),
    (302.8,213.8,12.4,11,107.5),(281,108,5,11,144),(279,106,4,9.6,144)]])
plate('Keyboard',deck,black,0,144,9.6,279,106,.27,4,.08)
rows=[[1.5]+[1]*12+[1.5],[1]*13+[2],[1.5]+[1]*12+[1.5],
      [1.75]+[1]*11+[2.25],[2.25]+[1]*10+[2.75],[1,1,1,1.25,5.25,1.25,1.25,1,1,1]]
for i,row in enumerate(rows):
    u=-7.5
    for j,width in enumerate(row):
        cx=(u+width/2)*18.25
        u+=width
        cy=189 if not i else 174-(i-1)*18.15
        if i==5 and j>=7:
            for offset in ([-4.4,4.4] if j==8 else [-4.4]):
                plate('Keyboard',deck,key,cx,cy+offset,9.87,16,7.6,1.8,1.5,.45,2)
        else:
            plate('Keyboard',deck,key,cx,cy,9.87,width*18.25-2,11 if not i else 16,1.8,2.2,.52,2)
plate('Trackpad',deck,trim,0,46,11,132,78,.09,5,0)
plate('Trackpad',deck,glass,0,46,11.09,130.8,76.8,.15,4.5,.06)
left=deck@Matrix.Rotation(-pi/2,4,'Y')
for c in (161,178):
    plate('USB-C',left,trim,5.5,c,152,4,10,.12,1.97,0)
    plate('USB-C',left,black,5.5,c,152.12,3.3,9.35,.08,1.64,0)
    plate('USB-C',left,rubber,5.5,c,152.2,.72,6.6,.08,.34,0)
plate('Hinge',deck,black,0,210,11,244,8,5,3,1.4)
plate('Display',lid,silver,0,99,-2.7,304,200,4.6,11,.75,8)
solid('Display',lid,black,[ring(w,h,r,z,8,0,c) for w,h,r,z,c in [
    (301.16,197.16,9.78,1.9,99),(301.6,197.6,10,2.12,99),
    (301.6,197.6,10,2.68,99),(301.16,197.16,9.78,2.9,99),
    (292.6,182.6,4.8,2.9,100),(292.6,182.6,4.8,1.95,100)]])
plate('Display',lid,lens,0,194.4,2.9,2.5,2.5,.08,1.24,0)
plate('Display',lid,black,0,194.4,2.98,1.45,1.45,.05,.72,0)
screen=ring(293,183,5,2.82,8,0,100)
parts['Laptop_Screen']=([(lid@Vector(v))*.001 for v in screen],[tuple(range(len(screen)))],[wall])
for name,(verts,faces,mats) in parts.items():
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],faces)
    obj=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    palette=list(dict.fromkeys(mats))
    for m in palette:
        mesh.materials.append(m)
    for p,m in zip(mesh.polygons,mats):
        p.material_index=palette.index(m)
    if name=='Laptop_Screen':
        uv=mesh.uv_layers.new()
        for l in mesh.loops:
            a,b,_=screen[l.vertex_index]
            uv.data[l.index].uv=(a/293+.5,(b-100)/183+.5)
    mesh.update()
bpy.ops.export_scene.gltf(filepath=str(output),export_yup=True,export_format='GLB',
                          export_image_format='JPEG',export_jpeg_quality=94)

# Blender emits one tightly packed view per accessor with identity transforms.
subprocess.run(['node','--input-type=module','-e',"""
import fs from 'node:fs'
import assert from 'node:assert/strict'
import {MeshoptEncoder as enc,MeshoptDecoder as dec} from 'meshoptimizer'
await Promise.all([enc.ready,dec.ready])
const file=process.argv[1], ext='EXT_meshopt_compression'
function read(){
  const b=fs.readFileSync(file), end=20+b.readUInt32LE(12)
  return [JSON.parse(b.toString('utf8',20,end)), b.subarray(end+8)]
}
const [g,bin]=read(), chunks=[]
let length=0
function append(bytes){
  const start=length, pad=(-bytes.length)&3
  chunks.push(bytes, Buffer.alloc(pad))
  length+=bytes.length+pad
  return start
}
g.bufferViews.forEach((v,i)=>{
  const offset=v.byteOffset||0, src=bin.subarray(offset,offset+v.byteLength)
  const a=g.accessors.find(a=>a.bufferView===i)
  if(!a){v.byteOffset=append(src);return}
  const stride=v.byteLength/a.count, mode=v.target===34963?'INDICES':'ATTRIBUTES'
  // Round float mantissas before lossless encoding. Keep positions within 4 microns.
  if(mode==="ATTRIBUTES"){
    const normal=g.meshes.some(m=>m.primitives.some(p=>g.accessors[p.attributes.NORMAL]===a))
    const step=normal?8192:256
    for(let j=0;j<src.length;j+=4){
      if(normal && Math.abs(src.readFloatLE(j))<.0001)src.writeFloatLE(0,j)
      else src.writeUInt32LE(Math.round(src.readUInt32LE(j)/step)*step,j)
    }
  }
  if(mode==="ATTRIBUTES" && (a.min || a.max)){
    const dim=stride/4
    a.min=Array(dim).fill(Infinity)
    a.max=Array(dim).fill(-Infinity)
    for(let j=0;j<src.length;j+=4){
      const axis=j/4%dim, value=src.readFloatLE(j)
      a.min[axis]=Math.min(a.min[axis],value)
      a.max[axis]=Math.max(a.max[axis],value)
    }
  }
  const data=enc.encodeGltfBuffer(src,a.count,stride,mode)
  v.buffer=1
  v.extensions={[ext]:{buffer:0,byteOffset:append(data),byteLength:data.length,
                        byteStride:stride,count:a.count,mode}}
})
g.buffers=[{byteLength:length},{byteLength:bin.length,extensions:{[ext]:{fallback:true}}}]
for(const k of ['extensionsUsed','extensionsRequired']) (g[k]??=[]).push(ext)
const json=Buffer.from(JSON.stringify(g))
const header=Buffer.alloc(20), body=Buffer.alloc(8), size=(json.length+3)&~3
;[0x46546c67,2,28+size+length,size,0x4e4f534a].forEach((n,i)=>header.writeUInt32LE(n,i*4))
body.writeUInt32LE(length)
body.writeUInt32LE(0x004e4942,4)
fs.writeFileSync(file,Buffer.concat([header,json,Buffer.alloc(size-json.length,32),body,...chunks]))
const [model,bytes]=read(), min=[Infinity,Infinity,Infinity], max=min.map(v=>-v)
let triangles=0
const decoded=model.bufferViews.map(v=>{
  const e=v.extensions?.[ext]
  if(!e)return
  const dst=Buffer.alloc(v.byteLength)
  dec.decodeGltfBuffer(dst,e.count,e.byteStride,bytes.subarray(e.byteOffset,e.byteOffset+e.byteLength),e.mode)
  assert(dst.equals(bin.subarray(v.byteOffset||0,(v.byteOffset||0)+v.byteLength)))
  return dst
})
for(const node of model.nodes){
  assert(!(node.translation||node.rotation||node.matrix||node.scale))
  for(const p of model.meshes[node.mesh].primitives){
    triangles+=model.accessors[p.indices].count/3
    const pos=decoded[model.accessors[p.attributes.POSITION].bufferView]
    for(let i=0;i<pos.length;i+=4){
      const axis=i/4%3, v=pos.readFloatLE(i)
      min[axis]=Math.min(min[axis],v)
      max[axis]=Math.max(max[axis],v)
    }
    if(node.name==='Laptop_Screen')assert(decoded[model.accessors[p.attributes.NORMAL].bufferView].readFloatLE(8)>.95)
  }
}
console.log(JSON.stringify({min,max,triangles,size:fs.statSync(file).size,meshes:model.meshes.map(m=>m.name)}))
assert(Math.abs(min[1])<.001 && Math.abs(max[0]+min[0])<.004 && Math.abs(max[2]+min[2])<.01)
""",str(output)],cwd=root,check=True)

scene.world=bpy.data.worlds.new('Studio')
scene.world.color=(.34,.36,.4)
scene.render.engine='CYCLES'
scene.cycles.samples=10
scene.cycles.use_denoising=True
scene.render.resolution_x=scene.render.resolution_y=960
scene.render.resolution_percentage=100
scene.render.image_settings.file_format='PNG'
bpy.ops.mesh.primitive_plane_add(size=20)
bpy.context.object.data.materials.append(material('Stone',(.28,.26,.24),0,.72))
def aim(o):
    o.rotation_euler=(Vector((0,0,.187))-o.location).to_track_quat('-Z','Y').to_euler()
for pos,power,size,color in [
    ((-.48,-.34,.68),8,.46,(1,.91,.8)),
    ((.44,.32,.57),12,.36,(.82,.9,1)),
    ((.12,-.65,.36),3,.5,(1,1,1))]:
    bpy.ops.object.light_add(type='AREA',location=pos)
    light=bpy.context.object
    light.data.energy=power
    light.data.size=size
    light.data.color=color
    aim(light)
bpy.ops.object.camera_add()
scene.camera=cam=bpy.context.object
cam.data.lens=70
for name,pos in [('front_34',(-.49,-.86,.52)),('side_profile',(-.94,0,.26)),('rear_34',(.57,.85,.48))]:
    cam.location=pos
    aim(cam)
    scene.render.filepath=str(verify/(name+'.png'))
    bpy.ops.render.render(write_still=True)

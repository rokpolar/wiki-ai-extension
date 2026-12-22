"""Daylight oak workstation. Blender coordinates and dimensions are in metres."""
import bpy
import numpy as np
from math import pi, cos, sin
from mathutils import Vector
from pathlib import Path
import subprocess
import shutil

root = Path(__file__).resolve().parents[2]
output = root / 'public/models/Daylight-Oak-Desk.glb'
proof = Path('/Users/rokpolar/.paseo-agy-acp/Antigravity 2/antigravity-cli/brain/a555a8dc-159a-4afb-8351-41cbf79d2399/scratch/verify_daylight_desk')
proof.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

def material(name, rgb, rough, metal=0):
    m = bpy.data.materials.new(name)
    m.use_backface_culling = True
    m.use_nodes = True
    shader = m.node_tree.nodes.get('Principled BSDF')
    shader.inputs['Base Color'].default_value = (*[(v/255)**2.2 for v in rgb], 1)
    shader.inputs['Roughness'].default_value = rough
    shader.inputs['Metallic'].default_value = metal
    return m

oak = material('Daylight | satin oak', (163,132,98), .45)
steel = material('Carbon | powder coat', (24,27,33), .52, .55)
rubber = material('Graphite | elastomer', (29,30,32), .78)
bolt = material('Gunmetal | fasteners', (66,70,75), .36, .8)

def grain():
    rng = np.random.default_rng(713)
    h,w = 640,1280
    y,x = np.indices((h,w))
    def field(nx,ny,vertical=y):
        grid = rng.normal(size=(ny+2,nx+2))
        u,v = x*nx/w, np.clip(vertical*ny/h,0,ny)
        i,j = u.astype(int),v.astype(int)
        a,b = u-i,v-j
        return ((1-b)*((1-a)*grid[j,i]+a*grid[j,i+1])
                + b*((1-a)*grid[j+1,i]+a*grid[j+1,i+1]))
    # Wandering growth lines, broken latewood bands and short open pores.
    t = y + 3*field(5,9) + .49*field(16,25)
    phase = t*.83 + field(3,64,t)*1.6
    pores = np.maximum(field(380,h,t)-.68,0)
    tone = (4*field(3,18,t)+4*field(8,120,t)+6*field(34,510,t)
            -10*pores - 10*(.5+.5*np.cos(phase))**7 + 2*rng.normal(size=x.shape))
    tree = oak.node_tree
    shader = tree.nodes.get('Principled BSDF')
    def texture(name, data, color=False):
        height,width = data.shape[:2]
        im = bpy.data.images.new(name,width,height,alpha=False)
        im.colorspace_settings.name = 'sRGB' if color else 'Non-Color'
        rgba = np.ones((height,width,4),np.float32)
        rgba[:,:,:3] = np.clip(data,0,1)
        im.pixels.foreach_set(rgba.ravel())
        im.pack()
        node = tree.nodes.new('ShaderNodeTexImage')
        node.image = im
        return node.outputs[0]
    base = (np.array([167,136,102])+tone[:,:,None])/255
    tree.links.new(texture('Rift oak',base,True),shader.inputs['Base Color'])
    rough = .445-.003*tone[::2,::2]
    separate = tree.nodes.new('ShaderNodeSeparateColor')
    tree.links.new(texture('Satin ORM',np.stack([np.ones_like(rough),rough,np.zeros_like(rough)],2)),separate.inputs[0])
    tree.links.new(separate.outputs[1],shader.inputs['Roughness'])
    tree.links.new(separate.outputs[2],shader.inputs['Metallic'])
    dy,dx = np.gradient((tone-8*pores)[::2,::2]*.004)
    normal = tree.nodes.new('ShaderNodeNormalMap')
    tree.links.new(texture('Oak pores',np.stack([.5-dx,.5-dy,np.ones_like(dx)],2)),normal.inputs[1])
    tree.links.new(normal.outputs[0],shader.inputs['Normal'])
grain()

def mesh(name,verts,faces,mat):
    data = bpy.data.meshes.new(name)
    data.from_pydata(verts,[],faces)
    data.update()
    obj = bpy.data.objects.new(name,data)
    scene.collection.objects.link(obj)
    data.materials.append(mat)
    return obj

def slab():
    # CCW perimeter with analytic outward normals for the rolled edge.
    path = []
    for sx,sy,quarter in [(1,-1,-1),(1,1,0),(-1,1,1),(-1,-1,2)]:
        for a in np.linspace(quarter*pi/2,(quarter+1)*pi/2,7):
            path.append((sx*.912+.008*cos(a),.05+sy*.452+.008*sin(a),cos(a),sin(a)))
        if quarter == 0:
            for x in np.linspace(.30,-.30,49):
                a = x*pi/.3
                n = Vector((-.021*pi/.3*sin(a),1)).normalized()
                path.append((x,.51-.021*(1+cos(a)),*n))
    r = .0025
    rings = [(r*(1-cos(a)),z+r*sin(a)) for z,start in [(-.032+r,-pi/2),(-r,0)]
             for a in np.linspace(start,start+pi/2,4)]
    verts = [(x-d*u,y-d*v,z) for d,z in rings for x,y,u,v in path]
    n = len(path)
    faces = [list(reversed(range(n))),list(range(7*n,8*n))]
    for k in range(7):
        for i in range(n):
            a,b = k*n+i,k*n+(i+1)%n
            faces.append((a,b,b+n,a+n))
    data = mesh('Daylight | bullnose and cable cove',verts,faces,oak).data
    uv = data.uv_layers.new()
    # Unroll the edge by distance, with seams at the ends of each long face.
    points = np.array(path)[:,:2]
    arc = np.r_[0,np.cumsum(np.linalg.norm(np.roll(points,-1,axis=0)-points,axis=1))]
    for p in data.polygons:
        p.use_smooth = p.index>=2
        for loop in p.loop_indices:
            x,y,z = verts[data.loops[loop].vertex_index]
            if p.index<2:
                u,v = x,y-.05
            else:
                i = (p.index-2)%n
                end = data.loops[loop].vertex_index%n != i
                start = max(j for j in [0,6,8,13,63,69,71,76] if j<=i)
                u = arc[i+int(end)]-arc[start]-.92
                k = (p.index-2)//n
                d = rings[data.loops[loop].vertex_index//n][0]
                v = z + (d if k>=4 else -d)
            uv.data[loop].uv = (.5+u/1.86,.5+v/.925)
slab()

def finish(obj,name,mat,r):
    obj.name = name
    obj.data.materials.append(mat)
    bevel = obj.modifiers.new('Soft tooling','BEVEL')
    bevel.width = r
    bevel.segments = 2
    bevel.harden_normals = True
    obj.modifiers.new('Planar faces','WEIGHTED_NORMAL')

def box(name,pos,size,r=.0015):
    bpy.ops.mesh.primitive_cube_add(size=1,location=pos)
    obj = bpy.context.object
    obj.dimensions = size
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    finish(obj,name,steel,r)
    return obj

def disc(name,pos,r,h,mat,sides=16):
    bpy.ops.mesh.primitive_cylinder_add(vertices=sides,radius=r,depth=h,location=pos)
    finish(bpy.context.object,name,mat,min(.00065,h*.2))

for s in (-1,1):
    x = s*.80
    box('End rail',(x,.05,-.05),(.046,.77,.036))
    box('Apron',(0,.05+s*.33,-.05),(1.554,.035,.036))
    for t in (-1,1):
        y = .05+t*.36
        box('Column',(x,y,-.394),(.046,.049,.652),.003)
        disc('Ferrule',(x,y,-.722),.021,.004,steel)
        disc('Adjuster',(x,y,-.727),.009,.006,bolt,12)
        disc('Glide',(x,y,-.735),.022,.010,rubber,24)
        box('Knee brace',(x-s*.065,y-t*.085,-.053),(.119,.016,.026),.001).rotation_euler.z = s*t*-pi/4
        disc('Socket bolt',(x,y-t*.075,-.0695),.006,.003,bolt,8)
    box('Tray hanger',(s*.36,.434,-.082),(.004,.075,.10),.0008)
    disc('Tray rivet',(s*.36,.434,-.136),.005,.002,bolt,8)
box('Cable shelf',(0,.423,-.1335),(.84,.106,.003),.0008)
for s in (-1,1):
    box('Folded lip',(0,.423+s*.0515,-.113),(.84,.003,.038),.0009)

bpy.ops.export_scene.gltf(filepath=str(output),export_format='GLB',export_yup=True,
    export_apply=True,export_image_format='JPEG',export_jpeg_quality=88)
# Run the repository optimizer from a directory with its Node dependencies.
node = shutil.which('node') or '/opt/homebrew/bin/node'
optimizer = (root/'scripts/ops/optimize-glb.mjs').read_text()
cwd = root
if subprocess.call([node,'-e',"require.resolve('@gltf-transform/core')"],cwd=root,
                   stderr=subprocess.DEVNULL):
    cwd = Path.home()/'Documents/ChatGPT/wiki plugin/B850-I'
check = """
const finalDoc = await io.read(output);
const {getBounds} = await import('@gltf-transform/core');
const bounds = getBounds(finalDoc.getRoot().listScenes()[0]);
const tris = finalDoc.getRoot().listMeshes().flatMap(m=>m.listPrimitives())
  .reduce((n,p)=>n+p.getIndices().getCount()/3,0);
console.log('SUMMARY',JSON.stringify({bounds,tris}));
if([...bounds.min,...bounds.max].some((v,i)=>Math.abs(v-[-.92,-.74,-.51,.92,0,.41][i])>.0005))
  throw Error('Desk dimensions changed');
"""
subprocess.run([node,'--input-type=module','-e',optimizer+check,'desk',str(output),str(output)],
               cwd=cwd,check=True)
print('SUMMARY bytes',output.stat().st_size)

scene.render.engine='CYCLES'
scene.cycles.samples=8
scene.cycles.use_denoising=True
scene.render.resolution_x=1080
scene.render.resolution_y=810
scene.render.resolution_percentage=100
scene.world=bpy.data.worlds.new('Studio')
scene.world.color=(.55,.56,.59)
bpy.ops.mesh.primitive_plane_add(size=200,location=(0,0,-.7401))
bpy.context.object.data.materials.append(material('Limestone',(199,197,192),.8))
def aim(obj,target):
    obj.rotation_euler=(Vector(target)-obj.location).to_track_quat('-Z','Y').to_euler()
for pos,power,size in [((-2,-1,3),210,2.5),((1,2,2),125,1.8),((3,-2,1),75,2)]:
    bpy.ops.object.light_add(type='AREA',location=pos)
    light=bpy.context.object
    light.data.energy=power
    light.data.size=size
    aim(light,(0,0,-.2))
bpy.ops.object.camera_add()
cam=scene.camera=bpy.context.object
for name,pos,target,lens in [
    ('front_34',(1.85,-3.22,1.38),(0,.05,-.32),53),
    ('rear_34',(-1.62,3.45,.68),(0,.05,-.32),54),
    ('top_detail',(.27,1.16,.63),(0,.41,-.025),46)]:
    cam.location=pos
    cam.data.lens=lens
    aim(cam,target)
    scene.render.filepath=str(proof/(name+'.png'))
    bpy.ops.render.render(write_still=True)

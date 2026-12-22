"""Run with Blender 5.3 in background mode. Design coordinates in mm."""
import bpy
import numpy as np
from math import sin, cos, pi
from mathutils import Vector
from pathlib import Path

root = Path(__file__).resolve().parents[2]
output = root/'public/models/Razer-Huntsman-V3-HE-TKL.glb'
views = Path('/Users/rokpolar/.paseo-agy-acp/Antigravity 2/antigravity-cli/brain/a555a8dc-159a-4afb-8351-41cbf79d2399/scratch/verify_keyboard')
views.mkdir(exist_ok=True, parents=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
groups = {}
def material(name, color, metal, rough):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bs = m.node_tree.nodes.get('Principled BSDF')
    bs.inputs['Base Color'].default_value = (*color,1)
    bs.inputs['Metallic'].default_value = metal
    bs.inputs['Roughness'].default_value = rough
    groups[m] = ([],[])
    return m

case = material('Graphite ABS',(.007,.008,.010),0,.58)
rubber = material('Elastomer',(.002,.003,.004),0,.77)
deck = material('Black anodized aluminum',(.052,.061,.07),.82,.34)
rim = material('Diamond cut',(.43,.47,.53),.88,.24)
caps = material('Doubleshot PBT',(.009,.0105,.014),.04,.52)
clear = material('Frosted switch',(.33,.39,.44),.1,.24)
clear.surface_render_method='DITHERED'
clear.node_tree.nodes.get('Principled BSDF').inputs['Alpha'].default_value=.36
rgb = material('Keyboard_Chroma_RGB',(.034,.036,.04),.04,.41)
def plane(y):
    return 19.6+.083*y

def loop(x,y,w,d,r,z,n=2):
    points=[]
    for i,(a,b) in enumerate(((1,1),(-1,1),(-1,-1),(1,-1))):
        for j in range(n+1):
            t=(i+j/n)*pi/2
            u=x+a*(w/2-r)+r*cos(t)
            v=y+b*(d/2-r)+r*sin(t)
            points.append((u,v,z(v) if callable(z) else z))
    return points

def add(m,points,faces):
    verts,polys=groups[m]
    base=len(verts)
    polys.extend(tuple(base+i for i in face) for face in faces)
    verts.extend(points)

def solid(m,*rings):
    n=len(rings[0])
    faces=[tuple(reversed(range(n))),tuple(range((len(rings)-1)*n,len(rings)*n))]
    for k in range(len(rings)-1):
        for i in range(n):
            a=k*n+i
            b=k*n+(i+1)%n
            faces.append((a,b,b+n,a+n))
    add(m,sum(rings,[]),faces)

def block(m,x,y,w,d,r,lo,hi,n=2):
    solid(m,loop(x,y,w,d,r,lo,n),loop(x,y,w,d,r,hi,n))

def border(inset,h):
    return loop(0,0,361-2*inset,139-2*inset,4-inset,h,6)
solid(case,border(3,1.3),border(.6,4.4),border(.6,lambda y:plane(y)-2.3),
      border(1,lambda y:plane(y)-1.85))
solid(rubber,border(1,lambda y:plane(y)-1.85),border(1,lambda y:plane(y)-1.55))
solid(rim,border(.35,lambda y:plane(y)-1.55),border(0,lambda y:plane(y)-1.2),
      border(0,lambda y:plane(y)-.85),border(.84,lambda y:plane(y)-.01))
solid(deck,border(.84,lambda y:plane(y)-.01),border(.85,plane))
for x in (-150,150):
    for y in (-54,54):
        block(rubber,x,y,37,10,3,0,1.3,4)

# USB-C cross-sections extruded along negative Y.
def socket(m,w,h,r,start,end):
    solid(m,*[[(x,t,z) for x,z,_ in loop(-112,13,w,h,r,0,5)] for t in (start,end)])
cutter=material('Port tool',(0,0,0),0,1)
socket(cutter,14,7,2,71,63)
socket(rubber,13.9,6.9,1.99,64,63)
socket(rim,9.6,3.7,1.83,66,64)
socket(rubber,9,3.1,1.54,66.06,66)
socket(rubber,6.8,.8,.37,67,66.06)

font=bpy.data.fonts.load('/System/Library/Fonts/Supplemental/Arial.ttf')
def label(m,s,x,y,h,width,z):
    f=bpy.data.curves.new('Legend','FONT')
    f.font=font
    f.body=s
    f.resolution_u=2
    o=bpy.data.objects.new('type',f)
    scene.collection.objects.link(o)
    bpy.context.view_layer.update()
    mesh=o.to_mesh()
    coords=np.array([v.co[:2] for v in mesh.vertices])
    size=np.ptp(coords,axis=0)
    coords-=coords.min(axis=0)+size/2
    coords*=min(h/size[1],width/size[0])
    add(m,[(x+a,y+b,z(y+b)+.045) for a,b in coords],[p.vertices[:] for p in mesh.polygons])
    o.to_mesh_clear()
    bpy.data.objects.remove(o,do_unlink=True)
    bpy.data.curves.remove(f)

centers=[]
def key(row,pos,name,units=1):
    x=(pos+units/2-9.125)*19.25
    y=[53,23,4,-15,-34,-53][row]
    w=units*19.25-1.25
    height=[10.4,11,10.6,10.3,10.65,11][row]
    tilt=[-.073,-.084,-.055,-.021,.019,.056][row]
    def top(v):
        return plane(v)+height+(v-y)*tilt
    solid(caps,loop(x,y,w-.4,17.5,1,lambda v:plane(v)+2.8),
          loop(x,y,w,17.9,1,lambda v:plane(v)+3.18),
          loop(x,y,w-4,13.65,1.55,lambda v:top(v)-.42),
          loop(x,y,w-4.86,12.8,1.28,top))
    centers.append((x,y))
    block(rgb,x,y,13.9,13.9,1.3,plane,lambda v:plane(v)+1.45,1)
    block(rgb,x,y,10,10,1,lambda v:plane(v)+1.45,lambda v:plane(v)+2.8,1)
    block(clear,x,y,14.6,14.6,1.6,lambda v:plane(v)+.22,lambda v:plane(v)+2.8,1)
    if units>=2:
        for a in (-1,1):
            block(case,x+a*(50 if units>5 else 11.9),y,4,6,.6,plane,lambda v:plane(v)+2.8,1)
    if name=='menu':
        for a in (-2,2):
            block(rgb,x+a,y+2,.38,4,.1,top,lambda v:top(v)+.05,1)
            block(rgb,x,y+2+a,4.38,.38,.1,top,lambda v:top(v)+.05,1)
        for a in (-1,0,1):
            block(rgb,x,y+2+a,2.15,.35,.1,top,lambda v:top(v)+.05,1)
    elif name=='backspace':
        block(rgb,x,y+2,10,.52,.14,top,lambda v:top(v)+.05,1)
        label(rgb,'<',x-4,y+2,3.7,3,top)
    elif name=='win':
        for a in (-1,1):
            for b in (-1,1):
                block(rgb,x+a*1.15,y+2+b*1.15,1.98,1.98,.09,top,lambda v:top(v)+.05,1)
    elif name=='space':
        block(rgb,x,y+3.3,9,.54,.2,top,lambda v:top(v)+.05,1)
    else:
        label(rgb,name,x,y+2.1,3.65 if len(name)==1 else (1.65 if name.startswith(chr(39)) else 3.1),w-7,top)
    if name in ('F','J'):
        block(caps,x,y-3,4,.54,.22,top,lambda v:top(v)+.26,1)
    return pos+units

key(0,0,'esc')
for i in range(12):
    key(0,2+i+.5*(i//4),'F'+str(i+1))
rows=[
    [a+' '+b for a,b in zip('`1234567890-=','~!@#$%^&*()_+')]+[('backspace',2)],
    [('tab',1.5),*'QWERTYUIOP','[ {','] }',('\\ |',1.5)],
    [('caps',1.75),*'ASDFGHJKL','; :',"' "+chr(34),('enter',2.25)],
    [('shift',2.25),*'ZXCVBNM',', <','. >','/ ?',('shift',2.75)],
    [(s,6.25 if s=='space' else 1.25) for s in 'ctrl win alt space alt fn menu ctrl'.split()]]
for row,items in enumerate(rows,1):
    p=0
    for item in items:
        p=key(row,p,*((item,) if isinstance(item,str) else item))
    assert p==15
for row,items in enumerate(['prt sc|scr lk|pause','ins|home|pg up','del|end|pg dn','','|^|','<|v|>']):
    for i,s in enumerate(items.split('|')):
        if s:
            key(row,15.25+i,s)
assert len(centers)==87
for i,c in enumerate('RAZER'):
    label(rim,c,147+(i-2)*6,-15,3.9,4.6,plane)

# Bake radial spill separately so disabling emission restores bare metal.
def spectrum(m,w,h,intensity):
    x=np.linspace(-180.5,180.5,w)
    stops=[(0,.91,1),(.015,.095,1),(.94,.005,.81),(.29,1,.02),(0,1,.41),(1,.48,.006)]
    colors=np.array([np.interp(x,np.linspace(-171,171,len(stops)),channel) for channel in zip(*stops)]).T
    pixels=np.ones((h,w,4),dtype=np.float32)
    if m==deck:
        y=np.linspace(-69.5,69.5,h)[:,None]
        spill=np.zeros((h,w))
        for a,b in centers:
            spill+=np.exp(-((x-a)**2+(y-b)**2)/72)
        colors=colors*np.sqrt(spill[:,:,None])*.62
    pixels[:,:,:3]=colors
    im=bpy.data.images.new(m.name,w,h,alpha=False)
    im.pixels.foreach_set(pixels.ravel())
    im.pack()
    tree=m.node_tree
    tex=tree.nodes.new('ShaderNodeTexImage')
    tex.image=im
    bs=tree.nodes.get('Principled BSDF')
    tree.links.new(tex.outputs[0],bs.inputs['Emission Color'])
    bs.inputs['Emission Strength'].default_value=intensity
    m['isRgb']=True
spectrum(rgb,256,4,1.8)
spectrum(deck,384,148,1)

objects={}
for m,(verts,faces) in groups.items():
    mesh=bpy.data.meshes.new(m.name)
    mesh.from_pydata([(a*.001,b*.001,c*.001) for a,b,c in verts],[],faces)
    mesh.update()
    if m in (deck,rgb):
        uv=mesh.uv_layers.new()
        for l in mesh.loops:
            x,y,z=verts[l.vertex_index]
            uv.data[l.index].uv=(x/361+.5,y/139+.5)
    mesh.materials.append(m)
    obj=bpy.data.objects.new(m.name,mesh)
    scene.collection.objects.link(obj)
    objects[m]=obj

# Cut the case before inserting the connector tongue.
body=objects[case]
bpy.context.view_layer.objects.active=body
cut=body.modifiers.new('Socket','BOOLEAN')
cut.operation='DIFFERENCE'
cut.object=objects[cutter]
bpy.ops.object.modifier_apply(modifier=cut.name)
bpy.data.objects.remove(objects[cutter],do_unlink=True)
bpy.ops.export_scene.gltf(filepath=str(output),export_format='GLB',export_yup=True,export_extras=True)

# Optional precompression for the repository optimizer.
import subprocess, os
if os.getenv('KEYBOARD_QUANTIZE'):
    subprocess.run(['node','--input-type=module','-e',"""
import {NodeIO} from '@gltf-transform/core';
import {ALL_EXTENSIONS} from '@gltf-transform/extensions';
import {quantize,weld,reorder} from '@gltf-transform/functions';
import {MeshoptEncoder} from 'meshoptimizer';
await MeshoptEncoder.ready;
const io=new NodeIO().registerExtensions(ALL_EXTENSIONS);
const file=process.argv[1], doc=await io.read(file);
await doc.transform(quantize({quantizePosition:16,quantizeNormal:10,quantizeTexcoord:12}),weld(),reorder({encoder:MeshoptEncoder}));
await io.write(file,doc);
""",str(output)],check=True,cwd=root)

scene.world=bpy.data.worlds.new('Studio')
scene.world.color=(.17,.19,.23)
scene.render.engine='CYCLES'
scene.cycles.samples=6
scene.cycles.use_denoising=True
scene.render.resolution_x=1440
scene.render.resolution_y=810
scene.render.resolution_percentage=100
scene.render.image_settings.file_format='PNG'
bpy.ops.mesh.primitive_plane_add(size=8,location=(0,0,-.00001))
bpy.context.object.data.materials.append(material('Slate',(.035,.045,.057),0,.75))
def aim(obj):
    obj.rotation_euler=(Vector((0,0,.016))-obj.location).to_track_quat('-Z','Y').to_euler()
for loc,power,size in [((-.32,-.35,.46),6,.36),((.15,.32,.25),5,.29),((.45,-.13,.19),2,.24)]:
    bpy.ops.object.light_add(type='AREA',location=loc)
    lamp=bpy.context.object
    lamp.data.energy=power*.55
    lamp.data.size=size
    aim(lamp)
bpy.ops.object.camera_add()
cam=scene.camera=bpy.context.object
cam.data.clip_start=.005
cam.data.lens=62
for name,loc in [('top_view',(0,0,.8)),('front_34',(.32,-.55,.455)),('side_rear_34',(-.47,.59,.285))]:
    cam.location=loc
    aim(cam)
    cam.data.type='ORTHO' if name=='top_view' else 'PERSP'
    cam.data.ortho_scale=.39
    scene.render.filepath=str(views/(name+'.png'))
    bpy.ops.render.render(write_still=True)

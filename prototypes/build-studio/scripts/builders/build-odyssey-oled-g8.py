"""Odyssey G8. Design dimensions in mm, positive Y towards the back."""
import bpy, bmesh, numpy as np
from math import pi, sin, cos
from mathutils import Vector
from pathlib import Path

root = Path(__file__).resolve().parents[2]
output = root / 'public/models/Odyssey-OLED-G8-32.glb'
verify = Path('/Users/rokpolar/.paseo-agy-acp/Antigravity 2/antigravity-cli/brain/a555a8dc-159a-4afb-8351-41cbf79d2399/scratch/verify_monitor')
verify.mkdir(exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


def finish(name, color, metal=0, rough=.38, pixels=None, glow=0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.use_backface_culling = True
    tree = m.node_tree
    p = tree.nodes.get('Principled BSDF').inputs
    p['Base Color'].default_value = (*color, 1)
    p['Metallic'].default_value = metal
    p['Roughness'].default_value = rough
    if pixels is not None:
        h, w, _ = pixels.shape
        img = bpy.data.images.new(name, w, h, alpha=False)
        img.pixels.foreach_set(np.dstack((pixels.clip(0,1),np.ones((h,w)))).astype('f').ravel())
        img.pack()
        tex = tree.nodes.new('ShaderNodeTexImage')
        tex.image = img
        for key in ('Base Color','Emission Color'):
            tree.links.new(tex.outputs[0],p[key])
        p['Emission Strength'].default_value = glow
    return m


def eclipse():
    v,u = np.mgrid[0:1:288j,0:1:512j]
    rng = np.random.default_rng(83)
    d = np.hypot((u-.59)*16/9,v+1.05)-1.54
    light = np.exp(-((u-.32)/.22)**2)
    sky = np.zeros((*v.shape,3)) + [.018,.025,.058]
    def add(f,c):
        sky[:] += f[...,None]*np.array(c)
    add(np.exp(-abs(d)*7)*(.22+light),[.10,.31,.54])
    add(np.exp(-abs(d)*17)*(1-light),[.48,.14,.28])
    add((rng.random(v.shape)>.994)*rng.random(v.shape)**4,[.64,.72,.85])
    sky[d<0] *= .09
    add(np.exp(-abs(d)*90)*(.34+light),[.4,.56,.85])
    add(np.exp(-abs(d)*310),[.8,.74,.68])
    add(np.exp(-((u-.31)**2*650+(d*65)**2)),[1,.85,.68])
    for i in range(4):
        line = v-.12-i*.027-.13*(u-.5)**2-.045*np.sin(6*u+i*.28)
        add(np.exp(-abs(line)*110)*(.5+.45*np.cos(8*u+i)),[.08,.13,.24])
    return sky


silver = finish('Satin aluminium',(.58,.60,.63),.78,.31)
edge = finish('Diamond cut',(.75,.77,.8),.86,.22)
black = finish('Graphite',(.016,.018,.022),.26)
void = finish('Socket shadow',(.003,.004,.006))
steel = finish('Gunmetal',(.15,.17,.21),.68)
screen = finish('Blue hour', (0,0,0),.04,.36,eclipse(),.35)
palette = np.array([[0,.9,1],[.35,.2,1],[1,.08,.55],[1,.42,.07],[1,.95,.14],[0,1,.68],[0,.9,1]])
rgb = finish('Core Lighting+', (0,0,0),0,.24,np.tile(np.stack([
    np.interp(np.linspace(0,6,256),range(7),c) for c in palette.T],1),(4,1,1)),2)


def mesh(name, verts, faces, mat, bevel=0, smooth=False, uv=None):
    data = bpy.data.meshes.new(name)
    data.from_pydata((np.array(verts)*.001).tolist(), [], faces)
    obj = bpy.data.objects.new(name,data)
    scene.collection.objects.link(obj)
    data.materials.append(mat)
    if uv:
        layer = data.uv_layers.new()
        for loop in data.loops:
            layer.data[loop.index].uv = uv[loop.vertex_index]
    else:
        bm = bmesh.new()
        bm.from_mesh(data)
        bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
        bm.to_mesh(data)
        bm.free()
    if smooth or bevel:
        for f in data.polygons:
            f.use_smooth = True
    if bevel:
        mod = obj.modifiers.new('Fillet','BEVEL')
        mod.width = bevel*.001
        mod.segments = 2
        mod.harden_normals = True
        obj.modifiers.new('Face weighting','WEIGHTED_NORMAL')
    return obj


def rect(w,h,r=0,n=4):
    if not r:
        return [(a*w/2,b*h/2) for a,b in [(1,1),(-1,1),(-1,-1),(1,-1)]]
    return [(a*(w/2-r)+r*cos(t),b*(h/2-r)+r*sin(t))
            for i,(a,b) in enumerate([(1,1),(-1,1),(-1,-1),(1,-1)])
            for t in [(i+j/n)*pi/2 for j in range(n+1)]]


def plane(shape,y,z,x=0):
    return [(x+a,y,z+b) for a,b in shape]


def circle(r,y,z=348,x=0,n=96):
    return plane([(r*cos(i*2*pi/n),r*sin(i*2*pi/n)) for i in range(n)],y,z,x)


def loft(name,loops,mat,bevel=0,smooth=False,closed=False):
    n = len(loops[0])
    count = n*len(loops)
    faces = [] if closed else [list(range(n)),list(range(count-1,count-n-1,-1))]
    for k in range(0,count if closed else count-n,n):
        for i in range(n):
            a,b = k+i,k+(i+1)%n
            faces.append((a,b,(b+n)%count,(a+n)%count))
    return mesh(name,sum(loops,[]),faces,mat,bevel,smooth)


def block(name,x,y,z,w,d,h,mat,b=.3,r=0):
    return loft(name,[plane(rect(w,h,r),y+s*d/2,z,x) for s in (-1,1)],mat,b)


plate = [(132,120),(-132,120),(-132,-74),(-86,-120),(86,-120),(132,-74)]
loft('Plinth',[[(x,y,z) for x,y in plate] for z in (1,8)],silver,1.5)
for x in (-72,72):
    for y in (-101,101):
        block('Foot',x,y,.6,26,11,1.2,void,.25)
# Continuous tapered post with through opening.
post = loft('Lift',[[ (x,83+y,z) for x,y in rect(w,d)] for z,w,d in
                   [(7,48,36),(462,43,30)]],silver,2)
cut = block('Tool',0,83,125,26,60,79,void,0,4)
mod = post.modifiers.new('Cable pass','BOOLEAN')
mod.operation = 'DIFFERENCE'
mod.object = cut
post.modifiers.move(2,0)
bpy.context.view_layer.objects.active = post
bpy.ops.object.modifier_apply(modifier=mod.name)
bpy.data.objects.remove(cut,do_unlink=True)
block('Runner',0,66,310,36,5,290,black,.8)
block('Runner',0,65,47,38,2,76,black,.6)
block('Hinge',0,38,348,39,62,40,steel,4)
block('Rim',0,-27.75,348,719,4.5,414,edge,.65,4)
mask = block('Mask',0,-30.35,348,717,1.1,412,black,.23,3)
mask_cut = block('Tool',0,-30.35,351.25,705.6,4,394.1,void,0,0)
mask_mod = mask.modifiers.new('Display opening','BOOLEAN')
mask_mod.operation = 'DIFFERENCE'
mask_mod.object = mask_cut
bpy.context.view_layer.objects.active = mask
bpy.ops.object.modifier_apply(modifier=mask.modifiers[0].name)
bpy.ops.object.modifier_apply(modifier=mask_mod.name)
bpy.data.objects.remove(mask_cut,do_unlink=True)
mesh('Monitor_Screen',plane(rect(706,394.5),-30.82,351.25),[(0,1,2,3)],screen,
     uv=[(1,1),(0,1),(0,0),(1,0)])
block('Jog',0,-26,140,22,8,5,black,1)
block('Indicator',0,-30.1,140,6,.4,1,edge,.12)
# Smoothly transition the rectangular back into the circular light well.
def contour(a,b,p,y):
    pts=[]
    for i in range(96):
        x,z=cos(i*pi/48),sin(i*pi/48)
        r=(abs(x/a)**p+abs(z/b)**p)**(-1/p)
        pts.append((r*x,y,348+r*z))
    return pts


shell = loft('Mantle',[contour(*spec) for spec in [
    (352,201,24,-26),(349,198,23,-23),(330,185,16,-19),
    (300,170,10,-16),(254,151,6,-13),(194,135,4,-9),
    (148,122,3,-3),(123,112,2.4,3),(108,104,2,6),
    (99,99,2,7),(94,94,2,7),(92,92,2,6),(90,90,2,3),
    (89,89,2,0),(88,88,2,-2)]],silver,smooth=True)
loft('Well',[circle(88,-3),circle(88,1)],void)
loft('VESA',[circle(84,0),circle(84,1.5)],black)
loft('Pivot',[circle(42,1,n=48),circle(42,4,n=48)],void,1)
loft('Pivot cap',[circle(36,3,n=48),circle(36,8,n=48)],black,1)
for x in (-35,35):
    for z in (313,383):
        loft('Fastener',[circle(3,1,z,x,16),circle(3,2,z,x,16)],steel,.2)
        block('Drive',x,2,z,4,.2,.65,void,0)
verts,uv,faces=[],[],[]
for i in range(97):
    t=i*pi/48
    for r,y in [(84,1.6),(85,2.1),(88,2.1),(89,1.6)]:
        verts.append((r*cos(t),y,348+r*sin(t)))
        uv.append((i/96,.5))
    if i:
        for j in range(i*4-4,i*4-1):
            faces.append((j,j+4,j+5,j+1))
mesh('Monitor_Core_RGB_Ring',verts,faces,rgb,smooth=True,uv=uv)

# Follow the actual skin for the inset seams and grille.
bpy.context.view_layer.update()
def back(x,z):
    return shell.ray_cast((x*.001,.1,z*.001),(0,-1,0))[1].y*1000


def strip(name,points,width,material):
    loops=[]
    for i,(x,z) in enumerate(points):
        dx,dz=np.subtract(points[min(i+1,len(points)-1)],points[max(0,i-1)])
        a,b=np.array([-dz,dx])*width/2/np.hypot(dx,dz)
        loops.append([(x+s*a,back(x+s*a,z+s*b)+t,z+s*b)
                      for s,t in [(1,-1),(1,.23),(-1,.23),(-1,-1)]])
    loft(name,loops,material)


strip('Exhaust',[(x,514) for x in range(-224,225,8)],6,void)
for side in (-1,1):
    path=[(x,348) for x in range(96,241,4)]
    path.extend((240+28*sin(t),320+28*cos(t)) for t in np.linspace(.05,1.28,14))
    path.extend((267+i*.3,328-i) for i in range(3,164,4))
    strip('Seam',[(side*x,z) for x,z in path],1.6,steel)

loft('Terminal surround',[plane(rect(w,h,r,8),y,183) for w,h,r,y in
    [(252,57,25,-20),(242,53,24,-10),(235,48,22,-6),(229,44,21,-5),
     (220,36,17,-5),(215,32,15,-7),(214,31,15,-9)]],silver,smooth=True)
block('Bay',0,-9,183,214,1,31,steel,.25,15)
for x,shape in [(86,rect(12,13,4)),(61,[(-8,5),(8,5),(8,-5),(-5,-5),(-8,-2)]),
                (36,[(8,4),(-8,4),(-8,0),(-5,-4),(5,-4),(8,0)]),
                (12,[(8,4),(-8,4),(-8,0),(-5,-4),(5,-4),(8,0)]),
                (-16,rect(10,4,2)),(-45,rect(15,7)),(-68,rect(15,7)),(-89,rect(15,7))]:
    loft('Shield',[plane(shape,y,183,x) for y in (-9,-7)],edge,.24)
    loft('Socket',[plane([(a*.89,b*.82) for a,b in shape],y,183,x) for y in (-7.2,-6.85)],void)
    block('Contact',x,-6.85,184 if x<-20 else 183,4 if x in (86,-16) else 10,.35,1.4,steel,0)

# Batch repeated components by function.
groups={}
for obj in list(scene.objects):
    name=obj.name.split('.')[0]
    groups.setdefault(name,[]).append(obj)
for name,objs in groups.items():
    if len(objs)>1:
        bpy.ops.object.select_all(action='DESELECT')
        for obj in objs:
            obj.select_set(True)
        bpy.context.view_layer.objects.active=objs[0]
        bpy.ops.object.convert(target='MESH')
        bpy.ops.object.join()
        objs[0].data.name=name
bpy.ops.export_scene.gltf(filepath=str(output),export_yup=True,export_apply=True,
                          export_format='GLB',export_image_format='AUTO')

scene.render.engine='CYCLES'
scene.cycles.samples=5
scene.cycles.use_denoising=True
scene.render.resolution_x=960
scene.render.resolution_y=720
scene.render.resolution_percentage=100
scene.world=bpy.data.worlds.new('Studio')
scene.world.color=(.32,.34,.39)
scene.view_settings.view_transform='AgX'
scene.view_settings.look='AgX - Medium High Contrast'
def aim(obj):
    obj.rotation_euler=(Vector((0,0,.28))-obj.location).to_track_quat('-Z','Y').to_euler()


for pos,power,size in [((-.65,-.5,1.15),20,.6),((.68,.48,.85),16,.45),
                       ((-.62,.65,.36),10,.32)]:
    bpy.ops.object.light_add(type='AREA',location=pos)
    lamp=bpy.context.object
    lamp.data.energy=power
    lamp.data.size=size
    aim(lamp)
bpy.ops.mesh.primitive_plane_add(size=100)
bpy.context.object.data.materials.append(finish('Sweep',(.08,.09,.115)))
bpy.ops.object.camera_add()
cam=scene.camera=bpy.context.object
cam.data.lens=68
for name,pos in [('front_34',(.77,-1.6,.6)),('rear_34',(-1.14,1.32,.62)),
                 ('side_profile',(1.75,-.12,.41))]:
    cam.location=pos
    aim(cam)
    scene.render.filepath=str(verify/(name+'.png'))
    bpy.ops.render.render(write_still=True)

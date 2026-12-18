"""Blender -b -P scripts/builders/build-atmos.py -- /path/to/Atmos
Requires gltfpack 1.3.0 and cwebp in PATH. The two source .blend files are read only.
"""
import bpy as b
from mathutils import Matrix, Vector
from pathlib import Path
from math import pi
import os, sys, tempfile, subprocess

root = Path(__file__).resolve().parents[2] / 'public'
source = Path(sys.argv[sys.argv.index('--')+1])
palette = {
 'Mark':'Steel_Powder_Mark','Chamfer':'Alu_Anodized_Edge','ARGB':'LED_ARGB',
 'Shell':'Plastic_Matte_Shell','Graphite':'Plastic_Matte_Graphite',
 'Cold plate':'Copper_Pipe','Sleeve':'Plastic_Matte_Pads'
}
pump = {'ATMOS','Atmos cover','Louvre','Nameplate','Badge','Copper','Pump','Union'}
def build(color, block, tmp):
    b.ops.wm.open_mainfile(filepath=str(source/f'Atmos240-{color}.blend'))
    scene = b.context.scene
    stem = f'Atmos240-{color}-'+('Block' if block else 'Rad')
    parts=[]
    for obj in list(scene.objects):
        if obj.type!='MESH': continue
        name=obj.name.split('.')[0]
        is_block=name in pump or (name=='Light guide' and obj.parent is None)
        if name in ('Tube clip','Braided hose') or is_block!=block:
            b.data.objects.remove(obj,do_unlink=True)
            continue
        world=obj.matrix_world.copy()
        obj.parent=None
        obj.matrix_world=Matrix.Identity(4)
        obj.data=obj.data.copy()
        obj.data.transform(world)
        if block:
            obj.data.transform(Matrix.Translation((.012,.086,0)))
            if name=='Union':
                # Fit the extended display fittings into the pump envelope.
                for v in obj.data.vertices:
                    v.co.x=.04245+(v.co.x-.065)*.36
            elif name not in ('Copper','Pump'):
                obj.data.transform(Matrix.Diagonal((1,81/76.483,1,1)))
        else:
            obj.data.transform(Matrix.Rotation(-pi/2,4,'Z') @ Matrix.Translation((0,-.04,0)))
        parts.append(obj)
    b.context.view_layer.update()
    height=max(v.co.z for obj in parts for v in obj.data.vertices)
    for obj in parts:
        for v in obj.data.vertices:
            if block: v.co.z*=.05315/height
            elif v.co.z>.0272: v.co.z=.0272+(v.co.z-.0272)*.025/(height-.0272)
    for mat in b.data.materials:
        if mat.name not in palette: continue
        mat.use_backface_culling=True
        mat.name='SFF_'+palette[mat.name]
        bs=mat.node_tree.nodes.get('Principled BSDF')
        if mat.name!='SFF_LED_ARGB':
            c=bs.inputs['Base Color'].default_value
            for i,n in enumerate([22,24,29]): c[i]=max(c[i],(n/255)**2.2)
    for i,sign in enumerate([-1,1],1):
        obj=b.data.objects.new(('port_tube_' if block else 'port_rad_')+str(i),None)
        scene.collection.objects.link(obj)
        obj.location=(.04245,sign*.012,.020) if block else (sign*.018,-.129,.0272+.0176*.025/(height-.0272))
        parts.append(obj)
    b.ops.object.select_all(action='DESELECT')
    for obj in parts: obj.select_set(True)
    # A low neutral emissive term allows per-vertex fan colours in glTF.
    bs=b.data.materials['SFF_LED_ARGB'].node_tree.nodes.get('Principled BSDF')
    bs.inputs['Emission Strength'].default_value=.065
    if not block:
        for part in parts:
            if part.type=='MESH' and len(part.data.polygons)>650:
                part.modifiers.new('Studio budget','DECIMATE').ratio=.24
    raw=tmp/(stem+'.glb')
    b.ops.export_scene.gltf(filepath=str(raw),use_selection=True,export_apply=True,export_vertex_color='ACTIVE',export_format='GLB')
    subprocess.run(['gltfpack','-i',str(raw),'-o',str(root/'models'/raw.name),'-cc','-kn','-km','-si','0.46' if block else '0.20','-se','0.003','-vpf','-vp','16'],check=True)
    bs.inputs['Emission Strength'].default_value=.54
    cam=scene.camera
    target=Vector((0,0,.026))
    cam.location=target+Vector((.23,-.34,.4) if block else (.46,-.13,.53))
    cam.rotation_euler=(target-cam.location).to_track_quat('-Z','Y').to_euler()
    cam.data.ortho_scale=.145 if block else .349
    scene.render.resolution_x,scene.render.resolution_y=1024,768
    scene.render.film_transparent=True
    scene.cycles.samples=10
    scene.render.filepath=str(tmp/'preview.png')
    b.ops.render.render(write_still=True)
    dest=root/'previews'/(stem+'.webp')
    dest.parent.mkdir(exist_ok=True)
    for opts in [['-q','97'],['-q','100'],['-near_lossless','60']]:
        subprocess.run(['cwebp','-quiet',*opts,scene.render.filepath,'-o',str(dest)],check=True)
        if dest.stat().st_size>=50000:break
    print(stem,dest.stat().st_size,flush=True)
with tempfile.TemporaryDirectory() as folder:
    for color in ['Black','White']:
        for block in [True,False]:build(color,block,Path(folder))

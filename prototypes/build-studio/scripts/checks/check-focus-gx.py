"""Blender -b -P scripts/checks/check-focus-gx.py -- /path/to/masters"""
import sys
import bpy as b
from mathutils import Vector
from pathlib import Path
folder=Path(sys.argv[-1]).resolve()
for watts in (1000,750,850):
    p=folder/f"Seasonic-Focus-GX-{watts}.blend"
    b.ops.wm.open_mainfile(filepath=str(p))
    s=b.context.scene
    panel=s.objects['Vented steel']
    dg=b.context.evaluated_depsgraph_get()
    m=panel.evaluated_get(dg)
    for a in panel.data.splines[1:]:
        center=sum((v.co.xyz for v in a.points),Vector())/len(a.points)
        assert not m.ray_cast(center+Vector((0,0,2)),Vector((0,0,-1)))[0], center
    assert m.ray_cast(Vector((0,40,2)),Vector((0,0,-1)))[0]
    for name in ['Left panel','Right panel']:
        for o in b.data.collections[name].objects:
            if o.type=='FONT':assert (o.matrix_world.to_3x3()@Vector((0,1,0))).z>.99
    print(p,len(s.objects),len(panel.data.splines)-1,'holes OK')
    if '1000' in p.name:
        s.camera=s.objects['Exhaust view']
        s.render.resolution_percentage=85
        s.cycles.samples=10
        for name in ['Exhaust','Internal']:
            if name=='Internal':
                for col in ['Stamped cover and badge','Fan and heatsink','Left panel','Right panel']:
                    b.data.collections[col].hide_render=True
                cam=s.camera
                cam.data.ortho_scale=305
                cam.location=(-260,145,445)
                cam.rotation_euler=(Vector((0,-70,0))-cam.location).to_track_quat('-Z','Y').to_euler()
            s.render.filepath=str(folder/(name+'.png'))
            b.ops.render.render(write_still=True)

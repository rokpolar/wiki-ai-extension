"""Extract the evaluated Terra assemblies in Build Studio's millimetre coordinates."""
import json
import sys
import bpy

scene = bpy.context.scene
groups = ['front', 'rear', 'lid', 'left', 'right', 'floor', 'tray', 'tray', 'tray']
batches = {}
for obj in scene.objects:
    if obj.type == "FONT":
        obj.data.bevel_depth = 0
        obj.data.resolution_u = 3
    if obj.type == 'CURVE':
        obj.data.resolution_u = 4
        obj.data.bevel_resolution = 0
    for mod in obj.modifiers:
        if mod.type == 'BEVEL':
            if obj.name.startswith(("Fan deck", "Torx cap", "Standoff", "Knurled nut")):
                mod.show_viewport = False
            mod.segments = 1
            if mod.width < .2 and not obj.name.startswith(('Gullwing', 'Sliding lid')):
                mod.show_viewport = False

graph = bpy.context.evaluated_depsgraph_get()
for obj in scene.objects:
    idx = int(obj.users_collection[0].name[:2])
    if idx > 9 or obj.type == 'EMPTY':
        continue
    name = obj.name.split('.')[0]
    if name == 'Knurl':
        continue
    group = groups[idx - 1]
    fastener = (idx == 7 and name in ('Torx cap', 'Hex recess')
                and abs(obj.location.z - 183) < 1)
    if name in ('SFX cradle', 'PSU flange') or fastener:
        group = 'psu'
    material = obj.active_material.name
    key = (group, material, 'case_power_button' if name == 'Turned switch' else group + '_' + material)
    if name in ('SFX cradle', 'PSU flange', 'Angled AC plug'):
        key = (group, material, name.replace(' ', '_'))
    vertices, indices, lookup = batches.setdefault(key, ([], [], {}))
    evaluated = obj.evaluated_get(graph)
    mesh = evaluated.to_mesh()
    mesh.transform(obj.matrix_world)
    # The studio seats ITX on -X and the riser on +X. Keep the exterior lettering readable.
    mirror = idx >= 7 or (idx == 2 and name not in ('Milled rear surround', 'Rear engraving'))
    for v in mesh.vertices:
        x, y, z = v.co
        if mirror:
            x = -x
            if idx == 2:
                x += 13
            elif idx == 7 and name not in ('PSU flange', 'SFX cradle', 'Spine guide'):
                x += 14 if name in ("Adjustable motherboard and PSU carrier", "Standoff") or (name in ("Torx cap", "Hex recess") and abs(obj.location.x) < 10) else 0
            elif idx == 8:
                x += 14
        # Fold the two returns outside the 125 mm shell. Keep the fasteners on the lip.
        if name == 'PSU flange':
            y += 5.6 if obj.location.y > -85 else -5.6
        if fastener:
            y += 2 if obj.location.y > -85 else -2
        # Follow the SF1000 inlet at (+36, +1.25) in the SFX mounting plane.
        if name in ('Angled AC plug', 'Strain relief', 'AC extension'):
            t = max(0, min(1, (-y - 42) / 38))
            x -= 3.25 * t
            y -= 15 * t
            z += 4.6 * t
        # Fit the flexible loop inside the catalog envelope.
        if name == 'Woven pull tab':
            y = 158 + (y - 158) * .69755
        if name == "Release latch":
            x *= 76.5 / 76.8
        if name == "Switch mark":
            y += .045
        v.co = (x, z * 218 / 217.36, -y)
    mesh.update()
    if mirror:
        mesh.flip_normals()
    mesh.calc_loop_triangles()
    for tri in mesh.loop_triangles:
        for loop in tri.loops:
            p = mesh.vertices[mesh.loops[loop].vertex_index].co
            normal = mesh.corner_normals[loop].vector
            row = tuple(round(a, 3) for a in (*p, *normal))
            if row not in lookup:
                lookup[row] = len(vertices)
                vertices.append(row)
            indices.append(lookup[row])
    evaluated.to_mesh_clear()
with open(sys.argv[-1], 'w') as out:
    json.dump([[*key, v, i] for key, (v, i, _) in batches.items()], out)

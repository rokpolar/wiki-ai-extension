"""Separate converted Blender meshes before housing joins or material packing."""
import bpy as b
from mathutils import Matrix, Vector


def split_rotor(prefixes, center):
    meshes = [o for o in b.context.scene.objects if o.type == 'MESH']
    rotor = [o for o in meshes if o.name.partition('.')[0] in prefixes]
    housing = [o for o in meshes if o not in rotor]
    for o in meshes:
        o.select_set(o in rotor)
    b.context.view_layer.objects.active = rotor[0]
    b.ops.object.join()
    fan = b.context.object
    fan.data.transform(Matrix.Translation(-Vector(center)) @ fan.matrix_world)
    fan.matrix_world = Matrix.Translation(center)
    fan.name = 'fan_rotor_1'
    fan.select_set(False)
    for o in housing:
        o.select_set(True)
    b.context.view_layer.objects.active = housing[0]
    return fan

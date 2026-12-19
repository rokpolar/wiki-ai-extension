"""Blender background build. Requires gltfpack 1.3 in PATH. Geometry in mm."""

import bpy as b
from math import pi, sin, cos, tau
from mathutils import Matrix, Vector
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from blender_rotor import split_rotor


def material(name, h, m=0.65, r=0.38):
    a = b.data.materials.new("SFF_" + name)
    a.diffuse_color = tuple((v / 255) ** 2.2 for v in bytes.fromhex(h)) + (1,)
    a.use_nodes = True
    a.use_backface_culling = True
    bs = a.node_tree.nodes.get("Principled BSDF")
    for k, v in [("Base Color", a.diffuse_color), ("Metallic", m), ("Roughness", r)]:
        bs.inputs[k].default_value = v
    return a


def obj(name, m, r=0):
    o = b.context.object
    o.name = name
    o.data.materials.append(m)
    if r:
        f = o.modifiers.new("Edge", "BEVEL")
        f.width = r
        f.segments = 2
    return o


def box(name, pt, d, m, r=0.4):
    b.ops.mesh.primitive_cube_add(size=1, location=pt)
    o = obj(name, m, r)
    o.dimensions = d
    b.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return o


def cyl(name, pt, r, h, m, n=24):
    b.ops.mesh.primitive_cylinder_add(vertices=n, radius=r, depth=h, location=pt)
    return obj(name, m, 0.16)


def tube(name, pts, r, m, smooth=False):
    d = b.data.curves.new(name, "CURVE")
    d.dimensions = "3D"
    d.bevel_depth = r
    d.bevel_resolution = 2
    d.resolution_u = 6
    d.use_fill_caps = True
    a = d.splines.new("BEZIER" if smooth else "POLY")
    if smooth:
        a.bezier_points.add(len(pts) - 1)
        for k, p in zip(a.bezier_points, pts):
            k.co = p
            k.handle_left_type = k.handle_right_type = "AUTO"
    else:
        a.points.add(len(pts) - 1)
        for k, p in zip(a.points, pts):
            k.co = (*p, 1)
    o = b.data.objects.new(name, d)
    s.collection.objects.link(o)
    d.materials.append(m)


def mesh(name, v, f, m):
    d = b.data.meshes.new(name)
    d.from_pydata(v, [], f)
    d.update()
    o = b.data.objects.new(name, d)
    s.collection.objects.link(o)
    d.materials.append(m)
    return o


def label(name, p, word, size, m):
    b.ops.object.text_add(location=p)
    o = obj(name, m)
    o.data.body = word
    o.data.align_x = o.data.align_y = "CENTER"
    o.data.size = size
    o.data.extrude = 0.06
    o.data.resolution_u = 3


def ring(name, x, y, z, r, R, h, m, square=False):
    v = []
    f = []
    for i in range(96):
        a = tau * i / 96
        c, d = cos(a), sin(a)
        outer = min(R / max(abs(c), abs(d)), 81) if square else R
        for radius, dz in [(r, -h / 2), (outer, -h / 2), (outer, h / 2), (r, h / 2)]:
            v.append((x + c * radius, y + d * radius, z + dz))
        for j in range(4):
            k = (j + 1) % 4
            f.append(
                (4 * i + j, 4 * i + k, (4 * i + 4 + k) % 384, (4 * i + 4 + j) % 384)
            )
    mesh(name, v, [face[::-1] for face in f], m)


def fan(y, z, h, index=1):
    # Construct along Blender Z, then bake tower rotation into every mesh.
    old = set(s.objects)
    frame, blade, pad, count = {
        "L": (cream, brown, brown, 7),
        "I": (dark, black, steel, 11),
        "A": (grey, slate, slate, 11),
        "U": (dark, black, rubber, 9),
        "R": (dark, led, rubber, 7),
    }[kind]
    name = "Impeller" + str(index)
    ring("Duct", 0, 0, 0, 57, 60, h - 2, frame, True)
    for sign in (-1, 1):
        ring("Lip", 0, 0, sign * (h - 1) / 2, 57, 59.9, 1, frame)
        for side in (-1, 1):
            x, t = 52.5 * sign, 52.5 * side
            box("Pad", (x, t, 0), (15, 15, h), pad, 1.5)
            if kind in "AI":
                for face in (-1, 1):
                    tube(
                        "Trim",
                        [
                            (35 * sign, 59 * side, face * (h / 2 - 0.32)),
                            (59 * sign, 35 * side, face * (h / 2 - 0.32)),
                        ],
                        0.3,
                        steel,
                    )
            cyl("Socket", (x, t, h / 2 - 0.32), 3.35, 0.6, rubber)
            cyl("Fastener", (x, t, h / 2 - 0.17), 2, 0.34, steel, 6)
            tube("Stay", [(0, 0, 1.6 - h / 2), (x, t, 1.6 - h / 2)], 1.45, frame)
    cyl(name, (0, 0, 1), 21, h - 3, blade, 64)
    cyl(name, (0, 0, h / 2 - 0.35), 16, 0.3, black if kind != "L" else brown, 64)
    if kind == "A":
        for x, y0, w, d in [(0, 4, 16, 6), (-5, -4, 6, 7), (4, -4, 9, 7)]:
            box(name, (x, y0, h / 2 - 0.13), (w, d, 0.12), white, 0)
    elif kind == "I":
        ring(name, 0, 0, h / 2 - 0.12, 14, 15, 0.12, white)
        label(name, (0, 0, h / 2 - 0.1), "ID", 12, white)
    elif kind == "R":
        label(name, (0, 0, h / 2 - 0.1), "NZXT", 6, white)
    else:
        cyl(name, (0, 0, h / 2 - 0.14), 5, 0.2, steel, 32)
    for j in range(count):
        v = []
        f = []
        for i in range(15):
            t = i / 14
            for k in range(9):
                u = k / 8
                r = 20 + 35.8 * t - 1.6 * t**8 * (2 * u - 1) ** 6
                a = (j + (0.94 - 0.24 * t) * u) * tau / count + 0.22 * t + 0.54 * t * t
                v.append(
                    (
                        r * cos(a),
                        r * sin(a),
                        1 + h * ((u - 0.5) * (0.61 - 0.2 * t) - 0.28 * u * (1 - u)),
                    )
                )
                q = i * 9 + k
                if i * k:
                    f.append((q - 10, q - 1, q, q - 9))
        o = mesh(name, v, f, blade)
        for p in o.data.polygons:
            p.use_smooth = True
        o.modifiers.new("Skin", "SOLIDIFY").thickness = 0.72
    b.context.view_layer.update()
    mat = Matrix.Translation((0, y, z))
    if kind == "U":
        mat = mat @ Matrix.Rotation(pi / 2, 4, "X")
    for o in set(s.objects) - old:
        o.matrix_world = mat @ o.matrix_world
    rotors.append((name, (0, y, z)))


def air():
    pipe = coated if kind in "UI" else nickel
    fin = black if kind in "UI" else silver
    box("Base", (0, 0, 2), (40, 40, 4), nickel, 1)
    box("Solder", (0, 0, 7), (45, 39, 7), pipe, 1)
    box("Bridge", (0, 0, 12), (86, 12, 3), pipe)
    for x in (-39, 39):
        cyl("Post", (x, 0, 11), 2.6, 16, steel)
        cyl("Bolt", (x, 0, 19), 4, 3, pipe, 6)
        tube(
            "Spring",
            [
                (x + 3.4 * cos(j * pi / 5), 3.4 * sin(j * pi / 5), 13 + j * 0.1)
                for j in range(45)
            ],
            0.51,
            steel,
        )
    if kind == "U":
        for i in range(50):
            box("Fin", (0, 0, 39 + i * 2.28), (125, 58, 0.46), fin, 0)
        for j in range(-3, 4):
            a = j * 6.25
            x = j * 15.5
            y = 15 + 6 * (j % 2)
            tube(
                "Pipe",
                [
                    (x, -y, 154),
                    (x, -y, 43),
                    (x * 0.86, -25, 26),
                    (a, -15, 7),
                    (a, 0, 7),
                    (a, 15, 7),
                    (x * 0.86, 25, 26),
                    (x, y, 43),
                    (x, y, 154),
                ],
                3,
                pipe,
                True,
            )
            for side in (-1, 1):
                cyl("Tip", (x, y * side, 155), 2.52, 6, pipe)
        label("Stamp", (0, 0, 151.08), "noctua", 9, steel)
        for i, d in enumerate((-1, 1), 1):
            fan(43.5 * d, 97, 25, i)
            for side in (-1, 1):
                tube(
                    "Clip",
                    [
                        (side * x, d * y, z)
                        for x, y, z in [
                            (52, 54, 44),
                            (61, 45, 45),
                            (61, 24, 68),
                            (61, 20, 76),
                            (61, 20, 118),
                            (61, 24, 126),
                            (61, 45, 149),
                            (52, 54, 149),
                        ]
                    ],
                    0.6,
                    steel,
                )
        return
    # Dimensions along the pipe run include the bend and sealed ends.
    w, l, h, n, count = {
        "L": (128, 146, 70, 4, 58),
        "I": (120, 120, 57, 5, 54),
        "A": (120, 123.5, 67, 6, 55),
    }[kind]
    under = kind == "L"
    top = h if under else h - 15
    bottom = 49 if under else 22
    cy = 10 if under else 0
    fan(cy, 41.5 if under else top + 7.5, 15)
    end = cy - l / 2
    start = cy + l / 2
    for i in range(count):
        y = end + 4 + (l - 24) * i / (count - 1)
        box("Fin", (0, y, (bottom + top) / 2), (w, 0.42, top - bottom), fin, 0)
    for side in (-1, 1):
        box("Rail", (side * (w / 2 - 1), cy - 8, top - 3), (2, l - 21, 5), fin)
        tube(
            "Latch",
            [
                (side * x, cy + y, (bottom - 13 * t if under else top + 13 * t))
                for x, y, t in [
                    (52, -52, 1),
                    (59, -52, 1),
                    (59, -42, 0),
                    (59, 42, 0),
                    (59, 52, 1),
                    (52, 52, 1),
                ]
            ],
            0.48,
            steel,
        )
    for i in range(n):
        t = i - (n - 1) / 2
        a = t * 6.5
        x = t * 90 / (n - 1)
        z = (bottom + top) / 2
        # Sample a half ellipse to bound the return bend exactly.
        bend = [
            (
                x,
                start - 16 + 13 * sin(pi * j / 16),
                7 + (z - 7) * (1 - cos(pi * j / 16)) / 2,
            )
            for j in range(17)
        ]
        tube(
            "Pipe",
            [(a, -19, 7), (a, 14, 7), ((a + x) / 2, 28, 7)] + bend + [(x, end + 3, z)],
            3,
            pipe,
        )
        tip = cyl("Tip", (x, end + 2, z), 2.42, 4, pipe)
        tip.rotation_euler.x = pi / 2
    if under:
        box("Nameplate", (0, end + 3.7, 59.5), (127, 0.35, 20.8), silver)
        label("Stamp", (0, end + 3.48, 59.5), "noctua", 5, steel)
        b.context.object.rotation_euler.x = pi / 2


def aio():
    if kind == "B":
        cyl("Cold plate", (0, 0, 2), 28, 4, copper, 80)
        cyl("Retainer", (0, 0, 6), 35, 5, steel, 80)
        cyl("Pump", (0, 0, 34), 35.28, 55, dark, 96)
        ring("Bezel", 0, 0, 62, 31, 35.28, 4.48, steel)
        cyl("Light", (0, 0, 61.6), 31, 1, led, 96)
        for i in range(-4, 5):
            y = i * 6
            box(
                "Grille",
                (0, y, 62.7),
                (2 * (31**2 - y * y) ** 0.5, 2 if i else 10, 1.2),
                dark,
            )
        label("Mark", (0, 0, 63.45), "NZXT", 11, white)
        for i, d in enumerate((-1, 1), 1):
            for x, r, l, m in [
                (34, 7, 9, rubber),
                (39, 7.5, 3, steel),
                (42, 6, 4, dark),
            ]:
                cyl("Union", (x, d * 13, 24), r, l, m).rotation_euler.y = pi / 2
            ports["port_tube_" + str(i)] = (44, d * 13, 24)
    else:
        for d in (-1, 1):
            box("Tank", (0, d * 129.25, 13.5), (120, 18.5, 27), dark, 2)
            box("Channel", (58 * d, 0, 13.5), (4, 244, 27), steel)
            box("Frame", (59 * d, 0, 40), (2, 240, 24), dark)
        for i in range(141):
            box("Louver", (0, (i - 70) * 1.7, 13.5), (112, 0.45, 23), black, 0)
        for i in range(13):
            box("Coolant", (9 * i - 54, 0, 13.5), (2, 242, 25), steel)
        for i, d in enumerate((-1, 1), 1):
            fan(d * 60, 40, 26, i)
            cyl("Collar", (18 * d, -129, 32), 8, 10, steel)
            cyl("Outlet", (18 * d, -129, 39), 6.5, 6, rubber)
            ports["port_rad_" + str(i)] = (18 * d, -129, 42)


def export():
    b.ops.object.select_all(action="SELECT")
    b.context.view_layer.objects.active = next(iter(s.objects))
    b.ops.object.convert(target="MESH")
    # Reserve each name after splitting so Blender never suffixes rotor 2.
    fans = []
    for name, center in rotors:
        o = split_rotor([name], center)
        o.name = "Separated" + name
        fans.append(o)
    for i, o in enumerate(fans, 1):
        o.name = "fan_rotor_" + str(i)
    for o in fans:
        o.select_set(False)
    b.ops.object.join()
    body = b.context.object
    body.name = "Housing"
    body.data.transform(body.matrix_world)
    body.matrix_world = Matrix.Identity(4)
    for o in [body] + fans:
        o.data.transform(Matrix.Scale(0.001, 4))
        o.location *= 0.001
    for name, p in {"mate_primary": (0, 0, 0), **ports}.items():
        o = b.data.objects.new(name, None)
        s.collection.objects.link(o)
        o.location = Vector(p) * 0.001
        o["role"] = "mate" if name == "mate_primary" else "port"
        if name == "mate_primary":
            o["mountInterface"] = "rad.240.v1" if kind == "R" else "cooler.cpu.v1"
            o["assetSpecVersion"] = "2.0"
    folder = Path("/tmp/danawa-ref-coolers")
    folder.mkdir(exist_ok=True)
    raw = folder / (stem + ".glb")
    dest = Path(__file__).resolve().parents[2] / "public/models" / raw.name
    b.ops.export_scene.gltf(filepath=str(raw), export_format="GLB", export_extras=True)
    subprocess.run(
        [
            "gltfpack",
            "-i",
            str(raw),
            "-o",
            str(dest),
            "-cc",
            "-kn",
            "-km",
            "-ke",
            "-vpf",
            "-vp",
            "16",
        ],
        check=True,
    )
    s.world = b.data.worlds.new("Studio")
    s.world.color = (0.49, 0.51, 0.55)
    target = Vector((0, 0, 0.078 if kind == "U" else 0.031))

    def aim(o):
        o.rotation_euler = (target - o.location).to_track_quat("-Z", "Y").to_euler()

    for loc, power in [
        ((0.18, -0.15, 0.24), 2.7),
        ((-0.14, -0.18, 0.1), 1.45),
        ((0.1, 0.15, 0.18), 2.45),
    ]:
        b.ops.object.light_add(type="AREA", location=loc)
        o = b.context.object
        o.data.energy = power
        o.data.size = 0.15
        aim(o)
    b.ops.object.camera_add(
        location=target
        + Vector(
            (
                0.32,
                0.45 if kind in "IA" else -0.45,
                {"U": 0.22, "L": 0.18}.get(kind, 0.56),
            )
        )
    )
    cam = s.camera = b.context.object
    aim(cam)
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = {"R": 0.35, "U": 0.25, "B": 0.125}.get(kind, 0.225)
    s.render.engine = "CYCLES"
    s.cycles.samples = 5
    s.render.resolution_x = s.render.resolution_y = 480
    s.render.filepath = str(folder / ("preview-" + stem + ".png"))
    b.ops.render.render(write_still=True)


for kind, stem in zip(
    "LIAUBR",
    [
        "NH-L12S",
        "IS-55-Black",
        "AXP120-X67",
        "NH-U12A-chromax-black",
        "KrakenCore240-Block",
        "KrakenCore240-Rad",
    ],
):
    b.ops.wm.read_factory_settings(use_empty=True)
    s = b.context.scene
    ports = {}
    rotors = []
    silver = material("Heatsink_Fin_Silver", "c3c6c8", 0.84)
    black = material("Heatsink_Fin_Black", "303138", 0.62)
    copper = material("Copper_Pipe", "d08555")
    coated = material("Alu_Anodized_Black", "222428")
    nickel = material("Alu_Anodized_Nickel", "d6d4ce", 0.92, 0.22)
    steel = material("Steel_Powder_Grey", "464950")
    dark = material("Plastic_Matte_Frame", "25272b", 0.06)
    rubber = material("Plastic_Matte_Rubber", "191b21", 0, 0.7)
    grey = material("Plastic_Matte_Gray", "969c99", 0.08)
    slate = material("Plastic_Matte_Slate", "49575c", 0.09)
    white = material("Plastic_Matte_Print", "fafafa", 0)
    cream = material("Plastic_Matte_Sand", "e4c7a2", 0)
    brown = material("Plastic_Matte_Brown", "874632", 0)
    led = material("LED_ARGB", "84d4ff", 0)
    bs = led.node_tree.nodes.get("Principled BSDF")
    bs.inputs["Emission Color"].default_value = led.diffuse_color
    bs.inputs["Emission Strength"].default_value = 0.65
    if kind in "BR":
        aio()
    else:
        air()
    export()

"""Three original interiors for the booking demo. Render with Blender 5.3's bpy."""

import argparse
import math
import random
from math import cos, sin, tau
from pathlib import Path

import bpy
from mathutils import Vector

OUT = Path(__file__).resolve().parents[1] / "docs" / "rooms"


def color(code):
    vals = [int(code[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(x / 12.92 if x < 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in vals)


def mat(name, code, rough=0.62, metal=0, grain=0, glow=0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nodes = m.node_tree.nodes
    bs = nodes["Principled BSDF"]
    bs.inputs["Base Color"].default_value = (*color(code), 1)
    bs.inputs["Roughness"].default_value = rough
    bs.inputs["Metallic"].default_value = metal
    if glow:
        bs.inputs["Emission Color"].default_value = (*color(code), 1)
        bs.inputs["Emission Strength"].default_value = glow
    if grain:
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = grain
        noise.inputs["Detail"].default_value = 3.8
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.33
        bump.inputs["Distance"].default_value = 0.018
        m.node_tree.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        m.node_tree.links.new(bump.outputs["Normal"], bs.inputs["Normal"])
    return m


def add(name, data, at):
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = at
    return obj


def mesh(name, points, faces, material, smooth=False):
    data = bpy.data.meshes.new(name)
    data.from_pydata(points, [], faces)
    data.update()
    shape = add(name, data, (0, 0, 0))
    return surface(shape, material, smooth=smooth)


def surface(shape, material, bevel=0, smooth=False):
    shape.data.materials.append(material)
    if smooth:
        for face in shape.data.polygons:
            face.use_smooth = True
    if bevel:
        edge = shape.modifiers.new("Round edges", "BEVEL")
        edge.width, edge.segments = bevel, 6 if bevel > 0.025 else 3
        shape.modifiers.new("Face normals", "WEIGHTED_NORMAL")
    return shape


def block(x, y, z, w, d, h, material, bevel=0.004, yaw=0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(x, y, z))
    shape = bpy.context.object
    shape.dimensions = (w, d, h)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    shape.rotation_euler.z = yaw
    return surface(shape, material, bevel)


def tube(a, b, r, material, r2=None, bevel=0.002, n=48):
    a, b = Vector(a), Vector(b)
    axis = b - a
    bpy.ops.mesh.primitive_cone_add(
        vertices=n, radius1=r, radius2=r if r2 is None else r2, depth=axis.length, location=(a + b) / 2
    )
    item = bpy.context.object
    item.rotation_euler = axis.to_track_quat("Z", "Y").to_euler()
    return surface(item, material, bevel, smooth=True)


def post(x, y, z, r, h, material, r2=None, bevel=0.003, n=48):
    return tube((x, y, z), (x, y, z + h), r, material, r2, bevel, n)


def ball(x, y, z, sx, sy, sz, material):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, location=(x, y, z))
    shape = bpy.context.object
    shape.scale = (sx, sy, sz)
    return surface(shape, material, smooth=True)


def softbox(origin, target, size, height, power, tint):
    light = bpy.data.lights.new("Soft source", "AREA")
    light.shape = "RECTANGLE"
    light.size = size
    light.size_y = height
    light.energy = power
    light.color = color(tint)
    lamp = add("Daylight", light, origin)
    lamp.rotation_euler = (Vector(target) - lamp.location).to_track_quat("-Z", "Y").to_euler()


def setup(eye, aim, lens, bright=1):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    random.seed(41)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.max_bounces = 6
    scene.cycles.use_denoising = True
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 4
    scene.render.image_settings.file_format = "WEBP"
    scene.render.image_settings.quality = 91
    scene.render.image_settings.color_mode = "RGB"
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    world = bpy.data.worlds.new("Sky")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.82, 0.9, 1, 1)
    world.node_tree.nodes["Background"].inputs[1].default_value = 0.79 * bright
    scene.world = world
    camera = add("Camera", bpy.data.cameras.new("Interior"), eye)
    camera.data.lens = lens
    camera.data.clip_start = 0.06
    camera.rotation_euler = (Vector(aim) - camera.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera
    sun = bpy.data.lights.new("Late morning", "SUN")
    sun.energy = 6.3 * bright
    sun.angle = 0.037
    sun.color = color("ffe2b7")
    obj = add("Late morning", sun, (-8, -4, 7))
    obj.rotation_euler = Vector((0.93, 0.74, -0.59)).to_track_quat("-Z", "Y").to_euler()
    softbox((-4.35, -1, 2.5), (0.1, 1.3, 1.4), 4.4, 3.4, 430 * bright, "e4ecff")
    softbox((0.9, -3.45, 3.1), (-0.1, 1.7, 0.74), 3.7, 3.6, 70 * bright, "ffecda")
    return scene


def room(plaster, ground, frame, back=True):
    block(0, 0, -0.06, 11, 15, 0.12, ground)
    block(0, 0, 4.52, 10, 14, 0.1, plaster)
    block(4.8, 0, 2.24, 0.2, 14, 4.5, plaster)
    if back:
        block(0, 3.81, 2.25, 10, 0.21, 4.5, plaster)
    # A full-height window with structural piers and a real shadow grid.
    for y, h, depth in [(-5.3, 4.5, 2.4), (3.43, 4.5, 1.62)]:
        block(-3.92, y, h / 2, 0.27, depth, h, plaster)
    block(-3.92, -0.7, 0.145, 0.29, 7, 0.29, plaster)
    block(-3.92, -0.7, 4.28, 0.29, 7, 0.54, plaster)
    for i in range(8):
        y = -4.05 + i * 0.955
        block(-3.935, y, 2.16, 0.09, 0.053, 3.83, frame)
    for z in (0.32, 1.57, 2.82, 4.02):
        block(-3.935, -0.71, z, 0.095, 6.81, 0.045, frame)
    block(-3.84, -0.71, 0.31, 0.48, 6.85, 0.068, plaster)
    sky = mat("Discreet exterior", "e1e7eb", glow=1.3)
    exterior = block(-6, 0, 2.5, 0.04, 24, 12, sky)
    exterior.visible_shadow = False
    exterior.visible_diffuse = False


def arch(cx, radius, height, front, back, plaster, inside):
    # Recessed circular head. The room wall and reveals meet without overlapping faces.
    left, right = cx - radius, cx + radius
    block((-5 + left) / 2, front + 0.075, 2.25, left + 5, 0.15, 4.5, plaster)
    block((5 + right) / 2, front + 0.075, 2.25, 5 - right, 0.15, 4.5, plaster)
    block(cx, back + 0.08, 2.25, 2 * radius + 0.2, 0.16, 4.5, inside)
    block(left - 0.055, (back + front) / 2, height / 2, 0.115, back - front + 0.015, height, plaster, 0.001)
    block(right + 0.055, (back + front) / 2, height / 2, 0.115, back - front + 0.015, height, plaster, 0.001)
    archway = []
    for i in range(65):
        angle = i * math.pi / 64
        x, z = cx + radius * cos(angle), height + radius * sin(angle)
        archway.extend([(x, front, z), (x, front, 4.5), (x, back, z)])
    faces = []
    for i in range(0, 192, 3):
        faces.extend([(i, i + 1, i + 4, i + 3), (i, i + 3, i + 5, i + 2)])
    mesh("Arched niche", archway, faces, plaster)
    block(cx, (front + back) / 2, 0.18, radius * 2 + 0.01, back - front + 0.045, 0.36, plaster, 0.013)


def plant(x, y, size, pot, green, wood):
    post(x, y, 0, 0.2 * size, 0.49 * size, pot, 0.29 * size, 0.009)
    post(x, y, 0.47 * size, 0.272 * size, 0.016 * size, wood)
    root = Vector((x, y, 0.46 * size))
    for k in range(7):
        a = k * tau / 7 + 0.3
        length = random.uniform(0.7, 1.65) * size
        end = root + Vector((cos(a) * length * 0.29, sin(a) * length * 0.29, length))
        tube(root, end, 0.011 * size, wood, 0.005 * size, 0, n=12)
        for j in range(4):
            start = root.lerp(end, 0.39 + 0.196 * j)
            az = a + (-1) ** j * 1.14
            axis = Vector((cos(az), sin(az), 0.6 + random.uniform(-0.4, 0.8))).normalized()
            direction = Vector((-sin(az), cos(az), 0))
            vertices = []
            for n in range(13):
                t = n / 12
                mid = start + axis * t * 0.48 * size + Vector((0, 0, sin(math.pi * t) * 0.102 * size))
                half = direction * (sin(math.pi * t) ** 0.7) * 0.123 * size
                vertices.extend([mid - half, mid + Vector((0, 0, -0.026 * size * sin(math.pi * t))), mid + half])
            quads = [(i, i + 1, i + 4, i + 3) for i in range(36) if i % 3 != 2]
            mesh("Leaf", vertices, quads, green[(j + k) % len(green)], smooth=True)


def lounge(x, y, fabric, base, pillow):
    block(x, y, 0.137, 2.49, 0.89, 0.24, base, 0.077)
    for i in (-1, 0, 1):
        block(x + i * 0.901, y - 0.06, 0.367, 0.914, 1.033, 0.356, fabric, 0.145)
        block(x + i * 0.901, y + 0.349, 0.704, 0.921, 0.325, 0.59, fabric, 0.151).rotation_euler.x = -0.14
    for side in (-1, 1):
        block(x + side * 1.407, y - 0.025, 0.516, 0.314, 0.99, 0.6, fabric, 0.142)
        cushion = block(x + side * 1.043, y - 0.018, 0.743, 0.477, 0.254, 0.49, pillow, 0.103, side * -0.22)
        cushion.rotation_euler.y = side * 0.205
        cushion.rotation_euler.x = -0.28


def still_life(x, y, z, body, wood):
    ball(x, y, z + 0.145, 0.129, 0.129, 0.163, body)
    post(x, y, z + 0.245, 0.065, 0.132, body, 0.047, 0.005)
    for i in range(5):
        d = (i - 2) * 0.085
        stem = (x + d, y + 0.1 * sin(i * 1.4), z + 0.674 + cos(i * 4.5) * 0.11)
        tube((x, y, z + 0.336), stem, 0.0031, wood, 0.002, 0, 10)
        flower = ball(*stem, 0.018, 0.024, 0.085, wood)
        flower.rotation_euler.y = d * 2


def sunroom():
    scene = setup((2.25, -5.65, 1.62), (-0.18, 1.43, 1.46), 34, 0.88)
    wall = mat("Mineral plaster", "ecdfcc", grain=88)
    sand = mat("Limestone", "d6c5a9", grain=240)
    timber = mat("Oak", "956c48", grain=85)
    fabric = mat("Cream boucle", "ece2ce", grain=164)
    clay = mat("Fired plaster", "be6545", grain=81)
    biscuit = mat("Oat rug", "c7a781", grain=310)
    green = [mat("Leaf", c, 0.41) for c in ("486338", "677d4a", "253d26")]
    room(wall, sand, timber, back=False)
    arch(0.26, 1.573, 1.92, 3.24, 3.72, wall, clay)
    block(-0.36, 0.74, 0.018, 4.48, 2.87, 0.036, biscuit, 0.017)
    for side in (-1, 1):
        for i in range(3):
            block(-0.36 + side * (2.08 - 0.067 * i), 0.74, 0.038, 0.019, 2.868, 0.003, fabric, 0)
    lounge(-0.31, 1.594, fabric, timber, mat("Sienna linen", "b66138", grain=120))
    plant(-2.51, 1.596, 1.07, clay, green, timber)
    post(0.32, 0.048, 0.036, 0.276, 0.402, timber, 0.354, 0.018)
    post(0.32, 0.048, 0.431, 0.594, 0.074, wall, 0.594, 0.025)
    still_life(0.49, 0.026, 0.506, clay, timber)
    block(0.055, -0.04, 0.523, 0.26, 0.196, 0.035, timber, 0.003, 0.29)
    block(0.035, -0.028, 0.55, 0.237, 0.178, 0.026, fabric, 0.003, 0.126)
    post(1.955, 1.53, 0, 0.239, 0.609, sand, 0.238, 0.026)
    post(1.955, 1.53, 0.61, 0.302, 0.044, timber, 0.3, 0.011)
    paper = mat("Paper shade", "ffe7c0", glow=0.22, grain=86)
    for i, (z, r) in enumerate(((2.544, 0.43), (2.03, 0.319))):
        x = 1.883 + i * 0.544
        post(x, 1.77, z, 0.008, 4.48 - z, timber)
        ball(x, 1.77, z, r, r, r * 1.15, paper)
        post(x, 1.77, z + r * 1.13, 0.052, 0.044, timber)
    return scene


def sweep(x, width, material, base=0.006):
    contour = [(-2.16, base), (1.37, base)]
    contour.extend((1.37 + 0.89 * sin(tau * i / 128), base + 0.89 * (1 - cos(tau * i / 128))) for i in range(1, 33))
    contour.append((2.26, 3.83))
    points = [(px, y, z) for y, z in contour for px in (x - width / 2, x + width / 2)]
    faces = [(i, i + 1, i + 3, i + 2) for i in range(0, len(points) - 2, 2)]
    mesh("Seamless paper", points, faces, material, True)


def stand(x, y, z, black, silver, direction=1):
    for i in range(3):
        a = i * tau / 3 + 0.21
        tube((x, y, 0.432), (x + cos(a) * 0.416, y + sin(a) * 0.416, 0.019), 0.017, black, bevel=0.004)
        tube((x, y, 0.117), (x + cos(a) * 0.266, y + sin(a) * 0.266, 0.173), 0.009, silver)
    post(x, y, 0.086, 0.026, 1.127, black)
    post(x, y, 1.20, 0.018, z - 1.17, silver)
    for height in (0.11, 0.392, 1.12, z - 0.185):
        post(x, y, height, 0.039, 0.068, black)
        tube((x, y, height + 0.04), (x + 0.09, y, height + 0.04), 0.014, black)
    axis = Vector((0.79 * direction, -0.22, -0.33)).normalized()
    start = Vector((x, y, z))
    tube(start - axis * 0.187, start + axis * 0.194, 0.105, black, bevel=0.014)
    tube(start + axis * 0.172, start + axis * 0.594, 0.106, black, 0.536, 0.007, 8)
    white = mat("Diffusion cloth", "fffbf6", glow=0.22)
    tube(start + axis * 0.59, start + axis * 0.61, 0.531, white, 0.529, 0.001, 8)
    for offset in (-0.11, 0.115):
        tube((x, y, z - 0.18), (x, y + offset, z - 0.153), 0.014, black)
        tube((x, y + offset, z - 0.153), (x, y + offset, z), 0.014, black)


def cyclorama():
    scene = setup((-2.66, -6.14, 1.85), (0.093, 0.483, 1.55), 31.5, 0.72)
    white = mat("White wall", "f5f4ed", grain=103)
    floor = mat("Warm concrete", "bab7b1", grain=126)
    steel = mat("Powder coat", "282a2b", 0.32, 0.56)
    silver = mat("Aluminium", "babbb9", 0.31, 0.84)
    blue = mat("Blue paper", "8599bf", grain=112)
    red = mat("Vermilion", "e45727", 0.27)
    wood = mat("Birch", "c39662", grain=65)
    room(white, floor, steel)
    sweep(0.28, 4.35, blue)
    tube((-1.998, 2.255, 3.82), (2.559, 2.255, 3.82), 0.068, blue)
    for x in (-2.044, 2.596):
        post(x, 2.273, 0, 0.026, 3.91, steel)
        block(x, 2.273, 0.024, 0.38, 0.48, 0.052, steel)
        block(x, 2.273, 3.815, 0.082, 0.192, 0.192, steel)
    for height, material in ((4.018, white), (4.20, red)):
        tube((-1.92, 2.282, height), (2.463, 2.282, height), 0.066, material)
    stand(-2.534, -0.452, 2.236, steel, silver, 1)
    stand(3.029, 0.56, 2.514, steel, silver, -1)
    block(0.612, 0.719, 0.439, 0.775, 0.775, 0.872, white, 0.016, 0.195)
    block(1.039, 0.028, 0.218, 0.647, 0.647, 0.431, white, 0.012, -0.129)
    post(-0.583, 0.088, 0.771, 0.238, 0.055, red, bevel=0.017)
    for i in range(3):
        angle = i * tau / 3 + 0.074
        tube(
            (-0.583 + 0.265 * cos(angle), 0.088 + 0.265 * sin(angle), 0.017),
            (-0.583 + 0.157 * cos(angle), 0.088 + 0.157 * sin(angle), 0.786),
            0.025,
            wood,
            0.024,
            0.008,
        )
    bpy.ops.mesh.primitive_torus_add(
        major_radius=0.232, minor_radius=0.01, major_segments=56, minor_segments=12, location=(-0.583, 0.088, 0.249)
    )
    surface(bpy.context.object, red, smooth=True)
    return scene


def loft():
    scene = setup((2.62, -5.87, 1.57), (-0.255, 1.464, 1.29), 34, 0.72)
    wall = mat("Slate plaster", "43484b", grain=85)
    timber = mat("Walnut", "78472e", 0.36, grain=45)
    wood = [mat("Oak", code, 0.46, grain=147) for code in ("835734", "926445", "956444", "996944", "86523a")]
    steel = mat("Black steel", "242429", 0.32, 0.51)
    velvet = mat("Amber corduroy", "c47631", grain=142)
    book = mat("Book pages", "efddc2", grain=94)
    forest = mat("Forest cotton", "204e46", grain=104)
    green = [mat("Leaf", code, 0.39) for code in ("385733", "647a46", "233822")]
    brass = mat("Brass", "cd9549", 0.29, 0.8)
    room(wall, timber, steel)
    for i in range(47):
        block(-4.33 + i * 0.207, -0.05, 0.015, 0.206, 10.05, 0.031, random.choice(wood), 0.002)
    for i in range(20):
        block(1.257 + i * 0.112, 3.549, 2.237, 0.071, 0.156, 4.45, wood[i % 5], 0.006)
    post(-0.331, 0.749, 0.037, 1.901, 0.018, mat("Woven rug", "a69273", grain=270), bevel=0.002, n=120)
    lounge(-0.586, 1.588, velvet, timber, forest)
    plant(1.913, 1.741, 1.314, wall, green, timber)
    block(-0.74, 3.51, 2.054, 2.374, 0.065, 1.85, timber, 0.021)
    block(-0.74, 3.447, 2.054, 2.287, 0.017, 1.773, book)
    block(-0.74, 3.428, 2.054, 1.925, 0.013, 1.423, forest)
    tube((-0.982, 3.404, 2.113), (-0.982, 3.419, 2.113), 0.567, velvet)
    block(-0.535, 3.389, 1.814, 1.061, 0.012, 0.585, mat("Carmine", "943c23"))
    block(-0.924, 3.377, 1.964, 0.419, 0.01, 0.9, book)
    post(-2.648, 0.91, 0.03, 0.349, 0.049, steel)
    post(-2.648, 0.91, 0.06, 0.02, 1.97, brass)
    post(-2.648, 0.91, 1.694, 0.455, 0.561, mat("Honey paper", "ffc578", grain=158, glow=0.59), 0.31)
    post(0.018, 0.014, 0.045, 0.346, 0.348, timber, 0.231, 0.009)
    post(0.018, 0.014, 0.378, 0.567, 0.062, steel, bevel=0.019)
    block(-0.047, 0.017, 0.456, 0.343, 0.218, 0.025, book, 0.004, 0.237)
    block(-0.027, 0.001, 0.488, 0.357, 0.199, 0.037, wood[2], 0.004, 0.016)
    ball(0.249, 0.037, 0.573, 0.082, 0.082, 0.128, brass)
    return scene


SCENES = {"sun": sunroom, "sky": cyclorama, "loft": loft}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, default=OUT)
    cli.add_argument("--width", type=int, default=1360)
    cli.add_argument("--samples", type=int, default=40)
    cli.add_argument("--rooms", nargs="+", choices=list(SCENES), default=list(SCENES))
    args = cli.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for name in args.rooms:
        scene = SCENES[name]()
        scene.cycles.samples = args.samples
        scene.render.resolution_x = args.width
        scene.render.resolution_y = round(args.width * 0.835)
        scene.render.filepath = str((args.out / (name + ".webp")).resolve())
        bpy.ops.render.render(write_still=True)
        print("Rendered", name, flush=True)

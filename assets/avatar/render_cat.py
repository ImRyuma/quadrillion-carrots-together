"""Draws cat.blend for review, in the poses Avatar.cs gives it (same formulas, same constants).

    blender -b assets/avatar/cat.blend -P assets/avatar/render_cat.py -- <output folder> [views] [poses] [colors] [face]
"""
import math
import os
import sys

import bpy
from mathutils import Matrix, Vector

args = sys.argv[sys.argv.index("--") + 1:]
OUT, WANT = os.path.abspath(args[0]), args[1:] or ["views", "poses", "colors", "face"]
os.makedirs(OUT, exist_ok=True)

FLIP = Matrix(((-1, 0, 0), (0, 0, 1), (0, -1, 0)))  # Blender -> Unity axes
NAMES = ["Body", "LegL", "LegR", "ArmL", "ArmR", "Head", "Tail"]
BASE = {n: bpy.data.objects[n] for n in NAMES}
REST = {n: BASE[n].location.copy() for n in NAMES}
GRIP = Vector((-0.325, -0.03, 0.44)) - REST["ArmR"]
PALETTE = [(1, .55, .1), (.25, .55, 1), (.3, .85, .35), (.95, .3, .3), (.8, .4, .95), (1, .85, .2), (.2, .9, .9), (1, .45, .75)]


def euler(x, y, z):
    """Unity's Quaternion.Euler as a Blender matrix."""
    rx, ry, rz = (Matrix.Rotation(math.radians(a), 3, k) for a, k in ((x, "X"), (y, "Y"), (z, "Z")))
    return (FLIP.transposed() @ (ry @ rx @ rz) @ FLIP).to_4x4()


def pose(speed=0.0, phase=0.0, crouch=0.0, air=0.0, use=0.0, use_time=0.0, tool=None, pitch=0.0, time=0.0):
    """Avatar.cs, Update: the pivots' local matrices."""
    walk = min(max(speed / 3, 0), 1) * (1 - air)
    sw = math.sin(phase) * (45 if speed > 6 else 32) * walk
    bob = abs(math.cos(phase)) * 0.03 * walk - 0.22 * (1 - math.cos(math.radians(sw)))  # the wider the stride, the lower the hips
    y = bob - 0.2 * crouch + math.sin(time * 2) * 0.01
    dig = use * (25 if tool == "hands" else 5)
    m = {"Body": Matrix.Translation((0, 0, y)) @ euler(12 * crouch + dig * 0.5 + (6 * walk if speed > 6 else 0), 0, 0)}
    lift = Matrix.Translation((0, 0, 0.2 * crouch))  # crouching, the legs slide up into the dungarees and stay upright
    m["LegL"], m["LegR"] = lift @ euler(sw - 12 * crouch - 20 * air, 0, 0), lift @ euler(-sw - 12 * crouch + 25 * air, 0, 0)
    m["Head"] = euler(pitch * 0.6 - dig * 0.5, 0, 0)
    sway = math.sin(time * 1.6) * 3
    al, ar, alz, arz = -sw * 0.9 - 30 * air, sw * 0.9 - 30 * air, -6 - sway - 35 * air, 6 + sway + 35 * air
    if tool and tool != "hands":
        ar, arz = -70 + pitch * 0.5, 6
    if use:
        cycle = math.sin(use_time * 9)
        if tool == "hands":
            pull = -75 + cycle * 18
            al, ar, alz, arz = al + (pull - al) * use, ar + (pull - ar) * use, alz + (8 - alz) * use, arz + (-8 - arz) * use
        else:
            ar += cycle * 20 * use
            al += (-55 - al) * use
    m["ArmL"], m["ArmR"] = euler(al, 0, alz), euler(ar, 0, arz)
    m["Grip"] = euler(-ar + pitch * 0.6 + math.sin(use_time * 9) * 15 * use, 0, -arz)
    m["Tail"] = euler(math.sin(time * 2.1) * 4 - 14 * walk + 25 * air, math.sin(time * 1.7) * 12 + math.sin(phase) * 10 * walk, 0)
    return m


def tint(color):
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in color]
    m = bpy.data.materials["Cat player colour"].copy()
    m.node_tree.nodes["Tint"].inputs["B"].default_value = (*lin, 1)
    return m


def flat(name, rgb):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*rgb, 1)
    m.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.8
    return m


def stand_in_fork(parent):
    """A plain 2 m fork standing in for the game's tools: about their size and their angle in the first-person view."""
    bits = [((0, 0, 0), (0.018, 0.018, 0.75), "wood"), ((0, 0, 0.80), (0.10, 0.012, 0.012), "steel")]
    bits += [((x, 0, 0.93), (0.008, 0.008, 0.13), "steel") for x in (-0.09, -0.03, 0.03, 0.09)]
    tilt = Matrix.Translation((0, -0.15, 0)) @ Matrix.Rotation(math.radians(75), 4, "X")
    for c, s, k in bits:
        bpy.ops.mesh.primitive_cube_add(size=2)
        o = bpy.context.object
        o.parent, o.matrix_parent_inverse = parent, Matrix()
        o.matrix_local = tilt @ Matrix.Translation(c) @ Matrix.Diagonal((*s, 1))
        o.data.materials.append(flat(k, (0.42, 0.22, 0.09) if k == "wood" else (0.35, 0.37, 0.42)))


def cat(at=(0, 0, 0), turn=0, color=PALETTE[0], **kw):
    m, mat, objs = pose(**kw), tint(color), {}
    for n in NAMES:
        o = objs[n] = BASE[n].copy()
        o.hide_render = False
        bpy.context.scene.collection.objects.link(o)
        o.material_slots[1].link = "OBJECT"
        o.material_slots[1].material = mat
        if n != "Body":
            o.parent = objs["Body"]
            o.matrix_local = Matrix.Translation(REST[n]) @ m[n]
    objs["Body"].matrix_world = Matrix.Translation(at) @ Matrix.Rotation(math.radians(turn), 4, "Z") @ m["Body"]
    if kw.get("tool") not in (None, "hands"):
        g = bpy.data.objects.new("Grip", None)
        bpy.context.scene.collection.objects.link(g)
        g.parent = objs["ArmR"]
        g.matrix_local = Matrix.Translation(GRIP) @ m["Grip"]
        stand_in_fork(g)
    return objs


def stage():
    sc = bpy.context.scene
    for o in list(sc.collection.objects):
        if o not in BASE.values():
            bpy.data.objects.remove(o)
    for o in BASE.values():
        o.hide_render = True
    w = bpy.data.worlds.get("Sky") or bpy.data.worlds.new("Sky")
    sc.world, w.use_nodes = w, True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.36, 0.56, 0.86, 1)
    w.node_tree.nodes["Background"].inputs[1].default_value = 0.75
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy, sun.data.color, sun.data.angle = 3.4, (1, 0.93, 0.80), 0.03
    sun.rotation_euler = (math.radians(48), 0, math.radians(35))
    sc.collection.objects.link(sun)
    bpy.ops.mesh.primitive_plane_add(size=200)
    bpy.context.object.data.materials.append(flat("grass", (0.13, 0.27, 0.03)))


def shoot(name, target, dist, height, width, size, turn=0.0):
    sc = bpy.context.scene
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    sc.collection.objects.link(cam)
    a = math.radians(turn)
    cam.location = Vector(target) + Vector((math.sin(a) * dist, -math.cos(a) * dist, height))
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.angle = 2 * math.atan(width / 2 / dist)
    sc.camera = cam
    sc.render.engine = "BLENDER_EEVEE_NEXT" if bpy.app.version < (5, 0) else "BLENDER_EEVEE"
    sc.eevee.taa_render_samples = 32
    sc.render.resolution_x, sc.render.resolution_y = size
    sc.view_settings.view_transform = "Standard"
    sc.render.filepath = os.path.join(OUT, name + ".png")
    bpy.ops.render.render(write_still=True)


if "views" in WANT:
    stage()
    for i, t in enumerate((0, 90, 180, -40)):
        cat(at=(i * 1.15, 0, 0), turn=t)
    shoot("views", (1.72, 0, 0.82), 9, 0.9, 4.7, (1900, 760))
if "face" in WANT:
    stage()
    cat()
    shoot("face", (0, 0, 1.2), 3, 0.1, 1.15, (1000, 900), turn=22)
    shoot("body", (0, 0, 0.62), 3, 0.35, 1.25, (1000, 900), turn=-30)
    shoot("rear", (0, 0, 0.9), 4, 0.9, 1.9, (1000, 900), turn=150)
if "poses" in WANT:
    stage()
    P = [dict(time=0.7), dict(speed=3, phase=1.5), dict(speed=8, phase=1.5), dict(speed=8, phase=-1.5), dict(crouch=1), dict(air=1),
         dict(pitch=-60), dict(pitch=60), dict(tool="fork"), dict(tool="fork", use=1, use_time=0.17, pitch=25), dict(tool="hands", use=1, use_time=0.0, pitch=45),
         dict(tool="fork", pitch=-50)]
    for i, p in enumerate(P):
        cat(at=((i % 6) * 1.7, (i // 6) * 0.001, -(i // 6) * 2.4 + 2.4), turn=-50, **p)
    for o in bpy.context.scene.objects:
        if o.name.startswith("Plane"):
            o.location.z = 2.4
            o.scale = (0.055, 0.006, 1)
            o.location.x = 4.25
            low = o.copy()
            low.location.z = 0
            bpy.context.scene.collection.objects.link(low)
            break
    shoot("poses", (4.25, 0, 2.1), 22, 0.6, 10.6, (2000, 960))
if "colors" in WANT:
    stage()
    for i, c in enumerate(PALETTE):
        cat(at=(i * 1.0, 0, 0), turn=-25 + 20 * (i % 3), color=c)
    shoot("colors", (3.5, 0, 0.8), 10, 1.0, 8.2, (1900, 500))
    stage()
    for i, c in enumerate(PALETTE):  # 15 to 45 m away, as another player sees them
        cat(at=((i - 3.5) * 2.4, i % 4 * 10, 0), turn=i * 45, color=c)
    shoot("far", (0, 0, 1.2), 15, 0.7, 17, (1900, 700))

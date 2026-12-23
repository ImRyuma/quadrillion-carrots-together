"""Draws avatars.blend for review, in poses and colours computed by the mod's own code (src/qcmp/AvatarPose.cs,
Look.cs).

    dotnet run --project harness/avatarcheck -- --poses poses.json
    blender -b assets/avatar/avatars.blend -P assets/avatar/render_avatars.py -- <output folder> <poses.json> <sheet>...

Sheets: lineup, faces, close:<model 0-7>, colors, looks, furs, hats:<model>, moves:<model>, emotes:<model>,
pairs:<model><model>.
"""
import base64
import json
import math
import os
import sys

import bpy
from mathutils import Matrix, Vector

args = sys.argv[sys.argv.index("--") + 1:]
OUT, POSES, SHEETS = os.path.abspath(args[0]), args[1], args[2:]
os.makedirs(OUT, exist_ok=True)
poses = json.load(open(POSES))
looks = poses.pop("looks")  # by "model fur outfit accent eyes accessory player"

FLIP = Matrix(((-1, 0, 0), (0, 0, 1), (0, -1, 0)))  # Blender -> Unity axes
WEAR = ["Bare", "Fringe", "Nape", "Straw", "Cap", "Knit", "Scarf", "Daisies", "Glasses"]
GROUPS = [c for c in bpy.context.scene.collection.children]
NAMES = [c.name for c in GROUPS]


def euler(x, y, z):
    """Unity's Quaternion.Euler as a Blender matrix."""
    rx, ry, rz = (Matrix.Rotation(math.radians(a), 3, k) for a, k in ((x, "X"), (y, "Y"), (z, "Z")))
    return (FLIP.transposed() @ (ry @ rx @ rz) @ FLIP).to_4x4()


def painted(base, look):
    """The model's material with the look's texture."""
    name = base.name + " " + look
    if name not in bpy.data.materials:
        m = base.copy()
        m.name = name
        tex = next(n for n in m.node_tree.nodes if n.type == "TEX_IMAGE")
        tex.image = tex.image.copy()
        tex.image.pixels = [b / 255 for b in base64.b64decode(looks[look]["pixels"])]
        tex.image.update()
    return bpy.data.materials[name]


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
    tilt = Matrix.Translation((0, -0.15, 0)) @ Matrix.Rotation(math.radians(105), 4, "X")
    for c, s, k in bits:
        bpy.ops.mesh.primitive_cube_add(size=2)
        o = bpy.context.object
        o.parent, o.matrix_parent_inverse = parent, Matrix()
        o.matrix_local = tilt @ Matrix.Translation(c) @ Matrix.Diagonal((*s, 1))
        o.data.materials.append(flat(k, (0.42, 0.22, 0.09) if k == "wood" else (0.35, 0.37, 0.42)))


def place(model, at=(0, 0, 0), turn=0, color=None, pose=None, look=None):
    """A copy of a model in a player's colour or a whole look; pose: a name in poses.json, or None to stand straight."""
    p = poses[pose] if pose else {}
    look = look or f"{model} 0 0 0 0 0 {model if color is None else color}"
    new = {}
    for o in GROUPS[model].objects:
        n = new[o.name] = o.copy()
        bpy.context.scene.collection.objects.link(n)
    for o in GROUPS[model].objects:
        n, pivot = new[o.name], o.name.split(".")[0]
        n.parent = new[o.parent.name] if o.parent else None
        n.matrix_parent_inverse = Matrix()
        if o.type == "MESH":
            n.hide_render = pivot in ("Eyes", "HappyEyes", "SadEyes") and pivot != p.get("eyes", "Eyes") or pivot == "Thumb" and not p.get("thumb") \
                or pivot in WEAR and pivot not in looks[look]["worn"]
            n.material_slots[0].link = "OBJECT"
            n.material_slots[0].material = painted(o.material_slots[0].material, look)
        elif pivot in p:
            x, y, z, rx, ry, rz = p[pivot]
            at_joint = o.location if pivot[:3] == "Ear" else FLIP.transposed() @ Vector((x, y, z))
            n.matrix_basis = Matrix.Translation(at_joint) @ euler(rx, ry, rz)
            if pivot == "Skirt":
                n.matrix_basis = n.matrix_basis @ Matrix.Diagonal((1, 1, p["skirt"], 1))
    body = new[f"Body.{model}"]
    body.matrix_basis = Matrix.Translation(at) @ Matrix.Rotation(math.radians(turn), 4, "Z") @ body.matrix_basis
    if p.get("tool"):
        stand_in_fork(new[f"Grip.{model}"])


def stage():
    sc = bpy.context.scene
    for o in list(sc.collection.objects):
        bpy.data.objects.remove(o)
    for c in GROUPS:
        c.hide_render = True
    w = bpy.data.worlds.get("Sky") or bpy.data.worlds.new("Sky")
    sc.world, w.use_nodes = w, True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.36, 0.56, 0.86, 1)
    w.node_tree.nodes["Background"].inputs[1].default_value = 0.75
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy, sun.data.color, sun.data.angle = 3.4, (1, 0.93, 0.80), 0.03
    sun.rotation_euler = (math.radians(48), 0, math.radians(35))
    sc.collection.objects.link(sun)


def floor(z=0.0, y=0.0, size=(200, 200)):
    bpy.ops.mesh.primitive_plane_add(size=1, location=(0, y, z))
    o = bpy.context.object
    o.scale = (*size, 1)
    o.data.materials.append(flat("grass", (0.13, 0.27, 0.03)))
    o.visible_shadow = False  # or the shelves shade the rows below


def shoot(name, target, dist, height, width, size, turn=0.0):
    sc = bpy.context.scene
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    sc.collection.objects.link(cam)
    a = math.radians(turn)
    cam.location = Vector(target) + Vector((math.sin(a) * dist, -math.cos(a) * dist, height))
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.angle = 2 * math.atan(width / 2 / dist)
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.clip_end = 500
    sc.camera = cam
    sc.render.engine = "BLENDER_EEVEE_NEXT" if bpy.app.version < (5, 0) else "BLENDER_EEVEE"
    sc.eevee.taa_render_samples = 24
    sc.render.resolution_x, sc.render.resolution_y = size
    sc.view_settings.view_transform = "Standard"
    sc.render.filepath = os.path.join(OUT, name + ".png")
    bpy.ops.render.render(write_still=True)


def grid(name, cells, columns, gap, size):
    """cells: functions of a place, drawn in rows on shelves of grass."""
    stage()
    rows = -(-len(cells) // columns)
    for r in range(rows):
        floor(-r * 2.15, 0, (200, 2.4))
    for i, cell in enumerate(cells):
        cell(((i % columns - (columns - 1) / 2) * gap, 0, -(i // columns) * 2.15))
    shoot(name, (0, 0, 0.88 - (rows - 1) * 2.15 / 2), 26, 1.6, gap * columns, size)


for sheet in SHEETS:
    kind, _, who = sheet.partition(":")
    ids = [int(c) for c in who]
    if kind == "lineup":
        grid("lineup", [lambda at, m=m, t=t: place(m, at, t) for t in (0, 40, 180) for m in range(8)], 8, 1.25, (2400, 1550))
    elif kind == "faces":
        for part, pick in (("a", (0, 1, 2, 3)), ("b", (4, 5, 6, 7))):
            stage()
            floor()
            for i, m in enumerate(pick):
                place(m, ((i - 1.5) * 1.0, 0, 0), 25)
            shoot("faces_" + part, (0, 0, 1.16), 8, 0.2, 4.0, (2400, 720))
    elif kind == "close":
        stage()
        floor()
        for i, turn in enumerate((0, 40, 180)):
            place(ids[0], ((i - 1) * 0.95, 0, 0), turn)
        shoot(f"close_{who}", (0, 0, 0.86), 9, 0.9, 2.75, (2000, 1330))
    elif kind == "colors":
        grid("colors", [lambda at, i=i: place(i % 8, at, -25, (i + i // 8 * 3) % 8) for i in range(16)], 8, 1.15, (1900, 880))
        stage()
        floor()
        for i in range(16):
            place(i % 8, ((i % 8 - 3.5) * 2.5, 5 + i // 8 * 20, 0), i * 50, (i * 3) % 8)
        shoot("far", (0, 0, 1.2), 15, 0.7, 14, (1900, 600))
    elif kind in ("looks", "furs"):
        pick = {"looks": lambda k: int(k[2]) and int(k[3]), "furs": lambda k: k[2:6] == ["0"] * 4 and k[6] == k[0]}[kind]
        cells = [lambda at, k=k: place(int(k[0]), at, -20, look=k) for k in looks if pick(k.split())]
        columns = len(cells) // 8
        grid(kind, cells, columns, 1.15, (200 * columns, 3000))
    elif kind == "hats":  # from the front, the side and the back
        stage()
        mine = [k for k in looks if k.startswith(f"{ids[0]} 0 0 0 0 ") and k.endswith(f" {ids[0]}")]
        for r, turn in enumerate((30, -60, 170)):
            for i, k in enumerate(mine):
                place(ids[0], ((i - (len(mine) - 1) / 2) * 0.88, 0, -r * 1.05), turn, look=k)
        for o in bpy.context.scene.collection.objects:  # heads only
            if o.type == "MESH" and o.parent and o.parent.name.split(".")[0] not in WEAR + ["Head", "EarL", "EarR", "Eyes"]:
                o.hide_render = True
        shoot(f"hats_{who}", (0, 0, 1.27 - 1.05), 20, 1.6, 0.88 * len(mine) + 0.1, (2400, 1100))
    elif kind == "moves":
        cells = [lambda at, p=p: place(ids[0], at, -50, pose=p) for p in poses if p.startswith("move ")]
        grid(f"moves_{ids[0]}", cells, 6, 1.9, (1900, 750))
    elif kind == "emotes":
        cells = [lambda at, p=p: place(ids[0], at, -28, pose=p) for p in poses if p.startswith("emote ")]
        grid(f"emotes_{ids[0]}", cells, 8, 1.45, (1900, 50 + 352 * -(-len(cells) // 8)))
    elif kind == "pairs":
        cells = []
        for turn in (0, 60):  # from the side, then more from behind the first
            c, s = 0.6 * math.cos(math.radians(turn)), 0.6 * math.sin(math.radians(turn))
            for p in [p[7:] for p in poses if p.startswith("pair A ")]:
                cells.append(lambda at, p=p, c=c, s=s, turn=turn: (place(ids[0], (at[0] - c, -s, at[2]), 90 + turn, pose="pair A " + p), place(ids[1], (at[0] + c, s, at[2]), turn - 90, pose=f"pair B {ids[1]} " + p)))
        grid(f"pairs_{who}", cells, 7, 2.0, (2800, 50 + 430 * -(-len(cells) // 7)))

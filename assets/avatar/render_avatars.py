"""Draws avatars.blend for review, in poses and colours computed by the mod's own code (src/qcmp/AvatarPose.cs,
Look.cs).

    dotnet run -c Release --project harness/avatarcheck -- --poses poses.json   (its build also paints the textures here)
    blender -b assets/avatar/avatars.blend -P assets/avatar/render_avatars.py -- <output folder> <poses.json> <sheet>...

Sheets: lineup, faces, close:<model 0-7>, head:<model>, body:<model>[.<outfit>], hands:<model>[.<outfit>] (in first person), colors, looks:, hairs:, coats:, furs:, outfits:, accessories:, hats:, moves:<model>,
emotes:<model>[.<outfit>[.<hair>]], pairs:<model><model>.
"""
import json
import math
import os
import subprocess
import sys
import tempfile

import bpy
import numpy as np
from mathutils import Matrix, Vector

args = sys.argv[sys.argv.index("--") + 1:]
OUT, POSES, SHEETS = os.path.abspath(args[0]), args[1], args[2:]
CHECK = os.path.join(os.path.dirname(os.path.abspath(__file__)), *"../../harness/avatarcheck/bin/Release/net10.0/avatarcheck.dll".split("/"))
os.makedirs(OUT, exist_ok=True)
poses = json.load(open(POSES))
looks = poses.pop("looks")  # by the ten fields of Look, then the player

FLIP = Matrix(((-1, 0, 0), (0, 0, 1), (0, -1, 0)))  # Blender -> Unity axes
GROUPS = [c for c in bpy.context.scene.collection.children]
# By model, the hair and the accessory that leave the most of the head to see.
BALD, NONE = json.loads(poses.pop("bald")), json.loads(poses.pop("none"))


def euler(x, y, z):
    """Unity's Quaternion.Euler as a Blender matrix."""
    rx, ry, rz = (Matrix.Rotation(math.radians(a), 3, k) for a, k in ((x, "X"), (y, "Y"), (z, "Z")))
    return (FLIP.transposed() @ (ry @ rx @ rz) @ FLIP).to_4x4()


waiting = {}  # materials whose texture isn't painted yet


def painted(base, look):
    """The model's material with the look's texture."""
    name = base.name + " " + look
    if name not in bpy.data.materials:
        m = waiting[look] = base.copy()
        m.name = name
    return bpy.data.materials[name]


def paint():
    """Has the mod's own code paint the textures that are waited for."""
    if not waiting:
        return
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run([os.environ.get("DOTNET", "dotnet"), CHECK, "--paint", folder, *waiting], check=True)
        for k, (look, m) in enumerate(waiting.items()):
            pixels = np.fromfile(os.path.join(folder, str(k)), np.uint8)
            size = round((len(pixels) / 4) ** 0.5)
            image = bpy.data.images.new(look, size, size)
            image.pixels.foreach_set(pixels.astype(np.float32) / 255)
            image.update()
            tex = m.node_tree.nodes.new("ShaderNodeTexImage")
            tex.image = image
            m.node_tree.links.new(tex.outputs[0], m.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    waiting.clear()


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


def look_of(model, player=None, **fields):
    """The name of a look: all defaults but the given fields."""
    names = ["model", "hair", "hair_colour", "coat", "coat_colour", "outfit", "outfit_colour", "accent", "accessory", "eyes"]
    return " ".join(str({"model": model, **fields}.get(n, 0)) for n in names) + f" {model if player is None else player}"


def place(model, at=(0, 0, 0), turn=0, color=None, pose=None, look=None):
    """A copy of a model in a player's colour or a whole look; pose: a name in poses.json, or None to stand straight."""
    p = poses[pose] if pose else {}
    look = look or look_of(model, color)
    new = {}
    for o in GROUPS[model].objects:
        n = new[o.name] = o.copy()
        bpy.context.scene.collection.objects.link(n)
    for o in GROUPS[model].objects:
        n, pivot = new[o.name], o.name.split(".")[0]
        n.parent = new[o.parent.name] if o.parent else None
        n.matrix_parent_inverse = Matrix()
        if o.type == "MESH":
            k = int(o.name.split(".")[1])
            n.hide_render = pivot in ("Eyes", "HappyEyes", "SadEyes") and pivot != p.get("eyes", "Eyes") or pivot == "Thumb" and not p.get("thumb") \
                or k not in looks[look]["shown"]
            n.hide_set(False)
            n.material_slots[0].link = "OBJECT"
            n.material_slots[0].material = painted(o.material_slots[0].material, look)
        elif pivot in p:
            x, y, z, rx, ry, rz = p[pivot]
            at_joint = o.location if pivot[:3] == "Ear" else FLIP.transposed() @ Vector((x, y, z))
            n.matrix_basis = Matrix.Translation(at_joint) @ euler(rx, ry, rz)
            if pivot == "Skirt":
                n.matrix_basis = n.matrix_basis @ Matrix.Diagonal((p["skirt"][0], p["skirt"][0], p["skirt"][1], 1))
    body = new[f"Body.{model}"]
    body.matrix_basis = Matrix.Translation(at) @ Matrix.Rotation(math.radians(turn), 4, "Z") @ body.matrix_basis
    if p.get("tool"):
        stand_in_fork(new[f"Grip.{model}"])
    return new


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


def shoot(name, target, dist, height, width, size, turn=0.0, up=False):
    sc = bpy.context.scene
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    sc.collection.objects.link(cam)
    a = math.radians(turn)
    cam.location = Vector(target) + Vector((math.sin(a) * dist, -math.cos(a) * dist, height))
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.angle = 2 * math.atan(width / 2 / dist)
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.clip_end = 500
    if up:  # from its own eyes: target is where they are, dist and height where they look
        cam.location, cam.rotation_euler, cam.data.angle, cam.data.clip_start = Vector(target), (math.radians(90 - height), 0, math.radians(180)), math.radians(width), 0.02
    sc.camera = cam
    sc.render.engine = "BLENDER_EEVEE_NEXT" if bpy.app.version < (5, 0) else "BLENDER_EEVEE"
    sc.eevee.taa_render_samples = 24
    sc.render.resolution_x, sc.render.resolution_y = size
    sc.view_settings.view_transform = "Standard"
    sc.render.filepath = os.path.join(OUT, name + ".png")
    paint()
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
    who, *dress = who.split(".")
    ids = [int(c) for c in who]
    worn = look_of(ids[0], **dict(zip(("outfit", "hair"), dress))) if dress else None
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
    elif kind == "hands":  # what the player sees of the own body, as src/qcmp/OwnBody.cs holds it: a tool, both paws, down at oneself
        eye, k = Vector((0, -0.19, 1.22)), 1.39
        for n, (paws, down) in enumerate((((("R", (0.27, -0.24, 0.55), (0.40, -0.75, -0.10)),), 0),
                                          ((("R", (0.17, -0.27, 0.62), (0.26, -0.55, 0)), ("L", (-0.17, -0.27, 0.62), (-0.26, -0.55, 0))), 0),
                                          ((("R", (0.10, -0.10, 0.36), (0.32, -0.55, 0)),), 0), ((), 74), ((), 89))):
            stage()
            floor()
            made = place(ids[0], look=worn)
            for o in bpy.context.scene.collection.objects:
                if o.type == "MESH" and o.parent and o.parent.name.split(".")[0] in ("Head", "EarL", "EarR", "Eyes", "HappyEyes", "SadEyes"):
                    o.hide_render = True
            for side, to, start in paws:
                to, start = (eye + Vector((x, -z, y)) / k for x, y, z in (to, start))
                to, start = (Vector((-v.x, v.y, v.z)) for v in (to, start))
                grip = Vector((-0.14 if side == "R" else 0.14, -0.03, -0.395))
                turn = grip.rotation_difference(to - start).to_matrix()
                made[f"Arm{side}.{ids[0]}"].matrix_basis = Matrix.Translation(to - turn @ grip) @ turn.to_4x4()
            shoot("_".join(["hands", who, *dress, str(n)]), eye, 1, down, 85, (960, 540), up=True)
    elif kind == "body":  # the clothes up close
        stage()
        floor()
        for i, turn in enumerate((-20, 55, 180)):
            place(ids[0], ((i - 1) * 0.85, 0, 0), turn, look=worn)
        shoot("_".join(["body", who, *dress]), (0, 0, 0.48), 7, 0.35, 2.5, (2400, 1060))
    elif kind == "head":
        stage()
        floor()
        for i, turn in enumerate((0, 50)):
            place(ids[0], ((i - 0.5) * 0.85, 0, 0), turn, look=worn or look_of(ids[0], accessory=NONE[ids[0]]))
        shoot("_".join(["head", who, *dress]), (0, 0, 1.20), 6, 0.3, 1.7, (2000, 1000))
    elif kind == "colors":
        grid("colors", [lambda at, i=i: place(i % 8, at, -25, (i + i // 8 * 3) % 8) for i in range(16)], 8, 1.15, (1900, 880))
        stage()
        floor()
        for i in range(16):
            place(i % 8, ((i % 8 - 3.5) * 2.5, 5 + i // 8 * 20, 0), i * 50, (i * 3) % 8)
        shoot("far", (0, 0, 1.2), 15, 0.7, 14, (1900, 600))
    elif kind == "looks":
        cells = [lambda at, k=k, t=t: place(int(k[0]), at, t, look=k) for t in (-25, 150) for k in looks if k.split()[-1] == str(7 - ids[0]) and int(k[0]) == ids[0] and any(c != "0" for c in k.split()[1:-1])]
        grid(f"looks_{who}", cells, len(cells) // 2, 1.15, (2400, 1200))
    elif kind in ("hairs", "coats", "outfits", "accessories"):  # each from the front, the side and the back
        field = {"accessories": "accessory"}.get(kind, kind[:-1])
        more = {"hairs": {"accessory": NONE[ids[0]]}, "coats": {"hair": BALD[ids[0]], "accessory": NONE[ids[0]]}}.get(kind, {})
        mine = [l for l in (look_of(ids[0], **{**more, field: v}) for v in range(16)) if l in looks]
        turns = {"outfits": (25, 180), "coats": (0, 40, 180)}.get(kind, (25, -65, 180))
        grid(f"{kind}_{who}", [lambda at, l=l, t=t: place(ids[0], at, t, look=l) for t in turns for l in mine], len(mine), 1.1, (330 * len(mine), 640 * len(turns)))
    elif kind == "furs":  # every colour of every pattern
        cells = [lambda at, l=l: place(ids[0], at, 20, look=l) for l in (look_of(ids[0], hair=BALD[ids[0]], accessory=NONE[ids[0]], coat=c, coat_colour=v) for c in range(8) for v in range(16)) if l in looks]
        columns = sum(l in looks for l in (look_of(ids[0], hair=BALD[ids[0]], accessory=NONE[ids[0]], coat_colour=v) for v in range(16)))
        grid(f"furs_{who}", cells, columns, 1.1, (2400, 2400 * 195 * -(-len(cells) // columns) // (110 * columns)))
    elif kind == "hats":  # every hair with every accessory, heads only
        stage()
        mine = {(h, a): l for h in range(8) for a in range(10) if (l := look_of(ids[0], hair=h, accessory=a)) in looks}
        wide, high = max(a for _, a in mine) + 1, max(h for h, _ in mine) + 1
        for (h, a), l in mine.items():
            for k, turn in enumerate((30, 200)):
                place(ids[0], ((a + k * wide - wide + 0.5) * 0.92, 0, -h * 1.0), turn, look=l)
        for o in bpy.context.scene.collection.objects:
            if o.type == "MESH" and o.parent and o.parent.name.split(".")[0] not in ("Head", "EarL", "EarR", "Eyes"):
                o.hide_render = True
        shoot(f"hats_{who}", (0, 0, 1.27 - (high - 1) * 0.5), 26, 1.6, 0.92 * wide * 2, (2800, 2800 * high * 108 // (184 * wide)))
    elif kind == "moves":
        cells = [lambda at, p=p: place(ids[0], at, -50, pose=p, look=worn) for p in poses if p.startswith("move ")]
        grid("_".join(["moves", who, *dress]), cells, 6, 1.9, (1900, 375 * -(-len(cells) // 6)))
    elif kind == "emotes":
        cells = [lambda at, p=p: place(ids[0], at, -28, pose=p, look=worn) for p in poses if p.startswith("emote ")]
        grid("_".join(["emotes", who, *dress]), cells, 8, 1.45, (1900, 50 + 352 * -(-len(cells) // 8)))
    elif kind == "pairs":
        cells = []
        for turn in (0, 60):  # from the side, then more from behind the first
            c, s = 0.6 * math.cos(math.radians(turn)), 0.6 * math.sin(math.radians(turn))
            for p in [p[7:] for p in poses if p.startswith("pair A ")]:
                cells.append(lambda at, p=p, c=c, s=s, turn=turn: (place(ids[0], (at[0] - c, -s, at[2]), 90 + turn, pose="pair A " + p), place(ids[1], (at[0] + c, s, at[2]), turn - 90, pose=f"pair B {ids[1]} " + p)))
        grid(f"pairs_{who}", cells, 7, 2.0, (2800, 50 + 430 * -(-len(cells) // 7)))

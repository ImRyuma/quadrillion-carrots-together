"""Builds the farm animals other players see: cat, rabbit, wolf and lynx, each in a male and a female version.
Original work, made from scratch by this script.

    blender -b --factory-startup -P assets/avatar/build_avatars.py

writes assets/avatar/avatars.blend (a collection per model, an object per pivot) and src/qcmp/avatars.bin (what the mod
embeds). render_avatars.py draws them in the mod's own poses; harness/avatarcheck checks the data without the game.
Why they look so: STYLE.md.

Blender space: metres, Z up, they look at -Y, so their right hand is at -X. Unity = (-x, z, -y).
"""
import contextlib
import glob
import math
import os
import pickle
import random
import struct
import subprocess
import sys
import tempfile
import zlib

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import clay  # noqa: E402
import shapes  # noqa: E402
from shapes import (Part, ball, bvh, creased, decal, ellipse, facing, flat_shape, lock, loft, mirrored, moved, oval, painted, poly, ribbon,  # noqa: E402
                    RAYS, sculpted, spline, strand, tube, turned)

BIN = os.path.join(HERE, "..", "..", "src", "qcmp", "avatars.bin")
sin, cos, pi, rad = math.sin, math.cos, math.pi, math.radians

# Model byte = species * 2 + version, as in src/qcmp/Look.cs.
MODELS = ["Cat (male)", "Cat (female)", "Rabbit (male)", "Rabbit (female)", "Wolf (male)", "Wolf (female)", "Lynx (male)", "Lynx (female)"]

# Joints: name -> (parent, place). The ears' place depends on the species.
PIVOTS = {
    "Body": ("", Vector((0, 0, 0))),
    "LegL": ("Body", Vector((0.115, 0, 0.44))), "LegR": ("Body", Vector((-0.115, 0, 0.44))),
    "ArmL": ("Body", Vector((0.185, 0, 0.835))), "ArmR": ("Body", Vector((-0.185, 0, 0.835))),
    "Head": ("Body", Vector((0, 0, 0.93))),
    "Tail": ("Body", Vector((0, 0.17, 0.47))),
    "Skirt": ("Body", Vector((0, 0, 0.62))),
    "Grip": ("ArmR", Vector((-0.325, -0.03, 0.44))),   # centre of the right paw
    "View": ("Head", Vector((0, 0, 1.22))),
    # Shown one at a time: open eyes, or eyes shut in joy or sorrow; the thumb only for a thumbs up.
    "Eyes": ("Head", Vector((0, 0, 0.93))), "HappyEyes": ("Head", Vector((0, 0, 0.93))), "SadEyes": ("Head", Vector((0, 0, 0.93))),
    "Thumb": ("ArmR", Vector((-0.325, -0.03, 0.44))),
}
EARS = {"cat": Vector((0.195, 0.045, 1.345)), "rabbit": Vector((0.085, 0.03, 1.42)), "wolf": Vector((0.185, 0.03, 1.37)), "lynx": Vector((0.185, 0.04, 1.35))}

# Each colour is a painted ramp (shadow, middle, light); a vertex picks a spot on it, so shading can shift hue.
RAMPS = {
    "fur": ((0.76, 0.52, 0.38), (0.97, 0.85, 0.66), (1.00, 0.95, 0.82)),
    "mark": ((0.38, 0.17, 0.10), (0.67, 0.36, 0.17), (0.84, 0.52, 0.27)),
    "stripe": ((0.38, 0.17, 0.10), (0.67, 0.36, 0.17), (0.84, 0.52, 0.27)),  # rings on arms and tail
    "white": ((0.80, 0.62, 0.52), (0.98, 0.90, 0.79), (1.00, 0.97, 0.90)),
    "pink": ((0.66, 0.27, 0.27), (0.95, 0.54, 0.50), (1.00, 0.72, 0.66)),
    "nose": ((0.66, 0.27, 0.27), (0.95, 0.54, 0.50), (1.00, 0.72, 0.66)),
    "dark": ((0.07, 0.03, 0.05), (0.15, 0.08, 0.08), (0.30, 0.19, 0.17)),
    "iris": ((0.10, 0.30, 0.16), (0.36, 0.62, 0.20), (0.80, 0.86, 0.36)),
    "shine": ((1.0, 1.0, 1.0), (1.0, 1.0, 1.0), (1.0, 1.0, 1.0)),
    "straw": ((0.60, 0.34, 0.10), (0.93, 0.70, 0.27), (1.00, 0.87, 0.47)),
    "straw2": ((0.48, 0.25, 0.07), (0.80, 0.55, 0.18), (0.93, 0.72, 0.32)),
    "shirt": ((0.62, 0.56, 0.62), (0.95, 0.92, 0.87), (1.00, 1.00, 0.97)),
    "cloth": ((0.10, 0.12, 0.25), (0.20, 0.27, 0.45), (0.33, 0.42, 0.62)),
    "cloth2": ((0.10, 0.12, 0.25), (0.20, 0.27, 0.45), (0.33, 0.42, 0.62)),
    "leather": ((0.24, 0.11, 0.07), (0.47, 0.26, 0.14), (0.68, 0.42, 0.24)),
    "sole": ((0.10, 0.07, 0.07), (0.20, 0.15, 0.14), (0.33, 0.26, 0.23)),
    "brass": ((0.55, 0.30, 0.08), (0.95, 0.70, 0.22), (1.00, 0.92, 0.55)),
    "carrot": ((0.70, 0.20, 0.03), (0.98, 0.46, 0.08), (1.00, 0.66, 0.22)),
    "leaf": ((0.12, 0.33, 0.07), (0.36, 0.64, 0.12), (0.66, 0.85, 0.25)),
    "hair": ((0.36, 0.14, 0.07), (0.72, 0.37, 0.15), (0.94, 0.60, 0.29)),
    # Neutral: multiplied by the outfit's colour, its accent, or half of each (Paint in src/qcmp/Look.cs). Trim is as painted here
    # until an accent is chosen.
    "trim": ((0.62, 0.56, 0.62), (0.95, 0.92, 0.87), (1.00, 1.00, 0.97)),
    "player": ((0.52, 0.46, 0.54), (0.95, 0.94, 0.95), (1.00, 1.00, 1.00)),
    "player2": ((0.36, 0.32, 0.40), (0.68, 0.66, 0.69), (0.84, 0.83, 0.84)),
    "player3": ((0.44, 0.39, 0.47), (0.82, 0.80, 0.82), (0.93, 0.92, 0.93)),
}
WHITE_FUR = ((0.66, 0.62, 0.72), (0.95, 0.93, 0.93), (1.00, 1.00, 1.00))
COATS = [
    {},
    {"fur": ((0.68, 0.28, 0.10), (0.95, 0.61, 0.27), (1.00, 0.78, 0.44)), "mark": ((0.48, 0.17, 0.06), (0.76, 0.36, 0.12), (0.90, 0.52, 0.22)),
     "stripe": ((0.48, 0.17, 0.06), (0.76, 0.36, 0.12), (0.90, 0.52, 0.22)), "iris": ((0.06, 0.28, 0.42), (0.20, 0.62, 0.72), (0.62, 0.92, 0.88)),
     "hair": ((0.24, 0.07, 0.05), (0.50, 0.19, 0.10), (0.76, 0.38, 0.19))},
    {"fur": ((0.40, 0.25, 0.19), (0.70, 0.52, 0.38), (0.86, 0.70, 0.54)), "mark": ((0.28, 0.16, 0.12), (0.50, 0.34, 0.24), (0.66, 0.48, 0.35)),
     "stripe": ((0.40, 0.25, 0.19), (0.70, 0.52, 0.38), (0.86, 0.70, 0.54)), "iris": ((0.22, 0.08, 0.04), (0.50, 0.26, 0.10), (0.80, 0.52, 0.22)),
     "cloth": ((0.20, 0.15, 0.13), (0.40, 0.32, 0.25), (0.57, 0.48, 0.38)),
     "hair": ((0.16, 0.08, 0.06), (0.36, 0.20, 0.13), (0.58, 0.37, 0.24))},
    {"fur": ((0.74, 0.60, 0.62), (0.97, 0.92, 0.87), (1.00, 0.99, 0.95)), "mark": ((0.62, 0.42, 0.38), (0.86, 0.69, 0.60), (0.96, 0.83, 0.74)),
     "stripe": ((0.74, 0.60, 0.62), (0.97, 0.92, 0.87), (1.00, 0.99, 0.95)), "iris": ((0.16, 0.12, 0.42), (0.38, 0.40, 0.82), (0.72, 0.78, 1.00)),
     "white": WHITE_FUR, "cloth": ((0.10, 0.28, 0.20), (0.22, 0.50, 0.34), (0.42, 0.70, 0.48)),
     "hair": ((0.62, 0.32, 0.14), (0.93, 0.66, 0.34), (1.00, 0.87, 0.58))},
    {"fur": ((0.20, 0.22, 0.34), (0.43, 0.49, 0.60), (0.62, 0.68, 0.76)), "mark": ((0.12, 0.13, 0.22), (0.26, 0.30, 0.41), (0.42, 0.47, 0.58)),
     "stripe": ((0.20, 0.22, 0.34), (0.43, 0.49, 0.60), (0.62, 0.68, 0.76)), "iris": ((0.45, 0.20, 0.03), (0.92, 0.62, 0.12), (1.00, 0.88, 0.42)),
     "white": ((0.56, 0.56, 0.68), (0.88, 0.89, 0.92), (1.00, 1.00, 1.00)), "nose": ((0.05, 0.04, 0.07), (0.14, 0.13, 0.18), (0.42, 0.42, 0.50)),
     "hair": ((0.07, 0.07, 0.13), (0.17, 0.19, 0.28), (0.34, 0.38, 0.50))},
    {"fur": ((0.46, 0.42, 0.56), (0.77, 0.76, 0.83), (0.93, 0.93, 0.97)), "mark": ((0.28, 0.24, 0.38), (0.52, 0.49, 0.62), (0.70, 0.68, 0.79)),
     "stripe": ((0.46, 0.42, 0.56), (0.77, 0.76, 0.83), (0.93, 0.93, 0.97)), "iris": ((0.06, 0.24, 0.48), (0.26, 0.60, 0.88), (0.72, 0.92, 1.00)),
     "white": WHITE_FUR, "nose": ((0.05, 0.04, 0.07), (0.14, 0.13, 0.18), (0.42, 0.42, 0.50)),
     "shirt": ((0.66, 0.50, 0.42), (0.95, 0.88, 0.75), (1.00, 0.97, 0.88)), "cloth": ((0.07, 0.17, 0.17), (0.15, 0.34, 0.30), (0.28, 0.50, 0.42)),
     "hair": ((0.24, 0.17, 0.36), (0.47, 0.39, 0.62), (0.72, 0.64, 0.84))},
    {"fur": ((0.52, 0.33, 0.22), (0.83, 0.62, 0.41), (0.96, 0.80, 0.60)), "mark": ((0.09, 0.05, 0.06), (0.21, 0.14, 0.13), (0.40, 0.29, 0.25)),
     "stripe": ((0.52, 0.33, 0.22), (0.83, 0.62, 0.41), (0.96, 0.80, 0.60)), "iris": ((0.42, 0.30, 0.04), (0.80, 0.72, 0.16), (0.97, 0.95, 0.52)),
     "nose": ((0.38, 0.15, 0.14), (0.70, 0.36, 0.31), (0.92, 0.58, 0.50)), "cloth": ((0.17, 0.17, 0.12), (0.40, 0.39, 0.25), (0.60, 0.58, 0.40)),
     "hair": ((0.20, 0.10, 0.07), (0.42, 0.25, 0.16), (0.66, 0.45, 0.29))},
    {"fur": ((0.58, 0.47, 0.47), (0.89, 0.81, 0.75), (1.00, 0.95, 0.90)), "mark": ((0.13, 0.09, 0.12), (0.29, 0.22, 0.25), (0.50, 0.41, 0.42)),
     "stripe": ((0.58, 0.47, 0.47), (0.89, 0.81, 0.75), (1.00, 0.95, 0.90)), "iris": ((0.05, 0.27, 0.27), (0.20, 0.64, 0.54), (0.66, 0.93, 0.76)),
     "white": WHITE_FUR, "nose": ((0.44, 0.18, 0.20), (0.80, 0.45, 0.43), (0.96, 0.66, 0.60)), "cloth": ((0.20, 0.13, 0.14), (0.43, 0.30, 0.28), (0.64, 0.48, 0.42)),
     "hair": ((0.40, 0.17, 0.10), (0.76, 0.42, 0.22), (0.96, 0.68, 0.42))},
]
# Places of the coat with a colour of their own, for its patterns, and which other colour they have on the animal as designed.
PLACES = {
    "cat": {"ear": "mark", "ear2": "mark", "band": "stripe", "paw": "fur", "toe": "white", "tip": "white", "tail": "fur", "back": "fur", "back2": "fur", "mark2": "dark"},
    "rabbit": {"ear": "fur", "ear2": "fur", "band": "stripe", "paw": "fur", "toe": "white", "tip": "white", "tail": "fur", "back": "fur", "back2": "fur", "mark2": "dark"},
    "wolf": {"ear": "mark", "ear2": "mark", "band": "stripe", "paw": "fur", "toe": "white", "tip": "white", "tail": "fur", "back": "fur", "back2": "fur", "mark2": "dark"},
    "lynx": {"ear": "fur", "ear2": "fur", "band": "stripe", "paw": "fur", "toe": "white", "tip": "mark", "tail": "fur", "back": "fur", "back2": "mark", "mark2": "dark"},
}
for k, places in enumerate(PLACES.values()):
    for own in COATS[k * 2:k * 2 + 2]:
        for place, like in places.items():
            own[place] = own.get(like, RAMPS[like])
ROWS = list(RAMPS) + list(PLACES["cat"])
TEX_W, ROW_H = 32, 4

# What things are made of: AvatarPaint in src/qcmp/AvatarPaint.cs draws each one's surface. A colour is made of the first here
# that has it, unless a part says otherwise (made_of).
KINDS = ["plain", "fur", "hair", "linen", "denim", "knit", "leather", "straw", "wool", "oilskin", "stitch", "metal"]
MADE_OF = {"fur": ["fur", "mark", "stripe", "white", *PLACES["cat"]], "hair": ["hair"], "linen": ["shirt", "cloth", "cloth2", "trim", "player", "player2", "player3"],
           "leather": ["leather", "sole"], "straw": ["straw", "straw2"], "metal": ["brass"]}
CLOTH = MADE_OF["linen"]
MATERIAL = None


def kind_of(color, own):
    """own: what the part is made of, for its cloth; "all plain" for all of it."""
    if own and own.startswith("all "):
        return KINDS.index(own[4:])
    if own and color in CLOTH:
        return KINDS.index(own)
    return next((KINDS.index(k) for k, colors in MADE_OF.items() if color in colors), 0)


@contextlib.contextmanager
def made_of(kind):
    """The cloth of the parts added here is this."""
    global MATERIAL
    was, MATERIAL = MATERIAL, kind
    yield
    MATERIAL = was


# What a look chooses between (Look in src/qcmp/Look.cs). A part belongs to a group: a slot, the options of that slot it is
# shown for (a bit each), and what hides it: a hat covers the TOP of the hair, some also its FRINGE or its NAPE, and a wreath
# the curls where its BAND lies.
SLOTS = ["always", "hair", "coat", "outfit", "accessory"]
TOP, FRINGE, NAPE, BAND = 1, 2, 4, 8
WITH = 16  # times one of these: only on show when that is covered
ALWAYS = ("always", 0xFFFF, 0)
GROUP = ALWAYS
PARTS = {}  # (pivot, group) -> parts


@contextlib.contextmanager
def only(slot, *options):
    global GROUP
    GROUP = (slot, sum(1 << o for o in options), 0)
    yield
    GROUP = ALWAYS


@contextlib.contextmanager
def under(cover):
    global GROUP
    was = GROUP
    GROUP = (*was[:2], cover)
    yield
    GROUP = was


def add(pivot, *parts):
    for p in parts:
        p.kind = p.kind or MATERIAL
    PARTS.setdefault((pivot, GROUP), []).extend(parts)
    return parts[0]


def both(pivot, part):
    """The part and its mirror image: on the head and body in place, on limbs and ears on the other one."""
    add(pivot, part)
    add(pivot[:-1] + "R" if pivot[-1] == "L" else pivot, mirrored(part))


# ------------------------------------------------------------------ heads

HEAD = Vector((0, -0.01, 1.2))


def skull_size(species):
    """Half its width, how far up and how far down, how round the cheeks are, how narrow the crown, half its depth, how boxy it is."""
    return {"cat": (0.325, 0.245, 0.27, 0.10, 0.08, 0.285, 2.35), "rabbit": (0.292, 0.262, 0.265, 0.17, 0.10, 0.285, 2.35),
            "wolf": (0.322, 0.285, 0.258, 0.07, 0.05, 0.298, 2.12), "lynx": (0.318, 0.248, 0.268, 0.12, 0.09, 0.285, 2.35)}[species]


def skull(species):
    rx, up, down, cheeks, narrow, deep, n = skull_size(species)

    def f(d):
        k = (abs(d.x) ** n + abs(d.y) ** n + abs(d.z) ** n) ** (-1 / n)
        x, y, z = rx * d.x * k, deep * d.y * k, (down if d.z < 0 else up) * d.z * k
        x *= 1 + cheeks * math.exp(-((d.z + 0.35) / 0.42) ** 2) - narrow * max(0, d.z)
        if d.y < 0:
            y *= 0.94
            y -= 0.03 * math.exp(-(d.x ** 2 / 0.16 + (d.z + 0.3) ** 2 / 0.10))
        return Vector((x, y, z))
    return f


def on_head(species, az, el, lift=0.0):
    """A point over the skull: az degrees from the front towards the left ear, el degrees up."""
    a, e = rad(az), rad(el)
    d = Vector((sin(a) * cos(e), -cos(a) * cos(e), sin(e)))
    return HEAD + skull(species)(d) + d * lift


def over_head(species, side, along, lift=0.0):
    """The same, but along = 0 the face, 90 the top, 180 the back; side degrees off to the left."""
    b, a = rad(side), rad(along)
    d = Vector((sin(b), -cos(b) * cos(a), cos(b) * sin(a)))
    return HEAD + skull(species)(d) + d * lift


def hair(species, *strands, color="hair", n=6, per=3, cover=0, at=on_head, wisps=True):
    """Locks of hair combed over the skull, each through (az, el, lift, half width, half thickness), with a thinner one on
    either side."""
    rnd = random.Random(len(strands))
    with under(cover):
        for rows in strands:
            add("Head", strand([(*at(species, *q[:3]), *q[3:]) for q in rows], HEAD, color, n=n, per=per, tone=rnd.uniform(-0.05, 0.05)))
            for side in (-1, 1) if wisps else ():
                off, k = side * rnd.uniform(0.45, 0.8), rnd.uniform(0.40, 0.55)
                thin = []
                for i, q in enumerate(rows):
                    p, out = at(species, *q[:3]), (at(species, *q[:3]) - HEAD).normalized()
                    ahead = (at(species, *rows[min(i + 1, len(rows) - 1)][:3]) - at(species, *rows[max(i - 1, 0)][:3])).normalized()
                    near = i / (len(rows) - 1)
                    thin.append((*(p + ahead.cross(out) * off * max(q[3], 0.022 * near) - out * 0.005 - ahead * 0.016 * near * (1 + side * 0.6)), max(q[3] * k, 0.001), max(q[4] * 0.75, 0.001)))
                add("Head", strand(thin, HEAD, color, n=n, per=2, tone=rnd.uniform(-0.09, 0.09)))


def cap_of(tilt, reach, wave=None):
    """Whether a direction from the middle of the head is under a head_shell like this."""
    turn = Matrix.Rotation(rad(-tilt), 3, "X")

    def covered(d):
        d = turn @ d
        return math.acos(max(-1, min(1, d.z))) < rad(reach * (1 + (wave(math.atan2(d.y, d.x)) if wave else 0)) + 3)
    return covered


def coat(face, covered, count, length, width, lift, rise, color="fur"):
    """Fur over the back and sides of the head, combed away from the face, which stays clean."""
    rnd = random.Random(7)
    front = Vector((0, -1, -0.12)).normalized()
    for i in range(count):
        z = 1 - 2 * (i + 0.5) / count
        a = i * 2.399963 + rnd.uniform(-0.2, 0.2)
        d = Vector((math.sqrt(1 - z * z) * cos(a), math.sqrt(1 - z * z) * sin(a), z))
        off = math.degrees(math.acos(max(-1, min(1, d.dot(front)))))
        if off < 74 or z < -0.88 or covered(d):
            continue
        flow = d * d.dot(front) - front + Vector((rnd.uniform(-0.25, 0.25), 0, -1.2))
        flow = (flow - d * flow.dot(d)).normalized()
        k = rnd.uniform(0.85, 1.2) * (0.75 if off < 90 else 1)
        at = face.ray_cast(HEAD, d)[0]
        pick = color(at, d) if callable(color) else color
        add("Head", lock(face, at, flow, length * k, width * k, lift, pick, rise * k, 0.16 * ((at.z - 0.93) / 0.52 - 0.5) + rnd.uniform(-0.05, 0.05)))


def fringe(limb, surface, at, axis, r, count, length, width, lift, color, rise):
    """A ring of locks around a limb, lying along its axis."""
    axis = Vector(axis).normalized()
    side = axis.orthogonal().normalized()
    up = axis.cross(side)
    for k in range(count):
        a = 2 * pi * k / count
        o = Vector(at) + (side * cos(a) + up * sin(a)) * r
        both(limb, lock(surface, surface.find_nearest(o)[0], axis, length * (1 + 0.15 * (k % 2)), width, lift, color, rise))


def leaf(l, w, t=0.0):
    return lambda a: (l * cos(a) - t * w * sin(a), w * sin(a) * (1 - 0.35 * cos(a)) + t * l * cos(a))


def smile(surface, line, width=0.0085):
    line = spline(line, 4)
    for s in (-1, 1):
        rings = []
        for i, (x, z) in enumerate(line):
            (x0, z0), (x1, z1) = line[max(i - 1, 0)], line[min(i + 1, len(line) - 1)]
            w = Vector((z1 - z0, 0, s * (x0 - x1))).normalized() * width * (0.5 if i < 2 else 0.62 - 0.45 * (i / (len(line) - 1)) ** 3)
            p = surface.ray_cast(Vector((s * x, -0.8, z)), Vector((0, 1, 0)))[0]
            rings.append([p + w * cos(a) + Vector((0, -0.0048 * sin(a) + 0.0004, 0)) for a in (2 * pi * j / 8 for j in range(8))])
        add("Head", loft(rings, "dark", ao=0, tone=0.05))


def whiskers(y, rows, length, color):
    for z, back, dz in rows:
        a = Vector((0.072, y, z))
        both("Head", tube([(*(a + Vector((length * t, back * t, dz * t + 0.045 * t * (1 - t)))), 0.0030 * (1 - t) + 0.0005) for t in (0, 0.2, 0.4, 0.6, 0.8, 1)], 4, color, ao=0, tone=-0.15))


def head(species, coat_=None):
    shape = skull(species)
    n, m = 34, 20

    def under_fur(i, j):  # as the fur above it, so that patches have no holes
        t, a = pi * (min(i, m - 2) + 1.5) / m, 2 * pi * (j + 0.5) / n
        d = Vector((sin(t) * cos(a), sin(t) * sin(a), -cos(t)))
        return coat_(HEAD + shape(d), d) if coat_ and d.y > 0 else "fur"
    solid = add("Head", ball(HEAD, None, n, m, under_fur, shape=shape, ao=0.45))
    face = bvh(ball(HEAD, None, 96, 60, "fur", shape=shape))  # patches follow the smooth shape, not the facets
    r, y, z = {"cat": ((0.116, 0.050, 0.060), -0.292, 1.104), "rabbit": ((0.088, 0.050, 0.052), -0.282, 1.108), "lynx": ((0.128, 0.062, 0.066), -0.290, 1.100)}[species]
    k = r[0] / 0.116
    soft = {"cat": (0.058, 0.052, 0.049), "rabbit": (0.048, 0.050, 0.046), "lynx": (0.064, 0.060, 0.054)}[species]
    lumps = [("ball", (s * 0.050 * k, y, z), soft, 0.016) for s in (-1, 1)] + [("ball", (0, y + 0.014, z - 0.036), (0.046 * k, 0.040, 0.030), 0.024), ("ball", (0, y + 0.012, z + 0.034), (0.034 * k, 0.040, 0.034), 0.034)]
    skin = lambda n, m: sculpted((0, y + 0.02, z), lumps, n, m, "white", poles=(0, 1, 0), ao=0.6)
    muzzle = bvh(skin(64, 40), solid)
    add("Head", skin(34, 20))
    front = lambda x, up: muzzle.ray_cast(Vector((x, -0.8, z + up)), Vector((0, 1, 0)))[0]
    n_ = {"cat": 1, "rabbit": 0.80, "lynx": 1.25}[species]  # the nose: broad above, pointed below
    at = front(0, 0.032) + Vector((0, 0.004, 0))
    add("Head", ball(at, None, 20, 12, "nose", shape=lambda d: Vector((0.034 * n_ * d.x * (1 + 0.42 * d.z), 0.020 * n_ * d.y, 0.021 * n_ * d.z * (1 - 0.25 * abs(d.x)))), ao=0.2, tone=0.03))
    for s in (-1, 1):
        add("Head", ball(at + Vector((s * 0.013, -0.0155, -0.007)) * n_, (0.0055 * n_, 0.005, 0.0038 * n_), 8, 6, "nose", ao=0, tone=-0.42))
        for x, up in ((0.052, 0.012), (0.074, 0.002), (0.056, -0.012)):  # where the whiskers grow
            p = front(s * x * k, up)
            add("Head", ball(p, (0.0042, 0.003, 0.0042), 6, 4, "mark", ao=0))
    if species != "rabbit":
        smile(muzzle, [(0, z + 0.020), (0.002, z - 0.006), (0.016, z - 0.026), (0.040, z - 0.030), (0.062, z - 0.016), (0.071, z + 0.002)])
        whiskers(-0.306, ((1.116, 0.03, 0.016), (1.104, 0.02, -0.022), (1.090, 0.04, -0.058)), 0.235, "mark")
    else:
        smile(muzzle, [(0, 1.135), (0.002, 1.104), (0.014, 1.090), (0.034, 1.088), (0.052, 1.102)], 0.0075)
        whiskers(-0.285, ((1.118, 0.03, 0.016), (1.098, 0.04, -0.030)), 0.17, "mark")
        both("Head", ball((0.0105, front(0.0105, -0.034).y - 0.002, 1.074), (0.0115, 0.008, 0.021), 10, 7, "shine", ao=0))
        for s in (-1, 1):
            add("Head", decal(face, (s * 0.215, 0, 1.110), (-s * 0.55, 1, 0), ellipse(0.040, 0.025), (0.002, 0.004), "pink", n=22, rings=1, tone=0.40))
    return face


def eyes(face, species, lashes):
    x, z, k = {"cat": (0.128, 1.222, 1.0), "rabbit": (0.128, 1.225, 0.97), "wolf": (0.126, 1.232, 0.90), "lynx": (0.130, 1.226, 0.95)}[species]
    lean = {"cat": 0.16, "rabbit": 0.0, "wolf": 0.20, "lynx": 0.18}[species]  # how far the outer corner is raised
    for s in (-1, 1):
        look = Vector((-s * 0.20, 1, 0))
        e = Vector((s * x, 0, z))

        def almond(w, h, grow=0.0):
            def f(a):
                c, d = cos(a), sin(a)
                q = c * s  # outwards
                return (w * math.copysign(abs(c) ** 0.92, c) + s * grow * max(0, q) ** 6, h * math.copysign(abs(d) ** 0.92, d) + w * lean * q * abs(q))
            return f
        put = lambda pivot, at, shape, lift, color, n, **kw: add(pivot, decal(face, e + Vector(at), look, shape, lift, color, n=n, **{"rings": 1, **kw}))
        put("Eyes", (0, 0, 0), almond(0.060 * k, 0.077 * k, 0.010), (0.0050, 0.0085), "dark", 28, rings=2)
        put("Eyes", (0, 0, -0.005), almond(0.0530 * k, 0.067 * k), (0.0092, 0.0110), "iris", 28, sink=0.0, tone=-0.40, rings=2)  # its dark rim
        put("Eyes", (0, 0, -0.007), almond(0.0470 * k, 0.060 * k), (0.0114, 0.0128), "iris", 28, grad=-0.9, sink=0.0, tone=0.06, rings=2)
        put("Eyes", (0, 0, 0.000), ellipse({"cat": 0.027, "lynx": 0.029, "wolf": 0.029, "rabbit": 0.034}[species] * k, 0.044 * k), (0.0134, 0.0144), "dark", 22, tone=-0.35, sink=0.0, rings=2)
        put("Eyes", (0, 0, -0.050 * k), ellipse(0.022 * k, 0.0075 * k), (0.0136, 0.0142), "iris", 20, tone=0.42, sink=0.0)  # light gathered below
        put("Eyes", (0.016, 0, 0.030), ellipse(0.0165, 0.0195, 0.3), (0.0152, 0.0172), "shine", 20, sink=0.0)
        put("Eyes", (-0.016, 0, -0.024), ellipse(0.0080, 0.0095), (0.0154, 0.0164), "shine", 14, sink=0.0)
        put("Eyes", (0.025, 0, 0.001), ellipse(0.0040, 0.0048), (0.0154, 0.0160), "shine", 10, sink=0.0)

        # The line of the upper lid, drawn out at the outer corner; and a brow.
        lid = []
        for t in range(17):
            a = rad(168 - 172 * t / 16)
            u, v = almond(0.0580 * k, 0.0750 * k, 0.010)(a if s > 0 else pi - a)
            u, v = (u + s * 0.010, v + 0.010) if t == 16 else (u, v)
            p = face.ray_cast(e + Vector((u, 0, v)) - look * 0.6, look)[0]
            lid.append((*(p - look * 0.005), 0.0018 + 0.0052 * sin(pi * min(1, 0.08 + t / 17)) ** 0.8 if t < 16 else 0.0006))
        add("Eyes", tube(lid, 8, "dark", ao=0, tone=-0.1))
        rows = []
        for t, w in ((0, 0.003), (0.3, 0.0085), (0.7, 0.0075), (1, 0.0015)):
            q = e + Vector((s * (-0.034 + 0.088 * t) * k, 0, (0.112 + 0.026 * sin(pi * t * 0.8) + lean * 0.02 * t) * k))
            p = face.ray_cast(q - look * 0.6, look)[0]
            rows.append((*(p - look.normalized() * 0.002), w, 0.0055))
        add("Head", strand(rows, p - look, "hair", n=7, per=3, tones=(0, 0), tone=-0.10))

        for name, up in (("HappyEyes", 1), ("SadEyes", -1)):
            rings = []
            for t in range(19):  # an arch, or the same upside down, thin at both ends
                a = rad(-15 + 210 * t / 18)
                p = e + Vector((0.050 * k * cos(a), 0, up * (0.046 * k * sin(a) - 0.018)))
                p = face.ray_cast(p - look * 0.6, look)[0]
                w, w_ = Vector((cos(a), 0, up * sin(a))), 0.0035 + 0.0065 * sin(pi * t / 18) ** 0.7
                rings.append([p + w * w_ * cos(b) - look * (0.011 * sin(b) - 0.001) for b in (2 * pi * j / 8 for j in range(8))])
            add(name, loft(rings, "dark", ao=0))
        for name, dz in (("Eyes", 0.0), ("HappyEyes", -0.040), ("SadEyes", -0.075)) if lashes else ():
            for a, l in ((8, 0.034), (28, 0.044), (50, 0.036)):
                d = Vector((s * cos(rad(a)), 0, sin(rad(a))))
                u, v = d.x * 0.060 * k, d.z * 0.075 * k + (0.062 * k * lean * cos(rad(a)) ** 2 if name == "Eyes" else 0)
                p = face.ray_cast(e + Vector((u, 0, v + dz)) - look * 0.6, look)[0] - look * 0.006
                q = p + d * l + Vector((0, 0.010, 0.012))
                add(name, tube(spline([(*p, 0.0070), (*(p.lerp(q, 0.5) + Vector((0, -0.003, -0.006))), 0.0052), (*q, 0.0008)], 3), 6, "dark", ao=0))


def ear(rows, place, shear, inner, outer, upto, n_back=8, tip=None):
    """A scooped ear with a thick rim: rows of (t, half width, half depth) along place(t)."""
    n_back = 12
    back = [pi * k / n_back for k in range(n_back + 1)]
    front = [(-0.86, -0.55), (-0.70, -0.62), (-0.50, -0.10), (-0.25, 0.18), (0.0, 0.26), (0.25, 0.18), (0.50, -0.10), (0.70, -0.62), (0.86, -0.55)]
    rings, upto = [], (len(rows) - 2) * 3
    for t, w, th in spline(rows, 3):
        o = place(t)
        ahead = (place(min(t + 0.02, 1)) - place(max(t - 0.02, 0))).normalized()
        side = Vector((1, shear[0], shear[1]))
        side = (side - ahead * side.dot(ahead)).normalized()
        depth = ahead.cross(side)
        ring = [(w * cos(a), th * sin(a)) for a in back] + [(w * x, th * y) for x, y in front]
        rings.append([o + side * x + depth * y for x, y in ring])
    return loft(rings, lambda i, j: inner if n_back + 2 <= j <= n_back + 7 and i < upto else tip if tip and i >= 3 * len(rows) - 9 else outer)


def ear_tufts(x, y, z, size, color):
    """Soft hair in the opening of the ear."""
    for dx, l, lean in ((0.040, 0.52, 0.030), (0.026, 0.86, 0.018), (0.008, 1.05, 0.006), (-0.012, 0.92, -0.004), (-0.030, 0.70, -0.014), (-0.040, 0.45, -0.024)):
        both("EarL", strand([(x + dx, y, z, 0.017 * size, 0.010), (x + dx * 1.15 + lean * 0.5, y - 0.020, z + 0.07 * l * size, 0.019 * size, 0.011), (x + dx * 1.1 + lean, y - 0.012, z + 0.155 * l * size, 0.001, 0.001)],
                            (x, y + 0.3, z), color, n=7, per=3, tones=(-0.10, 0.18)))


def cat_ears(hat):
    rows = [(0, 0.062, 0.040), (0.2, 0.098, 0.050), (0.42, 0.097, 0.047), (0.66, 0.074, 0.039), (0.86, 0.043, 0.027), (0.97, 0.020, 0.015), (1.0, 0.007, 0.006)]
    both("EarL", ear(rows, lambda t: Vector((0.185 + 0.105 * t, 0.045 - 0.02 * t, 1.295 + 0.335 * t)), (-0.18, -0.25), "pink", "ear", 4))
    with under(TOP if hat else 0):  # the straw hat would cut through them
        ear_tufts(0.212, 0.020, 1.330, 1.0, "fur")
    right = PARTS["EarR", GROUP][0]  # a calico's ears differ
    right.colors, right.twin = ["ear2" if c == "ear" else c for c in right.colors], None


def rabbit_ears(straight_up):
    rows = [(0, 0.034, 0.028), (0.12, 0.050, 0.032), (0.32, 0.066, 0.032), (0.55, 0.070, 0.031), (0.75, 0.060, 0.027), (0.90, 0.036, 0.020), (0.98, 0.014, 0.010), (1.0, 0.005, 0.004)]
    straight = lambda t: Vector((0.080 + 0.115 * t ** 1.4, 0.03 + 0.085 * t * t, 1.36 + 0.400 * t))

    def fold(t):
        if t <= 0.5:
            return straight(t)
        a = min(t - 0.5, 0.25) / 0.25 * rad(155)  # bends over forwards, the tip hangs down
        p = straight(0.5) + Vector((0.10 * (t - 0.5), -0.048 * (1 - cos(a)), 0.048 * sin(a)))
        return p + Vector((0.02, -0.12, -0.44)) * max(0, t - 0.75)
    one = ear(rows, straight, (-0.25, -0.2), "pink", "ear", 5)
    add("EarR", mirrored(one))
    if not straight_up:
        rows = [(0, 0.034, 0.028), (0.16, 0.054, 0.032), (0.36, 0.068, 0.030), (0.50, 0.070, 0.022), (0.58, 0.070, 0.018), (0.66, 0.070, 0.018), (0.75, 0.066, 0.020), (0.88, 0.046, 0.018), (1.0, 0.008, 0.006)]
        one = ear(rows, fold, (-0.1, -0.1), "pink", "ear", 3)
    add("EarL", one)


def lynx_ears(_):
    """Broad ears, dark at the tip, each with the long black brush that tells a lynx from a cat."""
    rows = [(0, 0.070, 0.042), (0.2, 0.098, 0.050), (0.42, 0.092, 0.047), (0.66, 0.066, 0.038), (0.86, 0.036, 0.026), (0.97, 0.018, 0.015), (1.0, 0.008, 0.007)]
    both("EarL", ear(rows, lambda t: Vector((0.178 + 0.080 * t, 0.045 - 0.015 * t, 1.300 + 0.275 * t)), (-0.18, -0.22), "white", "ear", 4, tip="mark"))
    ear_tufts(0.202, 0.020, 1.330, 0.95, "white")
    for dx, dy, l, w in ((0.0, 0.0, 1.0, 0.021), (-0.012, -0.010, 0.72, 0.016), (0.012, 0.010, 0.62, 0.016)):
        x, y, z = 0.252 + dx, 0.032 + dy, 1.545
        both("EarL", strand([(x, y, z, w, w * 0.9), (x + 0.010, y + 0.004, z + 0.070 * l, w, w * 0.8), (x + 0.034, y + 0.014, z + 0.135 * l, w * 0.6, w * 0.5), (x + 0.070, y + 0.030, z + 0.185 * l, 0.001, 0.001)],
                            (x, y - 0.3, z), "mark", tones=(0.0, 0.10)))


def head_shell(species, tilt, reach, lift, color, n=36, m=8, wave=None, crown=0.0, **kw):
    """Cloth over the top of the head, down to `reach` degrees from its (tilted) top. Returns the part and its rim."""
    shape, turn = skull(species), Matrix.Rotation(rad(tilt), 3, "X")
    rings, rim = [], []
    for k in range(1, m + 3):
        ring = []
        for j in range(n):
            a = 2 * pi * j / n
            t = rad(reach * (1 + (wave(a) if wave else 0))) * min(k / m, 1)
            d = turn @ Vector((sin(t) * cos(a), sin(t) * sin(a), cos(t)))
            ring.append(HEAD + shape(d) + Vector((0, 0, crown * cos(min(k / m, 1) * pi / 2))) + d * (lift if k <= m else 0.4 * lift if k == m + 1 else -0.025))
        rings.append(ring)
        if k == m:
            rim = ring
    part = loft(rings, color, **kw)
    return part, rim


def cuff(ring, r, color, flat=1.0, n=6, bumps=0.0, **kw):
    """A roll of cloth along a closed line of points; with bumps, of fleece."""
    c = sum(ring, Vector()) / len(ring)
    out = []
    for i, p in enumerate(ring):
        along = (ring[(i + 1) % len(ring)] - ring[i - 1]).normalized()
        away = p - c
        away = (away - along * away.dot(along)).normalized()
        up = along.cross(away)
        q = r * (1 + bumps * (1 if i % 2 else -1))
        out.append([p + away * q * flat * cos(2 * pi * k / n) + up * q * sin(2 * pi * k / n) for k in range(n)])
    return loft(out, color, closed=True, **kw)


def bow(frame, size, color, tails=0.0, **kw):
    """A tied bow in a frame's XY plane (Y up)."""
    soft, n = lambda *rows: spline(rows, 3 if size > 0.6 else 2), 14 if size > 0.6 else 8
    parts = [ball((0, 0, 0.012), (0.024 * size, 0.026 * size, 0.018 * size), n - 2, 7, color, **kw)]
    for s in (-1, 1):
        parts.append(tube(soft((0, 0, 0.004, 0.012 * size), (s * 0.045 * size, 0.008 * size, 0.010, 0.032 * size), (s * 0.085 * size, 0.018 * size, 0.012, 0.042 * size), (s * 0.108 * size, 0.022 * size, 0.008, 0.022 * size)), n, color, flat=0.45, creases=dict(depth=0.0045 * size, seed=5, count=3, steep=6), **kw))
        if tails:
            parts.append(tube(soft((s * 0.008, 0, 0.002, 0.012 * size), (s * 0.035 * size, -0.5 * tails, 0.006, 0.024 * size), (s * 0.055 * size, -tails, 0.004, 0.022 * size)), n - 2, color, flat=0.35, creases=dict(depth=0.004 * size, seed=2, count=2, steep=6), **kw))
    return [moved(p, frame) for p in parts]


def daisy(at, normal, r, turn=0.0):
    f = facing(at, normal, turn)
    petal = lambda a: r * (0.52 + 0.48 * abs(sin(4 * a)) ** 0.6)  # eight of them
    lower = f @ Matrix.Rotation(pi / 8, 4, "Z") @ Matrix.Translation((0, 0, -0.002))
    return [flat_shape(lambda a: (petal(a) * cos(a), petal(a) * sin(a)), 0.009, f, "shine", n=32, ao=0, tone=-0.05),
            flat_shape(lambda a: (petal(a) * cos(a) * 1.02, petal(a) * sin(a) * 1.02), 0.005, lower, "white", n=32, ao=0, tone=0.02),
            moved(ball((0, 0, 0.010), (r * 0.36, r * 0.36, 0.014), 12, 7, "brass", ao=0), f)]


def carrot(at, size, turn=0.0):
    """The top of a carrot sticking out of a pocket."""
    f = Matrix.Translation(at) @ Matrix.Rotation(turn, 4, "Y") @ Matrix.Scale(size, 4)
    parts = [ball((0, 0, 0), (0.027, 0.022, 0.030), 14, 9, "carrot", ao=0.3)]
    for x, l, lean in ((-0.018, 0.052, -0.020), (0.0, 0.066, 0.0), (0.02, 0.050, 0.024)):
        parts.append(tube(spline([(x * 0.4, -0.002, 0.019, 0.005), (x * 1.2, -0.005, 0.019 + l * 0.6, 0.012), (x * 1.2 + lean, -0.009, 0.019 + l, 0.002)], 2), 6, "leaf", ao=0.3))
    return [moved(p, f) for p in parts]


# ------------------------------------------------------------------ bodies and clothes

TORSO = [(0.55, 0.246, 0.221, -0.015), (0.62, 0.240, 0.216, -0.014), (0.70, 0.221, 0.196, -0.006), (0.78, 0.202, 0.172, 0.0),
         (0.85, 0.176, 0.146, 0.0), (0.91, 0.130, 0.115, 0.0), (0.955, 0.085, 0.085, 0.0)]


def torso_rings(n, per, lift=0.0, lo=0.0, hi=9.0):
    return [oval((0, cy, z), rx + lift, ry + lift, n, 2.2) for z, rx, ry, cy in spline(TORSO, per) if lo <= z <= hi]


SMOOTH = bvh(loft(torso_rings(72, 8), "shirt"))


def counted(color, per):
    """A color function that counts rings, for a part with that many times as many."""
    return (lambda i, j: color(i // per, j)) if callable(color) else color


def top(color, n=40, per=2):
    """color: a name, or f(half a ring of TORSO, segment)."""
    add("Body", loft(creased(torso_rings(n, 4), 0.0045, seed=2, count=3, steep=15, where=lambda t: 1 - t), counted(color, 2)))


def trousers(color, band):
    rows = [(0.375, 0.160, 0.140, 0.0), (0.42, 0.224, 0.196, -0.003), (0.49, 0.254, 0.228, -0.010), (0.56, 0.262, 0.236, -0.015), (0.608, 0.257, 0.232, -0.014)]
    if IN_CLAY:  # no paunch over the legs
        rows = [(0.345, 0.110, 0.070, 0.0), (0.362, 0.176, 0.122, 0.0), (0.40, 0.226, 0.160, -0.002), (0.44, 0.244, 0.182, -0.004), (0.49, 0.254, 0.202, -0.008), (0.56, 0.262, 0.230, -0.014), (0.608, 0.257, 0.232, -0.014)]
    add("Body", loft(creased([oval((0, cy, z), rx, ry, 40, 2.2) for z, rx, ry, cy in spline(rows, 2)], 0.004, seed=5, count=3, steep=22), color))
    add("Body", loft([oval((0, -0.014, z), 0.254 + o, 0.229 + o, 44, 2.2) for z, o in ((0.600, -0.004), (0.602, 0.004), (0.607, 0.0065), (0.632, 0.0065), (0.638, 0.004), (0.640, -0.004), (0.640, -0.018))], band))
    if color in CLOTH:
        for z in (0.609, 0.631):
            stitched("Body", [p for p in oval((0, -0.014, z), 0.2605, 0.2355, 44, 2.2)], (0, 0, 1), band, closed=True)


def stitches_on(pivot, surface, centre, towards, outline, lift, color, n=28, twice=False):
    """A closed row of stitches on a surface, along an outline as for decal."""
    d = Vector(towards).normalized()
    side = d.cross(Vector((0, 0, 1))).normalized()
    up, line, across = side.cross(d), [], []
    for j in range(n):
        x, y = outline(2 * pi * j / n)
        o = Vector(centre) - d * 0.5 + side * x + up * y
        line.append((surface.ray_cast(o, d)[0] or surface.find_nearest(o + d * 0.5)[0]) - d * lift)
        across.append(side * x + up * y)
    rings = []
    for i, p in enumerate(line):
        along = (line[(i + 1) % n] - line[i - 1]).normalized()
        w = (across[i] - along * across[i].dot(along)).normalized() * 0.0030
        rings.append([p - w - d * 0.0016, p + d * 0.003, p + w - d * 0.0016])
    part = loft(rings, color, closed=True, ao=0, tone=0.12, grad=0)
    part.kind = "all stitch"
    (both if twice else add)(pivot, part)


def scalloped(outline, count, depth):
    """The outline with that many round lobes along it."""
    points = [Vector(outline(2 * pi * k / 240)) for k in range(240)]
    way = [0.0]
    for k in range(240):
        way.append(way[-1] + (points[(k + 1) % 240] - points[k]).length)

    def f(a):
        t = a / (2 * pi) % 1 * way[-1]
        k = max(i for i in range(240) if way[i] <= t)
        p = points[k].lerp(points[(k + 1) % 240], (t - way[k]) / max(way[k + 1] - way[k], 1e-9))
        q = (points[(k + 1) % 240] - points[k]).normalized()
        return tuple(p + Vector((q.y, -q.x)) * depth * abs(sin(pi * count * t / way[-1])) ** 0.7)
    return f


def smaller(outline, by=0.007):
    """The same outline that much further in."""
    def f(a):
        x, y = outline(a)
        l = max(math.hypot(x, y), 1e-6)
        return x * (1 - by / l), y * (1 - by / l)
    return f


def straps(x0, x1, width, color, lifts=(0.024, 0.022, 0.012), start=-9, stop=189, tone=-0.06, collar=False):
    """Over both shoulders, x0 apart at the front and x1 at the back; under a collar they stop."""
    lift = lambda k: (lambda i, t: lifts[min(i, len(lifts) - 1)] * (1 - t) + lifts[min(i + 1, len(lifts) - 1)] * t)(int(min(k, 9 - k)), min(k, 9 - k) % 1)
    for s in (-1, 1):
        def way(off, more):
            path = []
            for k in range(19):
                a = rad(start + (stop - start) * k / 18)
                path.append(((s * (x0 + (x1 - x0) * (k / 18) ** 2) + off, -0.6 * cos(a), 0.76 + 0.6 * sin(a)), (0, cos(a), -sin(a)), (1, 0, 0), lift(k / 2) + more))
            return (path[:6], path[13:]) if collar else (path,)
        for part in way(0, 0):
            add("Body", ribbon(SMOOTH, part, width, color, ao=0.5, tone=tone))
        for off in (-1, 1):
            for part in way(off * (width / 2 - 0.006), 0.0014):
                row = ribbon(SMOOTH, part[1:-1], 0.0050, color, sink=-0.004, ao=0, tone=0.12, grad=0)
                row.kind = "all stitch"
                add("Body", row)


def on_front(x, z, shape, lift, color, n=20, back=False, seam=None, **kw):
    """seam: how far from the edge stitches run."""
    kw.setdefault("rings", 2)
    if seam:
        stitches_on("Body", SMOOTH, (x, 0, z), (0, -1 if back else 1, 0), smaller(shape, seam), lift[1] - 0.0006, color, n=max(28, n))
    return add("Body", decal(SMOOTH, (x, 0, z), (0, -1 if back else 1, 0), shape, lift, color, n=n, **kw))


def button(pivot, at, normal, r, color, holes=True, twice=False):
    f = facing(at, normal)
    put = both if twice else add
    put(pivot, turned([(r * 0.92, -0.004), (r, 0.0), (r, 0.0028), (r * 0.90, 0.0045), (r * 0.74, 0.0040), (r * 0.62, 0.0022)], 16, f, color, ao=0.2, grad=0))
    for x, y in ((-1, -1), (1, 1), (-1, 1), (1, -1)) if holes else ():
        put(pivot, moved(ball((x * r * 0.24, y * r * 0.24, 0.0024), (r * 0.13, r * 0.13, 0.0012), 6, 3, "dark", ao=0), f))


def button_on(surface, x, z, r, color, lift=0.0, way=(0, 1, 0), pivot="Body", **kw):
    at, normal = surface.ray_cast(Vector((x, 0, z)) - Vector(way) * 0.9, Vector(way))[:2]
    button(pivot, at + normal * lift, normal, r, color, **kw)


def neck_ring(r, color, n=28, drop=0.024):
    ring = []
    for j in range(n):
        a = 2 * pi * j / n
        ca, sa = cos(a), sin(a)
        q, z = r + 0.008 * max(0, -sa), 0.918 - drop * max(0, -sa)
        o, out = Vector((0.125 * ca, 0.115 * sa, z)), Vector((ca, sa, 0))
        ring.append([o + out * q * cos(b) + Vector((0, 0, 1)) * q * 0.8 * sin(b) for b in (2 * pi * k / 8 for k in range(8))])
    add("Body", loft(ring, color, closed=True))


def round_collar(color):
    neck_ring(0.024, color)
    for s in (-1, 1):
        on_front(s * 0.070, 0.874, lambda a: (0.072 * cos(a) - s * 0.012 * sin(a), (0.040 if sin(a) < 0 else 0.030) * sin(a) + s * 0.030 * cos(a)), (0.014, 0.025), color, n=32, rings=3, power=2, ao=0.4, tone=0.03)


def pointed_collar(color, lift=0.0):
    if IN_CLAY:
        c = clay.Clay(0.004)
        around = lambda a, r=0.0: ((0.140 + r) * sin(rad(a)), -(0.130 + r) * cos(rad(a)), 0.922 - 0.020 * max(0, cos(rad(a))))
        c.sweep([(*around(a), 0.024, 0.015) for a in range(-166, 167, 24)] + [(*around(180), 0.024, 0.015)], (0, 0, 0.920), least=0.004)
        c.sweep([(*around(a), 0.024, 0.015) for a in (160, 180, 200)], (0, 0, 0.920), 0.004)
        for s in (-1, 1):
            c.sweep([(s * 0.056, -0.138 - lift, 0.910, 0.050, 0.013), (s * 0.072, -0.170 - lift, 0.876, 0.048, 0.013), (s * 0.094, -0.190 - lift, 0.826, 0.009, 0.008)], (0, 0, 0.880), 0.010)
        add("Body", c.part(color, 0.00012, ao=0.4, tone=lambda p, t: 0.05 + 0.1 * t, smooth=0.0008))
        return
    neck_ring(0.026, color)
    for s in (-1, 1):
        shape = poly((-s * 0.048, 0.022), (s * 0.052, 0.036), (s * 0.064, 0.0), (s * 0.018, -0.052))
        on_front(s * 0.052, 0.868, shape, (0.018 + lift, 0.026 + lift), color, n=24, rings=3, power=3, ao=0.3, tone=0.12)
        stitches_on("Body", SMOOTH, (s * 0.052, 0, 0.868), (0, 1, 0), smaller(shape, 0.009), 0.0245 + lift, color, n=32)


def waist(color, z0, z1, off, n=36):
    rows = []
    for z, o in ((z0, -0.004), (z0 + 0.003, off * 0.62), (z0 + 0.012, off * 0.94), ((z0 + z1) / 2, off), (z1 - 0.012, off * 0.78), (z1 - 0.003, off * 0.40), (z1, -0.010)):
        rows.append(oval((0, -0.014, z), 0.247 + o, 0.222 + o, n, 2.2))
    add("Body", loft(rows, color))


def skirt(color, hem=0.265, flare=0.31, folds=0.018, n=70, shown=True, pleats=9):
    """A flared shell, open below, hung on the Skirt pivot. color: f(ring, segment); ring 5 is the hem."""
    rows = [(0.640, 0.245, 0.222), (0.600, 0.268, 0.246), (0.54, 0.284, 0.264), (0.45, 0.296, 0.280), (max(0.36, hem + 0.045), flare * 0.985, flare * 0.955), (hem + 0.028, flare, flare * 0.98),
            (hem, flare * 1.01, flare * 0.99), (hem + 0.004, flare * 0.93, flare * 0.91), (0.46, 0.262, 0.245), (0.58, 0.20, 0.18)]
    fine = [(a, tuple(p + (q - p) * t / 2 for p, q in zip(rows[a], rows[a + 1]))) for a in range(5) for t in (0, 1)] + [(a, rows[a]) for a in range(5, 10)]
    rings = []
    for i, (z, rx, ry) in fine:
        f = folds * max(0, min(1, (0.6 - z) / 0.3))
        ring = []
        for j, p in enumerate(oval((0, 0, z), rx, ry, n, 2.1)):
            w = cos(pleats * 2 * pi * j / n)
            ring.append(Vector((p.x * (1 + f * (w - 0.35 * w * w) / 0.3), p.y * (1 + f * (w - 0.35 * w * w) / 0.3), z)) + Vector((0, -0.012, 0)))
        rings.append(ring)
    part = loft(rings, (lambda i, j: color(fine[i][0], j)) if callable(color) else color, ao=0.8)
    shell = bvh(part)
    if shown:
        add("Skirt", part)
        up = [i for i, (a, _) in enumerate(fine) if a == 5][0]
        line = [p + (p - Vector((0, 0, p.z))).normalized() * 0.0006 + Vector((0, 0, 0.004)) for p in rings[up]]
        stitched("Skirt", line, (0, 0, 1), color(4, 0) if callable(color) else color, closed=True)
    return shell


def neck(species):
    """What is left to see of the neck from above, in first person: fur, combed outwards."""
    c = Vector((0, 0.0, 0.930))
    shape = lambda d: Vector((0.108 * d.x, 0.100 * d.y, 0.052 * d.z))
    skin = add("Body", ball(c, None, 26, 12, "fur", shape=shape, ao=0.5))
    if species in CLAY:
        skin.kind = "all plain"
        return
    skin = bvh(ball(c, None, 48, 24, "fur", shape=shape))
    for r_, count, l in ((0.012, 6, 0.050), (0.040, 12, 0.052), (0.068, 18, 0.048)):
        for k in range(count):
            a = 2 * pi * (k + r_ * 9) / count
            out = Vector((cos(a), sin(a), 0))
            add("Body", lock(skin, c + out * r_ + Vector((0, 0, 0.05)), out, l * (1 + 0.15 * (k % 2)), 0.016, 0.007, "fur", 0.006, 0.05 * (k % 3 - 1)))


ARM0, ARM1 = PIVOTS["ArmL"][1], Vector((-PIVOTS["Grip"][1].x, PIVOTS["Grip"][1].y, PIVOTS["Grip"][1].z))
AXIS = (ARM1 - ARM0).normalized()


def arm_tube(rows, n, color, per=1, creases=None, **kw):
    """per: rings between two rows; the color function still counts the rows."""
    pick = (lambda i, j: color(i // per, j)) if callable(color) else color
    n, rows = max(n, 24), spline(rows, per) if per > 1 else rows
    rings = [[p + (a * cos(b) + c * sin(b)) * r for b in (2 * pi * j / n for j in range(n))]
             for p, r in ((ARM0.lerp(ARM1, t), r) for t, r in rows) for a in (Vector((0, 1, 0)).cross(AXIS).normalized() * -1,) for c in (AXIS.cross(a),)]
    both("ArmL", loft(creased(rings, **creases) if creases else rings, pick, **kw))


def arm_seam(t, r, color="player2"):
    """A row of stitches around a sleeve."""
    ring = [ARM0.lerp(ARM1, t) + v * r for v in ((lambda a: a * cos(b) + AXIS.cross(a) * sin(b))(Vector((0, 1, 0)).cross(AXIS).normalized()) for b in (2 * pi * j / 24 for j in range(24)))]
    stitched("ArmL", ring, AXIS, color, closed=True, twice=True)


def stitched(pivot, line, up, color, closed=False, twice=False, width=0.0055, thick=0.0016):
    """A thin row of stitches along points of a surface. up: across it, a direction or one for each point."""
    middle, rings = sum(line, Vector()) / len(line), []
    for i, p in enumerate(line):
        along = (line[(i + 1) % len(line) if closed else min(i + 1, len(line) - 1)] - line[i - 1 if closed else max(i - 1, 0)]).normalized()
        w = Vector(up[i] if isinstance(up, list) else up)
        w = (w - along * w.dot(along)).normalized() * width / 2
        out = along.cross(w).normalized()
        out = out if closed and out.dot(p - middle) > 0 or not closed and out.dot(p - Vector((0, 0, p.z))) > 0 else -out
        rings.append([p - w + out * thick, p + w + out * thick, p - out * 0.003])
    part = loft(rings, color, closed=closed, ao=0, tone=0.10, grad=0)
    part.kind = "all stitch"
    (both if twice else add)(pivot, part)


def rolled_sleeves(color, cuff_color):
    arm_tube(((-0.17, 0.020), (-0.158, 0.038), (-0.13, 0.055), (-0.09, 0.068), (-0.03, 0.077), (0.04, 0.081), (0.10, 0.081), (0.20, 0.080), (0.26, 0.078), (0.42, 0.075)), 24, color, per=3,
             creases=dict(depth=0.0055, seed=4, steep=30, where=lambda t: max(0, t - 0.35) * 1.5))
    arm_tube(((0.375, 0.070), (0.378, 0.083), (0.392, 0.0875), (0.42, 0.0885), (0.45, 0.088), (0.462, 0.0845), (0.468, 0.0875), (0.49, 0.0880), (0.512, 0.0855), (0.522, 0.080), (0.518, 0.062), (0.44, 0.056)), 24, cuff_color)
    arm_seam(0.404, 0.0885, cuff_color)


def puff_sleeves(color, cuff_color):
    gather = lambda t: 1 - 0.75 * sin(pi * min(1, max(0, (t - 0.10) / 0.85)))
    rows = spline([(-0.19, 0.020), (-0.16, 0.058), (-0.06, 0.094), (0.08, 0.108), (0.20, 0.101), (0.28, 0.070)], 4)
    n, a = 40, Vector((0, 1, 0)).cross(AXIS).normalized()
    rings = [[ARM0.lerp(ARM1, t) + (a * cos(b) + AXIS.cross(a) * sin(b)) * r * (1 + 0.055 * gather(i / (len(rows) - 1)) * cos(10 * b)) for b in (2 * pi * j / n for j in range(n))] for i, (t, r) in enumerate(rows)]
    both("ArmL", loft(rings, color))
    arm_tube(((0.250, 0.060), (0.254, 0.074), (0.268, 0.0785), (0.318, 0.0785), (0.330, 0.074), (0.334, 0.062), (0.28, 0.052)), 24, cuff_color)
    frill = lambda i, b: 1 + (0.10 * cos(12 * b) if i > 1 else 0)
    rings = [[ARM0.lerp(ARM1, t) + (a * cos(b) + AXIS.cross(a) * sin(b)) * r * frill(i, b) for b in (2 * pi * j / 48 for j in range(48))] for i, (t, r) in enumerate(((0.31, 0.058), (0.325, 0.066), (0.360, 0.078), (0.363, 0.076), (0.33, 0.058)))]
    both("ArmL", loft(rings, color))


def long_sleeves(color, cuff_color, creases=0.007):
    arm_tube(((-0.17, 0.022), (-0.14, 0.050), (-0.07, 0.073), (0.04, 0.083), (0.22, 0.082), (0.42, 0.079), (0.62, 0.076)), 24, color, per=5, ao=0.25,  # they swing out from under the cape
             creases=dict(depth=creases, seed=9, steep=26, where=lambda t: 0.25 + 0.75 * math.exp(-((t - 0.62) / 0.20) ** 2)))
    arm_tube(((0.590, 0.062), (0.592, 0.0795), (0.604, 0.0830), (0.64, 0.0830), (0.70, 0.0830), (0.728, 0.0830), (0.742, 0.0790), (0.742, 0.060), (0.66, 0.054)), 24, cuff_color)
    arm_seam(0.612, 0.0832, cuff_color)
    arm_seam(0.722, 0.0832, cuff_color)
    p = ARM0.lerp(ARM1, 0.668) + Vector((0.012, 0.083, 0.010))
    both("ArmL", ball(p, (0.013, 0.006, 0.013), 12, 6, "trim", ao=0.2))


# The hand as it hangs on the left: along the arm, across the knuckles to the thumb, and out of the palm.
ALONG = AXIS
THUMB = (Vector((0, -1, 0)) - ALONG * -ALONG.y).normalized()
PALM = ALONG.cross(THUMB) if ALONG.cross(THUMB).x < 0 else THUMB.cross(ALONG)


FINGERS = ((-0.046, 0.90, -0.10), (0.0, 1.0, 0.0), (0.046, 0.95, 0.08))  # where, how long, how far it spreads


def on_hand(k):
    return lambda a, t, p: ARM1 + (ALONG * a + THUMB * t + PALM * p) * k


def hand(k, fine=1.0):
    """Half closed around the grip: a palm, three fingers and a thumb."""
    at, q = on_hand(k), lambda n: round(n * fine)
    parts = [sculpted(at(-0.014, 0, -0.004), [("rod", at(-0.060, 0, 0.000), at(-0.004, 0, -0.004), 0.050 * k, 0.03), ("rod", at(0.000, -0.026, -0.004), at(0.000, 0.026, -0.004), 0.050 * k, 0.03),
                                               ("ball", at(-0.020, 0.040, 0.020), (0.034 * k,) * 3, 0.03)], q(24), q(13), "paw", reach=0.2, poles=ALONG, ao=0.9)]
    for t, l, lean in FINGERS:
        knuckle, bend, tip = at(0.018, t * 0.92, -0.026), at(0.064 * l, t + 0.03 * lean, -0.004), at(0.056 * l, t + 0.08 * lean, 0.040)
        parts.append(sculpted(knuckle.lerp(bend, 0.72), [("rod", knuckle, bend, 0.0270 * k, 0.012), ("rod", bend, tip, 0.0250 * k, 0.008), ("ball", tip, (0.0265 * k,) * 3, 0.006)], q(14), q(11), "paw", reach=0.12, poles=ALONG, ao=0.9))
    a, b, c = at(-0.040, 0.038, 0.006), at(-0.002, 0.068, 0.024), at(0.022, 0.054, 0.050)
    parts.append(sculpted(b, [("rod", a, b, 0.0275 * k, 0.014), ("rod", b, c, 0.0235 * k, 0.008), ("ball", c, (0.0250 * k,) * 3, 0.006)], q(14), q(11), "paw", reach=0.12, poles=ALONG, ao=0.9))
    return parts


def paws(species):
    k = PAWS.get(species, 1)
    arm = [(0.28, 0.046), (0.40, 0.052), (0.47, 0.054), (0.55, 0.0545), (0.63, 0.053), (0.71, 0.051), (0.78, 0.050), (0.95, 0.050)]
    arm_tube(arm, 24, lambda i, j: "band" if i in (2, 4) else "fur", per=2)
    skin = bvh(tube([(*ARM0.lerp(ARM1, t), r) for t, r in spline(arm, 3)], 40, "fur"))
    for t, color, l in ((0.42, "fur", 0.055), (0.50, "band", 0.058), (0.585, "fur", 0.058), (0.655, "band", 0.060), (0.735, "fur", 0.062)):
        fringe("ArmL", skin, ARM0.lerp(ARM1, t), AXIS, 0.054, 13, l, 0.018, 0.0065, color, 0.009)
    fringe("ArmL", skin, ARM0.lerp(ARM1, 0.79), AXIS, 0.053, 13, 0.066, 0.020, 0.008, "paw", 0.013)
    for part in hand(k):
        both("ArmL", part)
    skin, at = bvh(*hand(k, 1.6)), on_hand(k)
    for a, t, l in ((-0.048, 0.022, 0.052), (-0.052, -0.020, 0.056), (-0.022, 0.002, 0.050), (-0.018, 0.034, 0.042), (-0.020, -0.036, 0.044)):  # longer hair on the back of the hand
        both("ArmL", lock(skin, skin.ray_cast(at(a, t, -0.2), PALM)[0], ALONG, l * k, 0.017 * k, 0.006, "paw", 0.008))
    # Pads: a broad one, one on each finger; and claws.
    palm = bvh(hand(k, 2)[0])
    both("ArmL", decal(palm, at(-0.010, -0.004, 0), -PALM, lambda a: (0.030 * k * cos(a) * (1 + 0.15 * sin(a)), 0.022 * k * sin(a)), (0.001, 0.005), "pink", n=20, rings=2))
    claw = {"cat": ("white", 0.0050, 0.010), "lynx": ("dark", 0.0070, 0.017), "wolf": ("dark", 0.0080, 0.018), "rabbit": ("dark", 0.0055, 0.010)}[species]
    for t, l, lean in (*FINGERS, (0, 0, 0)):  # the last: the thumb
        tip = at(0.056 * l, t + 0.08 * lean, 0.040) if l else at(0.022, 0.054, 0.050)
        way = (ALONG * 0.55 + PALM).normalized()
        both("ArmL", ball(tip + (PALM * 0.75 - ALONG * 0.65).normalized() * 0.0185 * k, (0.0115 * k,) * 3, 10, 7, "pink", ao=0.2))
        q = tip + way * 0.023 * k
        both("ArmL", tube([(*(q - way * 0.004), claw[1] * k), (*(q + way * claw[2] * 0.5), claw[1] * 0.75 * k), (*(q + way * claw[2] + PALM * 0.002), 0.0008)], 7, claw[0], ao=0.2))
    g = PIVOTS["Grip"][1]  # stands up when the arm reaches forward
    add("Thumb", sculpted((g.x + 0.030, g.y - 0.095, g.z + 0.008), [("rod", (g.x + 0.030, g.y - 0.040, g.z + 0.002), (g.x + 0.030, g.y - 0.085, g.z + 0.008), 0.029, 0.01), ("rod", (g.x + 0.030, g.y - 0.085, g.z + 0.008), (g.x + 0.030, g.y - 0.130, g.z + 0.018), 0.0285, 0.01)],
                          20, 14, "paw", poles=(0, 1, 0), ao=0))


LEG = PIVOTS["LegL"][1].x + 0.006


def foot(k=1.0):
    def f(d):
        z = 0.064 * d.z if d.z > 0 else -0.040 * min(1, -d.z * 1.8)
        return Vector((0.088 * k * d.x * (1 - 0.14 * d.y), 0.128 * k * d.y, z * (1 + (k - 1) * 2 if d.z > 0 else 1)))
    return f


def bare_feet(species):
    k = PAWS.get(species, 1)
    leg = [(0.05, 0.062), (0.10, 0.068), (0.17, 0.066), (0.23, 0.063), (0.29, 0.058)]
    tube_ = lambda n, per: loft([oval((LEG, 0, z), r, r, n) for z, r in spline(leg, per)], lambda i, j: "paw" if i < 2 * per else "fur")
    both("LegL", tube_(22, 2))
    skin = bvh(tube_(40, 4))
    for z, color, l in ((0.255, "fur", 0.060), (0.205, "fur", 0.060), (0.150, "paw", 0.062)):
        fringe("LegL", skin, (LEG, 0, z), (0, 0, -1), 0.066, 14, l, 0.021, 0.007, color, 0.010)
    c = Vector((LEG + 0.002, -0.045, 0.042))
    toes = ((-0.057, 0.146, 0.92), (-0.020, 0.170, 1.0), (0.020, 0.170, 1.0), (0.057, 0.146, 0.92))

    flat = lambda part: [setattr(v, "z", max(v.z, 0.003)) for v in part.verts] and part
    sole = lambda n, m: flat(sculpted(c, [("ball", c + Vector((0, 0.030, 0.004)), (0.074 * k, 0.090 * k, 0.056), 0.03), ("ball", c + Vector((0, -0.045 * k, -0.004)), (0.082 * k, 0.070 * k, 0.045), 0.03)], n, m, "paw", ao=0.9))
    both("LegL", sole(22, 12))
    for x, y, q in toes:
        a, b = c + Vector((x * 0.85 * k, 0.095 - y * k, 0.008)), c + Vector((x * k, 0.040 - y * k, -0.013))
        both("LegL", flat(sculpted(a.lerp(b, 0.6), [("rod", a, b, 0.0245 * k * q, 0.012), ("ball", b, (0.0275 * k * q, 0.0285 * k * q, 0.0270 * k * q), 0.010)], 11, 8, lambda p, y_=b.y: "toe" if p.y < y_ + 0.008 else "paw", reach=0.12, poles=(0, 1, 0), ao=0.9)))
    skin = bvh(sole(72, 40))
    for x, y, l in ((-0.030, -0.010, 0.056), (0.030, -0.010, 0.056), (0, -0.030, 0.060)):
        both("LegL", lock(skin, skin.ray_cast(Vector((c.x + x, c.y + y, 0.3)), Vector((0, 0, -1)))[0], (0, -1, -0.1), l, 0.020, 0.005, "paw", 0.002))
    claw = {"cat": ("white", 0.0055, 0.011), "lynx": ("dark", 0.0075, 0.020), "wolf": ("dark", 0.0085, 0.022), "rabbit": ("dark", 0.006, 0.010)}[species]
    for x, y, q in toes:
        p = Vector((c.x + x * k, c.y + 0.040 - (y + 0.0245 * q) * k, 0.031))
        both("LegL", tube([(*(p + Vector((0, 0.005, 0.002))), claw[1]), (*(p + Vector((0, -claw[2] * 0.6, -0.004))), claw[1] * 0.75), (*(p + Vector((0, -claw[2], -0.012))), 0.0008)], 7, claw[0], ao=0.2))
        both("LegL", ball((c.x + x * k, c.y + 0.052 - y * k, 0.005), (0.014, 0.015, 0.005), 9, 4, "pink", ao=0))
    both("LegL", ball((c.x, c.y - 0.020, 0.006), (0.040, 0.034, 0.007), 14, 4, "pink", ao=0))


def boots(color, trim, height=0.21):
    """Laced ones of leather, wellingtons of anything else."""
    laced = color == "leather"
    if IN_CLAY and laced:
        return clay_boots(color, height)
    rows = [(0.048, 0.066), (0.085, 0.072), (0.115, 0.074), (min(0.13, height - 0.042), 0.076), (height - 0.036, 0.083)]
    shaft = lambda n: creased([oval((LEG, 0.002, z), r, r, n) for z, r in spline(rows, 2)], 0.0055, seed=3, count=2, steep=40, where=lambda t: 1 - 0.7 * t)
    both("LegL", loft(shaft(24), color))
    both("LegL", loft([oval((LEG, 0.002, z), r, r, 28) for z, r in ((height - 0.040, 0.078), (height - 0.038, 0.090), (height - 0.030, 0.0945), (height - 0.012, 0.0950), (height + 0.004, 0.0940), (height + 0.012, 0.088), (height + 0.010, 0.070))], trim))
    c = Vector((LEG + 0.002, -0.045, 0.050))
    lumps = [("ball", c + Vector((0, -0.062, -0.006)), (0.095, 0.080, 0.056), 0.05), ("ball", c + Vector((0, 0.040, 0.000)), (0.082, 0.078, 0.060), 0.05)]
    upper = lambda n, m: sculpted(c, lumps, n, m, color, ao=0.8)
    grounded = lambda part: [setattr(v, "z", max(v.z, 0.006)) for v in part.verts] and part
    both("LegL", grounded(upper(20, 11)))
    skin = bvh(upper(60, 34), loft(shaft(60), color))
    edge = lambda z, o: [Vector((q.x * 1.0, q.y, z)) for q in (c + Vector(((0.096 + o - 0.010 * max(0, sin(a))) * cos(a), -0.012 + (0.133 + o) * sin(a), 0)) for a in (2 * pi * j / 30 for j in range(30)))]
    both("LegL", loft([edge(z, o) for z, o in ((0.003, -0.010), (0.004, 0.001), (0.012, 0.004), (0.013, 0.001), (0.021, 0.001), (0.022, 0.004), (0.031, 0.003), (0.034, -0.004), (0.034, -0.020))], "sole"))
    stitched("LegL", edge(0.0350, 0.0005), (0, 0, 1), "sole" if laced else trim, closed=True, twice=True)
    on = lambda x, y, z, way: skin.ray_cast(Vector((LEG + x, y, z)), Vector(way))[:2]
    if laced:
        # A tongue, laces over it, and a seam behind the toe.
        both("LegL", ribbon(skin, [((LEG, -0.5 * cos(rad(a)) - 0.02, 0.055 + 0.5 * sin(rad(a))), (0, cos(rad(a)), -sin(rad(a))), (1, 0, 0), 0.0035) for a in (0, 12, 24, 36, 48, 60)], 0.040, color, ao=0.3, tone=-0.14))
        eyes_ = []
        for a in (2, 17, 32, 47):
            way = Vector((0, cos(rad(a)), -sin(rad(a))))
            for s in (-1, 1):
                p, normal = on(s * 0.026, -0.5 * cos(rad(a)) - 0.02, 0.055 + 0.5 * sin(rad(a)), way)
                eyes_.append(p + normal * 0.003)
        for a, b in ((0, 1), (0, 3), (1, 2), (2, 5), (3, 4), (4, 7), (5, 6), (6, 7)):
            p, q = eyes_[a], eyes_[b]
            mid = (p + q) / 2 + Vector((0, -0.007, 0.006))
            both("LegL", tube([(*p, 0.0036), (*mid, 0.0040), (*q, 0.0036)], 6, "straw", ao=0.2))
        p, normal = on(0, -0.5, height - 0.052, (0, 1, 0))
        for part in bow(facing(p + normal * 0.006, normal), 0.42, "straw"):
            both("LegL", part)
        both("LegL", ribbon(skin, [((c.x + 0.4 * sin(rad(a)), -0.120, c.z + 0.4 * cos(rad(a))), (-sin(rad(a)), 0, -cos(rad(a))), (0, 1, 0), 0.0025) for a in range(-80, 81, 10)], 0.007, color, sink=0.004, ao=0, tone=-0.22))
    else:
        for z in (height - 0.054, 0.108):  # raised lines of rubber
            both("LegL", cuff([Vector((LEG, 0.002, z)) + Vector((cos(a), sin(a), 0)) * ((0.0800 if z > 0.12 else 0.0735)) for a in (2 * pi * j / 28 for j in range(28))], 0.0042, trim, n=6, ao=0.2))
        both("LegL", ribbon(skin, [((c.x + 0.4 * sin(rad(a)), -0.125, c.z + 0.4 * cos(rad(a))), (-sin(rad(a)), 0, -cos(rad(a))), (0, 1, 0), 0.0035) for a in range(-80, 81, 10)], 0.009, trim, sink=0.004, ao=0.2))


def clay_boots(color, height):
    """Round and stout, on a thick sole, laced over the instep."""
    o = Vector((LEG + 0.002, -0.045, 0.050))
    c = clay.Clay(0.004)
    c.sweep([(LEG, 0.002, z, r, r) for z, r in ((0.060, 0.074), (0.110, 0.077), (height - 0.030, 0.083), (height, 0.084))], per=2)
    c.ball(o + Vector((0, -0.060, 0.002)), (0.100, 0.090, 0.066), 0.045)
    c.ball(o + Vector((0, 0.036, 0.000)), (0.088, 0.086, 0.062), 0.045)
    c.sweep([(LEG + 0.084 * cos(a), 0.002 + 0.084 * sin(a), height - 0.006, 0.013, 0.013) for a in (2 * pi * k / 16 for k in range(17))], (LEG, 0.002, height), 0.006, per=2)  # its padded rim
    upper = clay.Clay(0.004)
    upper.lumps = list(c.lumps)
    print_ = lambda p: upper.far(np.column_stack([p[:, 0], p[:, 1], np.full(len(p), 0.048)])) - 0.007
    c.add(lambda p: np.maximum(print_(p), p[:, 2] - 0.034), (o.x - 0.12, -0.21, -0.01), (o.x + 0.12, 0.10, 0.034), 0.005)
    c.add(lambda p: p[:, 2] - 0.003, (-0.1, -0.3, -0.1), (0.35, 0.25, 0.003), 0.008, dig=True)
    both("LegL", c.part(color, 0.00020, [("sole", lambda p: 0.0345 - p[:, 2])], ao=0.8, smooth=0.0010))
    skin = c.skin(c.surface)

    def on(x, a, lift):
        way = Vector((0, cos(rad(a)), -sin(rad(a))))
        p, normal = skin.ray_cast(Vector((LEG + x, -0.5 * cos(rad(a)) - 0.02, 0.055 + 0.5 * sin(rad(a)))), way)[:2]
        return p + (normal if normal.dot(way) < 0 else -normal) * lift
    laces, holes = clay.Clay(0.0025), clay.Clay(0.0025)
    for a in (14, 29, 44):
        laces.sweep([(*on(x, a, 0.003), 0.0062, 0.0052) for x in (-0.032, -0.016, 0, 0.016, 0.032)], (LEG, 0.02, 0.05), 0.002, least=0.003, per=2)
        for x in (-0.034, 0.034):
            holes.ball(on(x, a, 0.001), (0.0085, 0.0085, 0.0085))
    both("LegL", laces.part("straw", 0.00003, ao=0.3))
    both("LegL", holes.part("sole", 0.00003, ao=0.2))
    tie = on(0, 60, 0.006)
    knot = clay.Clay(0.0025)
    knot.ball(tie, (0.010, 0.009, 0.009))
    for s in (-1, 1):
        knot.sweep([(*tie, 0.005, 0.005), (*(tie + Vector((s * 0.022, -0.008, 0.012))), 0.011, 0.006), (*(tie + Vector((s * 0.036, -0.010, -0.004))), 0.010, 0.006), (*(tie + Vector((s * 0.012, -0.004, -0.004))), 0.005, 0.005)], (LEG, 0.05, 0.05), 0.002, least=0.003)
        knot.sweep([(*tie, 0.004, 0.004), (*(tie + Vector((s * 0.016, -0.010, -0.020))), 0.005, 0.004), (*(tie + Vector((s * 0.024, -0.020, -0.034))), 0.004, 0.004)], (LEG, 0.05, 0.05), 0.002, least=0.003)
    both("LegL", knot.part("straw", 0.00003, ao=0.3))


def leg_tube(rows, color, creases=0.006, seed=6, per=3, **kw):
    deep = lambda z: 1 + 0.30 * max(0, min(1, (z - 0.24) / 0.16)) if IN_CLAY else 1
    both("LegL", loft(creased([oval((LEG, 0, z), r, r * deep(z), 30 if not IN_CLAY else 44) for z, r in spline(rows, per)], creases, seed=seed, count=3, steep=30, where=lambda t: 0.3 + 0.7 * t), color, **kw))


def leg_cuff(rows, color, cuff_tone, z):
    both("LegL", loft([oval((LEG, 0, z_), r, r, 30) for z_, r in rows], color, tone=cuff_tone))
    r = max(r for _, r in rows)
    stitched("LegL", oval((LEG, 0, z), r + 0.0003, r + 0.0003, 30), (0, 0, 1), color, closed=True, twice=True)


def trouser_legs(color, cuff_color, cuff_tone=0.15):
    leg_tube([(0.50, 0.095), (0.42, 0.121), (0.32, 0.114), (0.22, 0.108), (0.16, 0.106)], color)
    leg_cuff([(0.212, 0.106), (0.211, 0.115), (0.206, 0.1205), (0.196, 0.1225), (0.166, 0.1225), (0.153, 0.1205), (0.148, 0.115), (0.150, 0.080)], cuff_color, cuff_tone, 0.199)
    side_seam(color, 0.215)


def side_seam(color, low, high=0.42):
    for y in (-0.006, 0.006):  # down the outside of the leg
        line = [Vector((LEG + 0.1225 - 0.0165 * min(1, (0.42 - z) / 0.2) + 0.0006, y, z)) for z in (high - (high - low) * k / 6 for k in range(7))]
        stitched("LegL", line, (0, 1, 0), color, twice=True)


def shorts(color, cuff_color, cuff_tone=0.15):
    leg_tube([(0.50, 0.095), (0.42, 0.121), (0.34, 0.120), (0.28, 0.122)], color)
    leg_cuff([(0.318, 0.112), (0.317, 0.124), (0.312, 0.1295), (0.302, 0.1310), (0.276, 0.1310), (0.265, 0.1290), (0.260, 0.123), (0.262, 0.090)], cuff_color, cuff_tone, 0.304)


def bloomers(color):
    trousers(color, color)
    gathers = lambda z, r: [Vector((LEG + r * k * cos(a), r * k * sin(a), z)) for a in (2 * pi * j / 48 for j in range(48)) for k in (1 + 0.05 * cos(12 * a) * max(0, min(1, (0.36 - z) / 0.08)),)]
    both("LegL", loft([gathers(z, r) for z, r in ((0.50, 0.095), (0.42, 0.115), (0.37, 0.116), (0.33, 0.112), (0.29, 0.096), (0.268, 0.082), (0.262, 0.080), (0.250, 0.088), (0.236, 0.094), (0.234, 0.090), (0.25, 0.066))], color))
    both("LegL", loft([oval((LEG, 0, z), r, r, 24) for z, r in ((0.258, 0.076), (0.259, 0.0835), (0.267, 0.0850), (0.275, 0.0850), (0.276, 0.078))], "player2" if color != "player2" else color))


def plait(path, side=1, out_=(0.6, -0.8), tied=True):
    """Three strands crossing over one another, tied with a bow. out_: the side it is seen from."""
    line = spline([(side * x, y, z) for x, y, z in path], 5)
    for k in range(3):
        rows = []
        for i, q in enumerate(line):
            t, p = i / (len(line) - 1), Vector(q)
            ahead = (Vector(line[min(i + 1, len(line) - 1)]) - Vector(line[max(i - 1, 0)])).normalized()
            out = Vector((side * out_[0], out_[1], 0)) if tied else p - HEAD
            out = (out - ahead * out.dot(ahead)).normalized()
            f, thin = 2 * pi * (t * (2.3 if tied else 7) + k / 3), 1 - 0.35 * t * tied
            rows.append((*(p + (ahead.cross(out) * 0.030 * sin(f) + out * 0.018 * sin(2 * f)) * thin), 0.029 * thin))
        add("Head", tube(rows, 9, "hair", flat=0.85, ao=0.8, grad=0, tone=0.04))
    if not tied:
        return
    end = Vector(line[-1])
    for x, y in ((-0.022, 0.0), (0.004, -0.016), (0.026, 0.006)):
        add("Head", strand([(*end, 0.014, 0.012), (*(end + Vector((side * (x * 0.8 - 0.008), y - 0.010, -0.045))), 0.024, 0.018), (*(end + Vector((side * (x - 0.016), y - 0.014, -0.100))), 0.001, 0.001)], end + Vector((0, 0.3, 0)), "hair"))
    way = 1 if out_[1] > 0 else -1
    add("Head", *bow(facing(end + Vector((side * -0.002, 0.027 * way, -0.003)), (side * 0.35, way, 0)), 0.72, "player2"))


def hood(color):
    """Lies on the back, open towards the head."""
    rings = []
    for z, w, y, d in spline(((0.928, 0.150, 0.125, 0.040), (0.905, 0.172, 0.160, 0.072), (0.860, 0.165, 0.200, 0.085), (0.790, 0.115, 0.232, 0.062), (0.735, 0.050, 0.245, 0.030), (0.715, 0.010, 0.248, 0.008)), 2):
        rings.append([Vector((w * cos(b), y + d * sin(b) - 0.25 * abs(cos(b)) * w, z)) for b in (2 * pi * j / 26 for j in range(26))])
    add("Body", loft(rings, color, ao=0.7))


# ------------------------------------------------------------------ in clay: animals sculpted in one piece

CLAY = {"wolf"}  # the others are still made of parts, with locks of fur on them
IN_CLAY = False  # whether the one being made now is one of them


def skull_far(species, p):
    """How far points are outside of the skull, for clay."""
    rx, up, down, cheeks, narrow, deep, n = skull_size(species)
    q = p - np.array(HEAD)
    way = clay.unit(q)

    def shape(d):  # as skull()
        k = (np.abs(d) ** n).sum(-1) ** (-1 / n)
        x, y, z = rx * d[:, 0] * k, deep * d[:, 1] * k, np.where(d[:, 2] < 0, down, up) * d[:, 2] * k
        x = x * (1 + cheeks * np.exp(-((d[:, 2] + 0.35) / 0.42) ** 2) - narrow * np.maximum(0, d[:, 2]))
        front = d[:, 1] < 0
        y = np.where(front, y * 0.94 - 0.03 * np.exp(-(d[:, 0] ** 2 / 0.16 + (d[:, 2] + 0.3) ** 2 / 0.10)), y)
        return np.stack([x, y, z], -1)
    d = way
    for _ in range(5):  # the direction that ends up there
        d = clay.unit(d + way - clay.unit(shape(d)))
    return np.linalg.norm(q, axis=1) - np.linalg.norm(shape(d), axis=1)


def with_skull(c, species, lift=0.0, **kw):
    size = Vector((0.40, 0.36, 0.30)) + Vector((lift,) * 3)
    c.add(lambda p: skull_far(species, p) - lift, HEAD - size, HEAD + size, **kw)
    return c


def tuft(c, species, a, b, out, w, h, melt=0.022, sink=-0.030, belly=0.030, **kw):
    """A thick lock out of the skull at a to the tip near b, (az, el) both, `out` off the skull."""
    mid = [(x * 0.42 + y * 0.58) for x, y in zip(a, b)]
    c.sweep([(*on_head(species, *a, sink), w * 0.9, h), (*on_head(species, *mid, belly), w, h), (*on_head(species, *b, out), 0.010, 0.009)], HEAD, melt, **kw)


def clay_head(species):
    """Skull, cheeks, a small snout and the fluff of the cheeks, in one. Returns what patches lie on, and the clay itself."""
    c = with_skull(clay.Clay(0.005), species)
    for s in (-1, 1):
        c.ball((s * 0.165, -0.165, 1.070), (0.125, 0.105, 0.085), 0.06)
    c.sweep([(0, -0.200, 1.108, 0.105, 0.070), (0, -0.320, 1.096, 0.080, 0.054), (0, -0.378, 1.092, 0.060, 0.046)], (0, -0.2, 0), 0.050)
    face = clay.Clay(0.005)
    face.lumps = list(c.lumps)
    for s in (-1, 1):  # three big soft locks on each cheek, each over the next
        for a, b, out, w, h in (((56, 5), (87, -6), 0.110, 0.058, 0.034), ((52, -15), (86, -28), 0.140, 0.062, 0.036), ((44, -34), (76, -45), 0.090, 0.055, 0.034)):
            tuft(c, species, (s * a[0], a[1]), (s * b[0], b[1]), out, w, h, 0.016, belly=0.036)

    def mask(p):
        """Snout, cheeks and chin are pale, but for the bridge of the nose."""
        x, y, z = np.abs(p[:, 0]), p[:, 1], p[:, 2]
        line = 1.085 + 0.052 * clay.ramp(0.008, 0.062, x) - 0.034 * clay.ramp(0.075, 0.150, x) + 0.040 * clay.ramp(0.17, 0.29, x) - 0.40 * clay.ramp(-0.02, 0.18, y)
        return line - z

    def brows(p):
        x, z = np.abs(p[:, 0]) - 0.112, p[:, 2] - 1.352
        x, z = x * 0.95 - z * 0.30, z * 0.95 + x * 0.30
        return np.where(p[:, 1] < 0, 0.02 - 0.02 * np.sqrt((x / 0.040) ** 2 + (z / 0.019) ** 2), -1)
    add("Head", c.part("fur", 0.00030, [("white", mask), ("white", brows)], ao=0.6, smooth=0.0009))
    skin = c.skin(c.surface)
    y = skin.ray_cast(Vector((0, -0.8, 1.110)), Vector((0, 1, 0)))[0].y
    nose = clay.Clay(0.0025)
    nose.ball((0, y + 0.002, 1.126), (0.031, 0.022, 0.016))
    nose.ball((0, y - 0.001, 1.114), (0.016, 0.018, 0.017), 0.022)
    add("Head", nose.part("nose", 0.00003, ao=0.2, tone=lambda p, t: 0.40 * clay.ramp(1.128, 1.142, p[:, 2])))
    mouth = clay.Clay(0.0015)
    on = lambda x, z: skin.ray_cast(Vector((x, -0.8, z)), Vector((0, 1, 0)))[0] + Vector((0, 0.0012, 0))
    mouth.sweep([(*on(0, z), 0.0036, 0.0036) for z in (1.106, 1.090, 1.074)], least=0.002, per=3)
    for s in (-1, 1):
        mouth.sweep([(*on(s * x, z), r, r) for x, z, r in ((0, 1.075, 0.0036), (0.013, 1.064, 0.0040), (0.031, 1.063, 0.0040), (0.046, 1.074, 0.0034), (0.052, 1.085, 0.0022))], melt=0.002, least=0.002, per=4)
    add("Head", mouth.part("dark", 0.000012, ao=0))
    return face.skin(), face


def clay_eyes(face, species, lashes):
    """Each eye is one glassy lens that lies on the face, with everything on it drawn in its surface."""
    for s in (-1, 1):
        look = Vector((-s * 0.38, 1, 0)).normalized()
        side, middle = np.array((look.y * s, -look.x * s, 0)), np.array((s * 0.138, 0, 1.198))  # side: outwards
        middle = on_face(face, middle, np.array((1, 0, 0)), 0, 0)

        def flat(p):
            q = p - middle
            v = q[:, 2]
            u = q @ side
            return u, v - 0.16 * u

        def open_(p):
            """How far inside of the lids, in metres or so."""
            u, v = flat(p)
            k = (np.abs(u / 0.066) ** 2.25 + np.abs(v / np.where(v > 0, 0.084 if lashes else 0.077, 0.074)) ** 2.25) ** (1 / 2.25)
            return (1 - k) * 0.072

        def lid(p):
            u, v = flat(p)
            return 0.0035 + 0.0125 * clay.ramp(0.000, 0.060, v) * (0.55 + 0.45 * clay.ramp(-0.05, 0.03, u))
        whole = lambda p: open_(p) + lid(p)
        lens = clay.Clay(0.0025)

        def glass(p):
            far, inside = face.far(p), whole(p)
            return np.maximum(-clay.melted(inside, 0.0035 + 0.0075 * np.clip(inside / 0.03, 0, 1) - far, 0.004), -far - 0.006)
        lens.add(glass, (s * 0.138 - 0.10, -0.38, 1.08), (s * 0.138 + 0.10, -0.08, 1.32))
        wing = lambda u, v, r: (*on_face(face, middle, side, u, v), r, r)
        # The lid runs out into a point; hers has lashes.
        points = [((0.044, 0.066), (0.066, 0.064), (0.088, 0.080), 0.0085)] if lashes else [((0.044, 0.060), (0.060, 0.058), (0.074, 0.065), 0.0080)]
        points += [((0.030, 0.080), (0.047, 0.094), (0.063, 0.117), 0.0065), ((0.058, 0.046), (0.079, 0.046), (0.102, 0.056), 0.0060)] if lashes else []
        for a, b, tip, r in points:
            lens.sweep([wing(*a, r), wing(*b, r * 0.85), wing(*tip, r * 0.3)], melt=0.006, least=0.0016)

        def disc(u0, v0, ru, rv):
            def f(p):
                u, v = flat(p)
                x = p[:, 0] - middle[0]
                return (1 - np.sqrt(((x - u0) / ru) ** 2 + ((v + 0.16 * u - v0) / rv) ** 2)) * min(ru, rv)
            return f
        iris = disc(-s * 0.006, -0.003, 0.053, 0.069)
        within = lambda f: lambda p: np.minimum(f(p), open_(p))

        def tone(p, t):
            v = p[:, 2] - middle[2]
            shade = -0.34 + 0.72 * clay.ramp(0.045, -0.055, v) - 0.22 * clay.ramp(0.012, 0.002, iris(p))
            return np.where(within(iris)(p) > -0.0005, shade, 0.0)
        add("Eyes", lens.part("dark", 0.000012, [("shine", open_), ("iris", within(iris)), ("dark", within(disc(-s * 0.006, 0.002, 0.026, 0.038))), ("shine", within(disc(0.017, 0.032, 0.0175, 0.0205))),
                                                 ("shine", within(disc(-0.022, -0.034, 0.0095, 0.0110)))], tone=tone, ao=0, grad=0, line=0.0022, smooth=0.0005))
        for name, up in (("HappyEyes", 1), ("SadEyes", -1)):
            arc = clay.Clay(0.0025)
            rows = [(0.064 * cos(rad(a)), up * (0.052 * sin(rad(a)) - 0.022), 0.0030 + 0.0062 * sin(pi * k / 10) ** 0.7) for k, a in enumerate(range(-10, 191, 20))]
            arc.sweep([(*on_face(face, middle, side, u, v), r, r) for u, v, r in rows], least=0.002, per=2)
            if lashes:
                for a, b, tip, r in (((0.058, 0.006), (0.076, 0.010), (0.094, 0.022), 0.0055),) + ((((0.046, 0.022), (0.062, 0.034), (0.078, 0.054), 0.0055),) if up > 0 else ()):
                    dz = 0 if up > 0 else -0.018
                    arc.sweep([(*on_face(face, middle, side, u, v + dz), r_, r_) for (u, v), r_ in ((a, r), (b, r * 0.85), (tip, r * 0.3))], melt=0.004, least=0.0016)
            add(name, arc.part("dark", 0.00002, ao=0, grad=0))


def on_face(face, middle, side, u, v):
    """The point of the face u outwards of and v above the middle of an eye."""
    p = np.array([middle + side * u + np.array((0, 0, v))])
    way = np.array((-side[1], side[0], 0)) * np.sign(side[0])  # into the head
    p = p - way * 0.40
    for _ in range(40):
        p = p + way * np.minimum(face.far(p), 0.02)[:, None] * 0.8
    return p[0] - way * 0.001


def clay_ears(species, bare):
    """Big ones, round at the tip and along the rim, hollow, with soft hair inside. bare: the hairstyles that are none."""
    at = lambda t: Vector((0.162 + 0.092 * t, 0.045 - 0.006 * t, 1.300 + 0.350 * t))
    c = clay.Clay(0.004)
    front = (0.20, 3.0, 1.0)
    c.sweep([(*at(t), w, h) for t, w, h in ((-0.05, 0.090, 0.060), (0.15, 0.112, 0.064), (0.40, 0.108, 0.058), (0.66, 0.078, 0.046), (0.86, 0.046, 0.032), (1.0, 0.020, 0.018))], front)
    hollow = clay.Clay(0.004)
    hollow.sweep([(*(at(t) + Vector((-0.004, -0.050, 0))), w, h) for t, w, h in ((0.05, 0.060, 0.034), (0.22, 0.076, 0.044), (0.45, 0.068, 0.042), (0.66, 0.045, 0.033), (0.86, 0.016, 0.016))], front)
    c.join(hollow, 0.026, dig=True)
    hairs = clay.Clay(0.004)
    for x, l, lean in ((-0.044, 0.62, -0.012), (0.044, 0.78, 0.030), (0.000, 1.0, 0.012)):
        p = at(0.08) + Vector((x, -0.030, 0))
        hairs.sweep([(*p, 0.034, 0.020), (*(p + Vector((lean * 0.5, -0.014, 0.080 * l))), 0.036, 0.022), (*(p + Vector((lean * 1.6, -0.002, 0.170 * l))), 0.006, 0.006)], front, 0.006)
    both("EarL", c.part("ear", 0.00014, [("white", lambda p: 0.004 - hollow.far(p))], ao=0.7, smooth=0.0009))
    with only("hair", *bare):  # hair would cover all but the tips
        both("EarL", hairs.part("white", 0.00014, ao=0.7, smooth=0.0009))


def clay_tail(species):
    """A big soft brush of thick locks, dark before its pale tip."""
    c, back = clay.Clay(0.006), (0, -1.0, 0.9)
    c.sweep([(0, 0.10, 0.485, 0.040, 0.040), (0.010, 0.225, 0.440, 0.074, 0.074), (0.045, 0.350, 0.435, 0.114, 0.114), (0.100, 0.455, 0.510, 0.138, 0.138), (0.150, 0.515, 0.625, 0.134, 0.134),
             (0.178, 0.532, 0.725, 0.098, 0.098), (0.170, 0.510, 0.810, 0.050, 0.050), (0.135, 0.475, 0.862, 0.010, 0.010)], back)
    for a, b, tip, w in (((0.180, 0.520, 0.620), (0.290, 0.555, 0.700), (0.325, 0.540, 0.785), 0.064), ((0.110, 0.500, 0.600), (0.060, 0.610, 0.685), (0.045, 0.625, 0.780), 0.066),  # flicks beside the tip
                         ((0.100, 0.440, 0.480), (0.210, 0.520, 0.500), (0.275, 0.555, 0.565), 0.066), ((0.060, 0.440, 0.470), (0.020, 0.560, 0.520), (-0.010, 0.590, 0.600), 0.064),
                         ((0.030, 0.330, 0.430), (0.110, 0.400, 0.370), (0.175, 0.450, 0.390), 0.056)):  # and lower down
        c.sweep([(*a, w, w * 0.8), (*b, w * 0.85, w * 0.65), (*tip, 0.010, 0.009)], back, 0.026)

    def above(z):
        def f(p):
            turn = np.arctan2(p[:, 1] - 0.50, p[:, 0] - 0.15)
            return p[:, 2] + 0.30 * (p[:, 1] - 0.50) - z + 0.022 * np.sin(turn * 4 + 0.6)
        return f
    add("Tail", c.part("tail", 0.00028, [("mark", above(0.610)), ("tip", above(0.690))], ao=0.5, smooth=0.0010))


def clay_arms(species):
    """Arm and paw in one, half closed around the grip: three plump fingers and a thumb."""
    k = PAWS.get(species, 1)
    at = on_hand(k)
    c = clay.Clay(0.0035)
    c.sweep([(*ARM0.lerp(ARM1, t), r, r) for t, r in ((0.24, 0.046), (0.40, 0.055), (0.55, 0.059), (0.70, 0.057), (0.82, 0.052), (0.95, 0.048))], per=2)
    c.sweep([(*at(-0.062, 0, -0.002), 0.050 * k, 0.046 * k), (*at(-0.022, 0, -0.004), 0.063 * k, 0.050 * k), (*at(0.014, 0, -0.004), 0.058 * k, 0.044 * k)], at(0, 0, -1), 0.030, per=2)
    fingers = clay.Clay(0.0035)
    for t, l, lean in FINGERS:
        fingers.sweep([(*at(0.004, t * 0.90, -0.022), *(0.0285 * k,) * 2), (*at(0.050 * l, t + 0.02 * lean, -0.014), *(0.0285 * k,) * 2), (*at(0.070 * l, t + 0.05 * lean, 0.012), *(0.0275 * k,) * 2),
                       (*at(0.058 * l, t + 0.08 * lean, 0.040), *(0.0255 * k,) * 2)], melt=0.007, per=3)
    c.join(fingers, 0.016)
    c.sweep([(*at(-0.046, 0.030, 0.002), *(0.032 * k,) * 2), (*at(-0.006, 0.064, 0.022), *(0.0295 * k,) * 2), (*at(0.022, 0.054, 0.050), *(0.0265 * k,) * 2)], melt=0.020, per=3)
    middle, axes = np.array(at(0, 0, 0)), [np.array(v) for v in (ALONG, THUMB, PALM)]
    tips = [np.array(at(0.056 * l, t + 0.08 * lean, 0.040) + (PALM * 0.75 - ALONG * 0.65).normalized() * 0.022 * k) for t, l, lean in FINGERS] + [np.array(at(0.022, 0.054, 0.050) + (PALM * 0.75 - ALONG * 0.65).normalized() * 0.022 * k)]

    def pads(p):
        a, t, o = (((p - middle) @ v) / k for v in axes)
        broad = np.where(o > 0, 0.024 - np.sqrt((a + 0.012) ** 2 * 1.1 + (t + 0.004) ** 2 * 0.55), -1)
        return np.maximum(broad, np.max([0.013 * k - np.linalg.norm(p - q, axis=1) for q in tips], 0))
    t_ = lambda p: (p - np.array(ARM0)) @ np.array(AXIS) / (ARM1 - ARM0).length
    band = lambda p: np.maximum(0.045 - np.abs(t_(p) - 0.445), 0.040 - np.abs(t_(p) - 0.615)) * 0.4
    both("ArmL", c.part("fur", 0.00009, [("band", band), ("paw", lambda p: (t_(p) - 0.745) * 0.4), ("pink", pads)], ao=0.7, smooth=0.0006))
    claw = {"cat": ("white", 0.0060, 0.008), "lynx": ("dark", 0.0080, 0.013), "wolf": ("dark", 0.0085, 0.013), "rabbit": ("dark", 0.0060, 0.008)}[species]
    for t, l, lean in (*FINGERS, (0, 0, 0)):  # the last: the thumb
        tip = at(0.058 * l, t + 0.08 * lean, 0.040) if l else at(0.022, 0.056, 0.050)
        way = (ALONG * 0.55 + PALM).normalized()
        one = clay.Clay(0.002)
        one.sweep([(*(tip + way * 0.018 * k), *(claw[1] * k,) * 2), (*(tip + way * (0.024 * k + claw[2] * 0.5)), *(claw[1] * 0.8 * k,) * 2), (*(tip + way * (0.024 * k + claw[2])), *(claw[1] * 0.4 * k,) * 2)], least=0.002, per=2)
        both("ArmL", one.part(claw[0], 0.00002, ao=0.2, tone=lambda p, t: 0.15 * t))
    g, thumb = PIVOTS["Grip"][1], clay.Clay(0.003)  # stands up when the arm reaches forward
    thumb.sweep([(g.x + 0.030, g.y - 0.030, g.z + 0.002, 0.031, 0.031), (g.x + 0.030, g.y - 0.090, g.z + 0.010, 0.029, 0.029)])
    add("Thumb", thumb.part("paw", 0.0001, ao=0))


def clay_feet(species):
    """Leg and foot in one, broad and flat below, with three round toes."""
    k = PAWS.get(species, 1)
    c, o = clay.Clay(0.004), Vector((LEG + 0.002, -0.045, 0.042))
    c.sweep([(LEG, 0, z, r, r) for z, r in ((0.300, 0.060), (0.22, 0.068), (0.13, 0.070), (0.06, 0.064))], per=2)
    c.ball(o + Vector((0, 0.028, 0.000)), (0.078 * k, 0.092 * k, 0.058), 0.045)
    c.ball(o + Vector((0, -0.048 * k, -0.004)), (0.090 * k, 0.082 * k, 0.050), 0.040)
    toes, ends = clay.Clay(0.004), []
    for x, y in ((-0.056, 0.100), (0.0, 0.122), (0.056, 0.100)):
        ends.append(o + Vector((x * k, -y * k, -0.010)))
        toes.ball(ends[-1], (0.034 * k, 0.040 * k, 0.034 * k), 0.007)
    c.join(toes, 0.014)
    c.add(lambda p: p[:, 2] - 0.003, (0, -0.3, -0.1), (0.3, 0.2, 0.003), 0.014, dig=True)  # stands on the ground
    front = lambda p: (o.y - 0.092 * k + 0.35 * np.abs(p[:, 0] - o.x) - p[:, 1])

    def pads(p):
        q = p - np.array(o)
        broad = 0.040 * k - np.sqrt(q[:, 0] ** 2 + ((q[:, 1] + 0.035) * 1.2) ** 2)
        round_ = np.max([0.018 * k - np.linalg.norm((p - np.array(e))[:, :2] + (0, -0.004), axis=1) for e in ends], 0)
        return np.where(p[:, 2] < 0.012, np.maximum(broad, round_), -1)
    both("LegL", c.part("fur", 0.00020, [("paw", lambda p: 0.150 - p[:, 2]), ("toe", front), ("pink", pads)], ao=0.7))
    claw = {"cat": ("white", 0.0060, 0.009), "lynx": ("dark", 0.0085, 0.014), "wolf": ("dark", 0.0090, 0.014), "rabbit": ("dark", 0.0060, 0.009)}[species]
    for e in ends:
        p, one = e + Vector((0, -0.034 * k, 0.012)), clay.Clay(0.002)
        one.sweep([(*p, claw[1], claw[1]), (p.x, p.y - claw[2] * 0.6, p.z - 0.003, claw[1] * 0.8, claw[1] * 0.8), (p.x, p.y - claw[2], p.z - 0.008, claw[1] * 0.4, claw[1] * 0.4)], least=0.002, per=2)
        both("LegL", one.part(claw[0], 0.00002, ao=0.2, tone=lambda p, t: 0.15 * t))


def clay_crown(species):
    """For a head without hair: three soft locks between the ears."""
    c = clay.Clay(0.004)
    for a, b, out, w in ((-14, (-30, 44), 0.060, 0.036), (16, (34, 46), 0.055, 0.034), (0, (6, 36), 0.075, 0.042)):
        c.sweep([(*on_head(species, a, 74, -0.020), w, 0.024), (*on_head(species, (a + b[0]) / 2, 62, 0.040), w, 0.026), (*on_head(species, *b, out), 0.009, 0.008)], HEAD, 0.010)
    add("Head", c.part("fur", 0.00016, ao=0.6, tone=lambda p, t: -0.06 + 0.16 * t))


class Hairdo:
    """Hair as one piece of clay: a full head of it down to the hairline, big locks combed over it from a whorl or a parting,
    each fullest before its middle and drawn out to a tip."""

    def __init__(self, species, line=None, lift=0.0, top=0.0):
        """line: the hairline, (az, el) from the front (0) to the back (180); lift: how thick the hair is, and how much
        thicker on top. Without a line only the locks."""
        self.species, self.clay = species, clay.Clay(0.0045)
        if not line:
            return
        az, el = zip(*line)

        def far(p):
            q = p - np.array(HEAD)
            up = np.degrees(np.arcsin(np.clip(q[:, 2] / np.maximum(np.linalg.norm(q, axis=1), 1e-9), -1, 1)))
            inside = up - np.interp(np.degrees(np.abs(np.arctan2(q[:, 0], -q[:, 1]))), az, el)
            off = skull_far(species, p)
            full = (lift + top * np.clip(up / 90, 0, 1) ** 2 + 0.012) * np.sqrt(clay.ramp(-3, 34, inside)) - 0.012
            return np.maximum(off - full, np.maximum(-0.030 - off, (-6 - inside) * 0.005))
        size = Vector((0.40, 0.36, 0.33)) + Vector((lift + top,) * 3)
        self.clay.add(far, HEAD - size, HEAD + size)

    def lock(self, w, *points, thick=0.52, melt=0.007, root=0.5, full=0.42, centre=HEAD, tip=0.0065):
        """w: half its width. points: (az, el, lift) over the head, then, for hair that hangs free, places."""
        on, free = [q for q in points if len(q) == 3 and not isinstance(q, Vector)], [q for q in points if isinstance(q, Vector)]
        ways = [(*(on_head(self.species, a, e, 1) - on_head(self.species, a, e)), out) for a, e, out in on]
        path = []
        for x, y, z, out in spline(ways, 5) if ways else ():
            d = Vector((x, y, z)).normalized()
            path.append(HEAD + skull(self.species)(d) + d * out)
        path = [Vector(q) for q in spline([tuple(q) for q in path[::3 if free else 1] + free], 6)]
        long = [0.0]
        for a, b in zip(path, path[1:]):
            long.append(long[-1] + (b - a).length)
        n = max(6, min(16, round(long[-1] / 0.028)))
        rows = []
        for k in range(n + 1):
            t = k / n
            i = max(1, next((i for i, l in enumerate(long) if l >= t * long[-1] - 1e-9), len(path) - 1))
            at = path[i - 1].lerp(path[i], (t * long[-1] - long[i - 1]) / max(long[i] - long[i - 1], 1e-9))
            u = min(t / full, 1)
            r = w * (root + (1 - root) * u * u * (3 - 2 * u)) if t < full else w * (1 - ((t - full) / (1 - full)) ** 1.9)
            rows.append((*at, max(r, tip), max(r * thick, tip * 0.9)))
        self.clay.sweep(rows, centre, melt, least=tip * 0.9, per=1)

    def plait(self, w, *path, seen=(0, 1, 0), turns=None):
        """A plump braid: lobes from either side, each tucked under the next. Returns where it ends."""
        line = [Vector(q) for q in spline([tuple(q) for q in path], 8)]
        seen = Vector(seen)
        whole = sum((b - a).length for a, b in zip(line, line[1:]))
        n = turns or round(whole / (w * 0.52))
        for k in range(n):
            t = (k + 0.5) / n
            x = t * (len(line) - 1)
            at, ahead = line[int(x)].lerp(line[min(int(x) + 1, len(line) - 1)], x % 1), (line[min(int(x) + 1, len(line) - 1)] - line[max(int(x) - 1, 0)]).normalized()
            out = (seen - ahead * seen.dot(ahead)).normalized() if seen.length else (at - HEAD - ahead * (at - HEAD).dot(ahead)).normalized()
            side, r = ahead.cross(out) * (1 if k % 2 else -1), w * (1 - 0.28 * t)
            self.clay.sweep([(*(at + side * r * 0.50 - ahead * r * 0.80), r * 0.34, r * 0.40), (*(at + side * r * 0.56), r * 0.52, r * 0.62),
                             (*(at - side * r * 0.10 + ahead * r * 0.80), r * 0.26, r * 0.40)], at - out, 0.003, per=3)
        return line[-1], (line[-1] - line[-3]).normalized()

    def tassel(self, at, ahead, w, long, seen=(0, 1, 0)):
        """The end of a braid or a bunch, past its band."""
        seen = Vector(seen)
        side = ahead.cross(seen).normalized()
        for x, l in ((0, 1.0), (-0.5, 0.84), (0.5, 0.88)):
            self.lock(w * (1 if x == 0 else 0.72), at - ahead * 0.010, at + ahead * long * 0.45 * l + side * x * w * 1.1, at + ahead * long * l + side * x * w * 0.7 + seen * 0.012, thick=0.75, centre=at - seen, root=0.45, full=0.45, melt=0.004)

    def falling(self, w, az, long, flick, start=52, out=0.050, **kw):
        """A lock from the crown over the widest part of the head and freely down from there."""
        p, away = on_head(self.species, az, -6, out), Vector((sin(rad(az)), -cos(rad(az)), 0))
        self.lock(w, (180 + (az - 180) * 0.7, start, 0.034), (az, 20, out), p, *(p + Vector((0, 0, -long * t)) + away * (flick * t * t * t - 0.035 * t * (1 - t)) for t in (0.4, 0.75, 1.0)), full=0.6, **kw)

    def done(self, cover=None, fine=1.0):
        """Adds it, for `cover` to hide. Without that it is the hair on the head, which hats cover: under those it is cut to
        their shape, once they are made."""
        if cover is None:
            HAIRDOS.append((GROUP, self))
        with under(TOP if cover is None else cover):
            add("Head", self.piece(self.clay, 0.00030 / fine, 0.0009 / fine))

    def piece(self, c, spot, smooth):
        height = lambda p: np.degrees(np.arcsin(np.clip(clay.unit(p - np.array(HEAD))[:, 2], -1, 1)))
        return c.part("hair", spot, ao=0.75, smooth=smooth, tone=lambda p, t: -0.10 + 0.24 * t - 0.16 * np.exp(-c.furrow(p) / 0.006) + 0.09 * np.exp(-((height(p) - 50) / 11) ** 2))

    def under_hats(self, room):
        c = clay.Clay(0.005)
        lo, hi = np.min([l[1] - l[3] for l in self.clay.lumps], 0), np.max([l[2] + l[3] for l in self.clay.lumps], 0)
        c.add(lambda p: -clay.melted(-self.clay.far(p), -np.minimum(room(p), skull_far(self.species, p) - 0.012), 0.016), lo, hi)  # never down to the skin
        c.sweeps = self.clay.sweeps
        add("Head", self.piece(c, 0.00042, 0.0013))


HAIRDOS = []  # (group, Hairdo) of the model being made


def room_in_hats(hats):
    """How far points are outside of the room for hair in all of these accessories. Below the brim it widens again, so that the hair
    swells out from under it."""
    middle, az, el = np.array((0, 0, 1.23)), np.radians(np.arange(0, 360, 4)), np.radians(np.arange(-24, 91, 3))
    a, e = (g.ravel() for g in np.meshgrid(az, el, indexing="ij"))
    ways, room = np.stack([np.sin(a) * np.cos(e), -np.cos(a) * np.cos(e), np.sin(e)], -1), np.full(len(a), 0.9)
    for k in hats:
        for p in PARTS.get(("Head", ("accessory", 1 << k, 0)), ()):
            if len(p.verts) <= 200:  # a bow or a button
                continue
            tree = bvh(p)
            for i, d in enumerate(ways.tolist()):
                d, at, last = Vector(d), 0.0, None
                while (hit := tree.ray_cast(Vector(middle) + d * at, d)[3]) is not None:
                    last = at + hit
                    at = last + 1e-4
                if last:
                    room[i] = min(room[i], last - 0.013)
    apart = np.arccos(np.clip(ways @ ways.T, -1, 1))
    room = (room + 1.1 * apart).min(1).reshape(len(az), len(el))

    def far(p):
        q = p - middle
        r = np.maximum(np.linalg.norm(q, axis=1), 1e-9)
        x = np.degrees(np.arctan2(q[:, 0], -q[:, 1])) % 360 / 4
        y = np.clip((np.degrees(np.arcsin(np.clip(q[:, 2] / r, -1, 1))) + 24) / 3, 0, len(el) - 1.001)
        i, j = x.astype(int) % len(az), y.astype(int)
        u, v, i_ = x % 1, y % 1, (i + 1) % len(az)
        return (r - ((room[i, j] * (1 - u) + room[i_, j] * u) * (1 - v) + (room[i, j + 1] * (1 - u) + room[i_, j + 1] * u) * v)) / 1.15
    return far


# ------------------------------------------------------------------ the eight: face and fur, then hair, then clothes

def furry_tail(path, color, around, length, width, lift, rise):
    """A tail with fur in staggered rings, each lock pointing to the tip. color: by ring of the path."""
    add("Tail", tube(path, 16, lambda i, j: color(i)))
    skin, pts = bvh(tube(path, 32, "fur")), [Vector(p[:3]) for p in path]
    for i in range(2, len(pts) - 1):
        ahead = (pts[i + 1] - pts[i - 1]).normalized()
        side = ahead.orthogonal().normalized()
        up = ahead.cross(side)
        for k in range(around):
            a = 2 * pi * (k + 0.5 * (i % 2)) / around
            o = skin.find_nearest(pts[i] + (side * cos(a) + up * sin(a)) * path[i][3])[0]
            add("Tail", lock(skin, o, ahead, length * (1 + 0.2 * ((k * 3 + i) % 4) / 3), width, lift, color(i), rise))


def cat_tail():
    path = spline([(0, 0.13, 0.475, 0.040), (0.01, 0.24, 0.455, 0.047), (0.045, 0.340, 0.495, 0.050), (0.105, 0.375, 0.60, 0.053),
                   (0.165, 0.360, 0.71, 0.056), (0.215, 0.365, 0.82, 0.056), (0.275, 0.390, 0.90, 0.044), (0.315, 0.400, 0.93, 0.012)], 2)
    furry_tail(path, lambda i: "tip" if i >= 11 else "stripe" if i in (5, 6, 9) else "tail", 10, 0.066, 0.022, 0.007, 0.009)


# The places of the head hair can cover.
ON_TOP = lambda d: d.z > 0.72
ON_BACK = lambda d: 0.2 < d.z <= 0.72 and d.y > -0.35
ON_NECK = lambda d: not ON_TOP(d) and not ON_BACK(d) and (d.z > -0.2 or d.y > 0.1)
ALL_OVER = [ON_TOP, ON_BACK, ON_NECK]


def cat_coat(at, d):
    """Where a calico has her patches."""
    return "back" if d.x > 0.10 + 0.14 * sin(5 * d.z) and d.z > -0.55 and d.y > 0 else "back2" if d.x < -0.35 + 0.12 * sin(5 * d.z + 1) and d.z > -0.2 and d.y > 0 else "fur"


def eye_patch(face):
    add("Head", decal(face, (0.15, 0, 1.232), (-0.3, 1, 0), lambda a: (0.106 * cos(a) * (1 + 0.10 * cos(3 * a + 1)), 0.122 * sin(a) * (1 + 0.08 * cos(2 * a))),
                      (0.003, 0.004), "mark", n=36, rings=4))


def tabby(face):
    """An eye patch and two stripes on each cheek."""
    eye_patch(face)
    for el, l in ((-4, 1.0), (-19, 0.8)):
        both("Head", strand([(*on_head("cat", 66 + 24 * t * l, el + 7 * t, 0.004), w, 0.009) for t, w in ((0, 0.002), (0.35, 0.017), (0.8, 0.020), (1.5, 0.001))], HEAD, "mark", n=6, tones=(0.0, 0.0)))


def ginger(face):
    """Three stripes over the brow, for when no fringe hides them."""
    for x, z, h in ((0.0, 1.372, 0.040), (-0.052, 1.366, 0.032), (0.052, 1.366, 0.032)):
        add("Head", decal(face, (x, 0, z), (0, 1, -0.2), ellipse(0.011, h, -x * 3, 1.6), (0.002, 0.004), "mark", n=10, rings=1))


def tuxedo(face, w=0.165, up=0.195):
    """White from the brow down over the cheeks and the chin."""
    def blaze(a):
        x, y = cos(a), sin(a)
        return (w * x * (1 - 0.88 * max(0, y + 0.25) ** 0.55) if y > -0.25 else w * x, up * y if y > 0 else 0.100 * y)
    add("Head", decal(face, (0, 0, 1.115), (0, 1, 0), blaze, (0.002, 0.004), "white", n=44, rings=5))


def calico(face):
    """A ginger patch over one eye, a dark one over the other half of the brow."""
    eye_patch(face)
    add("Head", decal(face, (-0.165, 0, 1.325), (0.35, 1, -0.2), lambda a: (0.100 * cos(a) * (1 + 0.12 * cos(3 * a)), 0.075 * sin(a) * (1 + 0.10 * cos(2 * a + 1))), (0.002, 0.004), "mark2", n=30, rings=4))


def siamese(face):
    """A dark mask on the muzzle and up between the eyes, paler towards its edge."""
    mask = lambda w, up, down: lambda a: (w * cos(a) * (1 - 0.42 * max(0, sin(a))), (up if sin(a) > 0 else down) * sin(a))
    add("Head", decal(face, (0, 0, 1.140), (0, 1, 0), mask(0.185, 0.165, 0.092), (0.001, 0.003), "mark2", n=36, rings=5))
    add("Head", decal(face, (0, 0, 1.130), (0, 1, 0), mask(0.145, 0.120, 0.074), (0.002, 0.005), "mark", n=32, rings=4))


def cat_male_hair():
    crown_hair("cat", 52)
    hair("cat", *([(a, 54, 0.000, 0.034, 0.012), (a + b * 0.45, 46, 0.022, 0.054, 0.022), (a + b, e, 0.012, 0.002, 0.002)]
                  for a, b, e in ((-52, -8, 22), (-30, 6, 27), (-10, 12, 21), (10, 14, 29), (30, 12, 24), (50, 12, 20))), cover=FRINGE)
    hair("cat", *([(a, 53, 0.000, 0.042, 0.014), (a + b * 0.5, 24, 0.022, 0.060, 0.022), (a + b, e, 0.018, 0.002, 0.002)]
                  for a, b, e in ((102, -4, 4), (124, -4, -8), (145, -2, 0), (166, 2, -10), (187, 2, -2), (208, 4, -12), (229, 4, -2), (252, 6, 2))), cover=NAPE)


def cat_crest():
    """A mohawk, from the brow over the top to the nape."""
    for k in range(19):
        t = k / 18
        along, up = 44 + 142 * t, 0.085 + 0.075 * sin(pi * min(1, 0.22 + t * 0.80))
        side = (1.4, -1.4)[k % 2]
        base, ahead = over_head("cat", side, along, -0.014), over_head("cat", side, along + 1) - over_head("cat", side, along - 1)
        out, back = (base - HEAD).normalized(), ahead.normalized()
        with under(TOP):
            add("Head", strand([(*base, 0.048, 0.056), (*(base + out * up * 0.55 + back * 0.010), 0.046, 0.062), (*(base + out * up + back * 0.065), 0.001, 0.001)], base - back, "hair", n=6, per=3))


def cat_pompadour():
    """Combed up and back between the ears, curling at the nape."""
    add("Head", head_shell("cat", -20, 60, 0.020, "hair", wave=lambda a: 0.32 * max(0, sin(a)), ao=0.4)[0])
    hair("cat", *([(b, 40 + abs(b) * 0.2, -0.004, 0.040, 0.012), (b, 50 + abs(b) * 0.2, 0.042, 0.054, 0.026), (b, 78, 0.054, 0.064, 0.030), (b * 0.95, 125, 0.044, 0.068, 0.026), (b * 0.92, 160, 0.030, 0.002, 0.002)]
                  for b in (-42, -28, -14, 0, 14, 28, 42)), at=over_head, cover=TOP)
    hair("cat", *([(a, 34, 0.004, 0.020, 0.010), (a, 16, 0.032, 0.056, 0.022), (a * 1.01, e, 0.074, 0.002, 0.002)] for a, e in ((114, 0), (130, -10), (147, -2), (164, -13), (180, -4), (196, -13), (213, -2), (230, -10), (246, 0))), cover=NAPE)


def cat_mop():
    """Long and shaggy, nearly in the eyes."""
    crown_hair("cat", 46, 0.016)
    hair("cat", *([(a, 54, 0.000, 0.036, 0.012), (a + b * 0.45, 42, 0.034, 0.056, 0.026), (a + b, e, 0.030, 0.002, 0.002)]
                  for a, b, e in ((-46, -8, 14), (-28, 4, 20), (-10, 10, 15), (10, -8, 21), (28, 6, 16), (46, 8, 13))), cover=FRINGE)
    for s in (-1, 1):
        hair("cat", [(s * 62, 44, 0.000, 0.034, 0.012), (s * 68, 18, 0.036, 0.056, 0.026), (s * 72, -6, 0.040, 0.044, 0.022), (s * 66, -28, 0.034, 0.002, 0.002)],
             [(s * 84, 40, 0.000, 0.034, 0.012), (s * 88, 12, 0.036, 0.058, 0.026), (s * 92, -14, 0.044, 0.046, 0.022), (s * 86, -40, 0.046, 0.002, 0.002)])
    with under(NAPE):
        add("Head", head_shell("cat", -72, 66, 0.012, "hair", ao=0.5)[0])
    hair("cat", *([(a, 46, -0.004, 0.040, 0.012), (a + b * 0.4, 18, 0.034, 0.064, 0.026), (a + b * 0.8, -14, 0.040, 0.054, 0.024), (a + b, e, 0.066, 0.002, 0.002)]
                  for a, b, e in ((106, 6, -38), (127, -6, -46), (147, 6, -40), (168, -5, -49), (190, 5, -42), (212, -6, -47), (233, 6, -40), (254, -6, -42))), cover=NAPE)


def dungarees():
    """Sailor shirt, dungarees with a carrot in the bib, spotted neckerchief."""
    top(lambda i, j: "cloth" if i % 2 == 1 else "shirt")
    rolled_sleeves(lambda i, j: "cloth" if i in (5, 7) else "shirt", "shirt")
    with made_of("denim"):
        trousers("player", "player2")

        def bib(a):
            x, y = ellipse(0.128, 0.088, 0, 5)(a)
            return x * (1 - 0.9 * y), y
        on_front(0, 0.708, bib, (0.013, 0.0155), "player", n=44, ao=0.5, seam=0.008)
        on_front(0, 0.675, ellipse(0.100, 0.075, 0, 4), (0.013, 0.0155), "player", n=36, ao=0.5, back=True, seam=0.008)
        straps(0.090, 0.050, 0.044, "player")
        add("Body", *carrot((0.01, -0.217, 0.728), 1))
        on_front(0, 0.683, lambda a: (lambda x, y: (x, y if y > 0 else y * (1 + 0.25 * (1 - (x / 0.066) ** 2))))(*ellipse(0.066, 0.038, 0, 5)(a)), (0.020, 0.030), "player2", n=36, ao=0.4, tone=0.12, sink=0.0, seam=0.007)
        for s in (-1, 1):  # hip pockets, edged
            hips = bvh(*(q for q in PARTS["Body", GROUP] if len(q.verts) > 300 and min(v.z for v in q.verts) < 0.4))
            for back in (False, True):
                at, way = (s * 0.165, 0, 0.525), (-s * 0.75, -1 if back else 1, 0)
                shape = ellipse(0.045, 0.040, 0, 5)
                add("Body", decal(hips, at, way, shape, (0.003, 0.007), "player", n=32, rings=2, ao=0.3, tone=0.05))
                stitches_on("Body", hips, at, way, smaller(shape, 0.007), 0.0062, "player")
                if back:
                    add("Body", decal(hips, (at[0], 0, at[2] + 0.030), way, ellipse(0.050, 0.013, 0, 4), (0.008, 0.011), "player2", n=24, rings=1, ao=0.3))
        trouser_legs("player", "player2")
        leg = bvh(loft([oval((LEG, 0, z), r, r, 48) for z, r in ((0.42, 0.119), (0.32, 0.112), (0.22, 0.106))], "player"))
        patch = ellipse(0.046, 0.042, 0.2, 5)
        add("LegL", decal(leg, (0.125, 0, 0.285), (0, 1, 0), patch, (0.005, 0.009), "player2", n=28, rings=2, ao=0.3, tone=0.2))
        stitches_on("LegL", leg, (0.125, 0, 0.285), (0, 1, 0), smaller(patch, 0.006), 0.0086, "trim")
    for s in (-1, 1):
        button_on(SMOOTH, s * 0.088, 0.766, 0.018, "brass", lift=0.026)
    neckerchief()


def neckerchief():
    """Knotted at the back, its point on the chest."""
    neck_ring(0.036, "player2")

    def fall(a):
        x, y = cos(a), sin(a)
        return (0.125 * x, 0.01 * y) if y > 0 else (0.125 * x * (1 + 0.80 * y), 0.090 * y)
    on_front(0, 0.882, fall, (0.018, 0.030), "player2", n=40, rings=4, power=2, ao=0.4, sink=0.0)
    stitches_on("Body", SMOOTH, (0, 0, 0.880), (0, 1, 0), smaller(fall, 0.010), 0.0262, "player2", n=44)
    for x, z in ((-0.052, 0.856), (0, 0.848), (0.052, 0.856), (-0.022, 0.822), (0.022, 0.822)):
        on_front(x, z, ellipse(0.0085, 0.0085), (0.0296, 0.0306), "shirt", n=12, sink=0.002, rings=1)
    add("Body", ball((0, 0.152, 0.908), (0.036, 0.028, 0.032), 18, 11, "player2"))
    for s in (-1, 1):
        for x, y, z, k in ((0.075, 0.198, 0.81, 1.0), (0.046, 0.206, 0.795, 0.8)):  # two layers of each end
            add("Body", tube(spline([(s * 0.01, 0.16, 0.90, 0.012), (s * x * 0.6, 0.185, 0.865, 0.030 * k), (s * x, y, z, 0.024 * k), (s * x * 1.08, y, z - 0.024, 0.002)], 3), 10, "player2", flat=0.35, creases=dict(depth=0.004, seed=1, count=2, steep=10)))


def cat_female_hair():
    hair("cat", [(-8, 62, 0.004, 0.030, 0.012), (-22, 50, 0.026, 0.050, 0.022), (-44, 34, 0.026, 0.040, 0.020), (-62, 20, 0.014, 0.002, 0.002)],  # a parted fringe
         [(0, 62, 0.004, 0.030, 0.012), (12, 50, 0.028, 0.056, 0.024), (34, 36, 0.030, 0.046, 0.022), (56, 22, 0.014, 0.002, 0.002)],
         [(-6, 60, 0.004, 0.026, 0.012), (-10, 46, 0.026, 0.040, 0.020), (-22, 31, 0.012, 0.002, 0.002)],
         [(4, 60, 0.004, 0.022, 0.012), (4, 47, 0.024, 0.030, 0.018), (12, 32, 0.012, 0.002, 0.002)])
    nape = lambda a: 0.16 * max(0, sin(a))
    add("Head", head_shell("cat", -42, 92, 0.008, "hair", wave=nape, ao=0.5)[0])
    for s in (-1, 1):  # locks framing the cheeks, curling out
        hair("cat", [(s * 60, 36, 0.000, 0.022, 0.012), (s * 70, 16, 0.022, 0.046, 0.026), (s * 76, -10, 0.030, 0.052, 0.030), (s * 77, -28, 0.034, 0.042, 0.026), (s * 85, -40, 0.066, 0.002, 0.002)],
             [(s * 78, 28, 0.000, 0.022, 0.012), (s * 92, 4, 0.024, 0.056, 0.028), (s * 98, -20, 0.032, 0.050, 0.028), (s * 104, -36, 0.062, 0.002, 0.002)])
    hair("cat", *([(180 + a, -30, -0.024, 0.044, 0.012), (180 + a, -43, 0.018, 0.066, 0.026), (180 + a * 1.05, -53, 0.034, 0.048, 0.024), (180 + a * 1.15, e, 0.050, 0.002, 0.002)]
                  for a, e in ((-70, -52), (-46, -58), (-23, -54), (0, -59), (23, -54), (46, -58), (70, -52))))
    hair("cat", *([(a - b, 62, 0.000, 0.016, 0.008), (a, 34, 0.026, 0.066, 0.022), (a + b * 0.5, 4, 0.030, 0.070, 0.024), (a - b * 0.3, -26, 0.030, 0.052, 0.022), (a + b, e, 0.036, 0.002, 0.002)]
                  for a, b, e in ((112, 5, -44), (134, -6, -50), (157, 6, -44), (180, -5, -52), (203, 6, -45), (226, -6, -50), (248, 5, -43))), cover=NAPE)


def side_fringe(species):
    hair(species, [(18, 64, 0.004, 0.034, 0.012), (4, 50, 0.030, 0.056, 0.024), (-22, 37, 0.030, 0.046, 0.022), (-48, 24, 0.014, 0.002, 0.002)],
         [(24, 62, 0.004, 0.030, 0.012), (18, 46, 0.030, 0.044, 0.022), (2, 33, 0.020, 0.028, 0.016), (-10, 26, 0.012, 0.002, 0.002)],
         [(26, 62, 0.004, 0.030, 0.012), (38, 46, 0.028, 0.046, 0.022), (52, 28, 0.016, 0.002, 0.002)])


def combed_to(species, place, starts, end=0.026):
    """Hair drawn over the head to one place, (az, el), the shortest way from each start. end: how high it lies there."""
    def way(d):
        a, e = rad(d[0]), rad(d[1])
        return Vector((sin(a) * cos(e), -cos(a) * cos(e), sin(e)))
    for start in starts:
        rows = []
        for t, lift, w, h in ((0, 0.000, 0.034, 0.010), (0.25, 0.024, 0.052, 0.018), (0.6, min(0.032, end + 0.018), 0.056, 0.022), (1, end, 0.018, 0.014)):
            d = way(start).slerp(way(place), t)
            rows.append((*(HEAD + skull(species)(d) + d * lift), w, h))
        with under(NAPE):
            add("Head", strand(rows, HEAD, "hair", n=6, per=2))


def falling(species, *locks, cover=NAPE, start=44, wave=0.0, w=0.064):
    """Long locks down over the back of the head and off it: (az, how far below its widest part, how far out the tip)."""
    for az, drop, curl in locks:
        p, out = on_head(species, az, -8, 0.036), Vector((sin(rad(az)), -cos(rad(az)), 0))
        rows = [(*on_head(species, az, start, -0.004), w * 0.6, 0.012), (*on_head(species, az, 18, 0.030), w, 0.026), (*p, w * 1.05, 0.030)]
        for t, k in ((0.30, 1.0), (0.58, 0.85), (0.82, 0.6), (1.0, 0.02)):
            rows.append((*(p + Vector((0, 0, -drop * t)) + out * (curl * t * t - 0.030 * t * (1 - t)) + out.cross(Vector((0, 0, 1))) * wave * sin(2 * pi * t + az)), w * k, 0.030 * k))
        with under(cover):
            add("Head", strand(rows, HEAD, "hair", n=6, per=2))


def curls(species, where, count, r, lift, color="hair", covered=lambda d: (TOP if d.z > 0.70 else FRINGE if d.y < -0.3 else NAPE) | (BAND if abs(math.degrees(math.acos(d.z * cos(rad(6)) - d.y * sin(rad(6)))) - 40) < 9 else 0)):
    """Round curls, or wool, all over a part of the head."""
    rnd, wool = random.Random(3), {}
    for i in range(count):
        z = 1 - 2 * (i + 0.5) / count
        a = i * 2.399963
        d = Vector((math.sqrt(1 - z * z) * cos(a), math.sqrt(1 - z * z) * sin(a), z))
        if where(d):
            q = r * rnd.uniform(0.88, 1.15)
            if IN_CLAY:
                wool.setdefault(covered(d), clay.Clay(0.0045)).ball(HEAD + skull(species)(d) + d * lift, (q * 1.08, q * 1.08, q), r * 0.35)
                continue
            with under(covered(d)):
                add("Head", ball(HEAD + skull(species)(d) + d * lift, (q, q, q * 0.92), 16, 10, color, ao=0.8, tone=rnd.uniform(-0.05, 0.05)))
    for cover, c in wool.items():
        with under(cover):
            add("Head", c.part(color, 0.00018, ao=0.9, smooth=0.0010))


def puff(at, r, color="hair"):
    """A cloud of curls."""
    add("Head", ball(at, (r * 0.8,) * 3, 11, 7, color, ao=0.5))
    for i in range(11):
        z = 1 - 2 * (i + 0.5) / 11
        d = Vector((math.sqrt(1 - z * z) * cos(i * 2.399963), math.sqrt(1 - z * z) * sin(i * 2.399963), z))
        add("Head", ball(at + d * r * 0.72, (r * 0.45,) * 3, 12, 8, color, ao=0.8, tone=0.04 * (i % 3 - 1)))


def cat_ponytail():
    add("Head", head_shell("cat", -38, 86, 0.012, "hair", wave=lambda a: 0.10 * max(0, sin(a)), ao=0.5)[0])
    side_fringe("cat")
    for s in (-1, 1):
        combed_to("cat", (s * 176, 14), ((s * 68, 44), (s * 82, 24), (s * 98, 2), (s * 118, -20), (s * 146, -36), (s * 130, 58)))
    knot = on_head("cat", 180, 14, 0.052)
    with under(NAPE):
        add("Head", ball(knot, (0.050, 0.036, 0.050), 12, 8, "player2"))
        add("Head", *bow(facing(knot + Vector((0, 0.034, 0.022)), (0, 1, 0.3)), 1.25, "player2"))
        for x, l, w in ((0.0, 1.0, 0.066), (-0.050, 0.90, 0.056), (0.050, 0.94, 0.056), (-0.022, 0.72, 0.050), (0.026, 0.66, 0.048)):
            add("Head", strand([(*(knot + Vector((x * 0.3, 0.010, 0))), 0.022, 0.018), (*(knot + Vector((x * 0.9, 0.085, -0.020))), w, 0.038), (*(knot + Vector((x * 1.4, 0.108, -0.140 * l))), w * 1.05, 0.038), (*(knot + Vector((x * 1.2, 0.085, -0.260 * l))), w * 0.6, 0.024), (*(knot + Vector((x * 0.6, 0.110, -0.350 * l))), 0.001, 0.001)],
                               knot + Vector((0, -0.4, -0.1)), "hair", n=6, per=3))


def cat_plaits():
    add("Head", head_shell("cat", -40, 90, 0.008, "hair", wave=lambda a: 0.16 * max(0, sin(a)), ao=0.5)[0])
    for s in (-1, 1):
        hair("cat", [(s * 2, 66, 0.004, 0.030, 0.012), (s * 20, 52, 0.030, 0.054, 0.024), (s * 46, 38, 0.034, 0.054, 0.024), (s * 72, 14, 0.036, 0.048, 0.024), (s * 88, -20, 0.026, 0.024, 0.020)],
             [(s * 3, 62, 0.004, 0.022, 0.012), (s * 12, 46, 0.024, 0.032, 0.018), (s * 30, 30, 0.012, 0.002, 0.002)])
        combed_to("cat", (s * 96, -26), ((s * 100, 50), (s * 150, 62), (s * 172, 46), (s * 175, 26), (s * 176, 6), (s * 176, -16)))
        plait([(0.352, 0.010, 1.085), (0.394, -0.004, 1.050), (0.424, -0.022, 1.000), (0.434, -0.038, 0.945), (0.426, -0.048, 0.890)], s, (0.85, -0.55))


def cat_pixie():
    """Short, feathered, swept to one side."""
    add("Head", head_shell("cat", -32, 74, 0.014, "hair", wave=lambda a: 0.20 * max(0, sin(a)), ao=0.5)[0])
    side_fringe("cat")
    for start, tip, turn, lift, m, a0, a1, cover in ((74, 34, 12, 0.036, 8, 78, 282, TOP), (44, 2, -8, 0.034, 9, 84, 276, NAPE), (12, -34, 8, 0.030, 8, 98, 262, NAPE)):
        for k in range(m):
            a = a0 + (a1 - a0) * k / (m - 1)
            low = tip - 7 * (k % 2)
            hair("cat", [(a, start, 0.002, 0.014, 0.008), (a + turn * 0.4, start * 0.6 + low * 0.4, lift, 0.064, 0.022), (a + turn, low, lift * 1.2, 0.002, 0.002)], cover=cover)


def pinafore():
    """Puff-sleeved blouse, pinafore dress with an apron, a ribbon on the tail."""
    top("shirt")
    round_collar("shirt")
    button_on(SMOOTH, 0, 0.842, 0.015, "player2", lift=0.028)
    puff_sleeves("shirt", "player2")
    on_front(0, 0.700, ellipse(0.118, 0.080, 0, 4), (0.013, 0.0155), "player", n=40, ao=0.5, seam=0.008)
    on_front(0, 0.700, ellipse(0.120, 0.075, 0, 4), (0.013, 0.0155), "player", n=36, ao=0.5, back=True, seam=0.008)
    straps(0.098, 0.080, 0.050, "player", lifts=(0.018, 0.018, 0.006, 0.002), collar=True)
    for s in (-1, 1):
        button_on(SMOOTH, s * 0.098, 0.752, 0.015, "shine", lift=0.021)
    waist("player2", 0.597, 0.655, 0.028)
    bloomers("shirt")
    round_ = skirt(lambda i, j: "player2" if i == 5 else "player", folds=0.024)
    apron = lambda a: (lambda x, y: (x * (1 - 0.9 * y), y))(*ellipse(0.158, 0.138, 0, 3.6)(a))
    add("Skirt", decal(round_, (0, 0, 0.482), (0, 1, 0), scalloped(apron, 22, 0.017), (0.009, 0.012), "shirt", n=110, rings=1, ao=0.4, tone=-0.04))  # a frill, then the apron on it
    add("Skirt", decal(round_, (0, 0, 0.484), (0, 1, 0), apron, (0.013, 0.017), "shirt", n=44, rings=7, ao=0.4))
    stitches_on("Skirt", round_, (0, 0, 0.484), (0, 1, 0), smaller(apron, 0.010), 0.0166, "player2", n=48)
    add("Skirt", decal(round_, (0.060, 0, 0.480), (0, 1, 0), ellipse(0.050, 0.040, 0, 4), (0.020, 0.027), "player", n=32, rings=2, ao=0.3))
    stitches_on("Skirt", round_, (0.060, 0, 0.480), (0, 1, 0), smaller(ellipse(0.050, 0.040, 0, 4), 0.008), 0.0258, "player")
    add("Skirt", decal(round_, (0.060, 0, 0.514), (0, 1, 0), ellipse(0.053, 0.010, 0, 4), (0.027, 0.031), "player2", n=24, rings=1, ao=0.3))
    p = round_.ray_cast(Vector((0.060, -1, 0.524)), Vector((0, 1, 0)))[0]
    add("Skirt", *carrot(p + Vector((0, -0.018, 0)), 0.85, 0.2))
    add("Body", *bow(facing((0, 0.232, 0.635), (0, 1, 0)), 1.35, "player2", tails=0.15))
    add("Tail", cuff([Vector((0.165, 0.362, 0.715)) + Vector((0.066 * cos(a), 0.066 * sin(a), -0.024 * cos(a))) for a in (2 * pi * k / 18 for k in range(18))], 0.014, "player2", n=8))
    add("Tail", *bow(facing((0.150, 0.300, 0.705), (-0.15, -1, 0.1)), 0.7, "player2"))


def oilskin():
    """A flared raincoat with a hood and toggles, wellingtons."""
    with made_of("oilskin"):
        raincoat()
    trousers("cloth", "cloth")
    both("LegL", loft(creased([oval((LEG, 0, z), r, r, 24) for z, r in spline([(0.50, 0.095), (0.42, 0.108), (0.30, 0.092), (0.20, 0.080)], 4)], 0.005, seed=2, steep=30), "cloth"))
    with made_of("oilskin"):
        boots("player2", "trim", 0.225)


def buckle(x, z, w, h, lift):
    """A square frame of brass with its pin, on the front of a belt."""
    line = []
    for k in range(24):
        u, v = ellipse(w - 0.005, h - 0.005, 0, 6)(2 * pi * k / 24)
        line.append(SMOOTH.ray_cast(Vector((x + u, -0.8, z + v)), Vector((0, 1, 0)))[0] - Vector((0, lift, 0)))
    add("Body", cuff(line, 0.0062, "brass", n=8, ao=0.2))
    p, q = min(line, key=lambda v: v.x), max(line, key=lambda v: v.x)
    add("Body", tube([(p.x, p.y - 0.004, z, 0.0042), (x, min(p.y, q.y) - 0.012, z, 0.0042), (q.x + 0.004, q.y - 0.005, z, 0.0034)], 8, "brass", ao=0.2))


def raincoat():
    body = [oval((0, cy, z), rx + o, ry + o, 44, 2.2) for z, rx, ry, cy in spline(TORSO, 4) if 0.60 <= z <= 0.925 for o in (0.020 + 0.012 * max(0, min(1, (0.70 - z) / 0.08)),)]
    cloth = bvh(add("Body", loft(creased(body, 0.005, seed=11, count=3, steep=14, where=lambda t: 1 - t), "player")))
    flare = skirt(lambda i, j: "player2" if i in (5, 6) else "player", hem=0.300, flare=0.322, folds=0.010)
    add("Body", ribbon(cloth, [((0, -0.8, 0.640 + 0.24 * k / 10), (0, 1, 0), (1, 0, 0), 0.007) for k in range(11)], 0.054, "player2", ao=0.3))
    for x in (-0.021, 0.021):
        row = ribbon(cloth, [((x, -0.8, 0.645 + 0.23 * k / 14), (0, 1, 0), (1, 0, 0), 0.0084) for k in range(15)], 0.005, "player2", ao=0, tone=0.12)
        row.kind = "all stitch"
        add("Body", row)
    for z in (0.850, 0.785, 0.720):
        p = cloth.ray_cast(Vector((0, -1, z)), Vector((0, 1, 0)))[0]
        add("Body", tube(spline([(-0.036, p.y - 0.013, z, 0.004), (-0.022, p.y - 0.016, z, 0.0105), (0, p.y - 0.016, z, 0.0125), (0.022, p.y - 0.016, z, 0.0105), (0.036, p.y - 0.013, z, 0.004)], 2), 12, "straw", ao=0.2))
        for x in (-1, 1):  # its loops of cord
            q = cloth.ray_cast(Vector((x * 0.060, -1, z)), Vector((0, 1, 0)))[0]
            for dz in (-0.006, 0.006):
                add("Body", tube(spline([(x * 0.004, p.y - 0.026, z + dz * 0.6, 0.0035), (x * 0.030, p.y - 0.012, z + dz, 0.0035), (q.x, q.y - 0.002, z + dz * 0.5, 0.0035)], 3), 6, "leather", ao=0.2))
            add("Body", decal(cloth, (x * 0.060, 0, z), (0, 1, 0), ellipse(0.013, 0.013), (0.002, 0.005), "leather", n=14, rings=1))
    waist("player2", 0.598, 0.648, 0.036)
    buckle(0, 0.623, 0.036, 0.029, 0.050)
    for s in (-1, 1):
        add("Skirt", decal(flare, (s * 0.150, 0, 0.480), (-s * 0.30, 1, 0), ellipse(0.062, 0.056, 0, 5), (0.006, 0.013), "player", n=32, rings=3, ao=0.4, tone=0.06))
        stitches_on("Skirt", flare, (s * 0.150, 0, 0.480), (-s * 0.30, 1, 0), smaller(ellipse(0.062, 0.056, 0, 5), 0.008), 0.0118, "player")
        add("Skirt", decal(flare, (s * 0.150, 0, 0.532), (-s * 0.30, 1, 0), ellipse(0.070, 0.021, 0, 5), (0.013, 0.021), "player2", n=32, rings=2, ao=0.3))
        button_on(flare, s * 0.150, 0.530, 0.0105, "brass", lift=0.021, way=(-s * 0.30, 1, 0), pivot="Skirt")
    neck_ring(0.040, "player2")
    hood("player")
    long_sleeves("player", "player2")


def stockings(color, color2, top_=0.300):
    """Knitted, in stripes, turned down at the top."""
    with made_of("knit"):
        both("LegL", loft([oval((LEG, 0, top_ - 0.025 * k), 0.068, 0.068, 22) for k in range(7)], lambda i, j: color2 if i % 2 else color))
        both("LegL", loft([oval((LEG, 0, top_ + z), r, r, 26) for z, r in ((0.010, 0.062), (0.012, 0.071), (0.006, 0.0745), (-0.016, 0.0745), (-0.022, 0.071), (-0.022, 0.060))], color2))


def fisher_jumper():
    """A thick patterned jumper with a roll neck, shorts, long socks, boots."""
    star = ("11111111", "00000000", "00010000", "10111010", "01101100", "10111010", "00010000", "00000000", "11111111")

    def nordic(i, j):
        k = i - 14
        return ("player2" if star[k][j % 8] == "1" and k in (0, 8) else "shirt" if star[k][j % 8] == "1" else "player2" if k in (1, 7) else "player2") if 0 <= k < 9 else "shirt" if i in (12, 24) and j % 2 else "player"
    with made_of("knit"):
        add("Body", loft(creased([oval((0, cy, z), rx + 0.013, ry + 0.013, 64, 2.2) for z, rx, ry, cy in spline(TORSO, 6) if z > 0.585], 0.006, seed=8, count=3, steep=16, where=lambda t: 1 - t), lambda i, j: nordic(i + 3, j)))
        ribs = [(0.580, -0.004), (0.582, 0.018), (0.592, 0.024), (0.632, 0.025), (0.646, 0.019), (0.652, 0.004)]
        add("Body", loft([ribbed(z, o) for z, o in ribs], "player2"))
        for r_, z in ((0.040, 0.0), (0.034, 0.020), (0.028, 0.036)):
            neck_ring(r_, "player2", drop=0.024 - z * 0.3)
        for x in (-0.078, 0.0, 0.078):  # cables down the front
            for turn in (0, 1):
                path = []
                for k in range(25):
                    z = 0.648 + 0.085 * k / 24
                    p = SMOOTH.ray_cast(Vector((x + 0.011 * cos(pi * turn + 2 * pi * k / 8), -0.8, z)), Vector((0, 1, 0)))[0]
                    path.append((p.x, p.y - 0.016 - 0.0045 * sin(pi * turn + 2 * pi * k / 8), z, 0.0085))
                add("Body", tube(path, 8, "player", ao=0.6, tone=0.06))
        long_sleeves(lambda i, j: "shirt" if i == 5 else "player", "player2", 0.009)
    trousers("cloth", "cloth")
    shorts("cloth", "cloth", 0.2)
    stockings("shirt", "player2")
    boots("leather", "shirt", 0.17)


def ribbed(z, off, n=72, rx=0.247, ry=0.222, y=-0.014):
    """A ring of a knitted band: ribs all around."""
    out = []
    for j, p in enumerate(oval((0, y, z), rx + off, ry + off, n, 2.2)):
        away = Vector((p.x, p.y - y, 0)).normalized()
        out.append(p + away * 0.0032 * cos(pi * j))
    return out


def berry_picker():
    """Striped tee, dungaree shorts with a daisy in the bib, long socks, boots."""
    top(lambda i, j: "player2" if i % 2 else "shirt")
    rolled_sleeves(lambda i, j: "player2" if i in (5, 7) else "shirt", "shirt")
    round_collar("shirt")
    with made_of("denim"):
        trousers("player", "player2")
        on_front(0, 0.708, ellipse(0.116, 0.090, 0, 5), (0.013, 0.0155), "player", n=40, ao=0.5, seam=0.008)
        on_front(0, 0.690, ellipse(0.120, 0.075, 0, 4), (0.013, 0.0155), "player", n=36, ao=0.5, back=True, seam=0.008)
        straps(0.098, 0.082, 0.042, "player", lifts=(0.020, 0.020, 0.014, 0.012), collar=True)
        shorts("player", "player2")
    for s in (-1, 1):
        button_on(SMOOTH, s * 0.098, 0.768, 0.018, "brass", lift=0.024)
    on_front(0, 0.690, lambda a: (0.052 * cos(a) * (1 + 0.25 * sin(a)), 0.044 * sin(a) + 0.010 * abs(cos(a))), (0.019, 0.028), "player2", n=40, ao=0.4, tone=0.12, sink=0.0, seam=0.007)
    add("Body", *daisy(Vector((0.012, -0.226, 0.742)), Vector((0.1, -1, 0.25)), 0.034, 0.3))
    stockings("shirt", "player2")
    boots("leather", "shirt", 0.17)


def rabbit_tail():
    c = Vector((0, 0.255, 0.505))
    puff = add("Tail", ball(c, (0.090, 0.085, 0.090), 20, 12, "tip"))
    skin = bvh(puff)
    for i in range(60):
        z = 1 - 2 * (i + 0.5) / 60
        a = i * 2.399963
        d = Vector((math.sqrt(1 - z * z) * cos(a), z, math.sqrt(1 - z * z) * sin(a)))  # whorls out from the middle
        if d.y > -0.55:
            flow = (Vector((d.x, -0.3, d.z)) - d * 0.2 + Vector((0, 0, -0.15))).normalized()
            add("Tail", lock(skin, c + d * 0.088, flow, 0.060, 0.030, 0.010, "tip", 0.010))


def rabbit_coat(at, d):
    return "back" if d.y > -0.15 and sin(at.x * 21 + 1) * sin(at.z * 23) > 0.38 else "fur"


def dutch(face):
    """A white wedge from between the ears down to the cheeks."""
    tuxedo(face, 0.158, 0.262)


def english_spot(face):
    """Rings around the eyes, spots on the cheeks and the brow."""
    for s in (-1, 1):
        add("Head", decal(face, (s * 0.130, 0, 1.226), (-s * 0.2, 1, 0), ellipse(0.080, 0.100, 0, 2.2), (0.002, 0.004), "mark2", n=26, rings=3))
        for az, el, w in ((60, -4, 0.020), (72, 10, 0.024), (66, -22, 0.017), (78, -12, 0.021)):
            at = on_head("rabbit", s * az, el, -0.05)
            add("Head", decal(face, at, HEAD - at, ellipse(w, w * 1.15), (0.002, 0.004), "mark2", n=14, rings=1))
    add("Head", decal(face, (0.022, 0, 1.372), (0, 1, -0.25), ellipse(0.026, 0.034, 0.3), (0.002, 0.004), "mark2", n=16, rings=2))


def rabbit_male_hair():
    crown_hair("rabbit", 48)
    hair("rabbit", *([(a, 54, 0.000, 0.034, 0.012), (a * 0.98, 46, 0.018, 0.046, 0.018), (a * 0.96, e, 0.012, 0.002, 0.002)] for a, e in ((-46, 28), (-28, 33), (-9, 31), (9, 34), (28, 31), (46, 28))), cover=FRINGE)
    hair("rabbit", [(180, 50, -0.006, 0.032, 0.012), (180, 24, 0.026, 0.056, 0.022), (180, -10, 0.018, 0.002, 0.002)],
         *([(s * a, 50, -0.006, 0.032, 0.012), (s * (a + b * 0.5), 24, 0.024, 0.056, 0.022), (s * (a + b), e, 0.018, 0.002, 0.002)]
           for s in (-1, 1) for a, b, e in ((56, 4, 6), (67, 6, -8), (82, 6, 0), (102, 4, -12), (122, 4, -2), (142, 2, -14), (162, 0, -2))), cover=NAPE)


def rabbit_curls():
    """A mop of round curls."""
    add("Head", head_shell("rabbit", -24, 60, 0.014, "hair", wave=lambda a: 0.10 * max(0, sin(a)), ao=0.6)[0])
    curls("rabbit", lambda d: d.z > 0.60 + 0.12 * d.y * (d.y < 0) or d.z > 0.0 and d.y > 0.12 or d.z > 0.30 and d.y > -0.25, 104, 0.070, 0.016)


def rabbit_sweep():
    """Long on top and swept over to one side, short behind."""
    crown_hair("rabbit", 50, 0.010)
    hair("rabbit", *([(a, 66, 0.004, 0.034, 0.012), (a - 16, 50, 0.034, 0.060, 0.024), (a - 40, 34, 0.036, 0.054, 0.024), (a - 62, e, 0.028, 0.002, 0.002)]
                     for a, e in ((58, 26), (36, 22), (14, 16), (-8, 8))), cover=FRINGE)
    hair("rabbit", *([(a, 50, -0.006, 0.036, 0.012), (a, 26, 0.022, 0.056, 0.020), (a + 4, e, 0.014, 0.002, 0.002)]
                     for a, e in ((82, 6), (104, -2), (126, 4), (148, -6), (170, 2), (192, -6), (214, 4), (236, -2), (258, 8), (282, 4))), cover=NAPE)


def wound(at, out, r):
    """A bun: a ball with locks wound around it."""
    add("Head", ball(at, (r * 0.94,) * 3, 18, 12, "hair", ao=0.5))
    for k in range(8):
        f = facing(at, out, k * 2 * pi / 8) @ Matrix.Scale(r, 4)
        add("Head", strand([(*(f @ Vector(q)), w * r, h * r) for *q, w, h in ((0.90, -0.36, -0.30, 0.22, 0.10), (0.97, 0.26, 0.20, 0.38, 0.17), (0.54, 0.54, 0.68, 0.30, 0.14), (0.02, 0.14, 0.93, 0.02, 0.02))], at, "hair", n=6, per=2))


def rabbit_topknot():
    """Everything combed up into a knot behind the ears."""
    add("Head", head_shell("rabbit", -26, 78, 0.018, "hair", wave=lambda a: 0.12 * max(0, sin(a)), ao=0.5)[0])
    hair("rabbit", *([(b, 41 + abs(b) * 0.25, 0.010, 0.040, 0.012), (b, 54, 0.032, 0.054, 0.022), (b * 0.8, 84, 0.038, 0.052, 0.024), (b * 0.2, 112, 0.040, 0.026, 0.020)] for b in (-50, -34, -17, 0, 17, 34, 50)), at=over_head, cover=TOP)
    for s in (-1, 1):
        combed_to("rabbit", (s * 178, 62), ((s * 74, 36), (s * 92, 18), (s * 110, 4), (s * 131, -7), (s * 154, -12), (s * 176, -13)), end=0.004)
    knot = on_head("rabbit", 180, 62, 0.074)
    up = (knot - HEAD).normalized()
    with under(TOP):
        add("Head", cuff([knot - up * 0.036 + facing((0, 0, 0), up).to_3x3() @ Vector((0.052 * cos(a), 0.052 * sin(a), 0)) for a in (2 * pi * k / 14 for k in range(14))], 0.016, "player2"))
        wound(knot + up * 0.022, up, 0.086)


def waistcoat():
    """Waistcoat over a shirt with a bow tie, corduroy trousers, a carrot in the pocket."""
    top("shirt")
    rolled_sleeves("shirt", "shirt")
    vest = [oval((0, cy, z), rx + o, ry + o, 40, 2.2) for z, rx, ry, cy in spline(TORSO, 3) if 0.59 <= z <= 0.875 for o in (0.014 + 0.012 * max(0, min(1, (0.68 - z) / 0.06)),)]
    hem = [oval((0, cy, z - 0.004), rx, ry, 40, 2.2) for z, rx, ry, cy in spline(TORSO, 3) if 0.59 <= z][:1]
    cloth = bvh(add("Body", loft(hem + vest, "player")))
    on_vest = lambda x, z, *shape, n=20, **kw: add("Body", decal(cloth, (x, 0, z), (0, 1, 0), *shape, n=n, rings=1, **kw))
    on_front(0, 0.812, lambda a: (0.074 * cos(a) * (1 + 0.75 * sin(a)) * (1 if sin(a) > 0 else 1 + 0.25 * sin(a)), 0.105 * sin(a) if sin(a) < 0 else 0.055 * sin(a)), (0.0175, 0.019), "shirt", n=32, rings=3, ao=0.4)
    for z in (0.695, 0.655, 0.615):
        on_vest(0, z, ellipse(0.0125, 0.0125), (0.003, 0.011), "brass", n=16)
    for s in (-1, 1):  # two pockets, one with a carrot, one with a watch
        on_vest(s * 0.118, 0.655, ellipse(0.048, 0.036, 0, 4), (0.004, 0.009), "player2", ao=0.3)
    p = cloth.ray_cast(Vector((-0.118, -1, 0.700)), Vector((0, 1, 0)))[0]
    add("Body", *carrot(p + Vector((0, -0.004, 0)), 0.95, -0.15))
    chain = []
    for t in range(9):
        x, z = 0.004 + 0.012 * t, 0.655 + 0.0035 * t - 0.030 * sin(pi * t / 8)
        p, nrm = cloth.ray_cast(Vector((x, -1, z)), Vector((0, 1, 0)))[:2]
        chain.append((*(p + nrm * 0.009), 0.0045))
    add("Body", tube(chain, 6, "brass", ao=0))
    pointed_collar("shirt", 0.004)
    add("Body", *[p for p in bow(facing((0, -0.166, 0.862), (0, -1, 0.1)), 0.85, "player2")])
    trousers("cloth", "leather")
    trouser_legs("cloth", "cloth")


def rabbit_female_hair():
    add("Head", head_shell("rabbit", -20, 72, 0.020, "hair", wave=lambda a: 0.80 * max(0, sin(a) + 0.15), ao=0.5)[0])
    hair("rabbit", [(14, 66, 0.012, 0.034, 0.014), (-2, 50, 0.036, 0.058, 0.024), (-24, 36, 0.034, 0.046, 0.022), (-46, 24, 0.018, 0.002, 0.002)],  # a full fringe
         [(20, 64, 0.012, 0.032, 0.014), (12, 48, 0.038, 0.050, 0.024), (-2, 34, 0.030, 0.034, 0.018), (-14, 24, 0.014, 0.002, 0.002)],
         [(24, 64, 0.012, 0.030, 0.014), (26, 48, 0.036, 0.048, 0.024), (20, 34, 0.028, 0.034, 0.018), (12, 25, 0.014, 0.002, 0.002)],
         [(28, 64, 0.012, 0.032, 0.014), (42, 48, 0.034, 0.050, 0.024), (48, 34, 0.028, 0.038, 0.020), (44, 22, 0.014, 0.002, 0.002)])
    for s in (-1, 1):  # the bob: thick locks that curl in under the cheeks
        hair("rabbit", [(s * 50, 52, 0.010, 0.034, 0.016), (s * 66, 24, 0.028, 0.060, 0.028), (s * 74, -8, 0.036, 0.066, 0.034), (s * 72, -36, 0.036, 0.052, 0.030), (s * 58, -52, 0.026, 0.002, 0.002)])
    hair("rabbit", *([(a - b, 55, 0.006, 0.036, 0.014), (a, 26, 0.026, 0.070, 0.026), (a + b * 0.6, -8, 0.034, 0.078, 0.030), (a - b * 0.3, -36, 0.036, 0.052, 0.026), (a + b, e, 0.050, 0.002, 0.002)]
                     for a, b, e in ((92, 5, -56), (112, -7, -48), (131, 8, -60), (152, -5, -50), (170, 9, -62), (191, -8, -52), (210, 6, -61), (230, -9, -49), (249, 6, -59), (268, -5, -52))))
    hair("rabbit", *([(a, 50, 0.022, 0.020, 0.012), (a + b * 0.3, 28, 0.050, 0.036, 0.018), (a + b * 0.8, 0, 0.056, 0.028, 0.016), (a + b, e, 0.056, 0.002, 0.002)]  # a shorter layer over them
                     for a, b, e in ((102, 12, -26), (141, -10, -18), (178, 12, -28), (216, 10, -20), (258, -12, -27))))


def rabbit_fringe():
    """Full and rounded, down to the brows."""
    hair("rabbit", *([(a * 0.7, 66, 0.006, 0.032, 0.012), (a, 50, 0.036, 0.050, 0.024), (a * 1.04, 35, 0.036, 0.042, 0.022), (a * 1.02, e, 0.018, 0.004, 0.004)]
                     for a, e in ((-50, 22), (-33, 26), (-16, 24), (0, 27), (16, 24), (33, 26), (50, 22))))


def rabbit_buns():
    """Two buns low behind the cheeks."""
    add("Head", head_shell("rabbit", -36, 88, 0.012, "hair", wave=lambda a: 0.16 * max(0, sin(a)), ao=0.5)[0])
    rabbit_fringe()
    for s in (-1, 1):
        combed_to("rabbit", (s * 112, -6), ((s * 62, 40), (s * 92, 52), (s * 128, 58), (s * 166, 52), (s * 174, 28), (s * 174, 4), (s * 170, -20), (s * 140, -36)))
        at = on_head("rabbit", s * 108, -6, 0.066)
        out = Vector((s, 0.25, -0.05)).normalized()
        wound(at, out, 0.088)
        add("Head", *bow(facing(at + Vector((s * -0.012, -0.076, 0.060)), (s * 0.35, -1, 0.4)), 0.72, "player2"))


def rabbit_waves():
    """Long loose waves down the back."""
    add("Head", head_shell("rabbit", -38, 92, 0.012, "hair", wave=lambda a: 0.18 * max(0, sin(a)), ao=0.5)[0])
    side_fringe("rabbit")
    falling("rabbit", (76, 0.27, 0.030), (-76, 0.27, 0.030), cover=0, wave=0.018, w=0.052)
    falling("rabbit", *((a, 0.31 + 0.03 * (k % 2), 0.045) for k, a in enumerate((98, 120, 141, 162, 180, 198, 219, 240, 262))), wave=0.022)


def rabbit_ringlets():
    """Tight ringlets bouncing at both sides."""
    add("Head", head_shell("rabbit", -36, 90, 0.012, "hair", wave=lambda a: 0.16 * max(0, sin(a)), ao=0.5)[0])
    rabbit_fringe()
    for s in (-1, 1):
        combed_to("rabbit", (s * 104, 6), ((s * 64, 46), (s * 100, 60), (s * 140, 62), (s * 170, 46), (s * 175, 22), (s * 174, -2), (s * 164, -26)))
        knot = on_head("rabbit", s * 102, 6, 0.052)
        for x, y, l, r_ in ((0.020, -0.022, 0.250, 0.026), (0.040, 0.034, 0.270, 0.027), (0.004, 0.082, 0.235, 0.025)):
            rows = []
            for i in range(27):
                t = i / 26
                a, wide = 2 * pi * t * 4.2, r_ * (0.45 + 0.75 * sin(pi * min(1, t * 0.9 + 0.12)))
                rows.append((knot.x + s * x * min(1, t * 5) + wide * cos(a), knot.y + y * min(1, t * 5) + wide * sin(a), knot.z - 0.004 - l * t, 0.021 * min(1, (1 - t) * 5 + 0.2)))
            add("Head", tube(rows, 11, "hair", ao=0.7, grad=0, tone=0.02))
        add("Head", ball(knot, (0.038, 0.044, 0.038), 12, 8, "player2"))
        add("Head", *bow(facing(knot + Vector((s * 0.020, -0.026, 0.020)), (s * 0.9, -1, 0.3)), 0.95, "player2"))


def thick_top(color, off):
    """A sweater or jacket over the torso."""
    part = add("Body", loft([oval((0, cy, z), rx + off, ry + off, 36, 2.2) for z, rx, ry, cy in spline(TORSO, 2) if 0.60 <= z <= 0.925], color))
    return bvh(part)


def hoodie():
    """A hooded sweater with a carrot on the chest and a pouch, corduroy trousers."""
    cloth = thick_top("player", 0.018)
    waist("player2", 0.596, 0.646, 0.024)
    neck_ring(0.040, "player")
    hood("player")
    long_sleeves("player", "player2")
    put = lambda x, z, shape, lift, color, **kw: add("Body", decal(cloth, (x, 0, z), (0, 1, 0), shape, lift, color, rings=1, **kw))
    put(0, 0.704, poly((0.115, -0.034), (0.115, 0.004), (0.070, 0.040), (-0.070, 0.040), (-0.115, 0.004), (-0.115, -0.034)), (0.008, 0.016), "player2", n=12, ao=0.4, tone=0.10)
    put(0, 0.775, lambda a: (0.026 * cos(a) * (1 + 0.55 * sin(a)), 0.040 * sin(a)), (0.003, 0.006), "carrot", n=20)
    for x, turn in ((-0.016, 0.45), (0, 0), (0.016, -0.45)):
        put(x, 0.824, ellipse(0.008, 0.020, turn), (0.003, 0.006), "leaf", n=10)
    for s in (-1, 1):
        path = []
        for z in (0.880, 0.850, 0.820, 0.795):
            hit = cloth.ray_cast(Vector((s * 0.052, -1, z)), Vector((0, 1, 0)))[0]
            path.append((s * 0.052, hit.y - 0.008, z, 0.0065))
        add("Body", tube(path, 6, "shirt", ao=0.2), ball(path[-1][:3], (0.011, 0.010, 0.014), 10, 7, "shirt", ao=0))
    trousers("cloth", "cloth")
    trouser_legs("cloth", "cloth", 0.25)


def bee(at, normal, k=1.0):
    f = facing(at, normal, -0.5) @ Matrix.Scale(k, 4)
    wing = lambda x, turn: flat_shape(leaf(0.024, 0.013), 0.006, f @ Matrix.Translation((x, 0.026, 0.012)) @ Matrix.Rotation(turn, 4, "Z"), "shine", n=12, ao=0, tone=-0.08)
    return [moved(ball((0, 0, 0.004), (0.022, 0.032, 0.022), 14, 9, "brass", rot=Matrix.Rotation(pi / 2, 3, "Z"), ao=0), f), wing(-0.006, 1.9), wing(0.008, 1.2)] + [
        moved(cuff([Vector((x, 0.0200 * cos(a), 0.004 + 0.0205 * sin(a))) for a in (2 * pi * j / 12 for j in range(12))], 0.0045, "dark", ao=0), f) for x in (-0.012, 0.004)] + [
        moved(ball((0.030, 0, 0.006), (0.010, 0.012, 0.012), 10, 7, "dark", ao=0), f)]


def beekeeper():
    """A roomy zipped suit with a stand-up collar, gauntlets, a belt and a bee that has come along."""
    cloth = thick_top("player", 0.022)
    trousers("player", "player")
    waist("leather", 0.606, 0.640, 0.024)
    on_front(0, 0.623, ellipse(0.028, 0.022, 0, 6), (0.030, 0.038), "brass", n=24)
    add("Body", ribbon(cloth, [((0, -0.8, 0.645 + 0.235 * k / 9), (0, 1, 0), (1, 0, 0), 0.005) for k in range(10)], 0.034, "player2", ao=0.3))
    add("Body", ball(cloth.ray_cast(Vector((0, -1, 0.862)), Vector((0, 1, 0)))[0] + Vector((0, -0.010, -0.010)), (0.009, 0.007, 0.018), 10, 7, "brass", ao=0))
    for r_, dz in ((0.044, 0.0), (0.036, 0.020)):  # the collar the veil is pinned to
        neck_ring(r_, "shirt", drop=0.024 - dz)
    long_sleeves("player", "leather")
    for s in (-1, 1):
        add("Body", decal(cloth, (s * 0.105, 0, 0.770), (-s * 0.2, 1, 0), ellipse(0.042, 0.036, 0, 5), (0.005, 0.011), "player2", n=20, rings=1, ao=0.4, tone=0.10))
    at, normal = cloth.ray_cast(Vector((0.105, -1, 0.822)), Vector((0, 1, 0)))[:2]
    add("Body", *bee(at + normal * 0.012, normal, 1.15))
    both("LegL", loft([oval((LEG, 0, z), r, r, 24) for z, r in ((0.50, 0.095), (0.42, 0.123), (0.32, 0.117), (0.24, 0.112), (0.205, 0.104), (0.19, 0.08))], "player"))
    boots("leather", "leather", 0.17)


def summer_dress():
    """Summer dress with a white collar and hem, a big sash, wellingtons."""
    top("player")
    round_collar("shirt")
    on_front(0, 0.842, ellipse(0.018, 0.018), (0.026, 0.036), "brass", n=16)
    puff_sleeves("player", "trim")
    waist("trim", 0.600, 0.662, 0.026)
    bloomers("shirt")
    round_ = skirt(lambda i, j: "trim" if i in (5, 6) else "player", flare=0.315, folds=0.024)
    for ring, (z, m) in enumerate(((0.520, 7), (0.430, 8), (0.340, 9))):
        for k in range(m):
            a = 2 * pi * (k + 0.5 * (ring % 2)) / m + 0.3
            d = Vector((cos(a), sin(a), 0))
            hit, nrm = round_.ray_cast(d * 1 + Vector((0, 0, z)), -d)[:2]
            add("Skirt", moved(ball((0, 0, 0), (0.015, 0.015, 0.005), 12, 4, "shine", ao=0, tone=-0.1), facing(hit, nrm)))
    add("Body", *bow(facing((0, 0.240, 0.640), (0, 1, 0)), 1.6, "trim", tails=0.17))
    boots("cloth", "shirt")


def apron_front(color, half=0.215, low=0.330, z0=0.625):
    """The part of an apron below the belt: it hangs in front of the legs without touching them."""
    over = skirt("player", hem=0.29, flare=0.285, folds=0.0, shown=False)
    z, h = (z0 + low) / 2, (z0 - low) / 2
    add("Skirt", decal(over, (0, 0, z), (0, 1, 0), lambda a: ((lambda x, y: (x * (1 - 0.5 * y), y))(*ellipse(half, h, 0, 4.5)(a))), (0.006, 0.009), color, n=40, rings=4, ao=0.4))
    return over


def garden_apron():
    """Striped tee, a long apron with a trowel in its pocket, wellingtons."""
    top(lambda i, j: "player2" if i % 2 else "shirt")
    rolled_sleeves(lambda i, j: "player2" if i in (5, 7) else "shirt", "shirt")
    neck_ring(0.022, "shirt")
    trousers("cloth", "cloth")
    trouser_legs("cloth", "cloth", 0.25)
    on_front(0, 0.728, lambda a: (lambda x, y: (x * (1 - 1.6 * y), y))(*ellipse(0.120, 0.100, 0, 4.5)(a)), (0.013, 0.016), "player", n=36, rings=2, ao=0.5)
    straps(0.082, 0.050, 0.030, "player2", lifts=(0.018, 0.018, 0.014, 0.012), stop=212, collar=True)
    on_front(0, 0.752, lambda a: (0.036 * cos(a) * (1 + 0.25 * sin(a)), 0.030 * sin(a) + 0.007 * abs(cos(a))), (0.018, 0.025), "player2", n=24, ao=0.3)
    over = apron_front("player")
    waist("player2", 0.606, 0.640, 0.026)
    add("Body", *bow(facing((0, 0.236, 0.624), (0, 1, 0)), 1.35, "player2", tails=0.16))
    for s in (-1, 1):
        add("Skirt", decal(over, (s * 0.098, 0, 0.500), (0, 1, 0), ellipse(0.072, 0.052, 0, 5), (0.018, 0.027), "player2", n=24, rings=1, ao=0.3, tone=0.10))
    at = over.ray_cast(Vector((0.098, -1, 0.555)), Vector((0, 1, 0)))[0]
    add("Skirt", *carrot(at + Vector((0, -0.024, 0)), 0.9, -0.15))
    at = over.ray_cast(Vector((-0.098, -1, 0.555)), Vector((0, 1, 0)))[0] + Vector((0, -0.022, 0))  # the trowel's handle
    add("Skirt", tube([(*(at + Vector((0, 0, -0.020))), 0.008), (*(at + Vector((0.004, -0.002, 0.018))), 0.008)], 6, "dark", ao=0), tube([(*(at + Vector((0.003, -0.002, 0.012))), 0.011), (*(at + Vector((0.007, -0.004, 0.040))), 0.014), (*(at + Vector((0.012, -0.006, 0.066))), 0.012)], 9, "straw2", ao=0))
    boots("player2", "trim", 0.225)


def cardigan():
    """A chunky open cardigan over a blouse, a pleated skirt, long socks."""
    cloth = thick_top("player", 0.022)
    waist("player2", 0.600, 0.646, 0.030)
    add("Body", decal(cloth, (0, 0, 0.765), (0, 1, 0), lambda a: ((lambda x, y: (x * (1 + 3.2 * y), y))(*ellipse(0.052, 0.128, 0, 4)(a))), (0.001, 0.003), "shirt", n=32, rings=5, ao=0.3))
    round_collar("shirt")
    on_front(0, 0.842, ellipse(0.018, 0.018), (0.028, 0.040), "player2", n=16)
    for s in (-1, 1):
        edge = [((s * (0.062 + 0.050 * ((z - 0.63) / 0.24)), -0.8, z), (0, 1, 0), (1, 0, 0), 0.010) for z in (0.63 + 0.24 * k / 9 for k in range(10))]
        add("Body", ribbon(cloth, edge, 0.030, "player2", ao=0.3))
        add("Body", decal(cloth, (s * 0.135, 0, 0.690), (-s * 0.35, 1, 0), ellipse(0.046, 0.034, 0, 5), (0.006, 0.013), "player2", n=20, rings=1, ao=0.4, tone=0.08))
        if s > 0:
            for z in (0.670, 0.730, 0.790):
                x = s * (0.062 + 0.050 * ((z - 0.63) / 0.24))
                add("Body", ball(cloth.ray_cast(Vector((x, -1, z)), Vector((0, 1, 0)))[0] + Vector((0, -0.013, 0)), (0.011, 0.007, 0.011), 10, 7, "brass", ao=0))
    long_sleeves("player", "player2")
    bloomers("shirt")
    skirt(lambda i, j: "trim" if i == 4 else "cloth" if j % 3 else "cloth2", hem=0.300, flare=0.305, folds=0.026)
    stockings("shirt", "shirt", 0.285)
    boots("leather", "shirt", 0.17)


def straw_chewer(face):
    add("Head", tube([(0.050, -0.395, 1.070, 0.0055), (0.120, -0.445, 1.075, 0.0055), (0.190, -0.480, 1.098, 0.005)], 10, "straw", ao=0))
    add("Head", tube([(0.185, -0.478, 1.096, 0.005), (0.215, -0.490, 1.112, 0.014), (0.250, -0.503, 1.130, 0.011), (0.272, -0.511, 1.142, 0.002)], 10, "straw2", ao=0))


def plain(face):
    """Its colours alone make this coat."""


def black_wolf(face):
    """A dark mask around the eyes, back to the ears."""
    for s in (-1, 1):
        add("Head", decal(face, (s * 0.150, 0, 1.235), (-s * 0.35, 1, 0), ellipse(0.108, 0.088, s * 0.35, 2.0), (0.002, 0.004), "mark2", n=28, rings=4))


def red_wolf(face):
    """A dark peak on the brow and a dark stroke behind each eye."""
    add("Head", decal(face, (0, 0, 1.330), (0, 1, -0.15), lambda a: (0.062 * cos(a) * (0.62 + 0.38 * sin(a)), 0.105 * sin(a)), (0.001, 0.003), "mark2", n=28, rings=4))
    both("Head", strand([(*on_head("wolf", az, el, 0.003), w, 0.008) for az, el, w in ((44, 8, 0.002), (54, 12, 0.015), (66, 17, 0.017), (80, 22, 0.002))], HEAD, "mark2", n=6, tones=(0, 0)))


def wolf_male_hair():
    """Tousled, a big fringe swept to one side."""
    h = Hairdo("wolf", ((0, 44), (50, 36), (78, 20), (100, -4), (130, -22), (180, -26)), 0.030, 0.034)
    for w, a, b, e, out in ((0.066, 104, 100, -14, 0.050), (0.074, 128, 122, -30, 0.062), (0.076, 154, 150, -36, 0.060), (0.078, 180, 184, -42, 0.062),
                            (0.076, 206, 212, -34, 0.060), (0.074, 232, 240, -30, 0.062), (0.066, 256, 262, -14, 0.050)):  # down the back
        h.lock(w, (180 + (a - 180) * 0.7, 52, 0.030), (a, 18, 0.046), (a, -8, 0.044), (b, e, out))
    for w, a, b, e, out in ((0.066, 92, 104, 12, 0.076), (0.070, 122, 134, 0, 0.082), (0.072, 156, 166, -8, 0.084), (0.072, 192, 200, -4, 0.084), (0.070, 228, 232, -2, 0.082), (0.066, 266, 262, 12, 0.076)):  # over them, out of the whorl
        h.lock(w, (a - 34, 80, 0.052), (a - 10, 54, 0.066), (a, 34, 0.068), (b, e, out))
    h.lock(0.052, (-40, 72, 0.045), (-66, 52, 0.055), (-76, 28, 0.046), (-70, 3, 0.042))  # the temples
    h.lock(0.052, (30, 74, 0.045), (62, 54, 0.055), (74, 30, 0.046), (72, 4, 0.042))
    h.lock(0.058, (-34, 74, 0.050), (-52, 54, 0.064), (-54, 34, 0.054), (-40, 16, 0.040))  # the fringe
    h.lock(0.056, (-34, 70, 0.050), (-26, 50, 0.066), (-14, 34, 0.058), (6, 19, 0.040))
    h.lock(0.070, (-38, 76, 0.052), (-8, 60, 0.078), (24, 42, 0.074), (52, 20, 0.048))
    h.done()


def wolf_mane():
    """Long, thick and wild, down past the neck."""
    h = Hairdo("wolf", ((0, 46), (45, 38), (75, 16), (100, -10), (180, -40)), 0.034, 0.036)
    for k, a in enumerate((100, 126, 153, 180, 207, 234, 260)):
        h.falling(0.080, a, (0.24, 0.30, 0.28, 0.32, 0.28, 0.30, 0.24)[k], (0.06, 0.04, 0.05, 0.04, 0.05, 0.04, 0.06)[k], out=0.044)
    for k, a in enumerate((110, 139, 167, 194, 222, 250)):  # a shorter layer over it
        h.falling(0.068, a, (0.13, 0.17, 0.14, 0.18, 0.14, 0.16)[k], 0.050, start=70, out=0.078)
    for s_ in (-1, 1):  # parted, thrown back at the sides
        h.lock(0.058, (s_ * 4, 74, 0.050), (s_ * 34, 60, 0.076), (s_ * 58, 42, 0.066), (s_ * 78, 18, 0.056), (s_ * 84, -8, 0.070))
        h.lock(0.048, (s_ * 2, 70, 0.048), (s_ * 22, 52, 0.072), (s_ * 42, 34, 0.060), (s_ * 56, 14, 0.044))
    h.lock(0.044, (6, 70, 0.048), (-4, 52, 0.068), (-14, 37, 0.058), (-8, 22, 0.038))
    h.lock(0.036, (8, 68, 0.048), (14, 50, 0.064), (16, 37, 0.052), (26, 26, 0.036))
    h.done()


def wolf_spikes():
    """Big spikes swept up and back."""
    h = Hairdo("wolf", ((0, 40), (50, 34), (78, 26), (100, 0), (130, -14), (180, -20)), 0.022, 0.020)
    for along, sides, up, lean, w in ((172, (-44, -15, 15, 44), 0.080, 0.150, 0.066), (150, (-58, -30, 0, 30, 58), 0.110, 0.150, 0.070), (124, (-50, -17, 17, 50), 0.150, 0.140, 0.074),
                                      (96, (-26, 0, 26), 0.185, 0.130, 0.076), (68, (-32, -11, 11, 32), 0.175, 0.090, 0.068), (50, (-46, -23, 0, 23, 46), 0.115, 0.075, 0.058)):
        for k, side in enumerate(sides):
            base, ahead = over_head("wolf", side, along, 0.0), (over_head("wolf", side * 1.1, along + 6) - over_head("wolf", side, along)).normalized()
            out, high = (base - HEAD).normalized(), up * (1.12 if k % 2 else 0.95)
            h.lock(w, base - ahead * 0.010 - out * 0.055, base + out * high * 0.30 + ahead * lean * 0.02, base + out * high * 0.72 + ahead * lean * 0.36, base + out * high + ahead * lean, thick=0.72, root=1.0, full=0.12, centre=base - ahead * 2, melt=0.014)
    h.done()


def back(side, along, out):
    """As over_head, for a lock of a Hairdo."""
    b, a = rad(side), rad(along)
    x, y, z = sin(b), -cos(b) * cos(a), cos(b) * sin(a)
    return math.degrees(math.atan2(x, -y)), math.degrees(math.asin(z)), out


def wolf_braid():
    """Combed back into one braid behind, a few strands left out."""
    h = Hairdo("wolf", ((0, 44), (45, 37), (75, 22), (100, -6), (140, -20), (180, -24)), 0.042, 0.014)
    for b in (-50, -33, -16, 0, 16, 33, 50):
        h.lock(0.056, back(b * 1.05, 46 + abs(b) * 0.2, 0.004), back(b * 1.08, 70, 0.035), back(b, 100, 0.038), back(b * 0.72, 140, 0.036), back(b * 0.12, 178, 0.042), root=0.5, tip=0.02, thick=0.44, melt=0.009)
    for s_ in (-1, 1):
        h.lock(0.054, (s_ * 74, 28, -0.004), (s_ * 98, 16, 0.026), (s_ * 130, 6, 0.030), (s_ * 172, 0, 0.042), root=0.4, tip=0.02, thick=0.44, melt=0.009)
        h.lock(0.050, (s_ * 98, 2, -0.004), (s_ * 126, -7, 0.024), (s_ * 172, -8, 0.040), root=0.4, tip=0.02, thick=0.44, melt=0.009)
        h.lock(0.034, (s_ * 12, 58, 0.040), (s_ * 34, 46, 0.066), (s_ * 54, 28, 0.052), (s_ * 62, 6, 0.040))
    h.lock(0.030, (-6, 56, 0.040), (-14, 44, 0.062), (-10, 28, 0.042))
    h.done()
    braided("wolf", 0.068, [(0, 0.335, 1.235), (0, 0.372, 1.165), (0, 0.372, 1.080), (0, 0.360, 1.000), (0, 0.356, 0.955)], (0, 1, 0), 0.095)


def braided(species, w, path, seen, long):
    """A braid with its band, bow and end."""
    h = Hairdo(species)
    end, ahead = h.plait(w, *path, seen=seen)
    h.tassel(end, ahead, w * 0.78, long, seen)
    h.done(0, 0.8)
    seen = Vector(seen).normalized()
    with made_of("all plain"):
        add("Head", ball(end + ahead * 0.006, (w * 0.62, w * 0.62, 0.014), 18, 8, "player2", rot=facing((0, 0, 0), ahead).to_3x3()))
        add("Head", *bow(facing(end + ahead * 0.004 + seen * w * 0.60, seen), 0.80, "player2"))


def checked_shirt():
    """Checked shirt with rolled sleeves, braces, jeans, work boots, a straw to chew on."""
    gingham = lambda i, j: ("player", "player3", "player2")[(i % 2) + (j % 4 > 1)]
    top(gingham, 40)
    rolled_sleeves(lambda i, j: gingham(max(0, i - 3), j), "player")
    pointed_collar("player")
    on_front(0, 0.76, ellipse(0.017, 0.130, 0, 6), (0.005, 0.007), "player", n=24, rings=4)
    for z in (0.825, 0.765, 0.705):
        on_front(0, z, ellipse(0.0115, 0.0115), (0.009, 0.017), "shirt", n=16)
    trousers("cloth", "leather")
    belt_buckle(0.620)
    straps(0.105, 0.060, 0.034, "leather", lifts=(0.012, 0.012, 0.012), start=-30, stop=210, tone=0.0)
    for s in (-1, 1):
        on_front(s * 0.106, 0.672, ellipse(0.017, 0.017), (0.014, 0.022), "brass", n=16)
    trouser_legs("cloth", "cloth2", 0.3)
    boots("leather", "leather", 0.13)


def wolf_female_hair():
    """Combed over to one side into a plait in front of the shoulder, the fringe with it."""
    h = Hairdo("wolf", ((0, 46), (45, 38), (75, 18), (100, -14), (140, -38), (180, -44)), 0.034, 0.028)
    for k, (a, b, e, w) in enumerate(((-88, -14, -30, 0.066), (-108, -30, -42, 0.074), (-134, -48, -50, 0.078), (-160, -64, -52, 0.080), (174, -62, -48, 0.080), (150, -46, -40, 0.078), (126, -28, -32, 0.072), (102, -10, -26, 0.062))):
        up = 0.012 * (k % 2)  # one over the next
        h.lock(w, (a - b * 0.5, 66, 0.040 + up), (a, 40, 0.052 + up), (a + b * 0.35, 8, 0.052 + up), (a + b * 0.75, -20, 0.046 + up), (a + b, e, 0.038 + up))
    h.lock(0.052, (-30, 74, 0.046), (-60, 56, 0.062), (-74, 32, 0.052), (-72, 4, 0.042))
    h.lock(0.054, (28, 72, 0.046), (60, 54, 0.060), (76, 28, 0.050), (80, 2, 0.044))
    h.lock(0.046, (-30, 74, 0.048), (-44, 54, 0.066), (-50, 36, 0.054), (-42, 20, 0.038))
    h.lock(0.054, (-32, 72, 0.048), (-22, 52, 0.070), (-10, 38, 0.060), (8, 25, 0.040))
    h.lock(0.066, (-34, 76, 0.050), (-4, 60, 0.078), (28, 44, 0.072), (56, 22, 0.046))
    h.done()
    braided("wolf", 0.056, [(0.262, 0.080, 1.115), (0.335, 0.020, 1.080), (0.360, -0.070, 1.035), (0.335, -0.165, 0.985), (0.295, -0.235, 0.930)], (0.6, -0.8, 0.25), 0.085)


def wolf_cut():
    """Layered and shaggy, full above, longer and flicked out at the neck."""
    h = Hairdo("wolf", ((0, 46), (45, 38), (75, 16), (100, -12), (180, -40)), 0.034, 0.044)
    for k, a in enumerate((102, 128, 154, 180, 206, 232, 258)):  # the neck
        h.falling(0.062, a, (0.10, 0.15, 0.17, 0.18, 0.17, 0.15, 0.10)[k], 0.13, start=30, out=0.034)
    for k, a in enumerate((96, 124, 152, 180, 208, 236, 264)):
        h.lock(0.074, (180 + (a - 180) * 0.7, 66, 0.056), (a, 38, 0.070), (a, 14, 0.066), (a + (4, 5, 4, 0, -4, -5, -4)[k], -14, 0.104))
    for k, a in enumerate((84, 110, 138, 166, 194, 222, 250, 276)):
        h.lock(0.068, (a + 10, 82, 0.066), (a, 60, 0.086), (a, 42, 0.084), (a, 20, 0.118))
    for s_ in (-1, 1):
        h.lock(0.048, (s_ * 26, 74, 0.060), (s_ * 58, 56, 0.076), (s_ * 72, 32, 0.060), (s_ * 74, 0, 0.058))
        h.lock(0.044, (s_ * 18, 74, 0.060), (s_ * 40, 54, 0.080), (s_ * 50, 36, 0.064), (s_ * 52, 14, 0.044))
    for a, b, e, w in ((-16, -28, 22, 0.044), (2, -6, 25, 0.046), (18, 18, 22, 0.044)):
        h.lock(w, (a, 74, 0.060), (a, 56, 0.084), (b, 40, 0.070), (b * 0.8, e, 0.044))
    h.done()


def wolf_ponytail():
    """A high ponytail with a long parted fringe."""
    h = Hairdo("wolf", ((0, 44), (45, 37), (75, 22), (100, -8), (140, -34), (180, -40)), 0.042, 0.010)
    for a, e in ((62, 38), (84, 24), (102, 2), (124, -18), (150, -30), (180, -34), (210, -30), (236, -18), (258, 2), (276, 24), (298, 38)):  # all up to the knot
        way = lambda t: on_head("wolf", a, e, 1).lerp(on_head("wolf", 180, 50, 1), t) - HEAD
        h.lock(0.058, (a, e, 0.000), *((math.degrees(math.atan2(d.x, -d.y)), math.degrees(math.asin(d.normalized().z)), out) for d, out in ((way(0.3), 0.032), (way(0.62), 0.038), (way(0.97), 0.036))), root=0.5, full=0.5, tip=0.018, thick=0.44, melt=0.009)
    for b in (-20, 0, 20):
        h.lock(0.054, back(b, 46, 0.004), back(b * 1.1, 70, 0.034), back(b * 0.8, 104, 0.037), back(b * 0.1, 128, 0.036), root=0.5, tip=0.018, thick=0.44, melt=0.009)
    for s_ in (-1, 1):
        h.lock(0.050, (s_ * 4, 64, 0.034), (s_ * 28, 52, 0.066), (s_ * 54, 34, 0.058), (s_ * 70, 8, 0.048), (s_ * 70, -20, 0.058))
        h.lock(0.040, (s_ * 3, 62, 0.034), (s_ * 18, 48, 0.062), (s_ * 32, 34, 0.052), (s_ * 38, 18, 0.036))
    h.lock(0.032, (2, 62, 0.034), (-4, 46, 0.058), (-10, 32, 0.044), (-4, 24, 0.034))
    h.done()
    knot, tail = on_head("wolf", 180, 50, 0.070), Hairdo("wolf")
    for x, l, w in ((0.0, 1.0, 0.076), (-0.060, 0.90, 0.060), (0.060, 0.94, 0.060), (-0.030, 0.72, 0.056), (0.034, 0.66, 0.054)):
        near = 0.020 if l < 0.8 else 0.0
        tail.lock(w, knot + Vector((x * 0.2, -0.010, 0.0)), knot + Vector((x * 0.7, 0.070 + near, 0.045)), knot + Vector((x * 1.3, 0.140 + near, -0.030)), knot + Vector((x * 1.5, 0.150 + near, -0.190 * l)), knot + Vector((x * 1.2, 0.120 + near, -0.330 * l)), knot + Vector((x * 0.4 - 0.030, 0.165 + near, -0.460 * l)),
                  thick=0.62, root=0.35, full=0.45, centre=knot + Vector((0, -0.3, -0.25)))
    tail.done(TOP)
    with under(TOP), made_of("all plain"):
        add("Head", ball(knot + Vector((0, 0.004, 0.004)), (0.040, 0.040, 0.020), 20, 10, "player2", rot=facing((0, 0, 0), (0, 0.8, 0.6)).to_3x3()))


def wolf_crown_braid():
    """A braid laid around the head like a crown, a few strands left out."""
    h = Hairdo("wolf", ((0, 44), (45, 37), (75, 20), (100, -10), (140, -36), (180, -42)), 0.046, 0.008)
    for a in range(0, 360, 40):  # out of the whorl, under the braid
        h.lock(0.060, (a + 40, 86, 0.034), (a + 18, 68, 0.038), (a, 44, 0.034), root=0.6, tip=0.02, thick=0.44, melt=0.009)
    for a, e in ((96, -4), (120, -22), (148, -34), (180, -38), (212, -34), (240, -22), (264, -4)):  # up into it from the neck
        h.lock(0.070, (180 + (a - 180) * 0.94, e, 0.000), (a, (e + 10) / 2, 0.036), (180 + (a - 180) * 0.94, 36, 0.034), root=0.5, full=0.5, tip=0.03, thick=0.44, melt=0.009)
    for s_ in (-1, 1):
        h.lock(0.044, (s_ * 8, 60, 0.030), (s_ * 28, 48, 0.060), (s_ * 50, 32, 0.054), (s_ * 66, 8, 0.046), (s_ * 66, -18, 0.054))
        h.lock(0.034, (s_ * 6, 58, 0.030), (s_ * 18, 46, 0.056), (s_ * 28, 33, 0.046), (s_ * 34, 20, 0.034))
    h.done()
    ring = [on_head("wolf", a, 53 - 14 * (1 - cos(rad(a))) / 2, 0.052) for a in range(-180, 181, 20)]
    braid = Hairdo("wolf")
    braid.plait(0.060, *ring, seen=(0, 0, 0))
    braid.done(TOP, 0.7)
    with under(TOP):
        for k in (2, 7, 11, 16):
            out = (ring[k] - HEAD).normalized()
            add("Head", *daisy(ring[k] + out * 0.034, out, 0.038, k))


def hooded_cape():
    """Hooded cape, knitted jumper, long skirt, a plait tied with a ribbon, leg warmers."""
    top(lambda i, j: "shirt")
    long_sleeves("shirt", "shirt")
    trousers("cloth2", "cloth2")
    round_ = skirt(lambda i, j: "player2" if i in (4,) else "cloth", hem=0.235, flare=0.30, folds=0.016)
    waist("leather", 0.612, 0.652, 0.026)
    belt_buckle(0.632)
    # The cape: closed under the chin, longer behind, short enough to clear the tail.
    n, rings = 48, []
    for t, rx, ry in (*spline([(0.0, 0.140, 0.130), (0.08, 0.235, 0.180), (0.25, 0.315, 0.232), (0.55, 0.350, 0.272), (1.0, 0.380, 0.310)], 4), (1.03, 0.378, 0.308), (1.0, 0.366, 0.296), (0.5, 0.335, 0.25), (0.12, 0.20, 0.15)):
        ring = []
        for j in range(n):
            a = 2 * pi * j / n
            low = 0.645 + 0.045 * max(0, -sin(a)) ** 2 - 0.035 * max(0, sin(a))
            f = 1 + 0.022 * t * cos(8 * a)
            ring.append(Vector((rx * f * cos(a), ry * f * sin(a), 0.925 + (low - 0.925) * t)))
        rings.append(ring)
    add("Body", loft(rings, lambda i, j: "player2" if i in (16, 17) else "player", ao=0.8))
    over = bvh(loft(rings[:17], "player"))
    add("Body", decal(over, (0, 0, 0.785), (0, 1, 0), ellipse(0.010, 0.082, 0, 6), (0.003, 0.005), "player2", n=20, rings=4, ao=0, tone=-0.2))
    for s in (-1, 1):  # two leaf-shaped clasps
        add("Body", decal(over, (s * 0.030, 0, 0.852), (0, 1, 0), leaf(-s * 0.036, 0.020), (0.004, 0.014), "brass", n=20, rings=1))
    add("Body", decal(over, (0, 0, 0.852), (0, 1, 0), ellipse(0.013, 0.013), (0.010, 0.020), "brass", n=16, rings=1))
    neck_ring(0.034, "player2")
    hood("player")
    both("LegL", loft([oval((LEG, 0, z), r, r, 22) for z, r in ((0.44, 0.062), (0.262, 0.062), (0.256, 0.080), (0.225, 0.075), (0.195, 0.082), (0.165, 0.076), (0.135, 0.083), (0.110, 0.079), (0.104, 0.06))], "shirt"))


def fluff(line, r, color="shirt", pivot="Body"):
    """A trim of soft fleece along a closed line: one cloud of round tufts."""
    line = [Vector(p) for p in line]
    long = sum((p - q).length for p, q in zip(line, line[1:] + line[:1]))
    count, c = max(8, round(long / (r * 1.25))), clay.Clay(0.0045)
    middle, rnd = sum(line, Vector()) / len(line), random.Random(5)
    for k in range(count):
        at = k * len(line) / count
        p = line[int(at)].lerp(line[(int(at) + 1) % len(line)], at % 1)
        out = (p - middle).normalized()
        q = r * rnd.uniform(0.92, 1.12)
        p = p + out * r * 0.10 * (1 if k % 2 else -1) + Vector((0, 0, r * 0.22 * (1 if k % 2 else -1)))
        c.ball(p, (q, q, q), r * 0.45)
    part = c.part(color, 0.00022, ao=0.9, smooth=0.0012)
    (both if pivot[-1] == "L" else add)(pivot, part)


def belt_buckle(z, color="brass", w=0.036, h=0.028):
    """A rounded frame on the belt, with its tongue. Goes by what the belt is, so after waist or trousers."""
    y = bvh(*(p for (pivot, group), ps in PARTS.items() if pivot == "Body" and group in (GROUP, ALWAYS) for p in ps)).ray_cast(Vector((0, -1, z)), Vector((0, 1, 0)))[0].y - 0.004
    c = clay.Clay(0.0022)
    for a, b in (((-w, -h), (w, -h)), ((w, -h), (w, h)), ((w, h), (-w, h)), ((-w, h), (-w, -h))):
        c.sweep([(a[0], y, z + a[1], 0.0062, 0.0062), (b[0], y, z + b[1], 0.0062, 0.0062)], melt=0.004, least=0.003, per=1)
    c.sweep([(-w, y - 0.004, z, 0.0048, 0.0048), (w, y - 0.006, z, 0.0042, 0.0042)], melt=0.002, least=0.003, per=1)
    add("Body", c.part(color, 0.00003, ao=0.2, smooth=0.0006))


def fleece_cuffs(t=0.735):
    """Rolls of fleece at the wrists."""
    axis = (ARM1 - ARM0).normalized()
    side = axis.orthogonal().normalized()
    up = axis.cross(side)
    if IN_CLAY:
        return fluff([ARM0.lerp(ARM1, t) + (side * cos(a) + up * sin(a)) * 0.066 for a in (2 * pi * k / 24 for k in range(24))], 0.030, pivot="ArmL")
    both("ArmL", cuff([ARM0.lerp(ARM1, t) + (side * cos(a) + up * sin(a)) * 0.068 for a in (2 * pi * k / 18 for k in range(18))], 0.027, "shirt", bumps=0.16))


def fleece_ring(z, rx, ry, r_, y=0.0, n=30, dip=0.0):
    if IN_CLAY:
        return fluff([(rx * cos(a), y + ry * sin(a), z - dip * max(0, -sin(a))) for a in (2 * pi * k / 48 for k in range(48))], r_)
    add("Body", cuff([Vector((rx * cos(a), y + ry * sin(a), z - dip * max(0, -sin(a)))) for a in (2 * pi * k / n for k in range(n))], r_, "shirt", n=8, bumps=0.13))


def sheepskin_jacket():
    """A short jacket with fleece at the collar, the cuffs and the hem, jeans, work boots."""
    cloth = thick_top("player", 0.028)
    add("Body", ribbon(cloth, [((0, -0.8, 0.640 + 0.235 * k / 9), (0, 1, 0), (1, 0, 0), 0.006) for k in range(10)], 0.044, "shirt", ao=0.3))
    for z in (0.700, 0.765, 0.830):
        p = cloth.ray_cast(Vector((0, -1, z)), Vector((0, 1, 0)))[0]
        add("Body", tube([(-0.036, p.y - 0.012, z, 0.005), (-0.022, p.y - 0.014, z, 0.011), (0.022, p.y - 0.014, z, 0.011), (0.036, p.y - 0.012, z, 0.005)], 8, "leather", ao=0))
    for s in (-1, 1):
        add("Body", decal(cloth, (s * 0.130, 0, 0.700), (-s * 0.3, 1, 0), ellipse(0.050, 0.040, 0, 5), (0.005, 0.012), "player2", n=20, rings=1, ao=0.4, tone=0.10))
    fleece_ring(0.622, 0.272, 0.246, 0.032, -0.014, 40)
    fleece_ring(0.916, 0.150, 0.140, 0.046, 0.004, 26, 0.030)
    long_sleeves("player", "player")
    fleece_cuffs()
    trousers("cloth", "cloth")
    trouser_legs("cloth", "cloth2", 0.3)
    boots("leather", "leather", 0.13)


def smiths_apron():
    """A work shirt under a heavy leather apron, a hammer at the belt."""
    top("player")
    rolled_sleeves("player", "player2")
    pointed_collar("player2")
    trousers("cloth", "cloth")
    trouser_legs("cloth", "cloth2", 0.3)
    on_front(0, 0.728, lambda a: (lambda x, y: (x * (1 - 2.0 * y), y))(*ellipse(0.128, 0.102, 0, 5)(a)), (0.014, 0.017), "leather", n=36, rings=2, ao=0.5)
    straps(0.075, 0.050, 0.028, "leather", lifts=(0.020, 0.020, 0.014, 0.012), stop=212, collar=True)
    for s in (-1, 1):
        on_front(s * 0.074, 0.808, ellipse(0.011, 0.011), (0.022, 0.030), "brass", n=14, sink=0.0)
    over = apron_front("leather", 0.220, 0.300)
    waist("player2", 0.602, 0.644, 0.026)
    belt_buckle(0.623)
    add("Skirt", decal(over, (-0.075, 0, 0.480), (0, 1, 0), ellipse(0.078, 0.056, 0, 5), (0.016, 0.025), "leather", n=24, rings=1, ao=0.3, tone=0.14))
    h = Vector((0.150, -0.262, 0.560))  # the hammer, head up in its loop
    add("Skirt", tube([(h.x, h.y - 0.008, h.z - 0.115, 0.012), (h.x, h.y - 0.004, h.z - 0.020, 0.010), (h.x, h.y, h.z + 0.030, 0.010)], 8, "straw2", ao=0.2),
        tube([(h.x - 0.046, h.y, h.z + 0.036, 0.021), (h.x - 0.018, h.y, h.z + 0.036, 0.016), (h.x + 0.018, h.y, h.z + 0.036, 0.016), (h.x + 0.046, h.y, h.z + 0.036, 0.021)], 10, "sole", ao=0.2, tone=0.3),
        ball((h.x, h.y - 0.004, h.z - 0.004), (0.022, 0.018, 0.012), 12, 7, "player2"))
    add("Body", *bow(facing((0, 0.236, 0.624), (0, 1, 0)), 1.25, "leather", tails=0.13))
    boots("leather", "leather", 0.13)


def folk_dress():
    """A blouse, a laced bodice, a wide skirt with woven bands."""
    top("shirt")
    round_collar("shirt")
    on_front(0, 0.842, ellipse(0.018, 0.018), (0.026, 0.036), "brass", n=16)
    puff_sleeves("shirt", "player2")
    rows = [(z, rx, ry, cy) for z, rx, ry, cy in spline(TORSO, 3) if 0.60 <= z <= 0.80]
    bodice = bvh(add("Body", loft([oval((0, cy, z), rx + 0.013, ry + 0.013, 36, 2.2) for z, rx, ry, cy in rows], lambda i, j: "player2" if i > len(rows) - 3 else "player")))
    add("Body", decal(bodice, (0, 0, 0.722), (0, 1, 0), ellipse(0.034, 0.066, 0, 5), (0.002, 0.003), "shirt", n=20, rings=2, ao=0.3))
    for k in range(4):
        z = 0.662 + 0.026 * k
        for s in (-1, 1):
            add("Body", ribbon(bodice, [((s * (0.040 - 0.020 * i), -0.8, z + 0.0075 * i), (0, 1, 0), (0.4 * s, 0, 1), 0.007) for i in range(5)], 0.008, "player2", ao=0))
    waist("player2", 0.608, 0.648, 0.024)
    bloomers("shirt")
    skirt(lambda i, j: "player2" if i in (3, 5) else "trim" if i == 4 and j % 6 < 3 else "player2" if i == 4 else "player", hem=0.255, flare=0.318, folds=0.012)
    add("Body", *bow(facing((0, 0.232, 0.630), (0, 1, 0)), 1.35, "player2", tails=0.15))
    stockings("shirt", "shirt", 0.285)
    boots("leather", "shirt", 0.17)


def lynx_tail():
    """A bobbed tail, as if dipped in ink."""
    path = spline([(0, 0.13, 0.480, 0.044), (0.005, 0.215, 0.490, 0.060), (0.012, 0.285, 0.530, 0.070), (0.020, 0.325, 0.590, 0.066), (0.024, 0.340, 0.635, 0.014)], 2)
    furry_tail(path, lambda i: "tip" if i >= 5 else "fur", 9, 0.075, 0.030, 0.012, 0.014)


def freckled(pivot, surface, places, color="back2"):
    """Spots: (where to look from, which way, half width, half height, turn)."""
    for at, towards, w, h, turn in places:
        part = decal(surface, at, towards, ellipse(w, h, turn, 1.8), (0.002, 0.0035), color, n=8, rings=1, power=2)
        (both if pivot[-1] == "L" else add)(pivot, part)


def lynx_spots():
    """On the arms."""
    arm = bvh(tube([(*ARM0.lerp(ARM1, t), r) for t, r in ((0.28, 0.044), (0.47, 0.048), (0.65, 0.052), (0.95, 0.055))], 32, "fur"))
    along = (ARM1 - ARM0).normalized()
    side = along.orthogonal().normalized()
    freckled("ArmL", arm, [(ARM0.lerp(ARM1, t), -(side * cos(a) + along.cross(side) * sin(a)), 0.013, 0.017, 0.0)
                           for t, turns in ((0.56, (0.2, 1.5, 2.8, 4.1, 5.4)), (0.68, (0.9, 2.2, 3.5, 4.8, 6.0))) for a in turns])


def lynx_leg_spots():
    leg = bvh(loft([oval((LEG, 0, z), r, r, 32) for z, r in ((0.29, 0.058), (0.17, 0.065), (0.10, 0.070))], "fur"))
    freckled("LegL", leg, [((LEG, 0, z), (cos(a), sin(a), 0), 0.014, 0.018, 0.0) for z, turns in ((0.225, (0.3, 1.5, 2.8, 4.1, 5.3)), (0.155, (0.9, 2.2, 3.4, 4.7, 6.0))) for a in turns])


def lynx_face(face):
    """Pale eye surrounds, stripes over the brow, and the cheek ruff that hangs like a forked beard."""
    for s in (-1, 1):
        add("Head", decal(face, (s * 0.132, 0, 1.218), (-s * 0.2, 1, 0), ellipse(0.086, 0.108, 0, 2.2), (0.002, 0.004), "white", n=26, rings=3))
        add("Head", decal(face, (s * 0.185, 0, 1.075), (-s * 0.45, 1, 0), ellipse(0.120, 0.070, s * 0.45, 1.8), (0.003, 0.006), "white", n=26, rings=4))
        for x, z, w, h, turn in ((0.022, 1.322, 0.008, 0.030, 0.12), (0.060, 1.345, 0.009, 0.026, -0.15)):
            add("Head", decal(face, (s * x, 0, z), (0, 1, -0.25), ellipse(w, h, s * turn, 1.6), (0.002, 0.004), "mark", n=10, rings=1))
    # From under the eye back to the ruff.
    both("Head", strand([(*on_head("lynx", az, el, 0.003), w, 0.008) for az, el, w in ((46, -4, 0.002), (56, -7, 0.012), (68, -13, 0.014), (80, -20, 0.002))], HEAD, "mark", n=6, tones=(0, 0)))
    for az, el, dz, out, w, c in ((76, 2, -0.060, 0.090, 0.046, "fur"), (84, -12, -0.100, 0.085, 0.052, "fur"), (70, -14, -0.120, 0.080, 0.054, "white"), (62, -26, -0.150, 0.058, 0.056, "white"),
                                  (80, -26, -0.130, 0.072, 0.052, "white"), (74, -20, -0.190, 0.094, 0.022, "mark"), (54, -36, -0.090, 0.034, 0.046, "white")):
        a, mid = on_head("lynx", az - 12, el + 12, -0.020), on_head("lynx", az - 1, el - 5, 0.026)
        tip = on_head("lynx", az + 2, el - 12, out) + Vector((0, 0, dz * 0.5))
        tip.z = max(tip.z, 0.955 if c != "mark" else 0.945)  # above the shoulders, or raising an arm runs into it
        both("Head", strand([(*a, w * 0.5, 0.010), (*mid, w, 0.028), (*tip, 0.001, 0.001)], HEAD, c, n=6, per=3, tones=(-0.06, 0.12)))


def lynx_coat(at, d):
    return "back2" if d.y > 0.0 and math.sin(at.x * 52) * math.sin(at.z * 47 + 1.0) > 0.62 else "white" if at.z < 1.02 else "fur"


def quilted(color, piping):
    """A padded waistcoat, open at the neck: each row bulges."""
    rows = []
    for k in range(17):
        t = k / 16
        z = 0.598 + 0.285 * t
        rx, ry, cy = next((a[1] + (b[1] - a[1]) * u, a[2] + (b[2] - a[2]) * u, a[3] + (b[3] - a[3]) * u) for a, b in zip(TORSO, TORSO[1:]) if a[0] <= z <= b[0] for u in ((z - a[0]) / (b[0] - a[0]),))
        puff = 0.016 + 0.026 * abs(sin(pi * k / 4)) ** 0.7
        rows.append(oval((0, cy, z), rx + puff, ry + puff, 32, 2.2))
    rows = [oval((0, -0.014, 0.602), 0.225, 0.20, 32, 2.2)] + rows + [oval((0, 0, 0.880), 0.12, 0.10, 32, 2.2)]
    part = add("Body", loft(rows, lambda i, j: piping if i in (0, 1) or i > 13 else color, ao=0.7))
    return bvh(part)


def spotted_lynx(face):
    """Spots on the temples and the arms."""
    freckled("Head", face, [(on_head("lynx", s * az, el, -0.05), (HEAD - on_head("lynx", s * az, el)), w, w * 1.25, 0.0)
                            for s in (-1, 1) for az, el, w in ((52, 20, 0.014), (62, 32, 0.013), (66, 12, 0.015), (74, 24, 0.014), (80, 4, 0.013))])
    lynx_spots()


def snow_lynx(face):
    """Smoky blotches on the brow besides the spots."""
    spotted_lynx(face)
    for s in (-1, 1):
        for az, el, w in ((24, 47, 0.024), (43, 41, 0.026)):
            at = on_head("lynx", s * az, el, -0.05)
            add("Head", decal(face, at, HEAD - at, lambda a: (w * cos(a) * (1 + 0.2 * cos(3 * a)), w * 0.75 * sin(a)), (0.002, 0.003), "back2", n=20, rings=2))


def striped_lynx(face):
    """Bold strokes over the brow and across the cheeks."""
    for x, z, h, w in ((-0.098, 1.366, 0.038, 0.012), (0.098, 1.366, 0.038, 0.012)):
        add("Head", decal(face, (x, 0, z), (0, 1, -0.2), ellipse(w, h, -x * 3, 1.6), (0.003, 0.005), "mark", n=12, rings=2))
    for el, l in ((26, 1.0), (9, 1.05)):
        both("Head", strand([(*on_head("lynx", 58 + 26 * t * l, el + 8 * t, 0.005), w, 0.009) for t, w in ((0, 0.002), (0.35, 0.017), (0.8, 0.019), (1.4, 0.001))], HEAD, "mark", n=6, tones=(0.0, 0.0)))


def lynx_male_hair():
    crown_hair("lynx", 54, 0.034)
    hair("lynx", *([(a, 58, 0.004, 0.036, 0.014), (a + b * 0.4, 48, 0.040, 0.056, 0.028), (a + b, e, 0.030, 0.002, 0.002)]  # brushed to one side
                   for a, b, e in ((-52, 14, 30), (-32, 22, 25), (-10, 26, 29), (14, 26, 23), (38, 18, 29))), cover=FRINGE)
    with under(NAPE):
        add("Head", head_shell("lynx", -76, 62, 0.012, "hair", ao=0.5)[0])
    hair("lynx", *([(a, 46, -0.004, 0.038, 0.014), (a + b * 0.4, 18, 0.032, 0.062, 0.026), (a + b * 0.8, -14, 0.036, 0.050, 0.024), (a + b, e, 0.062, 0.002, 0.002)]
                   for a, b, e in ((112, 4, -30), (132, 5, -42), (152, 4, -36), (172, 3, -48), (192, -3, -40), (212, -4, -46), (232, -5, -34), (250, -4, -30))), cover=NAPE)


def lynx_crop():
    """Cropped short and dense, like velvet."""
    cap = lambda a: 0.16 * max(0, sin(a))
    add("Head", head_shell("lynx", -20, 58, 0.012, "hair", wave=cap, ao=0.5)[0])
    skin, inside = bvh(head_shell("lynx", -20, 62, 0.012, "hair", n=48, m=16, wave=cap)[0]), cap_of(-20, 54, cap)
    for i in range(230):
        z = 1 - (i + 0.5) / 160
        if z < -0.4:
            break
        d = Vector((math.sqrt(1 - z * z) * cos(i * 2.399963), math.sqrt(1 - z * z) * sin(i * 2.399963), z))
        if inside(d):
            flow = Vector((0.25 * d.x, 0.9 if d.y > -0.3 else -0.25, -0.9 if d.y > 0.2 else 0.1))
            with under(TOP if d.z > 0.62 else NAPE if d.y > 0 else FRINGE):
                add("Head", lock(skin, HEAD + skull("lynx")(d) + d * 0.012, (flow - d * flow.dot(d)).normalized(), 0.075, 0.026, 0.012, "hair", 0.014, 0.04 * (i % 3 - 1)))


def lynx_dreadlocks():
    """Thick dreadlocks with a few brass beads."""
    add("Head", head_shell("lynx", -34, 84, 0.012, "hair", wave=lambda a: 0.14 * max(0, sin(a)), ao=0.6)[0])
    for ring, (el, m, a0, a1, drop, cover) in enumerate(((40, 10, 66, 294, 0.20, NAPE), (10, 9, 78, 282, 0.24, NAPE))):
        for k in range(m):
            a = a0 + (a1 - a0) * k / (m - 1)
            p, out = on_head("lynx", a, -6, 0.040 - 0.012 * ring), Vector((sin(rad(a)), -cos(rad(a)), 0))
            d = drop + 0.035 * ((k * 2 + ring) % 3 - 1)
            end = p + Vector((0, 0, -d)) + out * 0.020
            path = spline([(*on_head("lynx", a, el + 26, 0.004), 0.020), (*on_head("lynx", a, el, 0.034), 0.027), (*p, 0.028), (*(p + Vector((0, 0, -d * 0.5)) - out * 0.006), 0.026), (*end, 0.017)], 2)
            with under(cover):
                add("Head", tube([(x, y, z, q * (1.07 if i % 2 else 0.95)) for i, (x, y, z, q) in enumerate(path)], 11, "hair", ao=0.7, tone=0.03 * (k % 2)))
                if (k + ring) % 3 == 0:
                    b = p + Vector((0, 0, -d * 0.72)) + out * 0.003
                    add("Head", tube([(*(b + Vector((0, 0, 0.014))), 0.026), (*(b + Vector((0, 0, 0.010))), 0.031), (*(b + Vector((0, 0, -0.010))), 0.031), (*(b + Vector((0, 0, -0.014))), 0.026)], 12, "brass", ao=0.2))
    for b in (-38, -22, -6, 10, 26, 40):  # combed over the top
        with under(TOP):
            add("Head", tube(spline([(*over_head("lynx", b, 46 + abs(b) * 0.2, -0.006), 0.018), (*over_head("lynx", b, 66, 0.022), 0.030), (*over_head("lynx", b, 100, 0.026), 0.031), (*over_head("lynx", b * 1.05, 138, 0.026), 0.028), (*over_head("lynx", b * 1.05, 158, 0.004), 0.018)], 2), 11, "hair", ao=0.7, tone=0.02))


def lynx_bun():
    """Combed back into a bun at the nape, one lock on the brow has come loose."""
    add("Head", head_shell("lynx", -36, 84, 0.012, "hair", wave=lambda a: 0.12 * max(0, sin(a)), ao=0.5)[0])
    hair("lynx", *([(b, 44 + abs(b) * 0.2, -0.004, 0.034, 0.012), (b, 56, 0.030, 0.050, 0.022), (b * 0.95, 92, 0.034, 0.056, 0.022), (b * 0.7, 134, 0.032, 0.046, 0.020), (b * 0.2, 164, 0.026, 0.020, 0.016)]
                   for b in (-40, -27, -13, 0, 13, 27, 40)), at=over_head, cover=TOP)
    hair("lynx", [(10, 50, 0.010, 0.020, 0.012), (0, 42, 0.044, 0.028, 0.018), (-14, 28, 0.030, 0.020, 0.014), (-10, 17, 0.022, 0.002, 0.002)], cover=FRINGE)
    for s in (-1, 1):
        combed_to("lynx", (s * 177, 10), ((s * 72, 26), (s * 94, 8), (s * 116, -10), (s * 142, -26), (s * 172, -32)))
    at = on_head("lynx", 180, 10, 0.066)
    with under(NAPE):
        add("Head", cuff([at + Vector((0.058 * cos(a), -0.036, 0.058 * sin(a))) for a in (2 * pi * k / 14 for k in range(14))], 0.015, "player2"))
        wound(at, Vector((0, 1, 0)), 0.084)


def padded_waistcoat():
    """Padded waistcoat over a tee, a long scarf, shorts with turn-ups, bare spotted legs."""
    top("shirt")
    rolled_sleeves("shirt", "shirt")
    vest = quilted("player", "player2")
    add("Body", ribbon(vest, [((0, -0.8, 0.610 + 0.250 * k / 16), (0, 1, 0), (1, 0, 0), 0.006) for k in range(17)], 0.026, "player2", ao=0, tone=-0.10))
    for z in (0.848, 0.777, 0.705, 0.633):  # poppers
        p = vest.ray_cast(Vector((0, -1, z)), Vector((0, 1, 0)))[0]
        add("Body", ball(p + Vector((0, -0.008, 0)), (0.012, 0.008, 0.012), 12, 8, "brass", ao=0))
    neck_ring(0.042, "player2")
    # The scarf: one end down the front, one over the shoulder.
    for path, w in (([(-0.060, -0.150, 0.900), (-0.075, -0.205, 0.840), (-0.082, -0.240, 0.760), (-0.086, -0.262, 0.680)], 0.040), ([(0.070, 0.130, 0.905), (0.085, 0.185, 0.850), (0.095, 0.220, 0.780)], 0.038)):
        rows = spline([(*p, w) for p in path], 3)
        add("Body", tube(rows, 12, lambda i, j, n=len(rows): "trim" if i in (n - 3, n - 5) else "player2", flat=0.32))
    trousers("cloth", "leather")
    on_front(0, 0.628, ellipse(0.030, 0.022, 0, 6), (0.018, 0.026), "brass", n=24)
    shorts("cloth", "cloth", 0.2)


def lynx_female_hair():
    add("Head", head_shell("lynx", -36, 88, 0.012, "hair", wave=lambda a: 0.16 * max(0, sin(a)), ao=0.5)[0])
    hair("lynx", [(-6, 64, 0.010, 0.034, 0.014), (-22, 50, 0.036, 0.052, 0.024), (-44, 38, 0.032, 0.040, 0.020), (-60, 26, 0.014, 0.002, 0.002)],
         [(-2, 64, 0.010, 0.030, 0.014), (-6, 48, 0.036, 0.046, 0.024), (-22, 34, 0.018, 0.002, 0.002)],
         [(2, 64, 0.010, 0.030, 0.014), (10, 48, 0.038, 0.046, 0.024), (6, 32, 0.018, 0.002, 0.002)],
         [(6, 64, 0.010, 0.034, 0.014), (26, 50, 0.036, 0.054, 0.024), (44, 38, 0.032, 0.040, 0.020), (58, 26, 0.014, 0.002, 0.002)])
    for s in (-1, 1):  # combed back to the ribbons, then hanging free
        hair("lynx", *([(s * a, e, -0.004, 0.036, 0.010), (s * (a * 0.8 + 118 * 0.2), e * 0.8 - 5, 0.020, 0.046, 0.018), (s * (a + 118) / 2, e / 2 - 8, 0.030, 0.062, 0.022), (s * 118, -24, 0.030, 0.030, 0.026)] for a, e in ((66, 42), (92, 46), (126, 48), (160, 40), (172, 22), (174, -4), (172, -26))))
        knot = on_head("lynx", s * 116, -25, 0.050)
        add("Head", ball(knot, (0.040, 0.040, 0.032), 12, 8, "player2"))
        add("Head", *bow(facing(knot + Vector((s * 0.020, -0.030, 0.012)), (s * 0.8, -1, 0.2)), 0.80, "player2"))
        for dx, dy, l in ((0.030, 0.000, 1.0), (0.060, 0.022, 0.92), (0.012, 0.034, 0.86)):
            p = knot + Vector((s * 0.012, 0, -0.012))
            add("Head", strand([(*p, 0.022, 0.018), (*(p + Vector((s * (0.030 + dx), dy, -0.055 * l))), 0.046, 0.034), (*(p + Vector((s * (0.022 + dx), dy - 0.010, -0.145 * l))), 0.040, 0.030), (*(p + Vector((s * (dx - 0.012), dy - 0.020, -0.225 * l))), 0.001, 0.001)],
                               p + Vector((-s * 0.3, 0, 0)), "hair", n=6, per=3))


def lynx_long():
    """Straight and long, cut blunt, with a level fringe; it falls behind the ruff."""
    add("Head", head_shell("lynx", -38, 92, 0.012, "hair", wave=lambda a: 0.16 * max(0, sin(a)), ao=0.5)[0])
    hair("lynx", *([(a * 0.7, 66, 0.004, 0.030, 0.012), (a, 50, 0.032, 0.044, 0.022), (a, 36, 0.030, 0.040, 0.020), (a, 26, 0.018, 0.034, 0.014)] for a in (-52, -35, -17, 0, 17, 35, 52)))
    for s in (-1, 1):
        hair("lynx", [(s * 60, 52, 0.004, 0.034, 0.012), (s * 72, 34, 0.032, 0.052, 0.024), (s * 88, 14, 0.036, 0.046, 0.024), (s * 100, -8, 0.040, 0.002, 0.002)])
    for k, a in enumerate((103, 118, 134, 149, 165, 180, 195, 211, 226, 242, 257)):
        p, out = on_head("lynx", a, -8, 0.044 + 0.008 * (k % 2)), Vector((sin(rad(a)), -cos(rad(a)), 0))
        with under(NAPE):
            add("Head", strand([(*on_head("lynx", a, 48, -0.004), 0.034, 0.012), (*on_head("lynx", a, 18, 0.028), 0.060, 0.024), (*p, 0.074, 0.026), (*(p + Vector((0, 0, -0.150)) - out * 0.010), 0.074, 0.026), (*(p + Vector((0, 0, -0.290)) - out * 0.012), 0.070, 0.022)], HEAD, "hair", n=6, per=2))


def lynx_puffs():
    """Two big curly puffs."""
    add("Head", head_shell("lynx", -36, 88, 0.012, "hair", wave=lambda a: 0.14 * max(0, sin(a)), ao=0.5)[0])
    for s in (-1, 1):
        hair("lynx", *([(s * 2, e, 0.004, 0.026, 0.012), (s * m, e - 6, 0.032, 0.046, 0.022), (s * m * 2.1, e - 17, 0.032, 0.042, 0.022), (s * m * 3.1, e - 34, 0.020, 0.002, 0.002)] for e, m in ((66, 24), (56, 19), (48, 13))))
    for s in (-1, 1):
        combed_to("lynx", (s * 105, -7), ((s * 58, 46), (s * 88, 56), (s * 128, 62), (s * 166, 52), (s * 174, 28), (s * 175, 4), (s * 170, -20), (s * 142, -34)))
        at = on_head("lynx", s * 102, -9, 0.092)
        add("Head", cuff([on_head("lynx", s * 103, -8, 0.040) + facing((0, 0, 0), (s, 0.2, 0)).to_3x3() @ Vector((0.052 * cos(a), 0.052 * sin(a), 0)) for a in (2 * pi * k / 14 for k in range(14))], 0.016, "player2"))
        puff(at, 0.112)


def lynx_asymmetric():
    """Swept over: cropped on one side, long on the other."""
    add("Head", head_shell("lynx", -32, 78, 0.012, "hair", wave=lambda a: 0.18 * max(0, sin(a)), ao=0.5)[0])
    hair("lynx", [(-30, 66, 0.004, 0.034, 0.012), (-10, 54, 0.040, 0.058, 0.026), (20, 42, 0.044, 0.056, 0.026), (48, 24, 0.038, 0.044, 0.022), (64, -4, 0.036, 0.002, 0.002)],
         [(-34, 62, 0.004, 0.030, 0.012), (-20, 46, 0.036, 0.044, 0.022), (4, 34, 0.032, 0.036, 0.020), (26, 24, 0.018, 0.002, 0.002)],
         [(-34, 64, 0.004, 0.026, 0.012), (-44, 48, 0.026, 0.036, 0.018), (-58, 30, 0.014, 0.002, 0.002)])
    for k, a in enumerate((98, 114, 130, 146, 162, 178, 194, 210, 226, 242, 258)):
        t = k / 10  # from the long side to the short one
        low, off = -50 + 44 * t + 6 * (k % 2), 0.075 - 0.050 * t
        hair("lynx", [(a - 14, 52, 0.000, 0.030, 0.012), (a - 4, 24 + 8 * t, 0.034, 0.062, 0.024), (a + 4, low * 0.45 + 6, 0.036, 0.058, 0.024), (a + 2, low, off, 0.002, 0.002)], cover=NAPE if k > 0 else 0)


def fur_hood(color):
    """The hood of a parka, edged with thick fleece."""
    hood(color)
    add("Body", cuff([Vector((0.166 * cos(a), 0.052 + 0.130 * sin(a) - 0.045 * abs(cos(a)), 0.938 + 0.016 * sin(a) - 0.022 * max(0, -sin(a)))) for a in (2 * pi * k / 28 for k in range(28))], 0.054, "shirt", n=8, bumps=0.14))


def parka():
    """A padded parka with a fur-edged hood and big pockets, warm boots."""
    cloth = thick_top("player", 0.030)
    flare = skirt(lambda i, j: "player2" if i in (5, 6) else "player", hem=0.400, flare=0.304, folds=0.0)
    add("Body", ribbon(cloth, [((0, -0.8, 0.632 + 0.240 * k / 9), (0, 1, 0), (1, 0, 0), 0.007) for k in range(10)], 0.054, "player2", ao=0.3))
    for z in (0.700, 0.765, 0.830):
        p = cloth.ray_cast(Vector((0, -1, z)), Vector((0, 1, 0)))[0]
        add("Body", tube([(-0.036, p.y - 0.013, z, 0.005), (-0.022, p.y - 0.016, z, 0.012), (0.022, p.y - 0.016, z, 0.012), (0.036, p.y - 0.013, z, 0.005)], 8, "leather", ao=0))
    waist("player2", 0.604, 0.636, 0.038)
    for s in (-1, 1):  # the drawstring's ends
        add("Body", tube([(s * 0.014, -0.268, 0.618, 0.006), (s * 0.026, -0.284, 0.590, 0.006), (s * 0.028, -0.286, 0.560, 0.010), (s * 0.028, -0.284, 0.544, 0.006)], 6, "leather", ao=0))
        add("Skirt", decal(flare, (s * 0.165, 0, 0.500), (-s * 0.35, 1, 0), ellipse(0.066, 0.060, 0, 5), (0.006, 0.018), "player", n=24, rings=2, ao=0.4, tone=0.08))
        add("Skirt", decal(flare, (s * 0.165, 0, 0.545), (-s * 0.35, 1, 0), ellipse(0.072, 0.022, 0, 5), (0.018, 0.026), "player2", n=24, rings=1, ao=0.3))
    neck_ring(0.040, "player")
    fur_hood("player")
    long_sleeves("player", "player")
    fleece_cuffs()
    trousers("cloth", "cloth")
    trouser_legs("cloth", "cloth", 0.2)
    boots("player2", "shirt", 0.17)


def backpacker():
    """A trail shirt with chest pockets, a backpack with a rolled blanket, shorts."""
    top("player")
    rolled_sleeves("player", "player2")
    pointed_collar("player2")
    on_front(0, 0.745, ellipse(0.016, 0.110, 0, 6), (0.005, 0.007), "player2", n=20, rings=3, tone=0.05)
    for z in (0.690, 0.745, 0.800):
        on_front(0, z, ellipse(0.010, 0.010), (0.009, 0.016), "shirt", n=12)
    for s in (-1, 1):
        on_front(s * 0.062, 0.762, ellipse(0.032, 0.030, 0, 5), (0.006, 0.013), "player2", n=20, ao=0.4, tone=0.10)
    straps(0.122, 0.090, 0.036, "leather", lifts=(0.010, 0.012, 0.012), start=-14, stop=196, tone=0.0)
    boxy = lambda rx, ry, rz: lambda d: Vector([math.copysign(abs(c) ** 0.55, c) * q for c, q in zip(d, (rx, ry, rz))])
    pack = bvh(add("Body", ball((0, 0.262, 0.782), None, 26, 16, "player2", shape=boxy(0.118, 0.068, 0.096))))
    add("Body", decal(pack, (0, 0, 0.838), (0, -1, 0), ellipse(0.112, 0.046, 0, 4), (0.004, 0.014), "leather", n=28, rings=2, ao=0.4))
    add("Body", decal(pack, (0, 0, 0.738), (0, -1, 0), ellipse(0.070, 0.036, 0, 5), (0.008, 0.022), "player", n=20, rings=1, ao=0.4))
    for s in (-1, 1):
        add("Body", decal(pack, (s * 0.060, 0, 0.800), (0, -1, 0), ellipse(0.009, 0.030, 0, 6), (0.018, 0.021), "leather", n=12, rings=1, ao=0))
        add("Body", decal(pack, (s * 0.060, 0, 0.782), (0, -1, 0), ellipse(0.013, 0.011, 0, 5), (0.022, 0.027), "brass", n=12, rings=1, ao=0))
    roll = Vector((0, 0.262, 0.908))
    add("Body", tube([(-0.150, roll.y, roll.z, 0.026), (-0.152, roll.y, roll.z, 0.040), (0.152, roll.y, roll.z, 0.040), (0.150, roll.y, roll.z, 0.026)], 18, "shirt", ao=0.4))
    for s in (-1, 1):
        add("Body", tube([(s * 0.070 - 0.010, roll.y, roll.z, 0.0405), (s * 0.070 - 0.009, roll.y, roll.z, 0.044), (s * 0.070 + 0.009, roll.y, roll.z, 0.044), (s * 0.070 + 0.010, roll.y, roll.z, 0.0405)], 18, "leather", ao=0))
    trousers("cloth", "leather")
    on_front(0, 0.628, ellipse(0.030, 0.022, 0, 6), (0.018, 0.026), "brass", n=24)
    shorts("cloth", "cloth", 0.2)


def forest_tunic():
    """A belted tunic with a collar and a hem of leaves, a pouch, leggings."""
    thick_top("player", 0.012)
    long_sleeves("shirt", "shirt")
    over = skirt("player", hem=0.385, flare=0.292, folds=0.010)
    for row, (z, m, l, color) in enumerate(((0.415, 14, 0.062, "player2"), (0.445, 14, 0.060, "player"))):
        for k in range(m):
            a = 2 * pi * (k + 0.5 * row) / m
            d = Vector((cos(a), sin(a), 0))
            hit, nrm = over.ray_cast(d + Vector((0, 0, z)), -d)[:2]
            f = facing(hit + d * (0.012 + 0.008 * row) + Vector((0, 0, -0.022)), Vector((d.x, d.y, 0.16)), -pi / 2)
            add("Skirt", flat_shape(leaf(l, 0.046), 0.010, f, color, n=10, ao=0.5, tone=0.05 * (k % 2)))
    neck_ring(0.032, "player2")
    for k in range(9):
        a = 2 * pi * (k + 0.75) / 9
        d = Vector((cos(a), sin(a), 0))
        p = Vector((0.150 * cos(a), 0.138 * sin(a), 0.890))
        add("Body", flat_shape(leaf(0.066, 0.040), 0.010, facing(p + d * 0.022, Vector((d.x, d.y, 0.95)), -pi / 2), "player2", n=12, ao=0.4, tone=0.10))
    waist("leather", 0.606, 0.646, 0.026)
    on_front(0, 0.626, ellipse(0.028, 0.023, 0, 6), (0.030, 0.038), "brass", n=24)
    add("Skirt", decal(over, (0.140, 0, 0.545), (-0.3, 1, 0), ellipse(0.046, 0.044, 0, 4), (0.012, 0.034), "leather", n=20, rings=2, ao=0.4), decal(over, (0.140, 0, 0.568), (-0.3, 1, 0), ellipse(0.050, 0.024, 0, 4), (0.034, 0.040), "leather", n=20, rings=1, ao=0.3, tone=0.12))
    trousers("cloth", "cloth")
    both("LegL", loft([oval((LEG, 0, z), r, r, 20) for z, r in ((0.50, 0.095), (0.42, 0.106), (0.30, 0.086), (0.20, 0.074))], "cloth"))
    boots("leather", "player2", 0.19)


def poncho():
    """Pointed poncho with a woven border, culottes, striped stockings, boots."""
    top("shirt")
    long_sleeves("shirt", "shirt")
    trousers("cloth", "cloth")
    shorts("cloth", "cloth", 0.2)
    both("LegL", loft([oval((LEG, 0, z), r, r, 20) for z, r in ((0.300, 0.066), (0.275, 0.068), (0.250, 0.068), (0.225, 0.068), (0.200, 0.068), (0.150, 0.066))], lambda i, j: "player2" if i % 2 else "shirt"))  # striped stockings
    boots("leather", "shirt", 0.17)
    n, rings = 40, []
    for t, rx, ry in ((0.0, 0.135, 0.125), (0.08, 0.225, 0.175), (0.25, 0.300, 0.225), (0.50, 0.332, 0.262), (0.66, 0.344, 0.278), (0.80, 0.352, 0.290), (0.93, 0.360, 0.300), (1.0, 0.364, 0.306), (1.02, 0.360, 0.302), (0.98, 0.350, 0.292), (0.5, 0.318, 0.24), (0.12, 0.19, 0.145)):
        ring = []
        for j in range(n):
            a = 2 * pi * j / n
            point = max(0, abs(sin(a)) - 0.35) / 0.65  # hangs lowest in front and behind
            low = 0.725 - 0.135 * point ** 1.3 + (0.035 if sin(a) > 0 else 0) * point
            ring.append(Vector((rx * cos(a), ry * sin(a), 0.925 + (low - 0.925) * t)))
        rings.append(ring)
    add("Body", loft(rings, lambda i, j: "player2" if i in (3, 5, 6, 7) else "trim" if i == 4 and j % 4 < 2 else "player2" if i == 4 else "player", ao=0.8))
    neck_ring(0.036, "player")


# ------------------------------------------------------------------ headgear, for any of the eight

def straw_hat(species, room):
    """Plaited: a ridge for each round of straw, ends of it sticking out at the brim, a ribbon with a bow at the side."""
    up = {"cat": 0.0, "rabbit": 0.018, "wolf": 0.006, "lynx": 0.002}[species] + room * 0.75
    frame = Matrix.Translation((0, 0.02, 1.415 + up)) @ Matrix.Rotation(rad(-8), 4, "X")
    wave = lambda a, r: (0.030 * cos(2 * a) + 0.008 * sin(3 * a)) * max(0, (r - 0.2) / 0.2) ** 1.5
    prof = [(0.05, 0.132), (0.110, 0.138), (0.145, 0.124), (0.163, 0.088), (0.176, 0.045), (0.190, 0.010), (0.25, 0.004), (0.32, 0.0), (0.385, -0.003)]
    fine = spline(prof, 3)
    outer = [(r, z + 0.0028 * (1 if i % 2 else -1)) for i, (r, z) in enumerate(fine)]
    rows = outer + [(0.396, -0.013), (0.384, -0.022), (0.27, -0.018), (0.10, -0.018)]
    add("Head", turned(rows, 38, frame, lambda i, j: "straw2" if i // 2 % 3 == 2 or i >= len(outer) else "straw", wave=wave))
    rnd = random.Random(8)
    for k in range(18):
        a = 2 * pi * (k + rnd.uniform(-0.3, 0.3)) / 18
        at = lambda r, z: frame @ Vector((r * cos(a + (r - 0.385) * 4), r * sin(a + (r - 0.385) * 4), z + wave(a, 0.39)))
        add("Head", tube([(*at(0.380, -0.010), 0.0035), (*at(0.402 + rnd.uniform(0, 0.012), rnd.uniform(-0.020, 0.002)), 0.0008)], 4, "straw", ao=0))
    band = [(0.1955, 0.004), (0.2005, 0.006), (0.2000, 0.028), (0.1935, 0.050), (0.1870, 0.052), (0.150, 0.050)]
    add("Head", turned(band, 38, frame, "player"))
    for r, z in ((0.2012, 0.012), (0.1960, 0.045)):
        stitched("Head", [frame @ Vector((r * cos(a), r * sin(a), z)) for a in (2 * pi * j / 40 for j in range(40))], (0, 0, 1), "player2", closed=True)
    a = rad(-118)  # in front of one ear
    for part in bow(facing(frame @ Vector((0.206 * cos(a), 0.206 * sin(a), 0.028)), Vector((cos(a), sin(a), 0.1))), 0.62, "player2", tails=0.045):
        add("Head", part)


def flat_cap(species, room):
    """Eight panels sewn together, a peak with rows of stitches, a covered button."""
    shell = lambda kind, extra, n=48: head_shell(kind, 10, 46, 0.036 + extra, "player", n=n, crown=0.02, ao=0.6)
    hat, rim = shell(species, room)
    add("Head", hat)
    n, rings = 48, 8
    for j in range(0, n, 6):  # the seams
        line = [hat.verts[i * n + j] for i in range(rings)]
        out = [(p - HEAD).normalized() for p in line]
        side = [(hat.verts[i * n + (j + 1) % n] - hat.verts[i * n + j - 1]).normalized() * 0.0045 for i in range(rings)]
        add("Head", loft([[p - w - o * 0.003, p + o * 0.0035, p + w - o * 0.003] for p, o, w in zip(line, out, side)], "player2", ao=0.2))
    top = max(hat.verts, key=lambda v: v.z)
    add("Head", ball((0, top.y, top.z), (0.018, 0.018, 0.011), 16, 8, "player2"))
    was, now = (min(ring, key=lambda v: v.y) for ring in (shell("rabbit", 0)[1], rim))  # the visor was made for the rabbit
    wide = 0.200 * now.length / was.length + 0.4 * room
    at = lambda r, dz, a: Vector((wide * r * cos(a), -0.125 - 0.150 * r * sin(a) + now.y - was.y, 1.348 + dz + 0.026 * cos(a) ** 2 + now.z - was.z))
    visor = []
    for r, dz in ((0.80, 0.004), (1.0, 0.006), (1.18, -0.008), (1.34, -0.026), (1.375, -0.031), (1.36, -0.038), (1.0, -0.010), (0.80, -0.008)):
        visor.append([at(r, dz, rad(12 + 156 * j / 27)) for j in range(28)])
    add("Head", loft([list(r) for r in zip(*visor)], "player2", ao=0.5))
    for r, dz in ((1.30, -0.0205), (1.22, -0.0115)):
        line = [at(r, dz, rad(16 + 148 * j / 27)) for j in range(28)]
        row = loft([[p + (p - at(0.9, 0, pi / 2)).normalized() * -0.0028, p + Vector((0, 0, 0.0028)), p + (p - at(0.9, 0, pi / 2)).normalized() * 0.0028] for p in line], "player2", ao=0, tone=0.12)
        row.kind = "all stitch"
        add("Head", row)


def knitted_hat(species, room):
    """Ribs from the crown down, a folded brim of finer ribs, a pompom of wool."""
    with made_of("knit"):
        n = 64
        hat, rim = head_shell(species, -9, 52, 0.026 + room, lambda i, j: "player2" if j % 8 > 3 else "player", n=n, m=7, crown=0.055, ao=0.6)
        middle = HEAD + Vector((0, 0, 0.1))
        hat.verts = [v if k >= 7 * n else v + (v - middle).normalized() * 0.0045 * (1 if k % 4 in (1, 2) else -0.35) for k, v in enumerate(hat.verts)]
        add("Head", hat)
        brim = cuff(rim, 0.030, "player2", n=8, flat=0.75)
        c = sum(rim, Vector()) / n
        brim.verts = [v + (v - c).normalized() * 0.0030 * (-1) ** (k // 8) for k, v in enumerate(brim.verts)]
        add("Head", brim)
    with made_of("wool"):
        c = Vector((0, 0.035, max(v.z for v in hat.verts) + 0.024))
        if IN_CLAY:
            wool = clay.Clay(0.004)
            wool.ball(c, (0.050, 0.050, 0.046))
            for i in range(26):
                z = 1 - 2 * (i + 0.5) / 30
                wool.ball(c + Vector((math.sqrt(1 - z * z) * cos(i * 2.399963), math.sqrt(1 - z * z) * sin(i * 2.399963), z * 0.92)) * 0.045, (0.021,) * 3, 0.007)
            add("Head", wool.part("shirt", 0.00005, ao=0.9, smooth=0.0009))
            return
        skin = bvh(add("Head", ball(c, (0.052, 0.052, 0.046), 16, 10, "shirt")))
        for i in range(60):
            z = 1 - 2 * (i + 0.5) / 74
            d = Vector((math.sqrt(1 - z * z) * cos(i * 2.399963), math.sqrt(1 - z * z) * sin(i * 2.399963), z))
            add("Head", lock(skin, c + d * 0.05, Vector((d.x, d.y, -0.6)).normalized(), 0.034, 0.013, 0.009, "shirt", 0.018, 0.05 * (i % 3 - 1)))


def headscarf(species, room, n=36, m=8):
    tip = lambda a: 0.30 * max(0, sin(a)) ** 5
    shell = lambda **kw: head_shell(species, -30, 74, 0.014 + room, "player", wave=tip, **kw)
    scarf, rim = shell(ao=0.6)
    add("Head", scarf, cuff(rim, 0.016, "player2", n=8))
    cloth = bvh(shell(n=48, m=16)[0])
    drop = lambda x, y: cloth.ray_cast(Vector((x, y, 2)), Vector((0, 0, -1)))[:2]
    knot = drop(0, -0.165)[0]
    add("Head", *bow(facing(knot + Vector((0, -0.004, 0.020)), (0, -1, 0.55)), 1.25, "player2"))
    turn = Matrix.Rotation(rad(-30), 3, "X")
    for ring, count in ((0, 1), (24, 6), (46, 11)):
        for k in range(count):
            a = 2 * pi * (k + 0.5 * (ring == 46)) / count + pi / 2
            d = turn @ Vector((sin(rad(ring)) * cos(a), sin(rad(ring)) * sin(a), cos(rad(ring))))
            hit = cloth.ray_cast(HEAD + d * 0.7, -d)
            if (hit[0] - knot).length > 0.10:
                add("Head", moved(ball((0, 0, 0), (0.0145, 0.0145, 0.0026), 12, 3, "shine", ao=0, tone=-0.1), facing(*hit[:2])))
    row = head_shell(species, -30, 69.5, 0.0148 + room, "player", wave=tip, n=n)[1]
    stitched("Head", row, [(p - HEAD).cross(row[(i + 1) % n] - p) .cross(p - HEAD).cross(p - HEAD) for i, p in enumerate(row)], "player2", closed=True)


BAND_ON = None  # the hair a wreath is being laid on


def head_band(species, room):
    """A ring of points around the head where a wreath sits, just behind the fringe."""
    tilt = Matrix.Rotation(rad(6), 3, "X")
    ring = [tilt @ Vector((sin(rad(40)) * cos(a), sin(rad(40)) * sin(a), cos(rad(40)))) for a in (2 * pi * k / 36 for k in range(36))]
    if BAND_ON:
        r = [1 - (BAND_ON.ray_cast(HEAD + d, -d)[3] or 0.7) for d in ring]
        r = [max(r[k - 1], r[k], r[(k + 1) % 36]) for k in range(36)]
        return [HEAD + d * (sum(r[(k + i) % 36] for i in range(-2, 3)) / 5 + 0.002) for k, d in enumerate(ring)]
    return [HEAD + skull(species)(d) + d * (0.040 + max(0, room - 0.036)) for d in ring]


def clover(at, normal, r, turn=0.0):
    f = facing(at, normal, turn)
    heart = lambda a: (0.55 * r * (cos(a) - 0.30 * math.exp(-(a if a < pi else a - 2 * pi) ** 2 / 0.12)), 0.54 * r * sin(a) * (1 + 0.40 * cos(a)))
    return [flat_shape(heart, 0.010, f @ Matrix.Rotation(2 * pi * k / 3 + pi / 2, 4, "Z") @ Matrix.Translation((r * 0.58, 0, 0.002)), "leaf", n=12, ao=0.2, tone=0.10) for k in range(3)] + [
        moved(ball((0, 0, 0.008), (r * 0.18, r * 0.18, 0.008), 10, 6, "leaf", ao=0, tone=0.30), f)]


def wreath(species, room, flowers=daisy):
    band = head_band(species, room)
    add("Head", cuff(band, 0.0085, "leaf", n=6))
    for k in range(0, 36, 2):
        out, along = (band[k] - HEAD).normalized(), (band[(k + 1) % 36] - band[k - 1]).normalized()
        up = out.cross(along) * (1 if k % 4 else -1)
        tip = (along + up * 0.8 + out * 0.35).normalized()
        add("Head", strand([(*(band[k] + out * 0.004), 0.004, 0.003), (*(band[k] + out * 0.010 + tip * 0.018), 0.011, 0.0035), (*(band[k] + out * 0.012 + tip * 0.040), 0.001, 0.001)], HEAD, "leaf", n=5, per=2, tones=(-0.10, 0.12), ao=0.2))
    for k, r in ((3, 0.040), (8, 0.036), (13, 0.040), (19, 0.044), (23, 0.050), (27, 0.058), (31, 0.050), (35, 0.044)):
        out = (band[k] - HEAD).normalized()
        if flowers is clover and k in (8, 23, 31):  # the plant's own pink pompoms
            add("Head", ball(band[k] + out * 0.022, (0.030, 0.030, 0.028), 12, 8, "pink", ao=0.2), ball(band[k] + out * 0.034, (0.020, 0.020, 0.018), 10, 7, "shine", ao=0, tone=-0.1))
        else:
            add("Head", *flowers(band[k] + out * 0.010, out, r, k * 0.7))


def feather_band(species, room):
    """A woven band with two feathers before one ear."""
    band = head_band(species, room)
    add("Head", cuff(band, 0.016, lambda i, j: ("player", "player2", "shirt", "player2")[i % 4], n=6, flat=0.55))
    at = band[29] + (band[29] - HEAD).normalized() * 0.018
    for turn, l, color in ((-0.42, 0.165, "player"), (0.02, 0.135, "shirt")):
        f = facing(at + Vector((0, 0.004 if turn < 0 else -0.006, 0)), (0.45, -1, 0.1), turn)
        blade = lambda a, l=l: (0.032 * cos(a) * (1 - 0.35 * sin(a)), l * 0.5 * (1 + sin(a)))
        add("Head", flat_shape(blade, 0.012, f, color, n=16, ao=0.2, tone=0.08))
        add("Head", tube([(*(f @ Vector((0, -0.010, 0.010))), 0.004), (*(f @ Vector((0, l * 0.9, 0.013))), 0.002)], 5, "straw", ao=0))
    add("Head", ball(at + Vector((0, -0.012, 0)), (0.016, 0.013, 0.016), 12, 8, "brass", ao=0))


def tucked_carrot(species, room):
    """A whole carrot kept behind the ear, for later."""
    at = on_head(species, -84, 30, 0.052 + max(0, room - 0.036))
    f = Matrix.Translation(at) @ Matrix.Rotation(rad(14), 4, "X") @ Matrix.Rotation(rad(-8), 4, "Z")
    rows = spline([(0, -0.170, 0, 0.003), (0, -0.130, 0.002, 0.013), (0, -0.060, 0.003, 0.024), (0, 0.020, 0.002, 0.033), (0, 0.060, 0, 0.030), (0, 0.074, 0, 0.010)], 2)
    parts = [tube([(x, y, z, q * (0.93 if i % 3 == 0 and i > 1 else 1)) for i, (x, y, z, q) in enumerate(rows)], 14, "carrot", ao=0.3)]
    for x, z, l in ((-0.030, 0.012, 0.080), (0.0, 0.036, 0.100), (0.026, 0.010, 0.085), (0.0, -0.012, 0.070)):
        parts.append(tube(spline([(x * 0.2, 0.066, z * 0.2, 0.006), (x * 0.8, 0.066 + l * 0.6, z * 0.9, 0.015), (x * 1.5, 0.066 + l, z * 1.6, 0.002)], 2), 6, "leaf", ao=0.3))
    add("Head", *(moved(p, f) for p in parts))


def sheep_cap(species, room):
    """A wolf in sheep's clothing: a woolly cap with a lamb's ears."""
    add("Head", head_shell(species, -12, 50, 0.026 + room, "shirt", ao=0.6)[0])
    inside = cap_of(-12, 46)
    curls(species, inside, 190, 0.049, 0.030 + room, "shirt", lambda d: 0)
    for s in (-1, 1):
        at = on_head(species, s * 76, 36, 0.020 + room)
        for color, k, back in (("shirt", 1.0, 0.0), ("pink", 0.62, -0.011)):
            add("Head", strand([(*(at + Vector((s * x, y + back, z))), w * k, h) for x, y, z, w, h in ((0.0, 0.0, 0.0, 0.022, 0.014), (0.060, -0.010, 0.000, 0.040, 0.017), (0.112, -0.020, -0.032, 0.040, 0.016), (0.142, -0.026, -0.078, 0.004, 0.004))],
                                at + Vector((0, 0.4, 0)), color, n=8, per=3, tones=(0, 0.05)))


def on_a_cord(color, r_=0.007):
    """A cord around the neck, down to a point on the chest."""
    ring = [Vector((0.150 * cos(a), 0.150 * sin(a) - 0.010 - 0.078 * max(0, -sin(a)) ** 3, 0.918 - 0.098 * max(0, -sin(a)) ** 2.2)) for a in (2 * pi * k / 32 for k in range(32))]
    add("Body", cuff(ring, r_, color, n=6, ao=0.2))
    return min(ring, key=lambda v: v.z)


def moon_pendant(species):
    at = on_a_cord("leather") + Vector((0, -0.014, -0.040))
    f = facing(at, (0, -1, 0.15), -0.5)  # a tube that thins out at both horns
    arc = [(*(f @ Vector((-0.027 * cos(rad(b)), 0.029 * sin(rad(b)), 0.004))), 0.0150 * cos(rad(b * 0.66)) ** 1.1 + 0.001) for b in range(-132, 133, 22)]
    add("Body", tube(arc, 12, "brass", flat=0.8, ao=0.1), ball(f @ Vector((0.010, 0.002, 0.004)), (0.008, 0.008, 0.008), 10, 7, "shine", ao=0))


def binoculars(species):
    at = on_a_cord("leather", 0.008) + Vector((0, -0.036, -0.030))
    for s in (-1, 1):
        x = at.x + s * 0.034
        add("Body", tube([(x, at.y, at.z + 0.044, 0.019), (x, at.y, at.z + 0.042, 0.024), (x, at.y, at.z + 0.026, 0.024), (x, at.y, at.z + 0.020, 0.021), (x, at.y - 0.002, at.z - 0.010, 0.030), (x, at.y - 0.002, at.z - 0.044, 0.033), (x, at.y - 0.002, at.z - 0.046, 0.026)], 16, "sole", ao=0.2, tone=0.10))
        for z, q in ((0.020, 0.0235), (-0.036, 0.0345)):
            add("Body", cuff([Vector((x + q * cos(a), at.y - (0.002 if z < 0 else 0) + q * sin(a), at.z + z)) for a in (2 * pi * k / 14 for k in range(14))], 0.004, "brass", n=5, ao=0))
    add("Body", tube([(at.x - 0.030, at.y, at.z + 0.004, 0.013), (at.x + 0.030, at.y, at.z + 0.004, 0.013)], 10, "sole", ao=0.2))


def round_glasses(species, face):
    x, z = {"cat": (0.128, 1.222), "rabbit": (0.128, 1.225), "wolf": (0.126, 1.232), "lynx": (0.130, 1.226)}[species]
    for s in (-1, 1):
        look = Vector((-s * 0.20, 1, 0)).normalized()
        side = look.cross(Vector((0, 0, 1)))
        c = face.ray_cast(Vector((s * x, 0, z)) - look * 0.6, look)[0] - look * 0.040
        ring = [c + side * 0.094 * cos(a) + Vector((0, 0, 0.100 * sin(a))) for a in (2 * pi * k / 24 for k in range(24))]
        add("Head", cuff(ring, 0.0095, "player2", n=5, ao=0))
        hinge = max(ring, key=lambda v: s * v.x)
        ear = face.ray_cast(HEAD + Vector((0, 0.02, 0.03)), Vector((s, 0, 0)))[0] + Vector((s * 0.012, 0, 0))
        mid = (hinge + ear) / 2 + Vector((s * 0.022, -0.020, 0))
        add("Head", tube(spline([(*hinge, 0.008), (*mid, 0.008), (*ear, 0.007)], 2), 6, "player2", ao=0))
        if s < 0:
            inner = max(ring, key=lambda v: v.x)
    a, b = inner, Vector((-inner.x, inner.y, inner.z))
    add("Head", tube(spline([(*a, 0.008), (0, a.y - 0.012, a.z + 0.016, 0.009), (*b, 0.008)], 3), 6, "player2", ao=0))


def crown_hair(species, down, lift=0.0):
    """The top of a head whose hat came off: a whorl of locks down to where the fringe starts."""
    add("Head", head_shell(species, -12, 90 - down, 0.018, "hair", ao=0.5)[0])  # seen below the smaller hats
    for k in range(13):
        a = 360 * k / 13 + 8
        e = down - 9 - 5 * (k % 3)
        rows = [(a + 30, 89, 0.034 + lift * 0.8, 0.026, 0.014), (a + 16, 68, 0.034 + lift, 0.050, 0.024), (a + 4, (68 + e) / 2, 0.030 + lift, 0.052, 0.024), (a - 6, e, 0.024 + lift * (0.4 + 0.5 * (k % 2)), 0.002, 0.002)]
        with under(TOP):
            add("Head", strand([(*on_head(species, *q[:3]), *q[3:]) for q in rows], HEAD, "hair"))
    with under(TOP):  # a few that won't lie down
        for a, e, l in ((-20, 80, 0.080), (50, 74, 0.066), (130, 76, 0.074), (200, 72, 0.060), (275, 75, 0.066)):
            p, out = on_head(species, a, e, 0.026 + lift), (on_head(species, a, e, 1) - on_head(species, a, e, 0)).normalized()
            way = (on_head(species, a - 12, e - 24) - on_head(species, a, e)).normalized()
            rows = [(p - way * 0.030, 0.020, 0.012), (p + way * 0.008 + out * 0.014, 0.024, 0.014), (p + way * l * 0.55 + out * 0.030, 0.017, 0.010), (p + way * l + out * 0.036, 0.001, 0.001)]
            add("Head", strand([(*q, w, h) for q, w, h in rows], HEAD, "hair", tone=0.05))


def bell_collar(species):
    """A sewn collar with a buckle at the back and a round bell."""
    at = lambda a, r, z: Vector(((0.172 + r) * cos(a), (0.160 + r) * sin(a) - 0.004, 0.922 + z - 0.024 * max(0, -sin(a))))
    ring = [at(2 * pi * k / 36, 0, 0) for k in range(36)]
    add("Body", cuff(ring, 0.022, "player2", flat=0.6, n=8, ao=0.4))
    for z in (-0.013, 0.013):
        stitched("Body", [at(2 * pi * k / 36, 0.0112, z) for k in range(36)], (0, 0, 1), "player2", closed=True)
    c = Vector((0, -0.196, 0.858))
    add("Body", ball(c, (0.034, 0.032, 0.034), 22, 14, "brass", ao=0.2))
    around = lambda z, r: [c + Vector(((0.034 + r) * cos(a), (0.032 + r) * sin(a), z)) for a in (2 * pi * k / 22 for k in range(22))]
    add("Body", cuff(around(0, 0.0005), 0.0042, "brass", n=6, ao=0, tone=-0.22))
    add("Body", tube([(c.x, c.y, c.z + 0.030, 0.010), (c.x, c.y, c.z + 0.042, 0.007), (c.x, c.y + 0.004, c.z + 0.050, 0.008)], 10, "brass", ao=0.2))
    skin = bvh(ball(c, (0.0345, 0.0325, 0.0345), 40, 26, "brass"))  # the slit, round at both ends
    add("Body", ribbon(skin, [((c.x + x, c.y - 0.1, c.z - 0.016), (0, 1, 0), (0, 0, 1), 0.0008) for x in (-0.018, -0.009, 0, 0.009, 0.018)], 0.005, "dark", sink=0.002, ao=0))
    for x in (-0.019, 0.019):
        p, normal = skin.ray_cast(Vector((c.x + x, c.y - 0.1, c.z - 0.016)), Vector((0, 1, 0)))[:2]
        add("Body", moved(ball((0, 0, 0), (0.0055, 0.0055, 0.0015), 10, 5, "dark", ao=0), facing(p, normal)))


def mouse(species):
    """A little friend asleep between the ears."""
    at = HEAD + skull(species)(Vector((0.10, -0.25, 1)).normalized())
    f = Matrix.Translation(at + Vector((0.060, 0.0, 0.060))) @ Matrix.Rotation(rad(-20), 4, "Z") @ Matrix.Scale(1.5, 4)
    parts = [ball((0, 0.015, 0.004), (0.044, 0.058, 0.040), 24, 15, "shirt"), ball((0, -0.045, 0.002), None, 22, 14, "shirt", shape=lambda d: Vector((0.031 * d.x * (1 - 0.35 * max(0, -d.y)), 0.040 * d.y, 0.029 * d.z * (1 - 0.35 * max(0, -d.y))))),
             ball((0, -0.086, 0.000), (0.0065, 0.006, 0.006), 8, 6, "pink", ao=0)]
    for s in (-1, 1):
        parts.append(ball((s * 0.031, -0.028, 0.030), (0.024, 0.009, 0.024), 14, 8, "shirt", rot=Matrix.Rotation(rad(s * 20), 3, "Y")))
        parts.append(ball((s * 0.031, -0.035, 0.030), (0.016, 0.006, 0.016), 12, 6, "pink", rot=Matrix.Rotation(rad(s * 20), 3, "Y"), ao=0))
        parts.append(tube([(s * 0.012, -0.0755, 0.010, 0.0012), (s * 0.017, -0.071, 0.0075, 0.0026), (s * 0.0225, -0.063, 0.010, 0.0012)], 5, "dark", ao=0))  # shut eyes
        parts.append(ball((s * 0.020, -0.058, -0.022), (0.010, 0.014, 0.008), 8, 6, "pink", ao=0))
    parts.append(tube(spline([(0, 0.066, -0.008, 0.007), (0.030, 0.092, -0.016, 0.006), (0.066, 0.078, -0.018, 0.005), (0.078, 0.040, -0.020, 0.003)], 3), 6, "pink", ao=0))
    for s in (-1, 1):  # whiskers
        for dz in (-0.004, 0.004):
            parts.append(tube([(s * 0.008, -0.080, -0.002 + dz * 0.5, 0.0009), (s * 0.034, -0.080, dz * 1.6, 0.0003)], 4, "dark", ao=0))
    with made_of("fur"):
        add("Head", *(moved(p, f) for p in parts))


# ------------------------------------------------------------------ who can wear what

def hats(index, species, face):
    """The headgear any of them can wear, made to measure: (what of the hair it replaces, how it is made)."""
    room = (0.004, 0.036, 0.004, 0.042, 0.006, 0.044, 0.030, 0.044)[index]  # what the hair under it needs
    return {
        "Straw": (TOP, lambda: straw_hat(species, room)),
        "Cap": (TOP | FRINGE, lambda: flat_cap(species, (0, 0.046, 0, 0.054, 0, 0.048, 0, 0.050)[index])),
        "Knit": (TOP, lambda: knitted_hat(species, (0.014, 0.036, 0.008, 0.042, 0, 0.044, 0.042, 0.046)[index])),
        "Scarf": (TOP | NAPE, lambda: headscarf(species, (0.034, 0, 0.012, 0.066, 0.034, 0.070, 0.056, 0.060)[index])),
        "Daisies": (BAND, lambda: wreath(species, 0.066 if index == 6 else room)),
        "Clover": (BAND, lambda: wreath(species, max(room, 0.036) + 0.012, clover)),
        "Feathers": (BAND, lambda: feather_band(species, 0.066 if index == 6 else room)),
        "Carrot": (0, lambda: tucked_carrot(species, room)),
        "Sheep": (TOP, lambda: sheep_cap(species, (0.014, 0.036, 0.008, 0.042, 0, 0.044, 0.042, 0.046)[index])),
        "Moon": (0, lambda: moon_pendant(species)),
        "Binoculars": (0, lambda: binoculars(species)),
        "Glasses": (0, lambda: round_glasses(species, face)),
        "Bell": (0, lambda: bell_collar(species)),
        "Mouse": (0, lambda: mouse(species)),
        "": (0, None),
    }


# By model: features of its own, then what a look chooses between, in the order of the names in src/qcmp/Look.cs. Hair says
# where it takes the place of the fur, an outfit whether the feet are bare.
CAST = [
    (None, [(cat_male_hair, [ON_TOP]), (cat_crest, []), (cat_pompadour, [ON_TOP, ON_BACK]), (cat_mop, ALL_OVER), (None, [])],
     [tabby, tuxedo, calico, siamese], [(dungarees, True), (oilskin, False), (fisher_jumper, False)], ["Straw", "", "Cap", "Knit", "Glasses", "Bell", "Mouse"]),
    (None, [(cat_female_hair, ALL_OVER), (cat_ponytail, ALL_OVER), (cat_plaits, ALL_OVER), (cat_pixie, ALL_OVER), (None, [])],
     [ginger, tuxedo, calico, siamese], [(pinafore, True), (oilskin, False), (berry_picker, False)], ["Scarf", "", "Straw", "Daisies", "Glasses", "Bell", "Mouse"]),
    (None, [(rabbit_male_hair, [ON_TOP]), (rabbit_curls, [ON_TOP, ON_BACK]), (rabbit_sweep, [ON_TOP]), (rabbit_topknot, [ON_TOP, ON_BACK]), (None, [])],
     [plain, dutch, english_spot, siamese], [(waistcoat, True), (hoodie, True), (beekeeper, False)], ["Cap", "", "Straw", "Glasses", "Carrot", "Clover"]),
    (None, [(rabbit_female_hair, ALL_OVER), (rabbit_buns, ALL_OVER), (rabbit_waves, ALL_OVER), (rabbit_ringlets, ALL_OVER), (None, [])],
     [plain, dutch, english_spot, siamese], [(summer_dress, False), (garden_apron, False), (cardigan, False)], ["Daisies", "", "Scarf", "Glasses", "Carrot", "Clover"]),
    (straw_chewer, [(wolf_male_hair, [ON_TOP]), (wolf_mane, ALL_OVER), (wolf_spikes, [ON_TOP, ON_BACK]), (wolf_braid, [ON_TOP, ON_BACK]), (None, [])],
     [plain, plain, black_wolf, red_wolf], [(checked_shirt, False), (sheepskin_jacket, False), (smiths_apron, False)], ["Knit", "", "Cap", "Glasses", "Sheep", "Moon"]),
    (None, [(wolf_female_hair, ALL_OVER), (wolf_cut, ALL_OVER), (wolf_ponytail, ALL_OVER), (wolf_crown_braid, ALL_OVER), (None, [])],
     [plain, plain, black_wolf, red_wolf], [(hooded_cape, True), (sheepskin_jacket, False), (folk_dress, False)], ["", "Straw", "Knit", "Daisies", "Sheep", "Moon"]),
    (lynx_face, [(lynx_male_hair, ALL_OVER), (lynx_crop, [ON_TOP, ON_BACK]), (lynx_dreadlocks, ALL_OVER), (lynx_bun, ALL_OVER), (None, [])],
     [spotted_lynx, plain, snow_lynx, striped_lynx], [(padded_waistcoat, True), (parka, False), (backpacker, True)], ["", "Knit", "Cap", "Glasses", "Feathers", "Binoculars"]),
    (lynx_face, [(lynx_female_hair, ALL_OVER), (lynx_long, ALL_OVER), (lynx_puffs, ALL_OVER), (lynx_asymmetric, ALL_OVER), (None, [])],
     [spotted_lynx, plain, snow_lynx, striped_lynx], [(poncho, False), (parka, False), (forest_tunic, False)], ["", "Knit", "Scarf", "Daisies", "Feathers", "Binoculars"]),
]
# Ears, tail, which place of the coat a lock of fur belongs to, and the fur itself: count, length, width, lift, rise.
SPECIES = {
    "cat": (cat_ears, cat_tail, cat_coat, (360, 0.090, 0.020, 0.007, 0.006)),
    "rabbit": (rabbit_ears, rabbit_tail, rabbit_coat, (300, 0.105, 0.025, 0.009, 0.009)),
    "wolf": (None, None, None, None),  # of clay
    "lynx": (lynx_ears, lynx_tail, lynx_coat, (300, 0.105, 0.025, 0.010, 0.012)),
}
PAWS = {"lynx": 1.18}  # stronger ones


def model(index):
    """Fills PARTS with one model's parts. Returns its species and what each accessory covers."""
    species = list(SPECIES)[index // 2]
    features, hairs, coats, outfits, accessories = CAST[index]
    ears, tail, coat_, fur = SPECIES[species]
    PARTS.clear()
    HAIRDOS.clear()
    global IN_CLAY
    IN_CLAY = in_clay = species in CLAY
    shapes.FINE = 1.6 if in_clay else 1.0
    face, lump = clay_head(species) if in_clay else (None, None)
    face = face or head(species, coat_ if species == "cat" else None)
    (clay_arms if in_clay else paws)(species)
    neck(species)
    clay_tail(species) if in_clay else tail()
    clay_eyes(lump, species, index % 2 == 1) if in_clay else eyes(face, species, index % 2 == 1)
    clay_ears(species, [k for k, (make, _) in enumerate(hairs) if not make]) if in_clay else ears(index % 2 == 0)
    if features:
        features(face)
    if in_clay:
        with only("hair", *(k for k, (make, _) in enumerate(hairs) if not make)), under(TOP):
            clay_crown(species)
    else:
        coat(face, lambda d: any(place(d) for place in ALL_OVER), *fur, coat_)
    for place in ALL_OVER if not in_clay else ():  # fur for the hair that leaves this place free
        with only("hair", *(k for k, (_, covered) in enumerate(hairs) if place not in covered)), under(TOP if place is ON_TOP else 0):
            coat(face, lambda d: not place(d), *fur, coat_)
    for k, make in enumerate(coats):
        with only("coat", k), made_of("all plain" if in_clay else None):
            make(face)
    for k, (make, _) in enumerate(hairs):
        with only("hair", k):
            if make:
                make()
    with only("outfit", *(k for k, (_, bare) in enumerate(outfits) if bare)):
        (clay_feet if in_clay else bare_feet)(species)
        if species == "lynx":
            lynx_leg_spots()
    for k, (make, _) in enumerate(outfits):
        with only("outfit", k):
            make()
    covers = []
    for k, name in enumerate(accessories):
        cover, make = hats(index, species, face)[name]
        covers.append(cover)
        if in_clay and cover == BAND:
            for h in range(len(hairs)):
                global BAND_ON
                BAND_ON = bvh(*(p for (pivot, g), ps in PARTS.items() if pivot == "Head" and (g[0] == "always" or g[:2] == ("hair", 1 << h)) for p in ps))
                with only("hair", h), under(BAND * WITH):
                    make()
            BAND_ON = None
            continue
        with only("accessory", k):
            if make:
                make()
    if in_clay:
        caps = [k for k, cover in enumerate(covers) if cover & TOP and cover & FRINGE]  # their peak takes the room of the fringe
        others = [k for k, cover in enumerate(covers) if cover & TOP and not cover & FRINGE]
        for worn, shown in ((others, TOP * WITH | FRINGE), (caps, FRINGE * WITH)):
            room = room_in_hats(worn)
            for (_, which, _), h in HAIRDOS if worn else ():
                with only("hair", *(k for k in range(len(hairs)) if which >> k & 1)), under(shown):
                    h.under_hats(room)
    else:
        tuck_in(covers)
    return species, covers


def tuck_in(covers):
    """Presses the hair that shows under a hat down to where it stays inside of it. harness/avatarcheck looks at the result."""
    middle, step = Vector((0, 0, 1.23)), rad(6.5)
    for k, cover in enumerate(covers):
        hat = PARTS.get(("Head", ("accessory", 1 << k, 0)))
        if not hat or not cover & TOP:
            continue
        tree = bvh(*([p for p in hat if len(p.verts) > 200] or hat))  # without bows: hair must not show between them and the hat

        def far(d):
            best, at = 0, 0
            while (hit := tree.ray_cast(middle + d * at, d)[3]) is not None:
                best = at + hit
                at = best + 1e-4
            return best
        for (pivot, (slot, _, hides)), parts in PARTS.items():
            if slot != "hair" or pivot != "Head" or hides & cover:
                continue
            for v in (v for p in parts for v in p.verts):
                d = (v - middle).normalized()
                edge = far(d) - 0.007
                if edge < 0 or (v - middle).length < edge:
                    continue
                side = Vector((0, 0, 1)).cross(d).normalized() * step
                down = side.cross(d)
                if all(far((d + t).normalized()) for t in (side, -side, down if down.z < 0 else -down)):  # not just coming out at the edge
                    v.xyz = middle + d * edge


# ------------------------------------------------------------------ export

def texture(coat):
    """RGB bytes, first row at the bottom (v = 0): one ramp per colour, ROW_H pixels tall so rows don't bleed."""
    data = bytearray()
    for name in ROWS:
        lo, mid, hi = coat.get(name) or RAMPS[name]
        line = bytearray()
        for i in range(TEX_W):
            u = i / (TEX_W - 1)
            a, b, t = (lo, mid, u * 2) if u < 0.5 else (mid, hi, u * 2 - 1)
            line += bytes(round(255 * (x + (y - x) * t)) for x, y in zip(a, b))
        data += line * ROW_H
    return bytes(data)


def material(name):
    """Grey: render_avatars.py gives each avatar its painted texture."""
    m = bpy.data.materials.new(name)
    m.use_nodes = m.use_backface_culling = True  # as in the game
    m.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.8
    return m


def unity(p):
    return (-p.x, p.z, -p.y)


def hidden(me, tree):
    """The faces nobody will miss: from all over them, all but a sliver of the ways out is blocked by the tree, which moves
    along with them. The undersides of fur, the body under its clothes..."""
    out = set()
    for f in me.polygons:
        n, c = f.normal, f.center  # triangles
        t = n.orthogonal().normalized()
        b = n.cross(t)
        ways = [t * x + b * y + n * z for x, y, z in RAYS]
        p0, p1, p2 = (me.vertices[v].co.lerp(c, 0.1) for v in f.vertices)
        k = min(12, 1 + int(max((p0 - p1).length, (p1 - p2).length, (p2 - p0).length) / 0.010))  # a spot every centimetre
        spots = [p0 + (p1 - p0) * (a / k) + (p2 - p0) * (e / k) for a in range(k + 1) for e in range(k + 1 - a)]
        for p in spots:
            free = (w for w in ways if tree.ray_cast(p + n * 0.0003, w)[0] is None)
            if all(next(free, None) for _ in range(int(0.04 * len(ways)) + 1)):
                break
        else:
            out.add(f.index)
    return out


def mesh_record(me, skip):
    """What is left of a mesh: three corners for each triangle, (position * 2048, normal * 127, tone * 63, row, kind, chart, x, y)
    in Unity's axes, the last two in metres on the unrolled chart. Coarser than a byte allows, because it can't be seen and
    makes the file a fifth smaller."""
    normals, uvs, tones = me.corner_normals, me.uv_layers[0].data, me.attributes["tone"].data
    row, kind, chart = (me.attributes[k].data for k in ("row", "kind", "chart"))
    corners = []
    for t in me.polygons:
        if t.index in skip:
            continue
        a, b, c = t.loop_indices
        p, q, w = (Vector([round(x * 2048) for x in me.vertices[me.loops[li].vertex_index].co]) for li in (a, b, c))
        if (q - p).cross(w - p).dot(normals[a].vector + normals[b].vector + normals[c].vector) <= 0:
            continue  # nothing left of it once rounded, or a sliver that rounding turned over
        for li in (a, c, b):  # Unity's axes are mirrored, so the winding turns around
            v = me.loops[li].vertex_index
            corners.append((*(round(x * 2048) for x in unity(me.vertices[v].co)), *(round(x * 127) for x in unity(normals[li].vector)),
                            round(tones[v].value * 63), row[t.index].value, kind[t.index].value, chart[t.index].value, *uvs[li].uv))
    return corners


ATLAS, CELL, PAD = 1024, 8, 2
FINE = ("ArmL", "ArmR", "Thumb")  # twice as many texels a metre: they fill the screen in first person


def charts_of(corners):
    """The charts of a mesh: key -> [least x, least y, most x, most y]. Locks of fur with about the same tone share one."""
    key, boxes, tone = {}, {}, {}
    for c in corners:
        tone.setdefault(c[9], []).append(c[6])
    for c in corners:
        n = c[9]
        k = key.setdefault(n, ("pool", c[7], round(sum(tone[n]) / len(tone[n]) / 7)) if n & 1 else n)
        b = boxes.setdefault(k, [9e9, 9e9, -9e9, -9e9])
        b[:] = min(b[0], c[10]), min(b[1], c[11]), max(b[2], c[10]), max(b[3], c[11])
    return key, boxes


def shelved(sizes, wide):
    """Rectangles on shelves no wider than that: (places, height, width used)."""
    at, x, y, high, used = {}, 0, 0, 0, 0
    for k, (w, h) in sorted(sizes.items(), key=lambda q: (-q[1][1], -q[1][0], str(q[0]))):
        if x + w > wide:
            x, y, high = 0, y + high, 0
        at[k] = (x, y)
        x, high, used = x + w, max(high, h), max(used, x + w)
    return at, y + high, used


def atlas(meshes, together):
    """Gives each mesh (pivot, corners) its place in the texture of its species, so that no two that can show together
    overlap; the most texels a metre that fit. Returns the records: (vertices, triangles, texels a metre / 4)."""
    rolled = [charts_of(corners) for _, corners in meshes]

    def laid_out(dense):
        blocks = []
        for (pivot, _), (_, boxes) in zip(meshes, rolled):
            k = dense * (2 if pivot in FINE else 1)
            sizes = {c: (math.ceil(min((b[2] - b[0]) * k, ATLAS - 2 * PAD)) + 2 * PAD, math.ceil((b[3] - b[1]) * k) + 2 * PAD) for c, b in boxes.items()}
            widest = max(w for w, _ in sizes.values())
            best = None
            for wide in sorted({max(widest, w) for w in range(64, ATLAS + 1, 32)}):
                at, high, used = shelved(sizes, wide)
                cells = (-(-used // CELL), -(-high // CELL))
                cost = cells[0] * cells[1] * (1 + 0.02 * max(cells) / min(cells))
                if best is None or cost < best[0]:
                    best = (cost, at, cells)
            blocks.append(best)
        size, rows = ATLAS // CELL, ATLAS // CELL
        places = [None] * len(meshes)
        for i in sorted(range(len(meshes)), key=lambda i: -blocks[i][0]):
            w, h = blocks[i][2]
            taken = np.zeros((rows + 1, size + 1), np.int32)
            for j, p in enumerate(places):
                if p and together(i, j):
                    taken[p[1] + 1:p[1] + 1 + blocks[j][2][1], p[0] + 1:p[0] + 1 + blocks[j][2][0]] = 1
            if h > rows or w > size:
                return None
            total = taken.cumsum(0).cumsum(1)
            free = total[h:, w:] - total[:-h, w:] - total[h:, :-w] + total[:-h, :-w] == 0
            spots = np.argwhere(free)
            if not len(spots):
                return None
            places[i] = (int(spots[0][1]), int(spots[0][0]))
        return blocks, places
    lo, hi, best = 100, 480, None
    while hi - lo > 6:
        dense = (lo + hi) // 2
        made = laid_out(dense)
        if made:
            lo, best = dense, (dense, *made)
        else:
            hi = dense
    dense, blocks, places = best
    out = []
    for (pivot, corners), (key, boxes), (_, at, _), place in zip(meshes, rolled, blocks, places):
        k = dense * (2 if pivot in FINE else 1)
        drawn, seen, order, idx = set(), {}, [], []
        for t in range(0, len(corners), 3):
            tri = []
            for c in corners[t:t + 3]:
                n = key[c[9]]
                b = boxes[n]
                squeeze = min(1, (ATLAS - 2 * PAD) / max(1e-6, (b[2] - b[0]) * k))
                tri.append((round(4 * (place[0] * CELL + at[n][0] + PAD + (c[10] - b[0]) * k * squeeze)), round(4 * (place[1] * CELL + at[n][1] + PAD + (c[11] - b[1]) * k))))
            pooled = corners[t][9] & 1
            again = pooled and tuple(tri) in drawn
            drawn.add(tuple(tri))
            for c, uv in zip(corners[t:t + 3], tri):
                v = (*c[:6], *uv, *((0, 0, 255) if again else c[6:9]))  # 255: another lock paints it
                if v not in seen:
                    seen[v] = len(order)
                    order.append(v)
                idx.append(seen[v])
        out.append((tuple(order), tuple(idx), round(k / 4)))
    print(f"atlas: {dense} texels a metre")
    return out


def as_mod_shows(name, rec):
    """A mesh made from a record, so that the renders show what the game gets."""
    order, idx, _ = rec
    back = lambda a: Vector((-a[0], -a[2], a[1]))
    me = bpy.data.meshes.new(name)
    me.from_pydata([back(v[:3]) / 2048 for v in order], [], [(idx[t], idx[t + 2], idx[t + 1]) for t in range(0, len(idx), 3)])
    uv = me.uv_layers.new(name="UVMap").data
    for l in me.loops:
        u, v = order[l.vertex_index][6:8]
        uv[l.index].uv = u / 4 / ATLAS, v / 4 / ATLAS
    me.normals_split_custom_set_from_vertices([back(v[3:6]).normalized() for v in order])
    me.materials.append(None)
    return me


def packed(records):
    """The meshes' numbers, sorted by kind so they compress well: each is stored as its difference from the one before,
    all low bytes, then all high bytes; an index as how far it lies behind the highest one so far."""
    columns = [[] for _ in range(12)]
    for order, idx, _ in records:
        last = (0,) * 11
        for v in order:
            for k in range(11):
                columns[k].append(v[k] - last[k])
            last = v
        top = 0
        for i in idx:
            columns[11].append(top - i)
            top += i == top
    out = bytearray(b"".join(struct.pack("<HIH", len(o), len(i), d) for o, i, d in records))
    for k, c in enumerate(columns):
        out += bytes(x & 255 for x in c)
        if k in (0, 1, 2, 6, 7, 11):
            out += bytes(x >> 8 & 255 for x in c)
    return bytes(out)


def shown_with(a, b):
    """Whether the group b is on show whenever a is."""
    return (b[0] == "always" or b[0] == a[0] and a[1] & ~b[1] == 0) and b[2] & ~a[2] == 0


ROOM = 0.02 * 2048  # looking for other layers this near is enough: further ones are out of LIGHTER's reach
LIGHTER = 0.008  # how far the lighter meshes may be off, in metres
MESHES = []  # (pivot, mesh_record), of both models of a species


def build(index, cache):
    """One model as plain data; its pieces name their meshes by their place in MESHES."""
    species, covers = model(index)
    joints = {**PIVOTS, "EarL": ("Head", EARS[species]), "EarR": ("Head", Vector((-EARS[species].x, *EARS[species].yz)))}
    print_of = lambda parts: hash(tuple(tuple(round(c, 5) for c in v) for p in parts for v in p.verts))
    pieces = []
    for (pivot, group), parts in PARTS.items():
        twin = PARTS.get((pivot[:-1] + "L", group), []) if pivot[-1] == "R" else []
        flip = len(twin) == len(parts) and all(p.twin is q for p, q in zip(parts, twin))  # the left one, mirrored
        from_ = pivot[:-1] + "L" if flip else pivot
        parts = twin if flip else parts
        beside = [p for (k, g), ps in PARTS.items() if k == from_ and g != group and shown_with(group, g) for p in ps]
        near = [p for (k, g), ps in PARTS.items() if k == "Body" and shown_with(group, g) for p in ps] if group[0] == "outfit" and pivot[:3] in ("Leg", "Arm") else []
        key = (from_, print_of(parts), print_of(beside), print_of(near), tuple(c for p in parts for c in p.colors))
        if key not in cache:
            bm = painted(parts, beside + near, ROWS, kind_of)
            assert all(len(e.link_faces) % 2 == 0 for e in bm.edges) and bm.calc_volume(signed=True) > 0, f"{pivot} {group}: not closed shells facing outwards"
            bmesh.ops.translate(bm, vec=-joints[from_][1], verts=bm.verts)
            bmesh.ops.triangulate(bm, faces=bm.faces)
            me = bpy.data.meshes.new(from_)
            bm.to_mesh(me)
            bm.free()
            soft, chart = [Vector(d.vector) for d in me.attributes["soft"].data], me.attributes["chart"].data
            own = [Vector(n.vector) for n in me.corner_normals]
            normals = list(own)
            for f in me.polygons:
                for l in f.loop_indices:
                    below = soft[me.loops[l].vertex_index]
                    n = below if chart[f.index].value & 2 else own[l] * 0.2 + below * 0.8 if below.length > 0 else own[l]
                    normals[l] = n.normalized() if n.dot(f.normal) > 0.02 else Vector(f.normal)  # a lock's hidden underside
            me.normals_split_custom_set(normals)
            # Its own triangles: a tree of its quads would fold them the other way and hide them from themselves.
            own = Part([v.co.copy() for v in me.vertices], [tuple(f.vertices) for f in me.polygons], "fur")
            gone = hidden(me, bvh(own, *(moved(p, Matrix.Translation(-joints[from_][1])) for p in beside)))
            cache[key] = len(MESHES)
            MESHES.append((from_, mesh_record(me, gone)))
            bpy.data.meshes.remove(me)
        crown = 0
        if pivot == "Head":
            hit = bvh(*PARTS[pivot, group]).ray_cast(Vector((0.06, -0.14, 3)), Vector((0, 0, -1)))[0]
            crown = max(0, hit.z - joints["Head"][1].z) if hit and hit.z > 1.3 else 0
        pieces.append((pivot, cache[key], flip, SLOTS.index(group[0]), group[1], group[2], crown))
    top = max(v.z for (_, g), parts in PARTS.items() if g[0] == "always" for p in parts for v in p.verts)
    return {"rgb": texture(COATS[index]), "height": top, "covers": covers, "joints": {n: (p, tuple(at)) for n, (p, at) in joints.items()}, "pieces": pieces}


def shows(piece, covers, hair=0, coat=0, outfit=0, accessory=0):
    """As Look.Shows in src/qcmp/Look.cs."""
    _, _, _, slot, options, hides, _ = piece
    return options >> (0, hair, coat, outfit, accessory)[slot] & 1 and not hides & 15 & covers[accessory] and (hides < 16 or hides >> 4 & covers[accessory])


def rooms(together):
    """For each mesh, by part and place, how far a corner may move (in the corners' unit) without coming through what is
    worn over or under it in another colour or material: a third of the way there, so that both may move."""
    trees = []
    for _, corners in MESHES:
        points = [Vector(c[:3]) for c in corners]
        trees.append(BVHTree.FromPolygons(points, [(i, i + 1, i + 2) for i in range(0, len(points), 3)]))
    made = []
    for i, (pivot, corners) in enumerate(MESHES):
        near = [j for j, (p, _) in enumerate(MESHES) if p == pivot and (j == i or together(i, j))]
        room = {}
        for c in corners:
            if c[9] & 1 or (c[9], c[:3]) in room:
                continue
            if c[9] & 2:  # clay is finished as it is
                room[c[9], c[:3]] = -1
                continue
            gaps = [d for j in near for _, _, t, d in trees[j].find_nearest_range(Vector(c[:3]), ROOM) if MESHES[j][1][t * 3][7:9] != c[7:9] and (j != i or MESHES[j][1][t * 3][9] != c[9])]
            if gaps:
                room[c[9], c[:3]] = max(min(gaps) / 3, 1)
        made.append(room)
    return made


def main():
    """avatars.bin, zlib-compressed, little endian: u8 palette width, u8 height, u16 texture size, u8 models, u16 meshes;
    u8 colour rows, their names from the bottom of the palette up; u8 materials and their names; the meshes (packed), each
    stored once; then for each model its palette (RGB24), f32 height, u8 joints with (name, parent, f32x3 place under the parent), u8 accessories with what each covers
    (u8), u8 pieces with (u8 joint, u16 mesh, u8 1 = its mirror image, u8 slot, u16 options, u8 what hides it and, times 16, what it only shows with, f32 how high
    above the neck a hand lies on it, 0 = not on top of the head). Texts have a u8 length.

    Each species is built by a Blender of its own, all at the same time. `-- cat` rebuilds only the cat and takes the others
    from the last time."""
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    store = lambda species: os.path.join(tempfile.gettempdir(), f"qcmp-avatar-{species}.pickle")
    if args[:1] == ["model"]:
        made = build(int(args[1]), {})
        with open(args[2], "wb") as f:
            pickle.dump((made, MESHES), f)
        return
    if args[:1] == ["one"]:
        first = list(SPECIES).index(args[1]) * 2
        made = []
        with tempfile.TemporaryDirectory() as folder:  # the two models at the same time; what they share is kept once
            files = [os.path.join(folder, str(k)) for k in (0, 1)]
            for one in [subprocess.Popen([bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1", "-P", os.path.abspath(__file__), "--", "model", str(first + k), files[k]]) for k in (0, 1)]:
                if one.wait():
                    sys.exit(1)
            at = {}
            for file in files:
                with open(file, "rb") as f:
                    m, meshes = pickle.load(f)
                for mesh in meshes:
                    if (key := pickle.dumps(mesh)) not in at:
                        at[key] = len(MESHES)
                        MESHES.append(mesh)
                m["pieces"] = [(p[0], at[pickle.dumps(meshes[p[1]])], *p[2:]) for p in m["pieces"]]
                made.append(m)
        uses = [[(n, p[3], p[4]) for n, m in enumerate(made) for p in m["pieces"] if p[1] == i] for i in range(len(MESHES))]
        together = lambda i, j: any(m == n and (s != t or not s or a & b) for m, s, a in uses[i] for n, t, b in uses[j])
        # Less where it is looked at, or seen from close by.
        limit = lambda pivot: LIGHTER * (0.12 if args[1] in CLAY else 1) * (0.25 if "Eyes" in pivot else 0.5 if pivot in FINE or pivot == "Head" else 1)
        python = glob.glob(os.path.join(os.path.dirname(bpy.app.binary_path), "*", "python", "bin", "python.exe"))[0]
        made_lighter = subprocess.run([python, os.path.join(HERE, "lighter.py")], input=pickle.dumps([(c, limit(p), r) for (p, c), r in zip(MESHES, rooms(together))]), stdout=subprocess.PIPE, check=True)
        records = atlas([(p, c) for (p, _), c in zip(MESHES, pickle.loads(made_lighter.stdout))], together)
        for m in made:
            m["pieces"] = [(p[0], records[p[1]], *p[2:]) for p in m["pieces"]]
        with open(store(args[1]), "wb") as f:
            pickle.dump(made, f)
        return
    asked = [a for a in args if a in SPECIES] or list(SPECIES)
    running = [subprocess.Popen([bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1", "-P", os.path.abspath(__file__), "--", "one", s],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for s in asked]
    for s, one in zip(asked, running):
        out = one.communicate()[0]
        if one.returncode:
            sys.exit(f"{s}:\n{out}")
        print(s, *(l for l in out.splitlines() if l.startswith("atlas")))
    made = []
    for s in SPECIES:
        with open(store(s), "rb") as f:
            made += pickle.load(f)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    records, meshes, models = {}, [], bytearray()
    text = lambda s: bytes((len(s),)) + s.encode()
    for index, (title, m) in enumerate(zip(MODELS, made)):
        mat = material(title)
        group = bpy.data.collections.new(title)
        bpy.context.scene.collection.children.link(group)
        names, empties = list(m["joints"]), {}
        models += m["rgb"] + struct.pack("<f", m["height"]) + bytes((len(names),))
        for name, (parent, at) in m["joints"].items():
            place = Vector(at) - (Vector(m["joints"][parent][1]) if parent else Vector())
            models += text(name) + text(parent) + struct.pack("<3f", *unity(place))
            ob = empties[name] = bpy.data.objects.new(f"{name}.{index}", None)
            ob.empty_display_size = 0.05
            group.objects.link(ob)
            ob.parent, ob.location = empties.get(parent), place
        models += bytes((len(m["covers"]), *m["covers"], len(m["pieces"])))
        for k, (pivot, rec, flip, *rest) in enumerate(m["pieces"]):
            if rec not in records:
                records[rec] = len(records)
                meshes.append(as_mod_shows(f"{pivot} {len(records)}", rec))
            models += struct.pack("<BHBBHBf", names.index(pivot), records[rec], flip, *rest)
            ob = bpy.data.objects.new(f"{pivot}.{k}.{index}", meshes[records[rec]])  # render_avatars.py goes by the names
            group.objects.link(ob)
            ob.parent, ob.scale.x = empties[pivot], -1 if flip else 1
            ob.material_slots[0].link, ob.material_slots[0].material = "OBJECT", mat
            ob.hide_render = not shows(m["pieces"][k], m["covers"])
            ob.hide_set(ob.hide_render)
        tris = sum(len(p[1][1]) // 3 for p in m["pieces"] if p[0] not in ("HappyEyes", "SadEyes", "Thumb") and shows(p, m["covers"]))
        print(f"{title}: {tris} triangles, {len(m['pieces'])} pieces, {m['height']:.2f} m")
        if "-v" in args:
            for p in m["pieces"]:
                print(f"   {len(p[1][1]) // 3:5d} {p[0]:9s} {SLOTS[p[3]]} {p[4] if p[3] else '':b} {p[5] or ''}" if p[3] else f"   {len(p[1][1]) // 3:5d} {p[0]}")
    raw = struct.pack("<BBHBHB", TEX_W, ROW_H * len(ROWS), ATLAS, len(MODELS), len(records), len(ROWS)) + b"".join(map(text, ROWS)) + bytes((len(KINDS),)) + b"".join(map(text, KINDS)) + packed(records) + models
    data = zlib.compress(raw, 9)
    with open(BIN, "wb") as f:
        f.write(data)
    print(f"avatars.bin: {len(data)} bytes ({len(raw)} unpacked), {len(records)} meshes")
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, "avatars.blend"), compress=True)


if __name__ == "__main__":
    main()

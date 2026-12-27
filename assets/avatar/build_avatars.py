"""Builds the farm animals other players see: cat, rabbit, wolf and lynx, each in a male and a female version.
Original work, made from scratch by this script.

    blender -b --factory-startup -P assets/avatar/build_avatars.py

writes assets/avatar/avatars.blend (not in the repository; a collection per model, an object per pivot) and src/qcmp/avatars.bin (what the mod
embeds). render_avatars.py draws them in the mod's own poses; harness/avatarcheck checks the data without the game.
Why they look so: STYLE.md.

Blender space: metres, Z up, they look at -Y, so their right hand is at -X. Unity = (-x, z, -y).
"""
import contextlib
import functools
import glob
import inspect
import math
import os
import pickle
import random
import struct
import subprocess
import sys
import tempfile
import time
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
from shapes import (Part, ball, bvh, creased, decal, ellipse, facing, flat_shape, joined, kept, lock, loft, mirrored, moved, oval, painted, ribbon,  # noqa: E402
                    RAYS, sculpted, spline, strand, Target, tube, turned, ways_out)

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
    # Shown one at a time: open eyes, or eyes shut in joy or sorrow.
    "Eyes": ("Head", Vector((0, 0, 0.93))), "HappyEyes": ("Head", Vector((0, 0, 0.93))), "SadEyes": ("Head", Vector((0, 0, 0.93))),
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
# shown for (a bit each), and what hides it: a hat covers the TOP of the hair, a cap also its FRINGE, a headscarf what is
# gathered at the NAPE. What is laid on each hairstyle (wreaths, the mouse, the carrot) has a bit of its own, BAND or another one
# that no hat of that model uses.
SLOTS = ["always", "hair", "coat", "outfit", "accessory"]
TOP, FRINGE, NAPE, BAND = 1, 2, 4, 8
WITH = 16  # times one of these: only on show when that is covered
ALWAYS = ("always", 0xFFFF, 0)
GROUP = ALWAYS
PARTS = {}  # (pivot, group) -> parts


LEAN = False  # fewer triangles, no stitches


def few(n, lean):
    return lean if LEAN else n


def lean(outfit):
    """Decorates an outfit that is made of fewer triangles."""
    @functools.wraps(outfit)
    def made():
        global LEAN
        LEAN, shapes.FINE, clay.COARSE, was = True, 1.0, 2.5, shapes.FINE
        outfit()
        LEAN, shapes.FINE, clay.COARSE = False, was, 1.0
    return made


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
    return {"cat": (0.325, 0.268, 0.262, 0.08, 0.06, 0.292, 2.20), "rabbit": (0.300, 0.278, 0.262, 0.13, 0.06, 0.290, 2.16),
            "wolf": (0.322, 0.285, 0.258, 0.07, 0.05, 0.298, 2.12), "lynx": (0.320, 0.270, 0.262, 0.09, 0.06, 0.292, 2.20)}[species]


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


def leaf(l, w, t=0.0):
    return lambda a: (l * cos(a) - t * w * sin(a), w * sin(a) * (1 - 0.35 * cos(a)) + t * l * cos(a))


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


def carrot(at, size, turn=0.0):
    """The top of a carrot sticking out of a pocket."""
    f, root, green = Matrix.Translation(at) @ Matrix.Rotation(turn, 4, "Y"), clay.Clay(0.0035), clay.Clay(0.0028)
    put = lambda *rows: [(*(f @ (Vector(q[:3]) * size)), q[3] * size, q[4] * size) for q in rows]
    root.sweep(put((0, 0, -0.026, 0.022, 0.018), (0, 0, 0.000, 0.028, 0.023), (0, 0, 0.014, 0.024, 0.020)))
    for x, l, lean in ((-0.018, 0.052, -0.022), (0.0, 0.066, 0.0), (0.02, 0.050, 0.024)):
        green.sweep(put((x * 0.4, -0.002, 0.024, 0.006, 0.006), (x * 1.0, -0.005, 0.026 + l * 0.45, 0.0125, 0.009), (x * 1.2 + lean * 0.7, -0.008, 0.026 + l * 0.8, 0.010, 0.007), (x * 1.2 + lean, -0.009, 0.026 + l, 0.004, 0.004)), f @ Vector((0, 0.3, 0.03)), 0.003, least=0.003)
    parts = [root.part("carrot", 0.0001, ao=0.3, smooth=0.0006), green.part("leaf", 0.00006, ao=0.3, smooth=0.0006)]
    for p in parts:
        p.kind = None
    return parts


# ------------------------------------------------------------------ bodies and clothes

TORSO = [(0.55, 0.246, 0.221, -0.015), (0.62, 0.240, 0.216, -0.014), (0.70, 0.221, 0.196, -0.006), (0.78, 0.202, 0.172, 0.0),
         (0.85, 0.176, 0.146, 0.0), (0.91, 0.130, 0.115, 0.0), (0.955, 0.085, 0.085, 0.0)]


def torso_rings(n, per, lift=0.0, lo=0.0, hi=9.0):
    return [oval((0, cy, z), rx + lift, ry + lift, n, 2.2) for z, rx, ry, cy in spline(TORSO, per) if lo <= z <= hi]


SMOOTH = bvh(loft(torso_rings(72, 8), "shirt"))


def counted(color, per):
    """A color function that counts rings, for a part with that many times as many."""
    return (lambda i, j: color(i // per, j)) if callable(color) else color


def top(color, n=None):
    """color: a name, or f(half a ring of TORSO, segment)."""
    add("Body", loft(creased(torso_rings(n or few(40, 28), few(4, 2)), 0.0045, seed=2, count=3, steep=15, where=lambda t: 1 - t), counted(color, few(2, 1))))


TROUSERS = [(0.345, 0.110, 0.070, 0.0), (0.362, 0.176, 0.122, 0.0), (0.40, 0.226, 0.160, -0.002), (0.44, 0.244, 0.182, -0.004), (0.49, 0.254, 0.202, -0.008), (0.56, 0.262, 0.230, -0.014), (0.608, 0.257, 0.232, -0.014)]


def trousers(color, band):
    add("Body", loft(creased([oval((0, cy, z), rx, ry, few(40, 28), 2.2) for z, rx, ry, cy in spline(TROUSERS, few(2, 1))], 0.004, seed=5, count=3, steep=22), color))
    add("Body", loft([oval((0, -0.014, z), 0.254 + o, 0.229 + o, few(44, 28), 2.2) for z, o in ((0.600, -0.004), (0.602, 0.004), (0.607, 0.0065), (0.632, 0.0065), (0.638, 0.004), (0.640, -0.004), (0.640, -0.018))], band))
    if color in CLOTH and not LEAN:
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


def neck_ring(r, color, n=28, drop=0.024):
    ring = []
    for j in range(n):
        a = 2 * pi * j / n
        ca, sa = cos(a), sin(a)
        q, z = r + 0.008 * max(0, -sa), 0.918 - drop * max(0, -sa)
        o, out = Vector((0.125 * ca, 0.115 * sa, z)), Vector((ca, sa, 0))
        ring.append([o + out * q * cos(b) + Vector((0, 0, 1)) * q * 0.8 * sin(b) for b in (2 * pi * k / 8 for k in range(8))])
    add("Body", loft(ring, color, closed=True))


def flat_collar(color, off=0.0):
    """Flat on the shoulders, in two round halves."""
    cloth, c = on_torso(off), clay.Clay(0.004)
    roll(c, 0.128, 0.118, 0.920, 0.022, 0.020, 0.020)

    def flat(p):
        front = clay.ramp(-0.10, 0.80, -p[:, 1] / np.maximum(np.hypot(p[:, 0], p[:, 1]), 1e-6))
        gap = np.where(p[:, 1] < 0, 0.002 + 0.25 * np.maximum(0.900 - p[:, 2], 0) - np.abs(p[:, 0]), -1)
        d = cloth(p)
        return rounded([d - 0.012, -d - 0.010, rounded([0.860 - 0.026 * front - p[:, 2], gap], 0.036), p[:, 2] - 0.925], 0.006)
    c.add(flat, (-0.22, -0.22, 0.82), (0.22, 0.20, 0.93), 0.006)
    cloth_part("Body", c, color, 0.0002, light=0.04, smooth=0.0004)


def round_collar(color):
    neck_ring(0.024, color)
    for s in (-1, 1):
        on_front(s * 0.070, 0.874, lambda a: (0.072 * cos(a) - s * 0.012 * sin(a), (0.040 if sin(a) < 0 else 0.030) * sin(a) + s * 0.030 * cos(a)), (0.014, 0.025), color, n=32, rings=3, power=2, ao=0.4, tone=0.03)


def pointed_collar(color, lift=0.0):
    c = clay.Clay(0.004)
    around = lambda a, r=0.0: ((0.140 + r) * sin(rad(a)), -(0.130 + r) * cos(rad(a)), 0.922 - 0.020 * max(0, cos(rad(a))))
    c.sweep([(*around(a), 0.024, 0.015) for a in range(-166, 167, 24)] + [(*around(180), 0.024, 0.015)], (0, 0, 0.920), least=0.004)
    c.sweep([(*around(a), 0.024, 0.015) for a in (160, 180, 200)], (0, 0, 0.920), 0.004)
    for s in (-1, 1):
        c.sweep([(s * 0.056, -0.138 - lift, 0.910, 0.050, 0.013), (s * 0.072, -0.170 - lift, 0.876, 0.048, 0.013), (s * 0.094, -0.190 - lift, 0.826, 0.009, 0.008)], (0, 0, 0.880), 0.010)
    add("Body", c.part(color, 0.00012, ao=0.4, tone=lambda p, t: 0.05 + 0.1 * t, smooth=0.0008))


def waist(color, z0, z1, off, n=36):
    rows = []
    for z, o in ((z0, -0.004), (z0 + 0.003, off * 0.62), (z0 + 0.012, off * 0.94), ((z0 + z1) / 2, off), (z1 - 0.012, off * 0.78), (z1 - 0.003, off * 0.40), (z1, -0.010)):
        rows.append(oval((0, -0.014, z), 0.247 + o, 0.222 + o, n, 2.2))
    add("Body", loft(rows, color))


def soft_hood(color):
    """Lies on the back, open towards the head."""
    c = clay.Clay(0.0045)
    c.sweep([(0, 0.150, 0.880, 0.120, 0.070), (0, 0.205, 0.850, 0.130, 0.070), (0, 0.230, 0.800, 0.112, 0.062), (0, 0.236, 0.768, 0.090, 0.056)], (0, -0.4, 0.70))
    roll(c, 0.136, 0.140, 0.916, 0.036, 0.034, 0.030, 0.018, 0.25, 0.020)
    c.ball((0, 0.110, 0.965), (0.098, 0.105, 0.062), 0.020, dig=True)
    cloth_part("Body", c, color, 0.0004, ao=0.7)


def skirt_rows(hem, flare):
    """(z, half its width, half its depth); ring 6 is the lowest outside."""
    return [(0.640, 0.245, 0.222), (0.600, 0.268, 0.246), (0.54, 0.284, 0.264), (0.45, 0.296, 0.280), (max(0.36, hem + 0.045), flare * 0.985, flare * 0.955), (hem + 0.028, flare, flare * 0.98),
            (hem, flare * 1.01, flare * 0.99), (hem + 0.004, flare * 0.93, flare * 0.91), (0.46, 0.262, 0.245), (0.58, 0.20, 0.18)]


def skirt(color, hem=0.265, flare=0.31, folds=0.018, n=None, shown=True, pleats=9):
    """A flared shell, open below, hung on the Skirt pivot. color: f(ring, segment); ring 5 is the hem."""
    rows, n = skirt_rows(hem, flare), n or few(70, 54)
    fine = [(a, tuple(p + (q - p) * t / 2 for p, q in zip(rows[a], rows[a + 1]))) for a in range(5) for t in range(few(2, 1))] + [(a, rows[a]) for a in range(5, 10)]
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
        if LEAN:
            return shell
        up = [i for i, (a, _) in enumerate(fine) if a == 5][0]
        line = [p + (p - Vector((0, 0, p.z))).normalized() * 0.0006 + Vector((0, 0, 0.004)) for p in rings[up]]
        stitched("Skirt", line, (0, 0, 1), color(4, 0) if callable(color) else color, closed=True)
    return shell


def neck():
    """What is left to see of the neck from above, in first person."""
    skin = add("Body", ball((0, 0, 0.930), None, 26, 12, "fur", shape=lambda d: Vector((0.108 * d.x, 0.100 * d.y, 0.052 * d.z)), ao=0.5))
    skin.kind = "all plain"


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
    if LEAN:
        return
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
    arm_tube(((-0.17, 0.020), (-0.158, 0.038), (-0.13, 0.055), (-0.09, 0.068), (-0.03, 0.077), (0.04, 0.081), (0.10, 0.081), (0.20, 0.080), (0.26, 0.078), (0.42, 0.075)), 24, color, per=few(3, 1),
             creases=dict(depth=0.0055, seed=4, steep=30, where=lambda t: max(0, t - 0.35) * 1.5))
    arm_tube(((0.375, 0.070), (0.378, 0.083), (0.392, 0.0875), (0.42, 0.0885), (0.45, 0.088), (0.462, 0.0845), (0.468, 0.0875), (0.49, 0.0880), (0.512, 0.0855), (0.522, 0.080), (0.518, 0.062), (0.44, 0.056)), 24, cuff_color)
    arm_seam(0.404, 0.0885, cuff_color)


def puff_sleeves(color, cuff_color):
    gather = lambda t: 1 - 0.75 * sin(pi * min(1, max(0, (t - 0.10) / 0.85)))
    rows = spline([(-0.19, 0.020), (-0.16, 0.058), (-0.06, 0.094), (0.08, 0.108), (0.20, 0.101), (0.28, 0.070)], 2)
    n, folds, a = 32, 8, Vector((0, 1, 0)).cross(AXIS).normalized()
    around_ = lambda t, r, k: [ARM0.lerp(ARM1, t) + (a * cos(b) + AXIS.cross(a) * sin(b)) * r * (1 + k * cos(folds * b)) for b in (2 * pi * j / n for j in range(n))]
    both("ArmL", loft([around_(t, r, 0.055 * gather(i / (len(rows) - 1))) for i, (t, r) in enumerate(rows)], color))
    arm_tube(((0.262, 0.060), (0.265, 0.079), (0.275, 0.0850), (0.304, 0.0870), (0.333, 0.0850), (0.343, 0.079), (0.347, 0.062), (0.28, 0.052)), 24, cuff_color)
    both("ArmL", loft([around_(t, r, k) for t, r, k in ((0.33, 0.058, 0), (0.342, 0.070, 0.01), (0.392, 0.084, 0.03), (0.402, 0.084, 0.03), (0.406, 0.078, 0.03), (0.35, 0.056, 0))], color))  # a soft frill


def long_sleeves(color, cuff_color, creases=0.007, cuffs="buttoned"):
    arm_tube(((-0.17, 0.022), (-0.14, 0.050), (-0.07, 0.073), (0.04, 0.083), (0.22, 0.082), (0.42, 0.079), (0.62, 0.076)), 24, color, per=few(5, 2), ao=0.25,  # they swing out from under the cape
             creases=dict(depth=creases, seed=9, steep=26, where=lambda t: 0.25 + 0.75 * math.exp(-((t - 0.62) / 0.20) ** 2)))
    if cuffs == "knitted":
        return knitted_cuffs(cuff_color)
    arm_tube(((0.590, 0.062), (0.592, 0.0795), (0.604, 0.0830), (0.64, 0.0830), (0.70, 0.0830), (0.728, 0.0830), (0.742, 0.0790), (0.742, 0.060), (0.66, 0.054)), 24, cuff_color)
    arm_seam(0.612, 0.0832, cuff_color)
    arm_seam(0.722, 0.0832, cuff_color)
    if cuffs == "buttoned":
        both("ArmL", ball(ARM0.lerp(ARM1, 0.668) + Vector((0.012, 0.083, 0.010)), (0.013, 0.006, 0.013), 12, 6, "trim", ao=0.2))


# The hand as it hangs on the left: along the arm, across the knuckles to the thumb, and out of the palm.
ALONG = AXIS
THUMB = (Vector((0, -1, 0)) - ALONG * -ALONG.y).normalized()
PALM = ALONG.cross(THUMB) if ALONG.cross(THUMB).x < 0 else THUMB.cross(ALONG)


FINGERS = ((-0.046, 0.90, -0.10), (0.0, 1.0, 0.0), (0.046, 0.95, 0.08))  # where, how long, how far it spreads


def on_hand(k):
    return lambda a, t, p: ARM1 + (ALONG * a + THUMB * t + PALM * p) * k


class Thumb:
    """The thumb is made sticking out, for a thumbs up, so that no other finger melts into it; fold() lays it over them, as
    the paw has it the rest of the time. It turns at its root and in its middle, and the skin beside its root gives way.
    All in the space of the left hand, in the hand's own size."""
    ROOT, MIDDLE, TIP = (np.array(v) for v in ((-0.052, 0.012, -0.004), (-0.006, 0.064, 0.022), (0.022, 0.054, 0.050)))  # folded
    OUT = clay.unit(np.array((0.20, 0.98, 0.06)))
    LONG, WHOLE = np.linalg.norm(MIDDLE - ROOT), np.linalg.norm(MIDDLE - ROOT) + np.linalg.norm(TIP - MIDDLE)

    def __init__(self, k):
        self.k, self.axes = k, np.array([tuple(v) for v in (ALONG, THUMB, PALM)])

    def turned(self, v, s):
        """Directions v of the thumb that sticks out, as they are once it is folded, at s along it."""
        def around(v, a, b, share):
            axis = np.cross(a, b)
            angle = np.arctan2(np.linalg.norm(axis), a @ b) * share[:, None]
            axis = axis / np.linalg.norm(axis)
            return v * np.cos(angle) + np.cross(axis, v) * np.sin(angle) + axis * (v @ axis)[:, None] * (1 - np.cos(angle))
        smooth = lambda x: (x := np.clip(x, 0, 1)) * x * (3 - 2 * x)
        one, two = clay.unit(self.MIDDLE - self.ROOT), clay.unit(self.TIP - self.MIDDLE)
        return around(around(v, self.OUT, one, smooth(s / 0.040)), one, two, smooth((s - self.LONG) / 0.044 + 0.5))

    def laid(self, q):
        s = (q - self.ROOT) @ self.OUT
        steps = np.linspace(0, self.WHOLE, 200)
        ways = self.turned(np.tile(self.OUT, (len(steps), 1)), steps)
        middle = np.concatenate([np.zeros((1, 3)), np.cumsum((ways[1:] + ways[:-1]) / 2 * steps[1], axis=0)])
        at = np.stack([np.interp(s, steps, middle[:, i]) for i in range(3)], 1) + ways[-1] * np.maximum(s - self.WHOLE, 0)[:, None]
        beside = q - self.ROOT - self.OUT * s[:, None]
        far = np.clip((np.linalg.norm(beside, axis=1) - 0.034) / 0.016, 0, 1)
        gone = self.ROOT + at + self.turned(beside, s)
        return np.where((s > 0)[:, None], q + (gone - q) * (1 - far * far * (3 - 2 * far))[:, None], q)

    def fold(self, p, n):
        """Points of the paw that is made, and their normals, with the thumb folded."""
        q, m, h = (p - np.array(ARM1)) @ self.axes.T / self.k, n @ self.axes.T, 1e-4
        x, y, z = ((self.laid(q + d) - self.laid(q - d)) / (2 * h) for d in np.eye(3) * h)
        m = np.cross(y, z) * m[:, :1] + np.cross(z, x) * m[:, 1:2] + np.cross(x, y) * m[:, 2:]
        return self.laid(q) @ self.axes * self.k + np.array(ARM1), clay.unit(m) @ self.axes

    def out(self, v, way=False):
        """Where something at the tip of the folded thumb is while that sticks out."""
        end = np.array([self.WHOLE])
        back = np.stack([self.turned(e[None], end)[0] for e in np.eye(3)])  # its rows: where each axis goes
        if way:
            return tuple(back @ np.array(v))
        return tuple(self.ROOT + self.OUT * self.WHOLE + back @ (np.array(v) - self.laid((self.ROOT + self.OUT * self.WHOLE)[None])[0]))


LEG = PIVOTS["LegL"][1].x + 0.006


def boots(color, trim, height=0.21):
    """Laced ones of leather, wellingtons of anything else."""
    return clay_boots(color, height) if color == "leather" else wellingtons(color, trim, height)


def boot(height):
    """Round and stout, on a thick sole."""
    o = Vector((LEG + 0.002, -0.045, 0.050))
    c = clay.Clay(0.004)
    c.sweep([(LEG, 0.002, z, r, r) for z, r in ((0.060, 0.074), (0.110, 0.077), (height - 0.030, 0.083), (height, 0.084))], per=2)
    c.ball(o + Vector((0, -0.060, 0.002)), (0.100, 0.090, 0.066), 0.045)
    c.ball(o + Vector((0, 0.036, 0.000)), (0.088, 0.086, 0.062), 0.045)
    c.sweep([(LEG + 0.084 * cos(a), 0.002 + 0.084 * sin(a), height - 0.006, 0.013, 0.013) for a in (2 * pi * k / 16 for k in range(17))], (LEG, 0.002, height), 0.006, per=2)  # its padded rim
    upper = clay.Clay(0.004)
    upper.lumps = list(c.lumps)
    print_ = lambda p: upper.far(np.column_stack([p[:, 0], p[:, 1], np.full(len(p), 0.048)])) - 0.007
    if LEAN:
        way, r = np.array([(cos(2 * pi * k / 32), sin(2 * pi * k / 32), 0) for k in range(32)]), np.full(32, 0.06)
        for _ in range(40):
            r = r - np.clip(0.7 * print_(np.array(o) + way * r[:, None]), -0.01, 0.01)
        both("LegL", loft([[Vector((o.x + d[0] * (q + e), o.y + d[1] * (q + e), z)) for d, q in zip(way, r)] for z, e in ((0.003, -0.010), (0.004, -0.002), (0.009, 0.001), (0.028, 0.001), (0.033, -0.002), (0.035, -0.012))], "sole"))
    else:
        c.add(lambda p: np.maximum(print_(p), p[:, 2] - 0.034), (o.x - 0.12, -0.21, -0.01), (o.x + 0.12, 0.10, 0.034), 0.005)
    c.add(lambda p: p[:, 2] - few(0.003, 0.012), (-0.1, -0.3, -0.1), (0.35, 0.25, few(0.003, 0.012)), 0.008, dig=True)
    return c


def clay_boots(color, height):
    """Laced over the instep."""
    c = boot(height)
    both("LegL", c.part(color, 0.00020, few([("sole", lambda p: 0.0345 - p[:, 2])], ()), ao=0.8, smooth=0.0010))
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
    deep = lambda z: 1 + 0.30 * max(0, min(1, (z - 0.24) / 0.16))
    both("LegL", loft(creased([oval((LEG, 0, z), r, r * deep(z), few(44, 26)) for z, r in spline(rows, few(per, 2))], creases, seed=seed, count=3, steep=30, where=lambda t: 0.3 + 0.7 * t), color, **kw))


def leg_cuff(rows, color, cuff_tone, z, deep=1.0):
    both("LegL", loft([oval((LEG, 0, z_), r, r * deep, few(30, 24)) for z_, r in rows], color, tone=cuff_tone))
    if LEAN:
        return
    r = max(r for _, r in rows)
    stitched("LegL", oval((LEG, 0, z), r + 0.0003, r + 0.0003, 30), (0, 0, 1), color, closed=True, twice=True)


LEG_ROWS = [(0.50, 0.095), (0.42, 0.121), (0.32, 0.114), (0.22, 0.108), (0.16, 0.106)]


def trouser_legs(color, cuff_color, cuff_tone=0.15):
    leg_tube(LEG_ROWS, color)
    leg_cuff([(0.212, 0.106), (0.211, 0.115), (0.206, 0.1205), (0.196, 0.1225), (0.166, 0.1225), (0.153, 0.1205), (0.148, 0.115), (0.150, 0.080)], cuff_color, cuff_tone, 0.199)
    side_seam(color, 0.215)


def side_seam(color, low, high=0.42):
    if LEAN:
        return
    for y in (-0.006, 0.006):  # down the outside of the leg
        line = [Vector((LEG + 0.1225 - 0.0165 * min(1, (0.42 - z) / 0.2) + 0.0006, y, z)) for z in (high - (high - low) * k / 6 for k in range(7))]
        stitched("LegL", line, (0, 1, 0), color, twice=True)


def shorts(color, cuff_color, cuff_tone=0.15):
    leg_tube([(0.50, 0.095), (0.42, 0.121), (0.34, 0.120), (0.28, 0.122)], color)
    leg_cuff([(0.318, 0.112), (0.317, 0.124), (0.312, 0.1295), (0.302, 0.1310), (0.276, 0.1310), (0.265, 0.1290), (0.260, 0.123), (0.262, 0.090)], cuff_color, cuff_tone, 0.304, 1.10)


def bloomers(color):
    """Gathered below the knee by a ribbon, over a soft frill."""
    trousers(color, color)
    n, folds = 32, 8
    gathers = lambda z, r, k: [Vector((LEG + r * (1 + k * cos(folds * a)) * cos(a), r * (1 + k * cos(folds * a)) * sin(a), z)) for a in (2 * pi * j / n for j in range(n))]
    both("LegL", loft([gathers(*row) for row in [(0.50, 0.095, 0), (0.42, 0.115, 0), (0.37, 0.116, 0.01), (0.33, 0.112, 0.03), (0.29, 0.096, 0.05), (0.272, 0.080, 0.0), (0.262, 0.079, 0.0), (0.250, 0.086, 0.04), (0.236, 0.094, 0.07)]] + [gathers(0.231, 0.092, 0.07), gathers(0.232, 0.085, 0.05), gathers(0.25, 0.066, 0)], color))
    both("LegL", loft([oval((LEG, 0, z), r, r, 24) for z, r in ((0.254, 0.074), (0.256, 0.0855), (0.262, 0.0895), (0.274, 0.0895), (0.280, 0.0855), (0.282, 0.074))], "player2" if color != "player2" else color))


def around(rows, off=0.0, x0=0.0, e=2.2):
    """How far points are outside of cloth given as rings (z, rx, ry, cy), for what lies on it."""
    z, rx, ry, cy = np.array(sorted(rows), float).T
    lean = 1 / np.sqrt(1 + np.gradient((rx + ry) / 2, z) ** 2)

    def far(p):
        at = lambda v: np.interp(p[:, 2], z, v)
        q = np.stack([p[:, 0] - x0, p[:, 1] - at(cy)], -1)
        k = (np.abs(q[:, 0] / (at(rx) + off)) ** e + np.abs(q[:, 1] / (at(ry) + off)) ** e) ** (1 / e)
        return np.linalg.norm(q, axis=1) * (1 - 1 / np.maximum(k, 1e-6)) * at(lean)
    return far


on_torso = lambda off=0.0: around(spline(TORSO, 6), off)
on_leg = around([(z, r, r * (1 + 0.30 * max(0, min(1, (z - 0.24) / 0.16))), 0) for z, r in spline(LEG_ROWS, 4)], 0, LEG, 2.0)


def on_skirt(hem=0.265, flare=0.31, folds=0.018, pleats=9):
    """The outside of a skirt."""
    plain = around([(z, rx, ry, -0.012) for z, rx, ry in skirt_rows(hem, flare)[6::-1]], 0, 0, 2.1)
    z, rx, ry = np.array(skirt_rows(hem, flare)[6::-1], float).T

    def far(p):
        a = np.arctan2(p[:, 1] + 0.012, p[:, 0] * np.interp(p[:, 2], z, ry / rx))
        w = np.cos(pleats * a)
        return plain(p) - folds / 0.3 * np.clip((0.6 - p[:, 2]) / 0.3, 0, 1) * (w - 0.35 * w * w) * np.hypot(p[:, 0], p[:, 1])
    return far


def touch(far, o, way):
    """Where something thrown from o reaches the cloth, and which way that faces."""
    o, way = np.array(o, float), np.array(Vector(way).normalized())
    for _ in range(60):
        o = o + way * 0.7 * far(o[None])[0]
    n = np.array([(far((o + e)[None]) - far((o - e)[None]))[0] for e in np.eye(3) * 0.002])
    return Vector(o), Vector(n).normalized()


def rounded(sides, r):
    """Where all of these are inside, with round edges."""
    q = np.stack(sides) + r
    return np.minimum(q.max(0), 0) + np.linalg.norm(np.maximum(q, 0), axis=0) - r


def within(outline, n=72):
    """How far points of the plane are outside of an outline(angle)."""
    a = np.array([outline(2 * pi * k / n) for k in range(n)])
    b = np.roll(a, -1, 0)

    def far(q):
        v, w = q[:, None] - a, b - a
        t = np.clip((v * w).sum(-1) / np.maximum((w * w).sum(-1), 1e-12), 0, 1)
        d = np.linalg.norm(v - w * t[..., None], axis=-1).min(1)
        cross = (a[:, 1] > q[:, 1:]) != (b[:, 1] > q[:, 1:])
        side = q[:, :1] < a[:, 0] + (q[:, 1:] - a[:, 1]) * w[:, 0] / np.where(w[:, 1] == 0, 1e-12, w[:, 1])
        return np.where((cross & side).sum(1) % 2 == 1, -d, d)
    return far


def seen_from(at, towards):
    """Places as seen along a direction: sideways and up."""
    d = Vector(towards).normalized()
    side = d.cross(Vector((0, 0, 1))).normalized()
    axes = np.array([side, side.cross(d)]).T
    return lambda p: (p - np.array(at)) @ axes


def lay(c, cloth, at, towards, outline, thick=0.006, puff=0.0, melt=0.0, n=72, sunk=0.010, r=0.005):
    """Adds a piece of cloth lying on other cloth, as far as an outline(angle) goes, seen along towards. puff: how much more it
    stands off away from its edge."""
    at = touch(cloth, Vector(at) - Vector(towards).normalized() * 0.5, towards)[0]
    see, edge = seen_from(at, towards), within(outline, n)
    line = np.array([outline(2 * pi * k / n) for k in range(n)])
    d = Vector(towards).normalized()
    side = d.cross(Vector((0, 0, 1))).normalized()
    ends = np.array([at + side * x + side.cross(d) * y + d * z for x in (line[:, 0].min(), line[:, 0].max()) for y in (line[:, 1].min(), line[:, 1].max()) for z in (-0.06, 0.10)])

    def far(p):
        b, a = edge(see(p)), cloth(p)
        return rounded([a - thick - (puff * clay.ramp(0, 0.030, -b) if puff else 0), -a - sunk, b], r)
    c.add(far, ends.min(0), ends.max(0), melt)
    return at


def cloth_part(pivot, c, color, spot=0.0003, paints=(), light=0.0, twice=False, **kw):
    """A finished piece of clay, of what its colour is made of. Returns its surface."""
    part = c.part(color, spot, paints, tone=lambda p, t: np.full(len(p), light), **{"ao": 0.4, "smooth": 0.0008 if spot > 0.0002 else 0.0005, **kw})
    part.kind = None
    (both if twice else add)(pivot, part)
    return c.skin(c.surface)


def sewn(pivot, cloth, at, towards, outline, color, thick=0.006, puff=0.0, seam=None, paints=(), light=0.0, twice=False, grain=0.0035, n=72, r=0.005, thread=None, **kw):
    """A pocket, a bib, a patch... with round edges, and stitches that far from them. Returns its surface."""
    c = clay.Clay(grain)
    at = lay(c, cloth, at, towards, outline, thick, puff, n=n, r=r)
    skin = cloth_part(pivot, c, color, paints=paints, light=light, twice=twice, **kw)
    if seam:
        stitches_on(pivot, skin, at, towards, smaller(outline, seam), 0.0012, thread or color, n=few(48, 28), twice=twice)
    return skin


def flap_pocket(pivot, cloth, x, z, way, w, h, color, flap):
    """A pocket on either side, with its flap and a button."""
    for s in (-1, 1):
        d, up = Vector((-s * way, 1, 0)), h * 0.72
        sewn(pivot, cloth, (s * x, 0, z), d, ellipse(w, h, 0, 5), color, 0.007, 0.007, 0.009)
        sewn(pivot, cloth, (s * x, 0, z + up), d, lambda a: (lambda x_, y: (x_, y if y > 0 else y * (1 + 0.45 * (1 - abs(x_ / w) ** 1.5))))(*ellipse(w * 1.12, h * 0.36, 0, 5)(a)), flap, 0.016, r=0.007)
        bead(pivot, lambda p: cloth(p) - 0.016, s * x, z + up - h * 0.12, 0.0100, "brass", d)


def bead(pivot, cloth, x, z, r, color, way=(0, 1, 0)):
    """A round button, lying where it touches the cloth."""
    p, normal = touch(cloth, Vector((x, 0, z)) - Vector(way) * 0.6, way)
    add(pivot, moved(ball((0, 0, 0), (r, r, r * 0.55), 12, 5, color, ao=0.2), facing(p, normal)))


def braces(cloth, x0, x1, low0, low1, width, color, thick=0.009, high=0.880):
    """Straps over both shoulders, x0 apart at the front from low0 up and x1 at the back; a collar hides where they meet."""
    for s in (-1, 1):
        for x, low, way in ((x0, low0, 1), (x1, low1, -1)):
            c, rows = clay.Clay(0.0035), [touch(cloth, (s * (x + (0.5 * (x0 + x1) - x) * k / 5), -0.6 * way, low + (high - low) * k / 5), (0, way, 0)) for k in range(6)]
            c.sweep([(*(p + n * thick * 0.4), width / 2, thick) for p, n in rows], lambda at: at * (1, 0, 1) - (0, 0, 0.08), least=0.004, per=3)
            cloth_part("Body", c, color, light=-0.04)


def soft_bow(pivot, at, normal, size, color, tails=0.0):
    """A tied bow of soft cloth: two full loops, a knot, and its ends hanging down."""
    f, c = facing(at, normal), clay.Clay(0.0035 if size > 0.9 else 0.0028)
    put = lambda *rows: [(*(f @ Vector((x * size, y * size, z * size))), w * size, t * size) for x, y, z, w, t in rows]
    behind = f @ Vector((0, 0, -0.3))
    for s in (-1, 1):
        if tails:
            c.sweep(put((s * 0.006, -0.004, -0.004, 0.012, 0.009), (s * 0.034, -0.45 * tails / size, 0.000, 0.024, 0.008), (s * 0.054, -tails / size, -0.002, 0.028, 0.007)), behind, 0.003, least=0.004)
        c.sweep(put((s * 0.008, 0, 0.004, 0.011, 0.012), (s * 0.034, 0.004, 0.009, 0.021, 0.018), (s * 0.066, 0.010, 0.010, 0.036, 0.022), (s * 0.090, 0.014, 0.006, 0.040, 0.018)), behind, 0.003, least=0.004)
    c.sweep(put((0, 0.012, 0.012, 0.018, 0.016), (0, -0.012, 0.012, 0.018, 0.016)), behind, 0.002, least=0.004)
    cloth_part(pivot, c, color, 0.0003 if size > 0.9 else 0.00015)


def knitted_cuffs(color, r=0.079):
    """Thick ribbed rolls at the wrists."""
    side = AXIS.orthogonal().normalized()
    up, rows = AXIS.cross(side), [(0.590, r - 0.018), (0.597, r + 0.004), (0.622, r + 0.013), (0.698, r + 0.013), (0.725, r + 0.004), (0.732, r - 0.020)]
    both("ArmL", loft([[ARM0.lerp(ARM1, t) + (side * cos(a) + up * sin(a)) * (q + (0.0024 * cos(12 * a) if 0 < i < 5 else 0)) for a in (2 * pi * k / 48 for k in range(48))] for i, (t, q) in enumerate(rows)], color, ao=0.4))


def toggles(cloth, places, color="straw", cord="leather"):
    """Pegs of wood or horn, each in a loop of cord."""
    pegs, cords = clay.Clay(0.003), clay.Clay(0.0028)
    for z in places:
        at = [touch(cloth, (x, -0.6, z), (0, 1, 0)) for x in (-0.062, -0.034, 0, 0.034, 0.062)]
        for i in (0, 4):
            cords.ball(at[i][0], (0.015, 0.011, 0.015))
        for dz in (-0.007, 0.007):
            cords.sweep([(*(p + n * h + Vector((0, 0, dz * k))), 0.0045, 0.0045) for (p, n), h, k in zip(at, (0.004, 0.007, 0.012, 0.007, 0.004), (0.3, 1, 1, 1, 0.3))], (0, 0, z), 0.002, least=0.003, per=2)
        p, n = at[2]
        pegs.sweep([(p.x + x, p.y - 0.016 - h, p.z, r, r) for x, h, r in ((-0.036, 0.0, 0.008), (-0.018, 0.003, 0.0125), (0.018, 0.003, 0.0125), (0.036, 0.0, 0.008))], (0, 0, z), 0.002, least=0.004, per=2)
    cloth_part("Body", cords, cord, 0.0001, smooth=0.0008)
    cloth_part("Body", pegs, color, 0.0001, smooth=0.0008)


def leggings(color, low=0.19):
    leg_tube([(0.50, 0.095), (0.42, 0.106), (0.30, 0.090), (low, 0.078)], color, creases=0.0015)


def wellingtons(color, trim, height=0.21):
    """Of rubber: smooth, with a pale rim."""
    c = boot(height)
    both("LegL", c.part(color, 0.00020, [(trim, lambda p: p[:, 2] - height + 0.036)], ao=0.8, smooth=0.0010))


def jacket(cloth, low, high, opening, color, band, trim, r=0.010, grain=0.0045, **kw):
    """A cardigan or a waistcoat around the body with an opening at the front, opening(x, z) > 0 in it, and an edge along that in another colour, band
    wide. low(p): how far down it goes."""
    open_ = lambda p: np.where(p[:, 1] < 0, opening(np.abs(p[:, 0]), p[:, 2]), -1.0)
    far = lambda p: rounded([cloth(p), open_(p), low(p) - p[:, 2], p[:, 2] - high], r)
    c = clay.Clay(grain)
    c.add(far, (-0.32, -0.30, 0.54), (0.32, 0.30, high + 0.005))
    cloth_part("Body", c, color, 0.0004, [(trim, lambda p: np.minimum(open_(p) + band, 0.02))] if band else (), **kw)


def roll(c, rx, ry, z, w, t, dip=0.0, y=0.0, wide=0.0, melt=0.0):
    """A soft ring around the neck, w high and t thick to either side, lower by dip in front and larger by wide behind."""
    def far(p):
        a = np.arctan2((p[:, 1] - y) / ry, p[:, 0] / rx)
        u, v = np.cos(a), np.sin(a)
        n = clay.unit(np.stack([u / rx, v / ry], -1))
        out, up = (p[:, 0] - rx * u) * n[:, 0] + (p[:, 1] - y - ry * v) * n[:, 1], p[:, 2] - z + dip * clay.ramp(0.3, 1.0, -v)
        k = 1 + wide * clay.ramp(-0.3, 1.0, v)
        return clay.ellipsoid(np.stack([out, up], -1), np.stack([t * k, w * k], -1))
    big = 1 + wide
    c.add(far, (-rx - t * big, y - ry - t, z - w * big - dip), (rx + t * big, y + ry + t * big, z + w * big), melt)


def collar_band(color, far):
    """A rolled neck: one soft ring in another."""
    c = clay.Clay(0.0045)
    roll(c, 0.132 + far, 0.122 + far, 0.912, 0.030, 0.031, 0.022)
    roll(c, 0.120 + far, 0.110 + far, 0.942, 0.027, 0.028, 0.016, melt=0.010)
    cloth_part("Body", c, color, 0.0003, smooth=0.0005)


def heart(r):
    """Its outline."""
    return lambda a: (-r * sin(a) ** 3, r * (0.81 * cos(a) - 0.31 * cos(2 * a) - 0.12 * cos(3 * a) - 0.06 * cos(4 * a) + 0.10))


def oblong(w, h, r):
    """The outline of a strip with round corners."""
    return lambda a: (math.copysign(w - r, cos(a)) + r * cos(a), math.copysign(h - r, sin(a)) + r * sin(a))


def hood(color):
    """Lies on the back, open towards the head."""
    rings = []
    for z, w, y, d in spline(((0.928, 0.150, 0.125, 0.040), (0.905, 0.172, 0.160, 0.072), (0.860, 0.165, 0.200, 0.085), (0.790, 0.115, 0.232, 0.062), (0.735, 0.050, 0.245, 0.030), (0.715, 0.010, 0.248, 0.008)), 2):
        rings.append([Vector((w * cos(b), y + d * sin(b) - 0.25 * abs(cos(b)) * w, z)) for b in (2 * pi * j / 26 for j in range(26))])
    add("Body", loft(rings, color, ao=0.7))


# ------------------------------------------------------------------ in clay: animals sculpted in one piece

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


def beside(x, z, rx, rz, turn=0.0):
    """An oval area on either side of the face, seen from the front: more than 0 inside."""
    def f(p):
        u, v = np.abs(p[:, 0]) - x, p[:, 2] - z
        u, v = u * cos(turn) - v * sin(turn), v * cos(turn) + u * sin(turn)
        return np.where(p[:, 1] < 0, (1 - np.sqrt((u / rx) ** 2 + (v / rz) ** 2)) * min(rx, rz), -1)
    return f


def stroke(a, b, w, both_sides=True):
    """A stripe on the head from a to b, (az, el) both, w: half its width in degrees; its ends are narrower and round."""
    a, b = np.array(a, float), np.array(b, float)

    def f(p):
        q = clay.unit(p - np.array(HEAD))
        x = np.abs(q[:, 0]) if both_sides else q[:, 0]
        at = np.stack([np.degrees(np.arctan2(x, -q[:, 1])), np.degrees(np.arcsin(np.clip(q[:, 2], -1, 1)))], -1) - a
        t = np.clip(at @ (b - a) / ((b - a) @ (b - a)), 0, 1)
        return (w * (0.42 + 0.58 * np.sin(pi * t)) - np.linalg.norm(at - t[:, None] * (b - a), axis=1)) * 0.005
    f.line = 0.0016 * w
    return f


def any_of(*fs):
    def f(p):
        return np.max([f(p) for f in fs], 0)
    f.line = min(getattr(f, "line", 0.008) for f in fs)
    return f


# Each face: the snout as a sweep (y, z, half width, half height); cheeks (place, size); the fluff on them (from, to, how far out, half
# width, half thickness); how large its nose and its mouth are; where its eyes are, and half the width of a pupil.
FACES = {
    "cat": (((-0.200, 1.112, 0.100, 0.064), (-0.285, 1.102, 0.078, 0.052), (-0.322, 1.098, 0.060, 0.045)), ((0.172, -0.160, 1.078), (0.125, 0.105, 0.085)),
            (((58, 0), (87, -10), 0.112, 0.050, 0.032), ((54, -19), (84, -32), 0.112, 0.052, 0.034)), 0.86, 0.92, (0.142, 1.200), 0.023),
    "rabbit": (((-0.200, 1.112, 0.090, 0.060), (-0.280, 1.106, 0.066, 0.050), (-0.312, 1.102, 0.050, 0.043)), ((0.172, -0.155, 1.075), (0.126, 0.110, 0.092)), (), 0.74, 0.72, (0.132, 1.205), 0.028),
    "wolf": (((-0.200, 1.108, 0.105, 0.070), (-0.320, 1.096, 0.080, 0.054), (-0.378, 1.092, 0.060, 0.046)), ((0.165, -0.165, 1.070), (0.125, 0.105, 0.085)),
             (((56, 5), (87, -6), 0.110, 0.058, 0.034), ((52, -15), (86, -28), 0.140, 0.062, 0.036), ((44, -34), (76, -45), 0.090, 0.055, 0.034)), 1.0, 1.0, (0.138, 1.198), 0.026),
    "lynx": (((-0.200, 1.110, 0.112, 0.070), (-0.295, 1.098, 0.090, 0.056), (-0.340, 1.094, 0.070, 0.048)), ((0.170, -0.160, 1.070), (0.128, 0.105, 0.085)),
             (((58, 6), (90, -3), 0.100, 0.060, 0.034), ((55, -13), (88, -26), 0.165, 0.068, 0.038), ((46, -31), (74, -41), 0.130, 0.060, 0.036)), 1.05, 1.0, (0.140, 1.198), 0.024),
}


def pale(species):
    """Where the snout, the cheeks and the chin are pale."""
    def wolf(x, y):  # but for the bridge of the nose
        return 1.085 + 0.052 * clay.ramp(0.008, 0.062, x) - 0.034 * clay.ramp(0.075, 0.150, x) + 0.040 * clay.ramp(0.17, 0.29, x) - 0.40 * clay.ramp(-0.02, 0.18, y)
    line = {"wolf": wolf, "lynx": wolf,
            "cat": lambda x, y: 1.100 + 0.034 * clay.ramp(0.004, 0.045, x) - 0.150 * clay.ramp(0.050, 0.270, x) - 0.30 * clay.ramp(-0.10, 0.10, y),
            "rabbit": lambda x, y: 1.112 + 0.022 * clay.ramp(0.004, 0.040, x) - 0.160 * clay.ramp(0.040, 0.270, x) - 0.30 * clay.ramp(-0.10, 0.10, y)}[species]
    return lambda p: line(np.abs(p[:, 0]), p[:, 1]) - p[:, 2]


def back_patches(p):
    """Where a calico has hers, on the back of the head: the first; the second."""
    z = (p[:, 2] - HEAD.z) / 0.26
    return np.minimum(p[:, 0] - 0.034 - 0.045 * np.sin(5 * z), p[:, 1] - 0.03), np.minimum(-p[:, 0] - 0.060 + 0.040 * np.sin(5 * z + 1), p[:, 1] - 0.03)


def dots(places):
    """Round areas: (place, radius) each."""
    at, r = np.array([q for q, _ in places], float), np.array([r for _, r in places])
    return lambda p: (r - np.linalg.norm(p[:, None] - at, axis=2)).max(1)


def clay_head(species):
    """Skull, cheeks, a small snout and the fluff of the cheeks, in one. Returns what patches lie on, and the clay itself, without the fluff and
    with it."""
    snout, cheek, fluff, big, wide, eye, _ = FACES[species]
    c = with_skull(clay.Clay(0.005), species)
    for s in (-1, 1):
        c.ball((s * cheek[0][0], *cheek[0][1:]), cheek[1], 0.06)
    c.sweep([(0, *q) for q in snout], (0, -0.2, 0), 0.050)
    face = clay.Clay(0.005)
    face.lumps = list(c.lumps)
    for s in (-1, 1):  # big soft locks on each cheek, each over the next
        for a, b, out, w, h in fluff:
            tuft(c, species, (s * a[0], a[1]), (s * b[0], b[1]), out, w, h, 0.016, belly=0.036)
    paints = [("white", pale(species))]
    if species in ("wolf", "lynx"):
        paints.append(("white", beside(0.112, 1.352, 0.040, 0.019, 0.305)))  # brows
    if species == "lynx":  # pale around the eyes, strokes over the brow and back from the eye, dark ends of the ruff
        paints.append(("white", beside(eye[0] + 0.004, eye[1] - 0.012, 0.086, 0.104)))
        paints.append(("mark", any_of(stroke((7, 34), (10, 50), 2.6), stroke((58, 2), (82, -3), 2.8))))
        paints.append(("mark", lambda p: np.minimum(skull_far(species, p) - 0.100, 1.075 - p[:, 2])))
        paints.append(("back2", dots([(on_head(species, a, e), 0.025) for a, e in ((124, 36), (163, 42), (202, 40), (240, 34), (143, 12), (182, 10), (220, 12))])))
    if species == "rabbit":
        paints.append(("back", dots([(on_head(species, a, e), r) for a, e, r in ((118, 30, 0.036), (152, 48, 0.030), (186, 22, 0.042), (222, 44, 0.034), (244, 14, 0.036), (150, 4, 0.030), (212, -8, 0.030))])))
        paints.append(("pink", beside(0.205, 1.112, 0.036, 0.022)))
    if species == "cat":
        paints += [("back", lambda p: back_patches(p)[0]), ("back2", lambda p: back_patches(p)[1])]
    add("Head", c.part("fur", 0.00036, paints, ao=0.6, smooth=0.0010))
    skin = c.skin(c.surface)
    y = skin.ray_cast(Vector((0, -0.8, 1.110)), Vector((0, 1, 0)))[0].y
    nose = clay.Clay(0.0025)
    nose.ball((0, y + 0.002, 1.126), (0.031 * big, 0.022 * big, 0.016 * big))
    nose.ball((0, y - 0.001, 1.126 - 0.012 * big), (0.016 * big, 0.018 * big, 0.017 * big), 0.022 * big)
    add("Head", nose.part("nose", 0.00003, ao=0.2, tone=lambda p, t: 0.40 * clay.ramp(1.128, 1.142, p[:, 2])))
    mouth = clay.Clay(0.0015)
    on = lambda x, z: skin.ray_cast(Vector((x, -0.8, z)), Vector((0, 1, 0)))[0] + Vector((0, -0.0006, 0))
    mouth.sweep([(*on(0, z), 0.0036, 0.0036) for z in (1.106, 1.090, 1.074)], least=0.002, per=3)
    for s in (-1, 1):
        mouth.sweep([(*on(s * x * wide, z), r, r) for x, z, r in ((0, 1.075, 0.0036), (0.013, 1.064, 0.0040), (0.031, 1.063, 0.0040), (0.046, 1.074, 0.0034), (0.052, 1.085, 0.0022))], melt=0.002, least=0.002, per=4)
    add("Head", mouth.part("dark", 0.000012, ao=0))
    if species == "rabbit":  # two front teeth
        teeth, q = clay.Clay(0.002), on(0, 1.062)
        for s in (-1, 1):
            teeth.sweep([(s * 0.0092, q.y + 0.003, 1.070, 0.0090, 0.006), (s * 0.0095, q.y - 0.001, 1.046, 0.0088, 0.006)], (0, 0, 1.05), least=0.004)
        add("Head", teeth.part("shine", 0.00002, ao=0))
    if species in ("cat", "lynx"):  # whiskers, a few and soft
        for z, back_, dz in ((1.108, 0.050, 0.004), (1.090, 0.060, -0.034)):
            a = on(0.058, z)
            hair_ = clay.Clay(0.0022)
            hair_.sweep([(a.x + 0.170 * t, a.y + back_ * t * t, z + dz * t + 0.030 * t * (1 - t), 0.0034 * (1 - 0.65 * t), 0.0034 * (1 - 0.65 * t)) for t in (0, 0.33, 0.67, 1)], least=0.0012, per=3)
            both("Head", hair_.part("white", 0.00002, ao=0, grad=0))
    return face.skin(), face, c


def clay_eyes(face, species, lashes):
    """Each eye is one glassy lens that lies on the face, with everything on it drawn in its surface."""
    *_, (x0, z0), pupil = FACES[species]
    for s in (-1, 1):
        look = Vector((-s * 0.38, 1, 0)).normalized()
        side, middle = np.array((look.y * s, -look.x * s, 0)), np.array((s * x0, 0, z0))  # side: outwards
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
        lens.add(glass, (s * x0 - 0.10, -0.38, 1.08), (s * x0 + 0.10, -0.08, 1.32))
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
        add("Eyes", lens.part("dark", 0.000018, [("shine", open_), ("iris", within(iris)), ("dark", within(disc(-s * 0.006, 0.002, pupil, 0.038))), ("shine", within(disc(0.017, 0.032, 0.0175, 0.0205))),
                                                 ("shine", within(disc(-0.022, -0.034, 0.0095, 0.0110)))], tone=tone, ao=0, grad=0, line=0.0023, smooth=0.0006))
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


def clay_ears(species, bare, folded=False):
    """Big ones, round at the tip and along the rim, hollow, with soft hair inside. bare: the hairstyles that are none.
    folded: a rabbit's left one, bent over forwards."""
    if species == "rabbit":
        return long_ears(folded)
    a, up, rows, dug = {
        "wolf": ((0.162, 0.045, 1.300), (0.092, -0.006, 0.350), ((-0.05, 0.090, 0.060), (0.15, 0.112, 0.064), (0.40, 0.108, 0.058), (0.66, 0.078, 0.046), (0.86, 0.046, 0.032), (1.0, 0.020, 0.018)), 1.0),
        "cat": ((0.160, 0.040, 1.295), (0.122, -0.010, 0.315), ((-0.05, 0.080, 0.056), (0.15, 0.112, 0.064), (0.40, 0.112, 0.058), (0.66, 0.082, 0.046), (0.86, 0.050, 0.034), (1.0, 0.024, 0.021)), 1.06),
        "lynx": ((0.160, 0.045, 1.300), (0.092, -0.006, 0.300), ((-0.05, 0.080, 0.058), (0.15, 0.116, 0.066), (0.40, 0.108, 0.060), (0.66, 0.076, 0.046), (0.86, 0.044, 0.032), (1.0, 0.026, 0.024)), 1.0)}[species]
    at = lambda t: Vector(a) + Vector(up) * t
    tall = up[2] / 0.350
    c = clay.Clay(0.004)
    front = (0.20, 3.0, 1.0)
    c.sweep([(*at(t), w, h) for t, w, h in rows], front)
    hollow = clay.Clay(0.004)
    hollow.sweep([(*(at(t) + Vector((-0.004, -0.050, 0))), w * dug, h) for t, w, h in ((0.05, 0.060, 0.034), (0.22, 0.076, 0.044), (0.45, 0.068, 0.042), (0.66, 0.045, 0.033), (0.86, 0.016, 0.016))], front)
    c.join(hollow, 0.026, dig=True)
    paints = [("pink" if species == "cat" else "white", lambda p: 0.004 - hollow.far(p))]
    if species == "lynx":  # dark at the tip, with the long brush that tells a lynx from a cat
        q = at(1.0)
        c.sweep([(*(q + Vector((x, y, z))), w, w * 0.8) for x, y, z, w in ((0, 0, -0.040, 0.022), (0.004, 0.002, 0.040, 0.028), (0.020, 0.012, 0.105, 0.020), (0.052, 0.028, 0.165, 0.006))], front, 0.014)
        paints.append(("mark", lambda p: p[:, 2] - q.z + 0.055 - 0.25 * np.abs(p[:, 0] - q.x + 0.012)))
    hairs = clay.Clay(0.004)
    for x, l, lean in ((-0.044, 0.62, -0.012), (0.044, 0.78, 0.030), (0.000, 1.0, 0.012)):
        p = at(0.08) + Vector((x, -0.030, 0))
        hairs.sweep([(*p, 0.034, 0.020), (*(p + Vector((lean * 0.5, -0.014, 0.080 * l * tall))), 0.036, 0.022), (*(p + Vector((lean * 1.6, -0.002, 0.170 * l * tall))), 0.006, 0.006)], front, 0.006)
    if species == "cat":  # a calico's differ
        add("EarL", c.part("ear", 0.00024, paints, ao=0.7, smooth=0.0012))
        right = mirrored(PARTS["EarL", GROUP][0])
        right.colors, right.twin = ["ear2" if x == "ear" else x for x in right.colors], None
        add("EarR", right)
    else:
        both("EarL", c.part("ear", 0.00024, paints, ao=0.7, smooth=0.0012))
    with only("hair", *bare):  # hair would cover all but the tips
        both("EarL", hairs.part("white", 0.00024, ao=0.7, smooth=0.0012))


def long_ears(folded):
    """A rabbit's, like spoons."""
    for pivot in ("EarR", "EarL"):
        c, hollow = clay.Clay(0.004), clay.Clay(0.004)
        ways = [(0.080, 0.030, 1.355), (0.090, 0.034, 1.440), (0.108, 0.044, 1.550), (0.134, 0.062, 1.660), (0.162, 0.086, 1.755), (0.180, 0.104, 1.815)]
        sizes = ((0.036, 0.034), (0.052, 0.038), (0.070, 0.038), (0.074, 0.036), (0.056, 0.030), (0.024, 0.020))
        front = (0.3, 3.0, 1.0)
        if folded and pivot == "EarL":
            ways = [(0.080, 0.030, 1.355), (0.090, 0.038, 1.440), (0.106, 0.044, 1.540), (0.118, 0.020, 1.612), (0.128, -0.036, 1.628), (0.138, -0.086, 1.590), (0.148, -0.104, 1.515), (0.154, -0.104, 1.450)]
            sizes = ((0.036, 0.034), (0.052, 0.038), (0.069, 0.034), (0.072, 0.027), (0.072, 0.026), (0.070, 0.028), (0.052, 0.027), (0.022, 0.018))
            front = lambda at: np.stack([at[:, 0], np.full(len(at), -0.030), np.minimum(at[:, 2], 1.540)], -1)  # what is inside of the bend
        c.sweep([(*q, *r) for q, r in zip(ways, sizes)], front)
        k = 3 if folded and pivot == "EarL" else 5
        hollow.sweep([(x - 0.004, y - 0.040, z + (0.030 if i == 0 else 0), w * 0.62, h * 0.86) for i, ((x, y, z), (w, h)) in enumerate(list(zip(ways, sizes))[:k])], (0.3, 3.0, 1.0))
        c.join(hollow, 0.020, dig=True)
        if pivot == "EarR":
            c, was = clay.Clay(0.004), c
            c.lumps = [(lambda p, f=was.far: f(p * (-1, 1, 1)), np.array((-0.30, -0.06, 1.28)), np.array((-0.02, 0.18, 1.86)), 0.0, False)]
            add(pivot, c.part("ear", 0.00026, [("pink", lambda p: 0.004 - hollow.far(p * (-1, 1, 1)))], ao=0.7, smooth=0.0009))
        else:
            add(pivot, c.part("ear", 0.00026, [("pink", lambda p: 0.004 - hollow.far(p))], ao=0.7, smooth=0.0009))


def clay_tail(species):
    """A big soft brush of thick locks, dark before its pale tip."""
    if species != "wolf":
        return {"cat": cat_tail, "rabbit": rabbit_tail, "lynx": lynx_tail}[species]()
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
    at, thumb = on_hand(k), Thumb(k)
    along = lambda s: at(*(thumb.ROOT + thumb.OUT * s))
    c = clay.Clay(0.0035)
    c.sweep([(*ARM0.lerp(ARM1, t), r, r) for t, r in ((0.24, 0.046), (0.40, 0.055), (0.55, 0.059), (0.70, 0.057), (0.82, 0.052), (0.95, 0.048))], per=2)
    c.sweep([(*at(-0.062, 0, -0.002), 0.050 * k, 0.046 * k), (*at(-0.022, 0, -0.004), 0.063 * k, 0.050 * k), (*at(0.014, 0, -0.004), 0.058 * k, 0.044 * k)], at(0, 0, -1), 0.030, per=2)
    fingers = clay.Clay(0.0035)
    for t, l, lean in FINGERS:
        fingers.sweep([(*at(0.004, t * 0.90, -0.022), *(0.0285 * k,) * 2), (*at(0.050 * l, t + 0.02 * lean, -0.014), *(0.0285 * k,) * 2), (*at(0.070 * l, t + 0.05 * lean, 0.012), *(0.0275 * k,) * 2),
                       (*at(0.058 * l, t + 0.08 * lean, 0.040), *(0.0255 * k,) * 2)], melt=0.007, per=3)
    c.join(fingers, 0.016)
    c.sweep([(*along(0), *(0.032 * k,) * 2), (*along(thumb.LONG), *(0.030 * k,) * 2), (*along(thumb.WHOLE), *(0.029 * k,) * 2)], melt=0.012, per=3)
    middle, axes = np.array(at(0, 0, 0)), [np.array(v) for v in (ALONG, THUMB, PALM)]
    tips = [np.array(at(0.056 * l, t + 0.08 * lean, 0.040) + (PALM * 0.75 - ALONG * 0.65).normalized() * 0.022 * k) for t, l, lean in FINGERS] \
        + [np.array(at(*thumb.out(thumb.TIP + np.array((-0.65, 0, 0.75)) * 0.022)))]

    def pads(p):
        a, t, o = (((p - middle) @ v) / k for v in axes)
        broad = np.where(o > 0, 0.024 - np.sqrt((a + 0.012) ** 2 * 1.1 + (t + 0.004) ** 2 * 0.55), -1)
        return np.maximum(broad, np.max([0.013 * k - np.linalg.norm(p - q, axis=1) for q in tips], 0))
    t_ = lambda p: (p - np.array(ARM0)) @ np.array(AXIS) / (ARM1 - ARM0).length
    rings = ((0.030, 0.405), (0.028, 0.700)) if species == "lynx" else ((0.045, 0.445), (0.040, 0.615))  # the lynx's spots lie between them
    band = lambda p: np.max([w - np.abs(t_(p) - t) for w, t in rings], 0) * 0.4
    side = AXIS.orthogonal().normalized()
    spots = dots([(ARM0.lerp(ARM1, t) + (side * cos(a) + AXIS.cross(side) * sin(a)) * 0.058, 0.022) for t, turns in ((0.487, (0.2, 1.8, 3.4, 5.0)), (0.612, (1.0, 2.6, 4.2, 5.8))) for a in turns])
    both("ArmL", c.part("fur", 0.00011, [("back2", spots)] * (species == "lynx") + [("band", band), ("paw", lambda p: (t_(p) - 0.745) * 0.4), ("pink", pads)], ao=0.7, smooth=0.0006))
    claw = {"cat": ("white", 0.0060, 0.008), "lynx": ("dark", 0.0080, 0.013), "wolf": ("dark", 0.0085, 0.013), "rabbit": ("dark", 0.0060, 0.008)}[species]
    for t, l, lean in (*FINGERS, (0, 0, 0)):  # the last: the thumb
        tip = at(0.058 * l, t + 0.08 * lean, 0.040) if l else at(*thumb.out((0.022, 0.056, 0.050)))
        way = (ALONG * 0.55 + PALM).normalized() if l else (at(*thumb.out((0.55, 0, 1), way=True)) - at(0, 0, 0)).normalized()
        one = clay.Clay(0.002)
        one.sweep([(*(tip + way * 0.018 * k), *(claw[1] * k,) * 2), (*(tip + way * (0.024 * k + claw[2] * 0.5)), *(claw[1] * 0.8 * k,) * 2), (*(tip + way * (0.024 * k + claw[2])), *(claw[1] * 0.4 * k,) * 2)], least=0.002, per=2)
        both("ArmL", one.part(claw[0], 0.00002, ao=0.2, tone=lambda p, t: 0.15 * t))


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
    spots = dots([((LEG + 0.069 * cos(a), 0.069 * sin(a), z), 0.022) for z, turns in ((0.240, (0.3, 1.9, 3.5, 5.0)), (0.182, (1.1, 2.7, 4.3, 5.9))) for a in turns])
    both("LegL", c.part("fur", 0.00030, [("back2", spots)] * (species == "lynx") + [("paw", lambda p: 0.150 - p[:, 2]), ("toe", front), ("pink", pads)], ao=0.7))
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

    def layer(self, w, tips, top=74, low=12, out=0.054, flick=0.010, turn=0, **kw):
        """Locks side by side from the crown down to each of the tips, (az, el), by turns a little further off."""
        for k, (a, e) in enumerate(tips):
            self.lock(w, (180 + (a - 180) * 0.5, top, 0.044), (180 + (a - 180) * 0.9, (top + low) / 2, 0.056), (a, low, 0.056), (a + turn + (5 if k % 2 else -3), e, out + flick * (k % 2)), **{"full": 0.55, **kw})

    def gather(self, az, el, starts, w=0.058, lift=0.036):
        """Hair drawn over the head to one place, the shortest way from each start, where it comes up out of the rest."""
        way = lambda a, e: Vector((sin(rad(a)) * cos(rad(e)), -cos(rad(a)) * cos(rad(e)), sin(rad(e))))
        for a, e in starts:
            on = [(way(a, e).slerp(way(az, el), t), out) for t, out in ((0.14, 0.012), (0.36, lift - 0.004), (0.66, lift + 0.002), (0.97, lift))]
            self.lock(w, *((math.degrees(math.atan2(d.x, -d.y)), math.degrees(math.asin(d.z)), out) for d, out in on), root=0.25, full=0.6, tip=0.018, thick=0.44, melt=0.009)

    def curl(self, at, out, r, turn=0.0):
        """A round curl, wound up like a snail."""
        f, rows = facing(at, out, turn).to_3x3(), []
        for k in range(9):
            t = k / 8
            a, wide = 2 * pi * 1.35 * t, 0.62 * (1 - t) ** 0.8
            rows.append((*(at + f @ Vector((wide * cos(a), wide * sin(a), -0.25 + 0.72 * t)) * r), r * (0.46 - 0.10 * t), r * (0.46 - 0.10 * t)))
        self.clay.ball(at - out * r * 0.35, (r * 0.75,) * 3, 0.004)
        self.clay.sweep(rows, at - out, 0.004, per=2)

    def bun(self, at, out, r):
        """Wound into a bun, like a cinnamon roll."""
        out = Vector(out).normalized()
        f, rows = facing(at, out).to_3x3(), []
        for k in range(17):
            t = k / 16
            a, wide = 2 * pi * 2.2 * t, 0.62 * (1 - t) ** 0.7
            rows.append((*(at + f @ Vector((wide * cos(a), wide * sin(a), -0.30 + 0.95 * t ** 0.8)) * r), r * (0.44 - 0.12 * t), r * (0.44 - 0.12 * t)))
        self.clay.ball(at - out * r * 0.2, (r * 0.80,) * 3, 0.004)
        self.clay.sweep(rows, at - out, 0.004, per=2)

    def ringlet(self, at, long, r, turns=4.5, ahead=Vector((0, 0, -1))):
        """A corkscrew hanging from there."""
        side = Vector((ahead.z, 0, -ahead.x)).normalized()
        across, n, rows = ahead.cross(side), round(turns * 7), []
        for k in range(n + 1):
            t = k / n
            a, wide = 2 * pi * turns * t, r * 0.62 * sin(pi * min(1, 0.18 + 0.72 * t)) ** 0.7
            q = r * 0.78 * min(1, (1 - t) * 4 + 0.25)
            rows.append((*(at + ahead * long * t + side * wide * cos(a) + across * wide * sin(a)), q, q))
        self.clay.sweep(rows, None, 0.003, per=1)

    def parted(self, s, w=0.052, low=6, tip=20):
        """The front of hair parted in the middle, on one side of it: a lock past the temple and one on the brow."""
        self.lock(w, (s * 3, 74, 0.046), (s * 38, 60, 0.066), (s * 66, 40, 0.056), (s * 78, low, 0.046))
        self.lock(w * 0.9, (s * 3, 74, 0.048), (s * 18, 54, 0.070), (s * 30, 38, 0.058), (s * 33, tip, 0.040))

    def swept(self, s, low=18):
        """A fringe combed over to one side (1: the left one)."""
        self.lock(0.068, (s * -24, 76, 0.050), (s * -2, 59, 0.077), (s * 28, 43, 0.070), (s * 57, low, 0.044))
        self.lock(0.052, (s * -26, 74, 0.048), (s * -18, 52, 0.070), (s * -4, 37, 0.060), (s * 14, 23, 0.040))
        self.lock(0.050, (s * -26, 74, 0.048), (s * -44, 54, 0.065), (s * -54, 36, 0.055), (s * -52, 17, 0.040))
        self.lock(0.050, (s * -26, 76, 0.046), (s * -60, 56, 0.060), (s * -76, 32, 0.051), (s * -76, 4, 0.044))
        self.lock(0.050, (s * 30, 74, 0.046), (s * 62, 54, 0.060), (s * 77, 30, 0.051), (s * 77, 4, 0.044))

    def fringe(self, low=21, w=0.048, **kw):
        """A full one, straight down to the brows."""
        for k, a in enumerate((-50, -30, -10, 10, 30, 50)):
            self.lock(w, (a * 0.6, 76, 0.048), (a * 0.95, 56, 0.072), (a, 38, 0.063), (a * 1.02, low + 2 * (k % 2), 0.040), **{"full": 0.52, "tip": 0.0075, **kw})

    def falling(self, w, az, long, flick, start=52, out=0.050, wave=0.0, **kw):
        """A lock from the crown over the widest part of the head and freely down from there."""
        p, away = on_head(self.species, az, -6, out), Vector((sin(rad(az)), -cos(rad(az)), 0))
        self.lock(w, (180 + (az - 180) * 0.7, start, 0.034), (az, 20, out), p, *(p + Vector((0, 0, -long * t)) + away * (flick * t * t * t - 0.035 * t * (1 - t)) + Vector((-away.y, away.x, 0)) * wave * sin(2 * pi * t) for t in ((0.2, 0.4, 0.6, 0.8, 1.0) if wave else (0.4, 0.75, 1.0))), **{"full": 0.6, **kw})

    def combed(self, w, crest, low, long=0.0):
        """Brushed back from the brow over the head, side by side in one layer, down to the nape. crest: how high it stands
        over the brow. low: where it leaves the head at the nape; long: how far it hangs on from there."""
        for k, b in enumerate((-60, -44, -27, -9, 9, 27, 44, 60)):
            side, up = abs(b) / 60, 45 + abs(b) * 0.25
            az, el, less = 180 - b * 1.18, low + 14 * side + 5 * (k % 2), 1 - 0.8 * side
            on = [back(b, up, 0.000), back(b * 1.02, up + 9, 0.018 + crest * less * 0.75), back(b, 78, 0.022 + crest * less), back(b * 0.98, 106, 0.056 + 0.022 * less), (az, 18, 0.062)]
            p, away = on_head(self.species, az, el, 0.054), Vector((sin(rad(az)), -cos(rad(az)), 0))
            free = [p + Vector((0, 0, -long * (1 - 0.35 * side) * t)) + away * 0.055 * t * t for t in (0.35, 0.7, 1.0)] if long else []
            self.lock(w, *on, *([p] + free if long else [(az, el, 0.060 + 0.012 * (k % 2))]), root=0.45, full=0.5, melt=0.012)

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
        """Pressed down rather than cut off, so that locks stay whole, but for what stands up further than hair does."""
        c = clay.Clay(0.006)
        lo, hi = np.min([l[1] - l[3] for l in self.clay.lumps], 0) - 0.02, np.max([l[2] + l[3] for l in self.clay.lumps], 0) + 0.02

        def loose(p):
            """Where each point would be without the hat, which way is up, how much is left of its height there, and how far it is out of the room."""
            off, far, up = skull_far(self.species, p), room(p), clay.unit(p - np.array(HEAD))
            k = np.clip((off - 1.15 * far - 0.014) / 0.081, 0.25, 1)
            return p + up * (np.maximum(off - 0.014, 0) * (1 / k - 1))[:, None], up, k, np.minimum(far - 0.004, off - 0.012), off > 0.014  # never down to the skin

        def far(p):
            q, up, k, over, pressed = loose(p)
            d = np.maximum(over, 0.02)
            near = over < 0.02  # further out of the room it doesn't matter
            d[near] = self.clay.far(q[near])
            at = q.copy()
            i = np.flatnonzero(near & (k < 0.98) & (d < 0.10) & (d > -0.03))
            for h in (0.03, 0.06):  # nothing hollow is left under a lock that is pressed down
                above = q[i] + up[i] * (h * (1 - k[i]))[:, None]
                e = self.clay.far(above)
                more = e < d[i]
                at[i[more]], d[i[more]] = above[more], e[more]
            i = i[pressed[i] & (np.abs(d[i]) < 0.05)]
            steep = np.clip((self.clay.far(at[i] + up[i] * 0.003) - d[i]) / 0.003, -1, 1)
            d[i] /= np.sqrt(1 + steep ** 2 * (1 / k[i] ** 2 - 1))
            return -clay.melted(-d, -over, 0.006)
        c.add(far, lo, hi)
        c.facing = lambda p: clay.Clay.facing(c, p, 0.004)  # smoothly over the creases
        c.sweeps = [(lambda p, both=both: both(loose(p)[0]), a - 0.08, b + 0.08) for both, a, b in self.clay.sweeps]
        add("Head", self.piece(c, 0.00045, 0.0018))


HAIRDOS = []  # (group, Hairdo) of the model being made


def room_in_hats(hats, swell=lambda apart: 0.6 * apart):
    """How far points are outside of the room for hair in all of these accessories. Below the brim it widens again (swell: by how much, so many radians away), so that the hair
    swells out from under it."""
    middle, az, el = np.array((0, 0, 1.23)), np.radians(np.arange(0, 360, 4)), np.radians(np.arange(-66, 91, 3))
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
                if last and last > 0.2:  # not the underside, within the head
                    room[i] = min(room[i], last - 0.013)
    apart = np.arccos(np.clip(ways @ ways.T, -1, 1))
    room = (room + swell(apart)).min(1).reshape(len(az), len(el))
    for _ in range(3):
        room = (np.roll(room, 1, 0) + 2 * room + np.roll(room, -1, 0)) / 4
        room[:, 1:-1] = (room[:, :-2] + 2 * room[:, 1:-1] + room[:, 2:]) / 4

    def far(p):
        q = p - middle
        r = np.maximum(np.linalg.norm(q, axis=1), 1e-9)
        x = np.degrees(np.arctan2(q[:, 0], -q[:, 1])) % 360 / 4
        y = np.clip((np.degrees(np.arcsin(np.clip(q[:, 2] / r, -1, 1))) + 66) / 3, 0, len(el) - 1.001)
        i, j = x.astype(int) % len(az), y.astype(int)
        u, v, i_ = x % 1, y % 1, (i + 1) % len(az)
        return (r - ((room[i, j] * (1 - u) + room[i_, j] * u) * (1 - v) + (room[i, j + 1] * (1 - u) + room[i_, j + 1] * u) * v)) / 1.15
    return far


# ------------------------------------------------------------------ the eight: face and fur, then hair, then clothes

def cat_tail():
    """Long and slim, up in a curve, with rings and a soft tip."""
    c, back = clay.Clay(0.005), (0, -1.0, 0.9)
    c.sweep([(0, 0.10, 0.470, 0.038, 0.038), (0.010, 0.240, 0.455, 0.045, 0.045), (0.045, 0.340, 0.495, 0.050, 0.050), (0.105, 0.375, 0.600, 0.053, 0.053), (0.165, 0.360, 0.710, 0.057, 0.057),
             (0.215, 0.365, 0.820, 0.062, 0.062), (0.262, 0.385, 0.895, 0.052, 0.052), (0.312, 0.400, 0.945, 0.014, 0.014)], back)
    t = c.sweeps[0][0]
    for a, b, tip, w in (((0.215, 0.365, 0.800), (0.285, 0.395, 0.850), (0.330, 0.415, 0.880), 0.040), ((0.215, 0.360, 0.810), (0.225, 0.400, 0.910), (0.262, 0.425, 0.965), 0.040)):
        c.sweep([(*a, w, w * 0.8), (*b, w * 0.8, w * 0.65), (*tip, 0.008, 0.008)], back, 0.020)
    ring = lambda at, w: lambda p: (w - np.abs(t(p)[1] - at)) * 0.9
    add("Tail", c.part("tail", 0.00020, [("stripe", any_of(ring(0.40, 0.045), ring(0.58, 0.045), ring(0.74, 0.030))), ("tip", lambda p: p[:, 2] + 0.5 * p[:, 0] - 0.945 + 0.010 * np.sin(p[:, 1] * 90))], ao=0.5, smooth=0.0010))


def on_coat(*paints):
    """Areas of the head in the colours of a coat's pattern."""
    add("Head", FUR.patch(paints))


FUR = None  # the head of the model being made


def one_side(p, s, x, z, rx, rz):
    """An uneven oval on the left (1) or right (-1) half of the face."""
    u, v = (p[:, 0] * s - x) / rx, (p[:, 2] - z) / rz
    return np.where(p[:, 1] < 0.05, (1 + 0.07 * np.cos(3 * np.arctan2(v, u) + 1) - np.hypot(u, v)) * min(rx, rz), -1)


def tabby(face):
    """An eye patch, strokes on the brow and on each cheek."""
    on_coat(("mark", any_of(lambda p: one_side(p, 1, 0.146, 1.215, 0.104, 0.122), stroke((0, 37), (0, 56), 2.8), stroke((15, 38), (19, 53), 2.5), stroke((68, 14), (96, 20), 4.2), stroke((72, 1), (98, 5), 3.8))))


def ginger(face):
    """Three strokes over the brow, two on each cheek."""
    on_coat(("mark", any_of(stroke((0, 37), (0, 56), 2.8), stroke((15, 38), (19, 53), 2.5), stroke((68, 14), (96, 20), 4.2), stroke((72, 1), (98, 5), 3.8))))


def tuxedo(face, species="cat", top=1.350, wide=0.0):
    """White from the brow down over the snout, the cheeks and the chin."""
    def blaze(p):
        half = 0.004 + (0.036 + wide) * clay.ramp(top, top - 0.140, p[:, 2])
        return np.where(p[:, 1] < 0.02, -clay.melted(np.abs(p[:, 0]) - half, -(pale(species)(p) + 0.034), 0.05), -1)
    on_coat(("white", lambda p: np.minimum(blaze(p), top - p[:, 2])))


def calico(face):
    """A ginger patch over one eye, a dark one over the other half of the brow."""
    on_coat(("mark", lambda p: one_side(p, 1, 0.146, 1.215, 0.104, 0.122)), ("mark2", lambda p: one_side(p, -1, 0.170, 1.335, 0.115, 0.085)))


def siamese(face, species="cat"):
    """A dark mask on the muzzle and up between the eyes, paler towards its edge."""
    def mask(w, up, more):
        far = lambda p: (1 - np.sqrt((p[:, 0] / (w * (1 - 0.42 * np.clip((p[:, 2] - 1.130) / up, 0, 1)))) ** 2 + ((p[:, 2] - 1.130) / np.where(p[:, 2] > 1.130, up, 0.10)) ** 2)) * w * 0.6
        return lambda p: np.where(p[:, 1] < 0.03, -clay.melted(-far(p), -(pale(species)(p) + more), 0.03), -1)
    on_coat(("mark2", mask(0.170, 0.160, 0.030)), ("mark", mask(0.128, 0.118, 0.004)))


def himalayan(face):
    siamese(face, "rabbit")


def cat_male_hair():
    """Tousled, with a jagged fringe."""
    h = Hairdo("cat", ((0, 46), (50, 38), (78, 22), (100, 4), (130, -8), (180, -12)), 0.034, 0.036)
    h.layer(0.064, ((98, -4), (119, -18), (141, -18), (162, -30), (184, -26), (206, -32), (227, -20), (248, -18), (266, -4)))
    for s in (-1, 1):
        h.lock(0.052, (s * 36, 76, 0.046), (s * 64, 56, 0.060), (s * 78, 32, 0.051), (s * 78, 6, 0.046))
    for a, b, e in ((-46, -52, 18), (-24, -26, 14), (-2, 4, 20), (20, 28, 13), (42, 50, 19)):
        h.lock(0.052, (a * 0.5 + 6, 76, 0.050), (a * 0.85 + 2, 56, 0.074), ((a + b) / 2, 38, 0.064), (b, e, 0.044))
    h.done()


def cat_crest():
    """A mohawk, from the brow over the top to the nape: a row of big spikes that lean back."""
    h = Hairdo("cat")
    h.clay.sweep([(*over_head("cat", 0, a, 0.004), 0.050 * w, 0.034 * w) for a, w in ((40, 0.3), (52, 0.9), (75, 1), (100, 1), (125, 1), (150, 1), (172, 0.9), (192, 0.3))], HEAD)
    for k in range(8):
        along, up = 50 + 18 * k, 0.105 + 0.065 * sin(pi * min(1, 0.22 + k / 8.5))
        base = over_head("cat", 0, along)
        out, back_ = (base - HEAD).normalized(), (over_head("cat", 0, along + 2) - over_head("cat", 0, along - 2)).normalized()
        h.lock(0.058, base - out * 0.010 - back_ * 0.010, base + out * up * 0.35 - back_ * 0.004, base + out * up * 0.72 + back_ * 0.024, base + out * up + back_ * 0.078, thick=0.80, root=0.9, full=0.25, centre=base - back_ * 2, melt=0.016)
    h.done()


def cat_pompadour():
    """A big wave combed up from the brow and back between the ears."""
    h = Hairdo("cat", ((0, 50), (40, 45), (66, 30), (90, 14), (120, -4), (180, -12)), 0.044, 0.030)
    h.clay.ball(over_head("cat", 0, 66, 0.016), (0.190, 0.110, 0.080), 0.050)  # what the wave lies on
    h.combed(0.072, 0.070, -24)
    h.done()


def cat_mop():
    """Long and shaggy, nearly in the eyes."""
    h = Hairdo("cat", ((0, 46), (50, 36), (78, 10), (100, -14), (180, -32)), 0.036, 0.042)
    for k, a in enumerate((96, 117, 138, 159, 180, 201, 222, 243, 264)):
        h.falling(0.068, a, (0.07, 0.11, 0.09, 0.14, 0.11, 0.14, 0.09, 0.11, 0.07)[k], 0.055 + 0.020 * (k % 2), start=70, out=0.054)
    for s in (-1, 1):
        h.lock(0.054, (s * 34, 76, 0.046), (s * 62, 56, 0.066), (s * 77, 30, 0.057), (s * 81, 0, 0.052), (s * 75, -24, 0.054))
    for a, b, e in ((-50, -56, 13), (-30, -32, 9), (-10, -6, 14), (10, 15, 8), (30, 35, 13), (50, 57, 10)):
        h.lock(0.048, (a * 0.6, 76, 0.052), (a * 0.92, 57, 0.078), ((a + b) / 2, 38, 0.070), (b, e, 0.050))
    h.done()


@lean
def dungarees():
    """Sailor shirt, dungarees with a carrot in the bib, spotted neckerchief."""
    top(lambda i, j: "cloth" if i % 2 == 1 else "shirt")
    rolled_sleeves(lambda i, j: "cloth" if i in (5, 7) else "shirt", "shirt")
    cloth, hips = on_torso(), around([(z, rx, ry, cy) for z, rx, ry, cy in TROUSERS])
    with made_of("denim"):
        trousers("player", "player2")

        def bib(a):
            x, y = ellipse(0.128, 0.095, 0, 5)(a)
            return x * (1 - 0.9 * y), y
        sewn("Body", cloth, (0, 0, 0.700), (0, 1, 0), bib, "player", 0.012, seam=0.010)
        sewn("Body", cloth, (0, 0, 0.670), (0, -1, 0), ellipse(0.105, 0.080, 0, 4), "player", 0.012, seam=0.010)
        braces(cloth, 0.088, 0.052, 0.750, 0.700, 0.044, "player", 0.012)
        sewn("Body", on_torso(0.012), (0, 0, 0.682), (0, 1, 0), lambda a: (lambda x, y: (x, y if y > 0 else y * (1 + 0.25 * (1 - (x / 0.066) ** 2))))(*ellipse(0.066, 0.038, 0, 5)(a)), "player2", 0.007, 0.008, light=0.10)
        for s in (-1, 1):
            sewn("Body", hips, (s * 0.118, 0, 0.548), (-s * 0.25, 1, 0), ellipse(0.046, 0.040, 0, 4), "player", 0.006, 0.004, seam=0.009, light=0.05)
            sewn("Body", hips, (s * 0.110, 0, 0.535), (-s * 0.25, -1, 0), ellipse(0.050, 0.044, 0, 4), "player", 0.006, 0.004, seam=0.009, light=0.05)
        trouser_legs("player", "player2")
        sewn("LegL", on_leg, (0.121, 0, 0.292), (0, 1, 0), ellipse(0.046, 0.042, 0.2, 5), "player2", 0.007, 0.003, seam=0.009, thread="trim", light=0.10)
    add("Body", *carrot((0.008, -0.218, 0.727), 1))
    for s in (-1, 1):
        bead("Body", on_torso(0.020), s * 0.088, 0.768, 0.018, "brass")
    neckerchief()


def neckerchief():
    """Knotted at the back, its point on the chest."""
    c, cloth = clay.Clay(0.004), on_torso(0.010)
    roll(c, 0.128, 0.118, 0.920, 0.034, 0.030, 0.026)

    def fall(a):
        x, y = cos(a), sin(a)
        return (0.128 * x, 0.02 * y) if y > 0 else (0.128 * x * (1 + 0.80 * y), 0.090 * y)
    lay(c, cloth, (0, 0, 0.880), (0, 1, 0), fall, 0.010, 0.006, 0.014, r=0.008)
    c.ball((0, 0.160, 0.905), (0.034, 0.028, 0.030), 0.006)
    for s in (-1, 1):
        c.sweep([(s * 0.010, 0.168, 0.900, 0.012, 0.010), (s * 0.040, 0.196, 0.860, 0.028, 0.010), (s * 0.066, 0.206, 0.815, 0.032, 0.010), (s * 0.080, 0.212, 0.780, 0.010, 0.008)], (0, 0, 0.84), 0.004, least=0.004)
    skin = cloth_part("Body", c, "player2")
    for x, z in ((-0.056, 0.852), (0, 0.848), (0.056, 0.852), (-0.027, 0.816), (0.027, 0.816)):
        add("Body", moved(ball((0, 0, 0), (0.0105, 0.0105, 0.0035), 10, 3, "shirt", ao=0.2), facing(*skin.ray_cast(Vector((x, -0.6, z)), Vector((0, 1, 0)))[:2])))


def cat_female_hair():
    """A bob that curls outwards at the ends, parted at the side."""
    h = Hairdo("cat", ((0, 46), (45, 38), (72, 20), (100, -14), (180, -38)), 0.036, 0.032)
    for k, a in enumerate((98, 118, 139, 160, 180, 200, 221, 242, 262)):
        h.falling(0.072, a, (0.045, 0.060, 0.070, 0.080, 0.080, 0.080, 0.070, 0.060, 0.045)[k], 0.105, start=70, out=0.052)
    for s in (-1, 1):  # framing the cheeks
        h.lock(0.052, (s * 10 - 8, 74, 0.046), (s * 50, 58, 0.066), (s * 72, 34, 0.057), (s * 81, 4, 0.054), (s * 83, -22, 0.062), (s * 94, -33, 0.106))
    h.lock(0.056, (-12, 74, 0.048), (-30, 54, 0.070), (-44, 38, 0.060), (-54, 20, 0.041))
    h.lock(0.062, (-6, 74, 0.050), (14, 56, 0.076), (34, 40, 0.066), (55, 19, 0.043))
    h.lock(0.042, (-8, 73, 0.048), (-11, 53, 0.068), (-14, 37, 0.056), (-5, 24, 0.037))
    h.done()


def curls(species, where, count, r, lift, color="hair", covered=lambda d: (TOP if d.z > 0.70 else FRINGE if d.y < -0.3 else NAPE) | (BAND if abs(math.degrees(math.acos(d.z * cos(rad(6)) - d.y * sin(rad(6)))) - 40) < 9 else 0)):
    """Round curls, or wool, all over a part of the head."""
    rnd, wool = random.Random(3), {}
    for i in range(count):
        z = 1 - 2 * (i + 0.5) / count
        a = i * 2.399963
        d = Vector((math.sqrt(1 - z * z) * cos(a), math.sqrt(1 - z * z) * sin(a), z))
        if where(d):
            q = r * rnd.uniform(0.88, 1.15)
            wool.setdefault(covered(d), clay.Clay(0.0045)).ball(HEAD + skull(species)(d) + d * lift, (q * 1.08, q * 1.08, q), r * 0.35)
    for cover, c in wool.items():
        with under(cover):
            add("Head", c.part(color, 0.00040, ao=0.9, smooth=0.0024))


def puff(at, r, color="hair"):
    """A cloud of curls."""
    add("Head", ball(at, (r * 0.8,) * 3, 11, 7, color, ao=0.5))
    for i in range(11):
        z = 1 - 2 * (i + 0.5) / 11
        d = Vector((math.sqrt(1 - z * z) * cos(i * 2.399963), math.sqrt(1 - z * z) * sin(i * 2.399963), z))
        add("Head", ball(at + d * r * 0.72, (r * 0.45,) * 3, 12, 8, color, ao=0.8, tone=0.04 * (i % 3 - 1)))


def cat_ponytail():
    """A ponytail at the nape with a big bow, the fringe to one side."""
    h = Hairdo("cat", ((0, 46), (45, 38), (75, 22), (100, -6), (140, -30), (180, -36)), 0.042, 0.012)
    h.gather(180, 14, [(s * a, e) for s in (-1, 1) for a, e in ((68, 38), (88, 20), (106, 0), (128, -18), (154, -30), (24, 74), (90, 78))] + [(180, -34)])
    h.swept(-1)
    h.done()
    knot, tail = on_head("cat", 180, 14, 0.056), Hairdo("cat")
    for x, l, w in ((0.0, 1.0, 0.070), (-0.052, 0.90, 0.058), (0.052, 0.94, 0.058), (-0.026, 0.70, 0.052), (0.030, 0.64, 0.050)):
        near = 0.018 if l < 0.8 else 0.0
        tail.lock(w, knot + Vector((x * 0.2, -0.010, 0.0)), knot + Vector((x * 0.8, 0.060 + near, 0.006)), knot + Vector((x * 1.4, 0.098 + near, -0.080)), knot + Vector((x * 1.5, 0.086 + near, -0.200 * l)), knot + Vector((x * 0.6 + 0.020, 0.124 + near, -0.330 * l)),
                  thick=0.62, root=0.35, full=0.45, centre=knot + Vector((0, -0.4, -0.1)))
    tail.done(NAPE)
    with under(NAPE):
        tie(knot + Vector((0, 0.008, 0)), (0, 1, 0), 0.040, (0, 0.15, 1), 1.15)


def cat_plaits():
    """Parted in the middle, a plait on either side of the front."""
    h = Hairdo("cat", ((0, 46), (45, 38), (75, 18), (100, -14), (140, -36), (180, -42)), 0.040, 0.016)
    for s in (-1, 1):
        h.gather(s * 98, -26, [(s * a, e) for a, e in ((176, 72), (177, 46), (177, 20), (177, -6), (176, -32), (150, -42))], 0.056)
        h.lock(0.056, (s * 3, 74, 0.046), (s * 36, 60, 0.066), (s * 64, 42, 0.056), (s * 82, 14, 0.048), (s * 94, -16, 0.042))
        h.lock(0.046, (s * 3, 74, 0.048), (s * 17, 54, 0.070), (s * 28, 38, 0.058), (s * 31, 21, 0.039))
    h.done()
    for s in (-1, 1):
        braided("cat", 0.050, [(s * 0.250, 0.085, 1.150), (s * 0.338, 0.010, 1.085), (s * 0.362, -0.070, 1.035), (s * 0.338, -0.155, 0.985), (s * 0.300, -0.215, 0.935)], (s * 0.6, -0.8, 0.25), 0.075)


def cat_pixie():
    """Short, feathered, swept to one side."""
    h = Hairdo("cat", ((0, 46), (50, 38), (76, 20), (100, 2), (130, -12), (180, -18)), 0.032, 0.034)
    h.layer(0.056, ((92, -8), (110, -14), (128, -24), (146, -24), (164, -34), (182, -32), (200, -36), (218, -26), (236, -24), (254, -12), (270, -8)), out=0.040, flick=0.014, turn=6)
    h.swept(1, 14)
    h.done()


@lean
def pinafore():
    """Puff-sleeved blouse, pinafore dress with an apron, a ribbon on the tail."""
    cloth, round_ = on_torso(), on_skirt(folds=0.024)
    top("shirt")
    flat_collar("shirt")
    bead("Body", on_torso(0.012), 0, 0.862, 0.015, "player2")
    puff_sleeves("shirt", "player2")
    sewn("Body", cloth, (0, 0, 0.700), (0, 1, 0), ellipse(0.122, 0.082, 0, 4), "player", 0.010, seam=0.010)
    sewn("Body", cloth, (0, 0, 0.700), (0, -1, 0), ellipse(0.122, 0.078, 0, 4), "player", 0.010, seam=0.010)
    braces(cloth, 0.092, 0.080, 0.750, 0.750, 0.048, "player", 0.012)
    for s in (-1, 1):
        bead("Body", on_torso(0.017), s * 0.094, 0.758, 0.015, "shine")
    waist("player2", 0.597, 0.655, 0.028)
    bloomers("shirt")
    skirt(lambda i, j: "player2" if i == 5 else "player", folds=0.024)
    apron = lambda a: (lambda x, y: (x * (1 - 0.9 * y), y))(*ellipse(0.150, 0.130, 0, 3.6)(a))
    c = clay.Clay(0.0035)  # with its frill in one
    lay(c, round_, (0, 0, 0.484), (0, 1, 0), scalloped(apron, 17, 0.024), 0.006, n=204)
    at = lay(c, round_, (0, 0, 0.484), (0, 1, 0), apron, 0.013, melt=0.003)
    skin = cloth_part("Skirt", c, "shirt")
    stitches_on("Skirt", skin, at, (0, 1, 0), smaller(apron, 0.012), 0.0014, "player2", n=48)
    lifted = lambda p: round_(p) - 0.013
    sewn("Skirt", lifted, (0.056, 0, 0.478), (0, 1, 0), ellipse(0.052, 0.042, 0, 4), "player", 0.006, 0.010, paints=[("player2", lambda p: p[:, 2] - 0.503)])
    add("Skirt", *carrot(touch(lifted, (0.056, -1, 0.528), (0, 1, 0))[0] + Vector((0, -0.006, 0)), 0.9, 0.2))
    soft_bow("Body", (0, 0.236, 0.635), (0, 1, 0), 1.35, "player2", 0.15)
    way = Vector((0.110, -0.012, 0.220)).normalized()
    side = way.orthogonal().normalized()
    at = Vector((0.162, 0.361, 0.705))
    add("Tail", cuff([at + (side * cos(a) + way.cross(side) * sin(a)) * 0.058 for a in (2 * pi * k / 24 for k in range(24))], 0.013, "player2", n=8))
    soft_bow("Tail", at + Vector((-0.012, -0.066, 0.002)), (-0.15, -1, 0.1), 0.7, "player2")


@lean
def oilskin():
    """A flared raincoat with a hood and toggles, wellingtons."""
    with made_of("oilskin"):
        raincoat()
    trousers("cloth", "cloth")
    leggings("cloth")
    wellingtons("player2", "trim", 0.225)


def raincoat():
    body = [oval((0, cy, z), rx + 0.020, ry + 0.020, 36, 2.2) for z, rx, ry, cy in spline(TORSO, 3) if 0.60 <= z <= 0.925]
    add("Body", loft(creased(body, 0.004, seed=11, count=3, steep=14, where=lambda t: 1 - t), "player"))
    cloth, flare = on_torso(0.020), on_skirt(0.300, 0.322, 0.010)
    skirt(lambda i, j: "player2" if i in (5, 6) else "player", hem=0.300, flare=0.322, folds=0.010)
    sewn("Body", cloth, (0, 0, 0.750), (0, 1, 0), oblong(0.026, 0.140, 0.010), "player2", 0.006)
    toggles(on_torso(0.026), (0.845, 0.775, 0.705))
    waist("player2", 0.592, 0.650, 0.040)
    belt_buckle(0.621)
    flap_pocket("Skirt", flare, 0.140, 0.480, 0.25, 0.058, 0.054, "player", "player2")
    soft_hood("player")
    long_sleeves("player", "player2")


def stockings(color, color2, top_=0.300):
    """Knitted, in stripes, turned down at the top."""
    with made_of("knit"):
        both("LegL", loft([oval((LEG, 0, top_ - 0.025 * k), 0.068, 0.068, few(22, 18)) for k in range(7)], lambda i, j: color2 if i % 2 else color))
        both("LegL", loft([oval((LEG, 0, top_ + z), r, r, few(26, 20)) for z, r in ((0.010, 0.062), (0.012, 0.071), (0.006, 0.0745), (-0.016, 0.0745), (-0.022, 0.071), (-0.022, 0.060))], color2))


@lean
def fisher_jumper():
    """A thick patterned jumper with a roll neck, shorts, long socks, boots."""
    star = ("11111111", "00000000", "00010000", "10111010", "01101100", "10111010", "00010000", "00000000", "11111111")

    def nordic(i, j):
        k = i - 14
        return ("player2" if star[k][j % 8] == "1" and k in (0, 8) else "shirt" if star[k][j % 8] == "1" else "player2" if k in (1, 7) else "player2") if 0 <= k < 9 else "shirt" if i in (12, 24) and j % 2 else "player"
    with made_of("knit"):
        add("Body", loft(creased([oval((0, cy, z), rx + 0.013, ry + 0.013, 64, 2.2) for z, rx, ry, cy in spline(TORSO, 6) if z > 0.585], 0.006, seed=8, count=3, steep=16, where=lambda t: 1 - t), lambda i, j: nordic(i + 3, j)))
        add("Body", loft([ribbed(0.616 + 0.036 * sin(rad(a)), 0.004 + 0.024 * cos(rad(a))) for a in range(-90, 91, 30)], "player2"))
        collar_band("player2", 0.004)
        long_sleeves(lambda i, j: "shirt" if i == 5 else "player", "player2", 0.009, "knitted")
    trousers("cloth", "cloth")
    shorts("cloth", "cloth", 0.2)
    stockings("shirt", "player2")
    boots("leather", "shirt", 0.17)


def ribbed(z, off, n=64, rx=0.247, ry=0.222, y=-0.014):
    """A ring of a knitted band: ribs all around."""
    out = []
    for j, p in enumerate(oval((0, y, z), rx + off, ry + off, n, 2.2)):
        away = Vector((p.x, p.y - y, 0)).normalized()
        out.append(p + away * 0.0030 * cos(pi * j / 2))
    return out


@lean
def berry_picker():
    """Striped tee, dungaree shorts with a daisy in the bib, long socks, boots."""
    cloth = on_torso()
    top(lambda i, j: "player2" if i % 2 else "shirt")
    rolled_sleeves(lambda i, j: "player2" if i in (5, 7) else "shirt", "shirt")
    flat_collar("shirt")
    with made_of("denim"):
        trousers("player", "player2")
        sewn("Body", cloth, (0, 0, 0.705), (0, 1, 0), ellipse(0.118, 0.092, 0, 5), "player", 0.010, seam=0.010)
        sewn("Body", cloth, (0, 0, 0.690), (0, -1, 0), ellipse(0.122, 0.082, 0, 4), "player", 0.010, seam=0.010)
        braces(cloth, 0.092, 0.082, 0.755, 0.740, 0.044, "player", 0.012)
        sewn("Body", on_torso(0.010), (0, 0, 0.688), (0, 1, 0), heart(0.054), "player2", 0.006, 0.010, light=0.10, spot=0.0001, smooth=0.0003)
        shorts("player", "player2")
    for s in (-1, 1):
        bead("Body", on_torso(0.018), s * 0.094, 0.766, 0.018, "brass")
    p, normal = touch(on_torso(0.016), (0.010, -1, 0.745), (0, 1, 0))
    f, petals = facing(p + normal * 0.006, normal, 0.3), clay.Clay(0.0028)
    for k in range(7):
        a = 2 * pi * k / 7
        petals.sweep([(*(f @ Vector((cos(a) * r, sin(a) * r, z))), w, 0.006) for r, w, z in ((0.006, 0.007, 0.004), (0.022, 0.0125, 0.006), (0.030, 0.0115, 0.007))], f @ Vector((0, 0, -0.2)), 0.002, least=0.004, per=3)
    cloth_part("Body", petals, "shine", 0.0001, light=-0.05)
    add("Body", moved(ball((0, 0, 0.010), (0.0125, 0.0125, 0.008), 14, 6, "brass", ao=0), f))
    stockings("shirt", "player2")
    boots("leather", "shirt", 0.17)


def rabbit_tail():
    """A powder puff."""
    c, o = clay.Clay(0.005), Vector((0, 0.245, 0.505))
    c.ball(o, (0.080,) * 3)
    for i in range(22):
        z = 1 - 2 * (i + 0.5) / 22
        d = Vector((math.sqrt(1 - z * z) * cos(i * 2.399963), z, math.sqrt(1 - z * z) * sin(i * 2.399963)))
        c.ball(o + d * 0.070, (0.037 + 0.005 * (i % 3),) * 3, 0.014)
    add("Tail", c.part("tip", 0.00016, ao=0.8, smooth=0.0010))


def dutch(face):
    """A white wedge from between the ears down to the cheeks."""
    tuxedo(face, "rabbit", 1.440, 0.012)


def english_spot(face):
    """Rings around the eyes, spots on the cheeks and the brow, a dark nose."""
    rings = beside(FACES["rabbit"][5][0], FACES["rabbit"][5][1], 0.088, 0.104)
    on_coat(("mark2", any_of(rings, beside(0.020, 1.122, 0.040, 0.030), dots([(on_head("rabbit", s * a, e, 0.012), r) for s in (-1, 1) for a, e, r in ((70, 12, 0.024), (84, -2, 0.021), (72, -14, 0.022), (92, 16, 0.020))] + [(on_head("rabbit", 5, 46), 0.030)]))))


def rabbit_male_hair():
    """A bowl cut: locks of one length all around from the crown."""
    h = Hairdo("rabbit", ((0, 42), (50, 34), (78, 14), (106, 0), (180, -8)), 0.036, 0.028)
    for a, e in ((0, 20), (24, 21), (48, 17), (70, 4), (92, -6), (115, -13), (137, -15), (158, -17), (180, -16), (202, -17), (223, -15), (245, -13), (268, -6), (290, 4), (312, 17), (336, 21)):
        h.lock(0.062, (a, 80, 0.044), (a, 58, 0.064), (a, e + 21, 0.064), (a, e, 0.046), full=0.60, tip=0.0085)
    h.done()


def rabbit_curls():
    """A mop of round curls."""
    h = Hairdo("rabbit", ((0, 44), (50, 36), (80, 16), (110, -4), (180, -18)), 0.020, 0.020)
    for i in range(96):
        z = 1 - 2 * (i + 0.5) / 96
        d = Vector((math.sqrt(1 - z * z) * cos(i * 2.399963), math.sqrt(1 - z * z) * sin(i * 2.399963), z))
        if z > 0.62 + 0.10 * d.y or z > -0.14 and d.y > 0.12 or z > 0.30 and d.y > -0.25:
            h.curl(HEAD + skull("rabbit")(d) + d * 0.030, d, 0.062 * (1 + 0.12 * (i % 3 - 1)), i * 1.7)
    h.done()


def rabbit_sweep():
    """Long on top and swept over to one side, short behind."""
    h = Hairdo("rabbit", ((0, 44), (50, 36), (78, 20), (100, 4), (130, -6), (180, -10)), 0.032, 0.034)
    h.layer(0.060, ((94, -4), (114, -14), (134, -14), (155, -24), (176, -20), (197, -25), (218, -15), (240, -14), (262, -4)))
    h.lock(0.048, (52, 74, 0.046), (70, 54, 0.058), (80, 32, 0.050), (78, 8, 0.044))
    h.lock(0.052, (-34, 74, 0.046), (-64, 54, 0.062), (-80, 30, 0.054), (-80, 0, 0.046))
    for a, e in ((62, 21), (40, 18), (16, 12), (-10, 6)):
        h.lock(0.062, (a, 78, 0.050), (a - 14, 59, 0.080), (a - 38, 41, 0.074), (a - 60, e, 0.050))
    h.done()


def rabbit_topknot():
    """Everything combed up into a knot behind the ears."""
    h = Hairdo("rabbit", ((0, 44), (45, 37), (75, 20), (100, 0), (140, -14), (180, -18)), 0.038, 0.010)
    h.gather(180, 64, [(s * a, e) for s in (-1, 1) for a, e in ((12, 42), (36, 38), (60, 29), (82, 14), (104, -2), (128, -10), (154, -14))] + [(180, -16)], 0.056)
    h.done()
    knot, bun = on_head("rabbit", 180, 62, 0.040), Hairdo("rabbit")
    up = (knot - HEAD).normalized()
    bun.bun(knot + up * 0.066, up, 0.086)
    bun.done(TOP)
    with under(TOP):
        tie(knot + up * 0.012, up, 0.074)


@lean
def waistcoat():
    """Waistcoat over a shirt with a bow tie, corduroy trousers, a carrot in the pocket."""
    top("shirt")
    rolled_sleeves("shirt", "shirt")
    neck = lambda x, z: (np.maximum(0.62 * (z - 0.715), -0.006) - x) * 0.85
    points = lambda p: 0.602 - 0.024 * np.exp(-((np.abs(p[:, 0]) - 0.064) / 0.046) ** 2) * (p[:, 1] < 0)
    far = around([(z, rx + 0.016 + 0.018 * max(0, min(1, (0.70 - z) / 0.08)), ry + 0.016 + 0.018 * max(0, min(1, (0.70 - z) / 0.08)), cy) for z, rx, ry, cy in spline(TORSO, 6)])
    jacket(far, points, 0.890, neck, "player", 0.016, "player2")
    for z in (0.690, 0.650, 0.612):
        bead("Body", far, 0.014, z, 0.0125, "brass")
    for s in (-1, 1):  # two pockets, one with a carrot, one with a watch
        sewn("Body", far, (s * 0.122, 0, 0.660), (-s * 0.15, 1, 0), ellipse(0.046, 0.036, 0, 4), "player2", 0.006, 0.006)
    add("Body", *carrot(touch(far, (-0.124, -1, 0.705), (0, 1, 0))[0] + Vector((0, -0.004, 0)), 0.95, -0.15))
    chain = clay.Clay(0.0028)
    chain.sweep([(*(p + n * 0.007), 0.0048, 0.0048) for p, n in (touch(far, (0.014 + 0.012 * t, -1, 0.650 + 0.0045 * t - 0.030 * sin(pi * t / 8)), (0, 1, 0)) for t in range(9))], (0, 0, 0.65), least=0.003, per=2)
    cloth_part("Body", chain, "brass", 0.00005)
    pointed_collar("shirt", 0.004)
    soft_bow("Body", (0, -0.178, 0.876), (0, -1, 0.1), 0.85, "player2")
    trousers("cloth", "cloth")
    trouser_legs("cloth", "cloth")


def rabbit_female_hair():
    """A round bob with a full fringe, the ends curling in under the cheeks."""
    h = Hairdo("rabbit", ((0, 42), (50, 34), (74, 14), (100, -18), (180, -42)), 0.042, 0.032)
    for k, a in enumerate((96, 117, 138, 159, 180, 201, 222, 243, 264)):
        h.falling(0.074, a, 0.125 + 0.012 * (k % 2), -0.045, start=70, out=0.062, full=0.60, tip=0.0085)
    for s in (-1, 1):
        h.lock(0.058, (s * 34, 76, 0.046), (s * 62, 56, 0.068), (s * 78, 26, 0.062), (s * 83, -8, 0.068), (s * 75, -36, 0.050), tip=0.0085)
    h.fringe()
    h.done()


def rabbit_buns():
    """Two buns low behind the cheeks."""
    h = Hairdo("rabbit", ((0, 42), (50, 34), (75, 18), (100, -14), (140, -36), (180, -42)), 0.040, 0.014)
    for s in (-1, 1):
        h.gather(s * 112, -4, [(s * a, e) for a, e in ((66, 38), (76, 26), (100, 72), (174, 70), (177, 46), (177, 20), (177, -8), (174, -34), (138, -36))], 0.054)
    h.fringe()
    h.done()
    for s in (-1, 1):
        at, bun = on_head("rabbit", s * 110, -4, 0.030), Hairdo("rabbit")
        out = Vector((s, 0.28, -0.05)).normalized()
        bun.bun(at + out * 0.058, out, 0.080)
        bun.done(0)
        tie(at + out * 0.010, out, 0.074, (s * 0.15, -1, 0.45), 0.80)


def rabbit_waves():
    """Long loose waves down the back."""
    h = Hairdo("rabbit", ((0, 44), (45, 37), (72, 18), (100, -14), (180, -40)), 0.036, 0.030)
    for k, a in enumerate((98, 118, 139, 160, 180, 200, 221, 242, 262)):
        h.falling(0.070, a, (0.20, 0.25, 0.28, 0.30, 0.31, 0.30, 0.28, 0.25, 0.20)[k], 0.055, start=70, out=0.054, wave=0.024, full=0.7, melt=0.013)
    h.swept(1)
    h.done()


def rabbit_ringlets():
    """Tight ringlets bouncing at both sides."""
    h = Hairdo("rabbit", ((0, 42), (50, 34), (75, 18), (100, -14), (140, -34), (180, -40)), 0.040, 0.014)
    for s in (-1, 1):
        h.gather(s * 106, 6, [(s * a, e) for a, e in ((62, 42), (76, 26), (100, 74), (174, 72), (177, 48), (177, 22), (177, -6), (172, -32), (136, -34), (108, -8))], 0.054)
    h.fringe()
    h.done()
    for s in (-1, 1):
        knot, locks = on_head("rabbit", s * 104, 6, 0.046), Hairdo("rabbit")
        for x, y, l, r in ((0.030, -0.030, 0.215, 0.031), (0.046, 0.032, 0.240, 0.033), (0.004, 0.078, 0.215, 0.030)):
            locks.ringlet(knot + Vector((s * x, y, -0.022)), l, r)
        locks.clay.ball(knot + Vector((s * 0.020, 0.024, -0.020)), (0.050, 0.066, 0.036), 0.010)
        locks.done(0)
        tie(knot + Vector((s * 0.004, 0.006, 0.004)), (s * 0.8, 0.1, -0.5), 0.044, (s * 0.15, -1, 0.3), 0.95)


def thick_top(color, off):
    """A sweater or jacket over the torso."""
    part = add("Body", loft([oval((0, cy, z), rx + off, ry + off, few(36, 32), 2.2) for z, rx, ry, cy in spline(TORSO, 2) if 0.60 <= z <= 0.925], color))
    return bvh(part)


@lean
def hoodie():
    """A hooded sweater with a carrot on the chest and a pouch, corduroy trousers."""
    thick_top("player", 0.018)
    cloth = on_torso(0.018)
    with made_of("knit"):
        add("Body", loft([ribbed(0.618 + 0.030 * sin(rad(a)), 0.006 + 0.022 * cos(rad(a))) for a in range(-90, 91, 30)], "player2"))
        long_sleeves("player", "player2", cuffs="knitted")
    soft_hood("player")
    pouch = lambda a: (lambda x, y: (x * (1 - 0.34 * clay.ramp(-0.024, 0.036, y)), y))(*oblong(0.116, 0.042, 0.014)(a))
    sewn("Body", cloth, (0, 0, 0.691), (0, 1, 0), pouch, "player2", 0.007, 0.006, n=144, light=0.08)
    sewn("Body", cloth, (0, 0, 0.786), (0, 1, 0), lambda a: (0.027 * cos(a) * (1 + 0.45 * sin(a)), 0.036 * sin(a)), "carrot", 0.004, 0.004)
    c = clay.Clay(0.003)
    for x, turn, h in ((-0.017, 0.5, 0.827), (0, 0, 0.831), (0.017, -0.5, 0.827)):
        lay(c, cloth, (x, 0, h), (0, 1, 0), ellipse(0.0085, 0.019, turn), 0.004, 0.002, 0.002, r=0.004)
    cloth_part("Body", c, "leaf", 0.0001)
    c = clay.Clay(0.0032)
    for s in (-1, 1):
        rows = [touch(cloth, (s * x, -1, z), (0, 1, 0)) for x, z in ((0.046, 0.885), (0.052, 0.850), (0.055, 0.815), (0.055, 0.790))]
        c.sweep([(*(p + n * 0.006), 0.0065, 0.0065) for p, n in rows], (0, 0, 0.8), least=0.004)
        c.ball(rows[-1][0] + rows[-1][1] * 0.007, (0.0105, 0.0105, 0.014), 0.002)
    cloth_part("Body", c, "shirt", 0.0001)
    trousers("cloth", "cloth")
    trouser_legs("cloth", "cloth", 0.25)


def bee(at, normal, k=1.0):
    """Round and content, with two wings."""
    f = facing(at, normal, -0.5) @ Matrix.Scale(k, 4)
    put = lambda *p: f @ Vector(p)
    body, head, wings = clay.Clay(0.0028), clay.Clay(0.0028), clay.Clay(0.0028)
    body.sweep([(*put(x, 0, 0.004), r * k, r * k) for x, r in ((-0.018, 0.016), (-0.006, 0.0225), (0.010, 0.0225), (0.020, 0.017))], least=0.004)
    head.ball(put(0.031, 0, 0.006), (0.0145 * k,) * 3)
    for x, y, l in ((-0.004, 0.018, -0.020), (0.008, 0.018, 0.012)):
        wings.sweep([(*put(x, y, 0.016), 0.006 * k, 0.004 * k), (*put(x + l * 0.6, y + 0.018, 0.022), 0.013 * k, 0.005 * k), (*put(x + l, y + 0.032, 0.025), 0.012 * k, 0.005 * k)], put(0, 0.02, -0.3), 0.002, least=0.003)
    way, o = np.array((f.to_3x3() @ Vector((1, 0, 0))).normalized()), np.array(put(0, 0, 0))
    along = lambda p: (p - o) @ way / k
    cloth_part("Body", body, "brass", 0.00002, [("dark", lambda p: np.maximum(0.0045 - np.abs(along(p) + 0.014), 0.0045 - np.abs(along(p) - 0.006)))], line=0.003, smooth=0.0002)
    cloth_part("Body", head, "dark", 0.00006)
    cloth_part("Body", wings, "shine", 0.00006, light=-0.08)


@lean
def beekeeper():
    """A roomy zipped suit with a stand-up collar, gauntlets, a belt and a bee that has come along."""
    thick_top("player", 0.022)
    cloth = on_torso(0.022)
    trousers("player", "player")
    waist("leather", 0.594, 0.644, 0.036)
    belt_buckle(0.619)
    sewn("Body", cloth, (0, 0, 0.765), (0, 1, 0), oblong(0.018, 0.132, 0.008), "player2", 0.005)
    c = clay.Clay(0.003)
    p, n = touch(on_torso(0.027), (0, -1, 0.862), (0, 1, 0))
    c.sweep([(*(p + n * 0.004), 0.0085, 0.006), (*(p + n * 0.007 + Vector((0, 0, -0.014))), 0.007, 0.005), (*(p + n * 0.008 + Vector((0, 0, -0.030))), 0.011, 0.006)], (0, 0, 0.84), least=0.004)
    cloth_part("Body", c, "brass", 0.00006)
    collar_band("shirt", 0.004)  # the veil is pinned to it
    long_sleeves("player", "leather")
    flap_pocket("Body", cloth, 0.108, 0.752, 0.2, 0.040, 0.038, "player", "player2")
    at, normal = touch(cloth, (0.100, -1, 0.835), (0, 1, 0))
    bee(at + normal * 0.012, normal, 1.15)
    both("LegL", loft(creased([oval((LEG, 0, z), r, r, 28) for z, r in spline([(0.50, 0.095), (0.42, 0.123), (0.32, 0.119), (0.24, 0.114), (0.200, 0.104), (0.18, 0.08)], 2)], 0.004, seed=4, count=3, steep=30), "player"))
    boots("leather", "leather", 0.17)


@lean
def summer_dress():
    """Summer dress with a white collar and hem, a big sash, wellingtons."""
    top("player")
    flat_collar("shirt")
    bead("Body", on_torso(0.012), 0, 0.860, 0.017, "brass")
    puff_sleeves("player", "trim")
    waist("trim", 0.600, 0.662, 0.026)
    trousers("shirt", "shirt")
    leggings("shirt")
    round_ = skirt(lambda i, j: "trim" if i in (5, 6) else "player", flare=0.315, folds=0.024)
    for ring, (z, m) in enumerate(((0.520, 8), (0.435, 8), (0.350, 8))):
        for k in range(m):
            a = 2 * pi * (k + 0.5 * (ring % 2)) / m + 0.3
            d = Vector((cos(a), sin(a), 0))
            hit, nrm = round_.ray_cast(d * 1 + Vector((0, 0, z)), -d)[:2]
            add("Skirt", moved(ball((0, 0, 0), (0.017, 0.017, 0.005), 10, 4, "shine", ao=0, tone=-0.1), facing(hit, nrm)))
    soft_bow("Body", (0, 0.248, 0.644), (0, 1, 0), 1.6, "trim")
    wellingtons("cloth", "shirt")


def apron_front(color, half=0.215, low=0.330, z0=0.625):
    """The part of an apron below the belt: it hangs in front of the legs without touching them."""
    over = skirt("player", hem=0.29, flare=0.285, folds=0.0, shown=False)
    z, h = (z0 + low) / 2, (z0 - low) / 2
    add("Skirt", decal(over, (0, 0, z), (0, 1, 0), lambda a: ((lambda x, y: (x * (1 - 0.5 * y), y))(*ellipse(half, h, 0, 4.5)(a))), (0.006, 0.009), color, n=40, rings=4, ao=0.4))
    return over


@lean
def garden_apron():
    """Striped tee, a long apron with a trowel in its pocket, wellingtons."""
    cloth, over = on_torso(), on_skirt(0.29, 0.285, 0)
    top(lambda i, j: "player2" if i % 2 else "shirt")
    rolled_sleeves(lambda i, j: "player2" if i in (5, 7) else "shirt", "shirt")
    neck_ring(0.022, "shirt")
    trousers("cloth", "cloth")
    tucked_legs("cloth", 0.196)
    sewn("Body", cloth, (0, 0, 0.722), (0, 1, 0), lambda a: (lambda x, y: (x * (1 - 1.6 * y), y))(*ellipse(0.122, 0.106, 0, 4.5)(a)), "player", 0.010, seam=0.010)
    braces(cloth, 0.078, 0.056, 0.790, 0.630, 0.032, "player2", 0.013)
    sewn("Body", on_torso(0.010), (0, 0, 0.742), (0, 1, 0), heart(0.040), "player2", 0.005, 0.007, spot=0.0001, smooth=0.0003)
    apron = lambda a: (lambda x, y: (x * (1 - 0.5 * y), y))(*ellipse(0.215, 0.148, 0, 4.5)(a))
    sewn("Skirt", over, (0, 0, 0.477), (0, 1, 0), apron, "player", 0.008)
    waist("player2", 0.594, 0.646, 0.034)
    soft_bow("Body", (0, 0.250, 0.632), (0, 1, 0), 1.35, "player2")
    lifted = lambda p: over(p) - 0.008
    for s in (-1, 1):
        sewn("Skirt", lifted, (s * 0.098, 0, 0.490), (0, 1, 0), ellipse(0.072, 0.054, 0, 5), "player2", 0.008, 0.012, seam=0.010, light=0.08)
    add("Skirt", *carrot(touch(lifted, (0.098, -1, 0.552), (0, 1, 0))[0] + Vector((0, -0.008, 0)), 1.0, -0.15))
    at, neck_, grip = touch(lifted, (-0.098, -1, 0.555), (0, 1, 0))[0] + Vector((0, -0.010, 0)), clay.Clay(0.0028), clay.Clay(0.003)  # the trowel
    neck_.sweep([(*(at + Vector((0, 0, z))), r, r) for z, r in ((-0.030, 0.008), (0.012, 0.008))], least=0.004)
    grip.sweep([(*(at + Vector((0.10 * z, -0.03 * z, z))), r, r) for z, r in ((0.010, 0.011), (0.030, 0.0145), (0.052, 0.0135), (0.066, 0.0145))], least=0.006)
    cloth_part("Skirt", neck_, "dark", 0.0001)
    cloth_part("Skirt", grip, "straw2", 0.0001)
    wellingtons("player2", "trim", 0.200)


def tucked_legs(color, low):
    """Trouser legs that bulge over the tops of boots."""
    leg_tube([(0.50, 0.095), (0.42, 0.121), (0.32, 0.116), (0.25, 0.113), (low + 0.020, 0.109), (low + 0.005, 0.101), (low, 0.080)], color)


@lean
def cardigan():
    """A chunky open cardigan over a blouse, a pleated skirt, long socks."""
    top("shirt")
    flat_collar("shirt", 0.020)
    soft_bow("Body", (0, -0.186, 0.858), (0, -1, 0.35), 0.62, "player2", 0.03)
    with made_of("knit"):
        far = on_torso(0.024)
        jacket(far, lambda p: np.full(len(p), 0.612), 0.905, lambda x, z: 0.030 + 0.30 * np.maximum(z - 0.62, 0) - x, "player", 0.026, "player2")
        add("Body", loft([ribbed(0.620 + 0.028 * sin(rad(a)), 0.012 + 0.022 * cos(rad(a))) for a in range(-90, 91, 30)], "player2"))
        for s in (-1, 1):
            sewn("Body", far, (s * 0.142, 0, 0.695), (-s * 0.35, 1, 0), ellipse(0.044, 0.036, 0, 5), "player2", 0.006, 0.006, light=0.06)
        long_sleeves("player", "player2", cuffs="knitted")
    for z in (0.668, 0.722, 0.776):
        bead("Body", far, 0.043 + 0.30 * (z - 0.62), z, 0.0115, "brass")
    trousers("shirt", "shirt")
    leggings("shirt")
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
    """Tousled, a big fringe swept to one side. One layer, lock beside lock."""
    h = Hairdo("wolf", ((0, 44), (50, 36), (78, 20), (100, 2), (130, -10), (180, -14)), 0.036, 0.032)
    for k, (a, e) in enumerate(((98, -8), (119, -22), (141, -24), (162, -36), (184, -32), (206, -38), (227, -24), (248, -22), (266, -6))):
        h.lock(0.066, (180 + (a - 180) * 0.5, 74, 0.044), (180 + (a - 180) * 0.9, 44, 0.056), (a, 12, 0.056), (a + (5 if k % 2 else -3), e, 0.054 + 0.010 * (k % 2)), full=0.55)
    h.lock(0.054, (-40, 74, 0.046), (-66, 54, 0.058), (-78, 30, 0.050), (-74, 2, 0.044))  # the temples
    h.lock(0.054, (30, 76, 0.046), (62, 56, 0.058), (77, 32, 0.050), (76, 4, 0.044))
    h.lock(0.058, (-34, 74, 0.050), (-52, 54, 0.064), (-54, 34, 0.054), (-40, 16, 0.040))  # the fringe
    h.lock(0.056, (-34, 70, 0.050), (-26, 50, 0.066), (-14, 34, 0.058), (6, 19, 0.040))
    h.lock(0.070, (-38, 76, 0.052), (-8, 60, 0.078), (24, 42, 0.074), (52, 20, 0.048))
    h.done()


def wolf_mane():
    """Long, thick and wild, down past the neck, in one layer."""
    h = Hairdo("wolf", ((0, 46), (45, 38), (75, 16), (100, -8), (180, -30)), 0.036, 0.036)
    for k, a in enumerate((94, 113, 133, 152, 171, 190, 209, 228, 247, 266)):
        h.falling(0.072, a, (0.14, 0.23, 0.29, 0.25, 0.32, 0.27, 0.32, 0.26, 0.22, 0.14)[k], 0.055 + 0.020 * (k % 2), start=70, out=0.056)
    for s_ in (-1, 1):  # parted, thrown back at the sides
        h.lock(0.060, (s_ * 4, 74, 0.050), (s_ * 36, 62, 0.072), (s_ * 62, 44, 0.062), (s_ * 80, 20, 0.054), (s_ * 88, -8, 0.056))
        h.lock(0.048, (s_ * 2, 70, 0.048), (s_ * 22, 52, 0.070), (s_ * 42, 34, 0.060), (s_ * 56, 14, 0.044))
    h.lock(0.046, (4, 70, 0.048), (-4, 52, 0.066), (-12, 37, 0.056), (-4, 22, 0.038))
    h.done()


def wolf_spikes():
    """Big spikes that all spring from the whorl: a ring of them along the head, their tips lifted, and a few straight up."""
    h = Hairdo("wolf", ((0, 44), (50, 36), (78, 26), (100, 8), (130, 0), (180, -4)), 0.030, 0.038)
    for a, e, out, w in ((-6, 27, 0.080, 0.056), (24, 29, 0.095, 0.056), (52, 25, 0.105, 0.058), (78, 22, 0.120, 0.056), (108, 12, 0.135, 0.066), (134, -2, 0.125, 0.070), (161, 6, 0.140, 0.072),
                         (188, -8, 0.125, 0.074), (215, 5, 0.140, 0.072), (238, -3, 0.125, 0.068), (260, 12, 0.135, 0.062), (284, 22, 0.120, 0.056), (326, 26, 0.100, 0.060)):
        h.lock(w, (a, 76, 0.040), (a, 56, 0.060), (a, (e + 50) / 2, 0.060), (a, e - 5, out), thick=0.66, root=0.6, full=0.5)
    top = on_head("wolf", 180, 84, 0.0)
    for x, y, long, w in ((0.0, -0.045, 0.190, 0.062), (-0.075, 0.005, 0.165, 0.056), (0.075, 0.005, 0.175, 0.056), (0.0, 0.060, 0.170, 0.060)):
        root, way = top + Vector((x * 0.6, y, -0.020)), Vector((x * 5, y * 3 + 0.10, 1)).normalized()
        h.lock(w, root, root + way * long * 0.45, root + way * long * 0.80 + Vector((0, 0.012, 0)), root + way * long + Vector((0, 0.040, 0)), thick=0.80, root=1.0, full=0.20, centre=root + Vector((0, -1, 0)), melt=0.016)
    h.done()


def back(side, along, out):
    """As over_head, for a lock of a Hairdo."""
    b, a = rad(side), rad(along)
    x, y, z = sin(b), -cos(b) * cos(a), cos(b) * sin(a)
    return math.degrees(math.atan2(x, -y)), math.degrees(math.asin(z)), out


def wolf_braid():
    """Parted, combed back behind the ears into one braid."""
    h = Hairdo("wolf", ((0, 46), (45, 38), (75, 20), (100, -4), (140, -20), (180, -24)), 0.040, 0.022)
    for b in (-40, -20, 0, 20, 40):  # from the parting down to the braid
        h.lock(0.058, back(b * 0.7, 88, 0.038), back(b * 1.1, 112, 0.042), back(b * 0.8, 144, 0.040), back(b * 0.12, 178, 0.042), root=0.5, tip=0.02, thick=0.44, melt=0.009)
    for s_ in (-1, 1):
        h.lock(0.074, (s_ * 3, 76, 0.046), (s_ * 36, 60, 0.066), (s_ * 66, 42, 0.050), (s_ * 92, 20, 0.036), (s_ * 132, 6, 0.030), (s_ * 172, 0, 0.036), root=0.6, tip=0.02, full=0.35, melt=0.018)
    h.lock(0.052, (-3, 74, 0.046), (-22, 54, 0.066), (-34, 38, 0.056), (-32, 20, 0.040))  # what falls forward from the parting
    h.lock(0.052, (3, 74, 0.046), (22, 54, 0.066), (34, 38, 0.056), (32, 20, 0.040))
    h.done()
    braided("wolf", 0.068, [(0, 0.335, 1.235), (0, 0.372, 1.165), (0, 0.372, 1.080), (0, 0.360, 1.000), (0, 0.356, 0.955)], (0, 1, 0), 0.095)


def braided(species, w, path, seen, long):
    """A braid with its band, bow and end."""
    h = Hairdo(species)
    end, ahead = h.plait(w, *path, seen=seen)
    h.tassel(end, ahead, w * 0.78, long, seen)
    h.done(0, 0.8)
    tie(end + ahead * 0.006, ahead, w * 0.62, seen)


def tie(at, ahead, r, seen=None, size=0.80):
    """A band around hair that runs that way, with a bow on the side it is seen from."""
    ahead = Vector(ahead).normalized()
    with made_of("all plain"):
        add("Head", ball(at, (r, r, 0.014), 18, 8, "player2", rot=facing((0, 0, 0), ahead).to_3x3()))
        if seen:
            seen = Vector(seen).normalized()
            add("Head", *bow(facing(at - ahead * 0.002 + seen * r * 0.97, seen), size, "player2"))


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
    fluff([ARM0.lerp(ARM1, t) + (side * cos(a) + up * sin(a)) * 0.066 for a in (2 * pi * k / 24 for k in range(24))], 0.030, pivot="ArmL")


def fleece_ring(z, rx, ry, r_, y=0.0, dip=0.0):
    fluff([(rx * cos(a), y + ry * sin(a), z - dip * max(0, -sin(a))) for a in (2 * pi * k / 48 for k in range(48))], r_)


def sheepskin_jacket():
    """A short jacket with fleece at the collar, the cuffs and the hem, jeans, work boots."""
    cloth = thick_top("player", 0.028)
    add("Body", ribbon(cloth, [((0, -0.8, 0.640 + 0.235 * k / 9), (0, 1, 0), (1, 0, 0), 0.006) for k in range(10)], 0.044, "shirt", ao=0.3))
    for z in (0.700, 0.765, 0.830):
        p = cloth.ray_cast(Vector((0, -1, z)), Vector((0, 1, 0)))[0]
        add("Body", tube([(-0.036, p.y - 0.012, z, 0.005), (-0.022, p.y - 0.014, z, 0.011), (0.022, p.y - 0.014, z, 0.011), (0.036, p.y - 0.012, z, 0.005)], 8, "leather", ao=0))
    for s in (-1, 1):
        add("Body", decal(cloth, (s * 0.130, 0, 0.700), (-s * 0.3, 1, 0), ellipse(0.050, 0.040, 0, 5), (0.005, 0.012), "player2", n=20, rings=1, ao=0.4, tone=0.10))
    fleece_ring(0.622, 0.272, 0.246, 0.032, -0.014)
    fleece_ring(0.916, 0.150, 0.140, 0.046, 0.004, 0.030)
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
    """Bobbed and thick, as if dipped in ink."""
    c, back = clay.Clay(0.005), (0, -1.0, 0.9)
    c.sweep([(0, 0.10, 0.475, 0.042, 0.042), (0.004, 0.205, 0.485, 0.062, 0.062), (0.010, 0.290, 0.535, 0.076, 0.076), (0.016, 0.330, 0.610, 0.070, 0.070), (0.020, 0.335, 0.675, 0.040, 0.040), (0.020, 0.330, 0.715, 0.010, 0.010)], back)
    for a, b, tip, w in (((0.010, 0.300, 0.560), (0.075, 0.345, 0.620), (0.100, 0.350, 0.685), 0.046), ((0.010, 0.310, 0.560), (-0.045, 0.355, 0.625), (-0.062, 0.365, 0.695), 0.046),
                         ((0.010, 0.290, 0.550), (0.020, 0.395, 0.590), (0.030, 0.420, 0.655), 0.048), ((0.005, 0.220, 0.480), (0.055, 0.320, 0.465), (0.080, 0.355, 0.500), 0.044),
                         ((0.005, 0.220, 0.480), (-0.040, 0.325, 0.468), (-0.058, 0.362, 0.510), 0.044)):
        c.sweep([(*a, w, w * 0.8), (*b, w * 0.85, w * 0.65), (*tip, 0.009, 0.008)], back, 0.020)
    add("Tail", c.part("fur", 0.00020, [("tip", lambda p: p[:, 2] - 0.595 + 0.010 * np.sin(np.arctan2(p[:, 1] - 0.32, p[:, 0] - 0.015) * 4))], ao=0.5, smooth=0.0010))


def quilted(color, piping):
    """A padded waistcoat, open at the neck: each row bulges. Returns how far points are outside of it."""
    plain = on_torso()
    puff = lambda z: 0.008 + 0.034 * (np.sin(pi * np.clip((z - 0.596) / 0.264, 0, 1) * 4) ** 2 + 0.06) ** 0.4
    far = lambda p: (plain(p) - puff(p[:, 2])) * 0.8
    z_, rx, ry, cy = np.array(spline(TORSO, 6)).T
    rows = [(z, o) for z, o in ((0.600, -0.010), (0.594, 0.004))] + [(z, puff(z)) for z in (0.596 + 0.011 * k for k in range(27))] + [(0.888, 0.004), (0.884, -0.012)]
    add("Body", loft([oval((0, np.interp(z, z_, cy), z), np.interp(z, z_, rx) + o, np.interp(z, z_, ry) + o, 36, 2.2) for z, o in rows], lambda i, j: piping if rows[i][0] > 0.790 and i > 1 else color, ao=0.7))
    return far


TEMPLES = lambda p: dots([(on_head("lynx", s * a, e), r) for s in (-1, 1) for a, e, r in ((54, 24, 0.019), (64, 36, 0.018), (68, 16, 0.020), (78, 28, 0.019))])(p)


def spotted_lynx(face):
    """Spots on the temples."""
    on_coat(("back2", TEMPLES))


def snow_lynx(face):
    """Smoky blotches on the brow besides the spots."""
    on_coat(("back2", any_of(TEMPLES, dots([(on_head("lynx", s * a, e), r) for s in (-1, 1) for a, e, r in ((24, 47, 0.030), (43, 41, 0.033), (34, 58, 0.024))]))))


def striped_lynx(face):
    """Bold strokes over the brow and across the cheeks."""
    on_coat(("mark", any_of(stroke((26, 45), (31, 57), 2.8), stroke((66, 28), (92, 36), 4.0), stroke((68, 14), (96, 20), 4.0))))


def lynx_male_hair():
    """A mane: brushed back from the brow, full and long at the neck."""
    h = Hairdo("lynx", ((0, 50), (45, 41), (72, 22), (100, -8), (180, -34)), 0.040, 0.036)
    h.clay.ball(over_head("lynx", 0, 70, 0.012), (0.190, 0.110, 0.075), 0.050)  # what the locks lie on
    h.combed(0.072, 0.056, -8, 0.150)
    h.lock(0.034, (-4, 62, 0.050), (-14, 50, 0.082), (-22, 37, 0.066), (-14, 25, 0.044))  # one has come loose
    h.done()


def lynx_crop():
    """Cropped short and dense, like velvet, with a sharp hairline."""
    h = Hairdo("lynx", ((0, 45), (38, 42), (58, 30), (76, 26), (88, 8), (112, 2), (146, -10), (180, -14)), 0.022, 0.014)
    h.done()


def lynx_dreadlocks():
    """Thick dreadlocks with a few brass beads."""
    h = Hairdo("lynx", ((0, 47), (45, 39), (75, 20), (100, -8), (180, -30)), 0.022, 0.012)
    rope = dict(thick=1.0, root=0.8, full=0.95, tip=0.019, melt=0.004)
    beads = []

    def hang(az, long, out):
        p, away = on_head("lynx", az, -6, out), Vector((sin(rad(az)), -cos(rad(az)), 0))
        return [p + Vector((0, 0, -long * t)) + away * (0.022 * t * t - 0.030 * t * (1 - t)) for t in (0, 0.35, 0.7, 1.0)]
    for k, a in enumerate(range(80, 281, 20)):
        way = hang(a, (0.17, 0.21, 0.15, 0.20)[k % 4], 0.040)
        h.lock(0.029, (180 + (a - 180) * 0.8, 58, 0.014), (a, 34, 0.034), (a, 12, 0.040), *way, **rope)
        beads += [way[2]] if k % 3 == 0 else []
    for k, a in enumerate(range(90, 271, 20)):
        way = hang(a, (0.13, 0.17, 0.11)[k % 3], 0.082)
        h.lock(0.029, (180 + (a - 180) * 0.5, 80, 0.024), (180 + (a - 180) * 0.85, 60, 0.050), (a, 32, 0.070), (a, 10, 0.080), *way, **rope)
        beads += [way[2]] if k % 3 == 1 else []
    for b in (-49, -35, -21, -7, 7, 21, 35, 49):  # combed over the top
        h.lock(0.031, back(b, 49 + abs(b) * 0.1, 0.006), back(b, 62, 0.032), back(b, 84, 0.042), back(b, 112, 0.054), back(b * 0.98, 136, 0.074), **rope)
    h.done(fine=0.7)
    for q in beads:
        add("Head", ball(q, (0.035, 0.035, 0.015), 16, 8, "brass", ao=0.2))


def lynx_bun():
    """Combed back into a bun at the nape, one lock on the brow has come loose."""
    h = Hairdo("lynx", ((0, 47), (45, 39), (75, 22), (100, -4), (140, -26), (180, -32)), 0.040, 0.014)
    h.gather(180, 8, [(s * a, e) for s in (-1, 1) for a, e in ((12, 46), (36, 42), (60, 32), (80, 16), (100, -2), (124, -18), (152, -28))] + [(180, -30)], 0.058)
    h.lock(0.036, (12, 74, 0.030), (0, 58, 0.056), (-16, 42, 0.062), (-15, 23, 0.040), root=0.3)
    h.done()
    at, bun = on_head("lynx", 180, 8, 0.030), Hairdo("lynx")
    bun.bun(at + Vector((0, 0.062, 0)), (0, 1, 0.1), 0.086)
    bun.done(FRINGE)  # a cap comes down to there
    with under(FRINGE):
        tie(at + Vector((0, 0.012, 0)), (0, 1, 0.1), 0.075)


@lean
def padded_waistcoat():
    """Padded waistcoat over a tee, a long scarf, shorts with turn-ups, bare spotted legs."""
    top("shirt")
    rolled_sleeves("shirt", "shirt")
    vest = quilted("player", "player2")
    c = clay.Clay(0.0035)
    lay(c, vest, (0, 0, 0.735), (0, 1, 0), oblong(0.016, 0.125, 0.008), 0.008)
    cloth_part("Body", c, "player2", 0.0001, smooth=0.0003)
    for z in (0.827, 0.761, 0.695, 0.629):  # poppers
        bead("Body", lambda p: vest(p) - 0.007, 0, z, 0.0125, "brass")
    # The scarf: one end down the front, one over the shoulder.
    c = clay.Clay(0.0045)
    roll(c, 0.134, 0.124, 0.920, 0.038, 0.036, 0.026)
    c.ball((-0.066, -0.156, 0.884), (0.034, 0.030, 0.034), 0.008)
    over = on_torso(0.038)  # from row to row of the padding
    for way, rows in ((1, ((-0.070, 0.880), (-0.080, 0.830), (-0.086, 0.780), (-0.088, 0.730), (-0.088, 0.690))), (-1, ((0.080, 0.900), (0.090, 0.860), (0.096, 0.810), (0.098, 0.760)))):
        c.sweep([(*(p + n * 0.010), 0.036, 0.013) for p, n in (touch(over, (x, -way, z), (0, way, 0)) for x, z in rows)], (0, 0, 0.78), 0.006, least=0.006)
    below = lambda up: lambda p: np.where(p[:, 1] < 0, 0.722, 0.796) + up - p[:, 2]
    with made_of("knit"):
        cloth_part("Body", c, "player2", paints=[("trim", below(0.015)), ("player2", below(-0.015))], line=0.0045)
    trousers("cloth", "leather")
    shorts("cloth", "cloth", 0.2)


def lynx_female_hair():
    """Parted in the middle, a thick bunch on either side."""
    h = Hairdo("lynx", ((0, 46), (45, 38), (75, 18), (100, -14), (140, -34), (180, -40)), 0.040, 0.016)
    for s in (-1, 1):
        h.gather(s * 112, -20, [(s * a, e) for a, e in ((176, 72), (177, 46), (177, 20), (177, -6), (176, -32), (146, -38))], 0.056)
        h.lock(0.056, (s * 3, 74, 0.032), (s * 36, 60, 0.060), (s * 66, 42, 0.056), (s * 88, 16, 0.048), (s * 108, -12, 0.042))
        h.lock(0.046, (s * 3, 74, 0.032), (s * 17, 54, 0.062), (s * 28, 38, 0.058), (s * 31, 21, 0.039))
    h.lock(0.034, (0, 72, 0.032), (-3, 52, 0.056), (-7, 37, 0.052), (-2, 25, 0.036))
    h.done()
    for s in (-1, 1):
        knot, tail = on_head("lynx", s * 112, -20, 0.040), Hairdo("lynx")
        for x, y, l, w in ((0.030, 0.000, 1.0, 0.056), (0.050, 0.044, 0.90, 0.048), (0.004, 0.056, 0.82, 0.046)):
            tail.lock(w, knot, knot + Vector((s * (0.036 + x * 0.6), y * 0.6, -0.018)), knot + Vector((s * (0.040 + x), y, -0.110 * l)), knot + Vector((s * (0.012 + x * 0.8), y + 0.010, -0.200 * l)), knot + Vector((s * (0.030 + x), y + 0.020, -0.270 * l)),
                      thick=0.70, root=0.4, full=0.42, centre=knot + Vector((-s * 0.3, 0, -0.1)))
        tail.done(0)
        tie(knot + Vector((s * 0.008, 0, -0.002)), (s, 0.2, -0.5), 0.036, (s * 0.5, -1, 0.5), 0.85)


def lynx_long():
    """Straight and long, cut blunt, with a level fringe."""
    h = Hairdo("lynx", ((0, 43), (50, 35), (74, 14), (100, -16), (180, -40)), 0.036, 0.028)
    for k in range(8):
        h.falling(0.082, 104 + 152 * k / 7, 0.285, 0.004, start=70, out=0.052, full=0.88, tip=0.030, thick=0.44, melt=0.012)
    for s in (-1, 1):
        h.lock(0.054, (s * 34, 76, 0.046), (s * 64, 56, 0.066), (s * 84, 30, 0.056), (s * 99, 4, 0.058), (s * 101, -16, 0.060))
    h.fringe(22)
    h.done()


def lynx_puffs():
    """Two big curly puffs."""
    h = Hairdo("lynx", ((0, 46), (45, 38), (75, 18), (100, -14), (140, -34), (180, -40)), 0.040, 0.014)
    for s in (-1, 1):
        h.gather(s * 106, 0, [(s * a, e) for a, e in ((20, 58), (42, 44), (64, 32), (80, 24), (90, 76), (174, 72), (177, 48), (177, 22), (177, -6), (172, -32), (136, -34), (108, -8))], 0.052)
        h.parted(s, 0.050, 12, 24)
    h.done()
    for s in (-1, 1):
        at, puff_ = on_head("lynx", s * 106, 0, 0.034), Hairdo("lynx")
        out = Vector((s, 0.30, 0.05)).normalized()
        o = at + out * 0.086
        puff_.clay.ball(o, (0.080,) * 3)
        for i in range(15):
            z = 1 - 2 * (i + 0.5) / 15
            d = Vector((math.sqrt(1 - z * z) * cos(i * 2.399963), math.sqrt(1 - z * z) * sin(i * 2.399963), z))
            if d.dot(out) > -0.75:
                puff_.curl(o + d * 0.066, d, 0.058, i * 1.7)
        puff_.done(NAPE)
        with under(NAPE):
            tie(at + out * 0.004, out, 0.056)


def lynx_asymmetric():
    """Swept over: short on one side, long on the other."""
    h = Hairdo("lynx", ((0, 46), (50, 38), (76, 18), (100, -6), (180, -28)), 0.034, 0.036)
    for k, a in enumerate((94, 115, 136, 157, 178, 199)):
        h.falling(0.070, a, (0.19, 0.18, 0.155, 0.125, 0.095, 0.060)[k], 0.030 + 0.016 * (k % 2), start=70, out=0.054)
    h.layer(0.060, ((220, -28), (241, -18), (262, -8)))
    h.lock(0.056, (20, 76, 0.048), (58, 58, 0.068), (82, 32, 0.058), (99, 4, 0.060), (102, -30, 0.068))
    h.lock(0.068, (-30, 76, 0.052), (-6, 60, 0.080), (26, 45, 0.076), (56, 22, 0.052), (64, 4, 0.044))
    h.lock(0.054, (-34, 74, 0.050), (-24, 53, 0.072), (-8, 38, 0.062), (14, 22, 0.042))
    h.lock(0.050, (-34, 74, 0.048), (-52, 54, 0.064), (-60, 36, 0.054), (-54, 18, 0.040))
    h.lock(0.048, (-40, 76, 0.046), (-68, 56, 0.058), (-80, 32, 0.050), (-78, 8, 0.044))
    h.done()


def fur_hood(color):
    """The hood of a parka, edged with thick fleece."""
    soft_hood(color)
    fluff([(0.160 * cos(a), 0.030 + 0.150 * sin(a) + 0.010 * max(0, sin(a)), 0.922 + 0.012 * sin(a) - 0.018 * max(0, -sin(a))) for a in (2 * pi * k / 48 for k in range(48))], 0.044)


@lean
def parka():
    """A padded parka with a fur-edged hood and big pockets, warm boots."""
    thick_top("player", 0.030)
    cloth, flare = on_torso(0.030), on_skirt(0.400, 0.304, 0)
    skirt(lambda i, j: "player2" if i in (5, 6) else "player", hem=0.400, flare=0.304, folds=0.0)
    sewn("Body", cloth, (0, 0, 0.750), (0, 1, 0), oblong(0.027, 0.140, 0.010), "player2", 0.006)
    toggles(on_torso(0.036), (0.830, 0.765, 0.700), "leather", "trim")
    waist("player2", 0.594, 0.644, 0.046)
    c = clay.Clay(0.0032)  # the drawstring
    c.ball((0, -0.292, 0.619), (0.013, 0.010, 0.012))
    for s in (-1, 1):
        c.sweep([(s * 0.004, -0.292, 0.619, 0.006, 0.005), (s * 0.026, -0.300, 0.633, 0.0085, 0.005), (s * 0.040, -0.300, 0.622, 0.0085, 0.005), (s * 0.026, -0.298, 0.612, 0.0070, 0.005), (s * 0.006, -0.292, 0.616, 0.005, 0.005)], (0, 0, 0.62), 0.002, least=0.004)
        c.sweep([(s * 0.004, -0.292, 0.616, 0.006, 0.006), (s * 0.020, -0.300, 0.585, 0.006, 0.006), (s * 0.024, -0.302, 0.556, 0.006, 0.006), (s * 0.024, -0.302, 0.545, 0.0105, 0.0105), (s * 0.024, -0.302, 0.538, 0.009, 0.009)], (0, 0, 0.62), 0.002, least=0.004)
    cloth_part("Body", c, "leather", 0.0001)
    flap_pocket("Skirt", flare, 0.140, 0.492, 0.25, 0.058, 0.056, "player", "player2")
    fur_hood("player")
    long_sleeves("player", "player", cuffs="plain")
    fleece_cuffs()
    trousers("cloth", "cloth")
    tucked_legs("cloth", 0.196)
    wellingtons("player2", "shirt", 0.185)
    fluff([(LEG + 0.084 * cos(a), 0.002 + 0.084 * sin(a), 0.192) for a in (2 * pi * k / 24 for k in range(24))], 0.026, pivot="LegL")


@lean
def backpacker():
    """A trail shirt with chest pockets, a backpack with a rolled blanket, shorts."""
    cloth = on_torso()
    top("player")
    rolled_sleeves("player", "player2")
    pointed_collar("player2")
    sewn("Body", cloth, (0, 0, 0.745), (0, 1, 0), oblong(0.016, 0.126, 0.008), "player2", 0.005, light=0.05)
    for z in (0.690, 0.745, 0.800):
        bead("Body", on_torso(0.005), 0, z, 0.0115, "shirt")
    flap_pocket("Body", cloth, 0.066, 0.745, 0.1, 0.032, 0.032, "player", "player2")
    c = clay.Clay(0.004)
    for s in (-1, 1):  # the straps: under the arms, over the shoulders and into the pack
        rows = [touch(cloth, o, way) for o, way in (((s * 0.080, 0.6, 0.730), (0, -1, 0)), ((s * 0.44, 0.42, 0.705), (-s * 0.85, -1, 0)), ((s * 0.6, 0.0, 0.692), (-s, 0, 0)), ((s * 0.42, -0.42, 0.700), (-s * 0.75, 1, 0)), ((s * 0.140, -0.6, 0.745), (0, 1, 0)), ((s * 0.128, -0.6, 0.800), (0, 1, 0)),
                                                ((s * 0.120, -0.6, 0.850), (0, 1, 0)), ((s * 0.112, -0.5, 1.10), (0, 1, -0.45)), ((s * 0.105, 0.5, 1.10), (0, -1, -0.45)), ((s * 0.095, 0.6, 0.860), (0, -1, 0)), ((s * 0.090, 0.6, 0.800), (0, -1, 0)))]
        c.sweep([(*(p + n * 0.005), 0.021, 0.009) for p, n in rows], (0, 0, 0.78), least=0.004, per=3)
    cloth_part("Body", c, "leather")
    # The pack: a soft box under a lid, with a pocket.
    box = lambda o, half, r: (lambda p: rounded(list((np.abs(p - np.array(o)) - np.array(half)).T), r))
    c, o = clay.Clay(0.0045), Vector((0, 0.250, 0.785))
    c.add(box(o, (0.118, 0.066, 0.090), 0.042), (-0.13, 0.17, 0.68), (0.13, 0.33, 0.89))
    c.add(box(o + Vector((0, 0.062, -0.036)), (0.074, 0.028, 0.040), 0.022), (-0.09, 0.27, 0.70), (0.09, 0.35, 0.80), 0.004)
    cloth_part("Body", c, "player2", 0.0004, [("player", lambda p: np.minimum(p[:, 1] - 0.317, 0.079 - np.abs(p[:, 0])))])
    lid, strap = clay.Clay(0.004), clay.Clay(0.0032)
    lid.add(lambda p: rounded([box(o, (0.127, 0.076, 0.099), 0.046)(p), 0.822 + 0.016 * (p[:, 0] / 0.12) ** 2 - p[:, 2]], 0.006), (-0.14, 0.16, 0.81), (0.14, 0.34, 0.89))
    cloth_part("Body", lid, "leather", 0.0003)
    for s in (-1, 1):
        strap.sweep([(s * 0.052, y, z, 0.011, 0.005) for y, z in ((0.330, 0.846), (0.332, 0.815), (0.338, 0.790), (0.340, 0.774))], (0, 0, 0.80), least=0.004)
        add("Body", moved(ball((0, 0, 0), (0.0125, 0.0125, 0.007), 12, 5, "brass", ao=0), facing((s * 0.052, 0.342, 0.790), (0, 1, 0.1))))
    cloth_part("Body", strap, "leather", 0.0001)
    blanket, y, z = clay.Clay(0.0045), 0.250, 0.918
    blanket.add(lambda p: rounded([np.hypot(p[:, 1] - y, p[:, 2] - z) - 0.041, np.abs(p[:, 0]) - 0.150], 0.014), (-0.16, 0.20, 0.87), (0.16, 0.30, 0.97))
    cloth_part("Body", blanket, "shirt", 0.0003, smooth=0.0003)
    ties = clay.Clay(0.0035)
    for s in (-1, 1):
        ties.sweep([(s * 0.078, y + 0.041 * cos(a), z + 0.041 * sin(a), 0.009, 0.0045) for a in (2 * pi * k / 12 for k in range(13))], (s * 0.078, y, z), least=0.003, per=2)
    cloth_part("Body", ties, "leather", 0.0001, smooth=0.0003)
    trousers("cloth", "leather")
    belt_buckle(0.620)
    shorts("cloth", "cloth", 0.2)


def leaves(pivot, cloth, count, z, long, wide, color, turn=0.0, light=0.0, lift=0.008, dip=0.0):
    """A ring of soft leaves hanging down over cloth."""
    c = clay.Clay(0.004)
    for k in range(count):
        a = 2 * pi * (k + turn) / count
        d = Vector((cos(a), sin(a), 0))
        p, n = touch(cloth, d * 0.6 + Vector((0, 0, z - dip * max(0, -sin(a)))), -d)
        down = (Vector((0, 0, -1)) + n * n.z).normalized()
        c.sweep([(*(p + down * long * t + n * (lift + h)), wide * w, 0.008) for t, w, h in ((0.0, 0.70, 0.0), (0.30, 1.0, 0.003), (0.60, 0.84, 0.005), (0.84, 0.46, 0.007), (1.0, 0.10, 0.009))], (0, 0, p.z - 0.2 * abs(n.z)), 0.0015, least=0.0035)
    cloth_part(pivot, c, color, 0.0003, light=light, ao=0.6)


@lean
def forest_tunic():
    """A belted tunic with a collar and a hem of leaves, a pouch, leggings."""
    thick_top("player", 0.012)
    long_sleeves("shirt", "shirt")
    over = on_skirt(0.415, 0.290, 0)
    skirt("player", hem=0.415, flare=0.290, folds=0.0)
    leaves("Skirt", over, 12, 0.462, 0.108, 0.066, "player2", 0.0, 0.0, 0.004)
    leaves("Skirt", over, 12, 0.482, 0.098, 0.066, "player", 0.5, 0.05, 0.015)
    neck_ring(0.026, "player2")
    leaves("Body", on_torso(0.012), 9, 0.905, 0.080, 0.046, "player2", 0.75, 0.08, 0.004, 0.012)
    waist("leather", 0.596, 0.648, 0.032)
    belt_buckle(0.622)
    way, pouch = (-0.35, 1, 0), clay.Clay(0.004)
    lay(pouch, over, (0.095, 0, 0.545), way, ellipse(0.044, 0.044, 0, 3.4), 0.016, 0.014, r=0.014)
    cloth_part("Skirt", pouch, "leather")
    sewn("Skirt", lambda p: over(p) - 0.022, (0.095, 0, 0.568), way, ellipse(0.049, 0.027, 0, 3.0), "leather", 0.015, r=0.008, light=0.12)
    bead("Skirt", lambda p: over(p) - 0.037, 0.095, 0.556, 0.0115, "brass", way)
    trousers("cloth", "cloth")
    leggings("cloth")
    boots("leather", "player2", 0.19)


@lean
def poncho():
    """Pointed poncho with a woven border, culottes, striped stockings, boots."""
    top("shirt")
    long_sleeves("shirt", "shirt")
    trousers("cloth", "cloth")
    shorts("cloth", "cloth", 0.2)
    stockings("shirt", "player2")
    boots("leather", "shirt", 0.17)
    t_, rx, ry = np.array(spline([(0.0, 0.130, 0.120), (0.05, 0.195, 0.158), (0.13, 0.258, 0.200), (0.28, 0.305, 0.232), (0.50, 0.334, 0.264), (0.75, 0.352, 0.290), (1.0, 0.366, 0.308), (1.3, 0.380, 0.326)], 4)).T
    lean = 1 / np.sqrt(1 + (np.gradient((rx + ry) / 2, t_) / 0.27) ** 2)

    def hem(p):
        """How far above the hem, which hangs lowest in front and behind."""
        y = p[:, 1] / np.maximum(np.hypot(p[:, 0], p[:, 1]), 1e-6)
        point = np.maximum(0, np.abs(y) - 0.25) / 0.75
        low = 0.725 - 0.135 * point ** 1.4 + 0.035 * (y > 0) * point
        return p[:, 2] - low, low

    def far(p):
        high, low = hem(p)
        t = 1 - high / (0.925 - low)
        at = lambda v: np.interp(t, t_, v)
        k = np.hypot(p[:, 0] / at(rx), p[:, 1] / at(ry))
        return np.hypot(p[:, 0], p[:, 1]) * (1 - 1 / np.maximum(k, 1e-6)) * at(lean) - 0.008
    c = clay.Clay(0.0045)
    c.add(lambda p: rounded([np.abs(far(p) + 0.008) - 0.008, -hem(p)[0] * 0.9, p[:, 2] - 0.925], 0.007), (-0.40, -0.34, 0.57), (0.40, 0.34, 0.94))
    cloth_part("Body", c, "player", 0.0010, [("player2", lambda p: 0.088 - hem(p)[0])], ao=0.8, smooth=0.0012)
    cord, low = [], lambda d: 0.925 - hem(np.array([d * 0.3 + Vector((0, 0, 0.925))]))[0][0]
    for k in range(48):
        d = Vector((cos(2 * pi * k / 48), sin(2 * pi * k / 48), 0))
        cord.append(touch(far, d * 0.6 + Vector((0, 0, low(d) + 0.088)), -d)[0])
        if k % 4 == 0:
            add("Body", flat_shape(ellipse(0.036, 0.028, 0, 1.3), 0.008, facing(*touch(far, d * 0.6 + Vector((0, 0, low(d) + 0.044)), -d)), "trim", ao=0.2))
    add("Body", cuff(cord, 0.0060, "trim", ao=0.2))
    neck_ring(0.036, "player")


# ------------------------------------------------------------------ headgear, for any of the eight

@functools.cache  # made once, and then moved
def plump_bow():
    """In the XY plane, 22 cm wide."""
    c = clay.Clay(0.003)
    for s in (-1, 1):
        c.sweep([(s * x, y, z, w, h) for x, y, z, w, h in ((0.006, 0, 0.004, 0.012, 0.010), (0.034, 0.005, 0.009, 0.024, 0.015), (0.070, 0.013, 0.011, 0.038, 0.018), (0.096, 0.018, 0.010, 0.034, 0.016), (0.110, 0.021, 0.008, 0.018, 0.011))], (0, 0, -9), 0.004)
    knot = clay.Clay(0.003)
    knot.ball((0, 0, 0.012), (0.021, 0.025, 0.020))
    return [c.part("player2", 0.00030, ao=0.5, smooth=0.0016, tone=lambda p, t: -0.22 * clay.ramp(0.050, 0.020, np.abs(p[:, 0]))), knot.part("player2", 0.00016, ao=0.3, smooth=0.0014)]


def straw_hat(species, room):
    """Plaited: a ridge for each round of straw, a ribbon with a bow at the side."""
    up = {"cat": 0.0, "rabbit": 0.004, "wolf": 0.006, "lynx": 0.002}[species] + room * 0.75
    frame = Matrix.Translation((0, 0.02, 1.415 + up)) @ Matrix.Rotation(rad(-8), 4, "X")
    wave = lambda a, r: (0.030 * cos(2 * a) + 0.008 * sin(3 * a)) * max(0, (r - 0.2) / 0.2) ** 1.5
    prof = [(0.05, 0.146), (0.110, 0.143), (0.150, 0.126), (0.172, 0.088), (0.183, 0.045), (0.193, 0.010), (0.25, 0.004), (0.32, 0.0), (0.385, -0.003)]
    fine = spline(prof, 2)
    outer = [(r, z + 0.0028 * (1 if i % 2 else -1)) for i, (r, z) in enumerate(fine)]
    rows = outer + [(0.394, -0.008), (0.396, -0.015), (0.391, -0.021), (0.380, -0.023), (0.27, -0.018), (0.10, -0.018)]
    add("Head", turned(rows, 36, frame, lambda i, j: "straw2" if i // 2 % 3 == 2 or i >= len(outer) + 2 else "straw", wave=wave))
    band = [(0.1975, 0.004), (0.2045, 0.006), (0.2065, 0.017), (0.2045, 0.030), (0.1990, 0.048), (0.1930, 0.052), (0.150, 0.050)]
    add("Head", turned(band, 36, frame, "player"))
    for r, z in ((0.2068, 0.012), (0.2008, 0.043)):
        stitched("Head", [frame @ Vector((r * cos(a), r * sin(a), z)) for a in (2 * pi * j / 36 for j in range(36))], (0, 0, 1), "player2", closed=True)
    a = rad(-118)  # in front of one ear
    add("Head", *(moved(p, facing(frame @ Vector((0.211 * cos(a), 0.211 * sin(a), 0.036)), Vector((cos(a), sin(a), 0.1))) @ Matrix.Scale(0.80, 4)) for p in plump_bow()))


def flat_cap(species):
    """A puffy one: eight panels sewn together over a band, a round peak, a covered button."""
    tilt, reach, c = rad(-11), 65, clay.Clay(0.005)

    def around(p):
        """How far each point is from the top, in degrees, and how far it is from the nearest seam."""
        q = clay.unit(p - np.array(HEAD))
        y, z = q[:, 1] * cos(tilt) + q[:, 2] * sin(tilt), q[:, 2] * cos(tilt) - q[:, 1] * sin(tilt)
        t = np.arccos(np.clip(z, -1, 1))
        return np.degrees(t), 0.075 * np.sin(t) * np.abs(np.sin(4 * np.arctan2(y, q[:, 0])))

    def far(p):
        t, seam = around(p)
        x = t / (reach - 7)
        full = 0.038 + 0.050 * (0.80 + 0.20 * clay.ramp(0, 0.55, x)) * clay.ramp(1.03, 0.60, x) - 0.008 * np.exp(-(seam / 0.013) ** 2) * clay.ramp(reach - 7, reach - 12, t) * clay.ramp(3, 12, t)
        return -clay.melted(full - skull_far(species, p), (reach - t) * 0.0050, 0.014)
    c.add(far, HEAD - Vector((0.46, 0.46, 0.0)), HEAD + Vector((0.46, 0.46, 0.44)))
    add("Head", c.part("player", 0.00120, [("player2", lambda p: (around(p)[0] - reach + 8.5) * 0.005)], ao=0.6, smooth=0.0024, line=0.012,
                       tone=lambda p, t: -0.14 * np.exp(-(around(p)[1] / 0.010) ** 2) * (np.abs(around(p)[0] - reach / 2) < reach / 2 - 8)))
    skin = c.skin(c.surface)
    on = lambda d: skin.ray_cast(HEAD + d, -d)[:2]
    add("Head", moved(ball((0, 0, 0.004), (0.026, 0.026, 0.014), 10, 5, "player2", ao=0), facing(*on(Vector((0, -sin(tilt), cos(tilt)))))))
    front = on(Vector((0, -cos(rad(39)), sin(rad(39)))))[0]
    peak = clay.Clay(0.004)

    def slab(p):
        x, f = p[:, 0], front.y - p[:, 1]
        z = front.z + 0.006 - 0.30 * f - 0.8 * f * np.abs(f) - 1.1 * x * x
        k = (np.abs(x / 0.205) ** 2.3 + np.abs((f + 0.065) / 0.200) ** 2.3) ** (1 / 2.3)  # it starts from behind the brow, where the band curves away
        return np.hypot(np.maximum((k - 1) * 0.20 + 0.007, 0), np.maximum(np.abs(p[:, 2] - z) - 0.0005, 0)) - 0.0075
    peak.add(slab, front + Vector((-0.22, -0.155, -0.13)), front + Vector((0.22, 0.16, 0.05)))
    add("Head", peak.part("player2", 0.00080, ao=0.5, smooth=0.0020))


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
        wool = clay.Clay(0.004)
        wool.ball(c, (0.050, 0.050, 0.046))
        for i in range(26):
            z = 1 - 2 * (i + 0.5) / 30
            wool.ball(c + Vector((math.sqrt(1 - z * z) * cos(i * 2.399963), math.sqrt(1 - z * z) * sin(i * 2.399963), z * 0.92)) * 0.045, (0.021,) * 3, 0.007)
        add("Head", wool.part("shirt", 0.00010, ao=0.9, smooth=0.0014))


def headscarf(species, room, n=36, m=8):
    tip = lambda a: 0.30 * max(0, sin(a)) ** 5
    shell = lambda **kw: head_shell(species, -30, 74, 0.014 + room, "player", wave=tip, **kw)
    scarf, rim = shell(n=n, m=m, ao=0.6)
    add("Head", scarf, cuff(rim, 0.016, "player2", n=8))
    cloth = bvh(scarf)
    drop = lambda x, y: cloth.ray_cast(Vector((x, y, 2)), Vector((0, 0, -1)))[:2]
    knot = drop(0, -0.165)[0]
    add("Head", *(moved(p, facing(knot + Vector((0, -0.004, 0.022)), (0, -1, 0.55)) @ Matrix.Scale(1.20, 4)) for p in plump_bow()))
    turn = Matrix.Rotation(rad(-30), 3, "X")
    for ring, count in ((0, 1), (24, 6), (46, 11)):
        for k in range(count):
            a = 2 * pi * (k + 0.5 * (ring == 46)) / count + pi / 2
            d = turn @ Vector((sin(rad(ring)) * cos(a), sin(rad(ring)) * sin(a), cos(rad(ring))))
            hit = cloth.ray_cast(HEAD + d * 0.7, -d)
            if (hit[0] - knot).length > 0.10:
                add("Head", moved(ball((0, 0, 0), (0.0165, 0.0165, 0.0030), 8, 2, "shine", ao=0, tone=-0.1), facing(*hit[:2])))
    row = head_shell(species, -30, 69.5, 0.0148 + room, "player", wave=tip, n=n)[1]
    stitched("Head", row, [(p - HEAD).cross(row[(i + 1) % n] - p) .cross(p - HEAD).cross(p - HEAD) for i, p in enumerate(row)], "player2", closed=True)


BAND_ON = None  # the head and hair that a wreath, a mouse or a carrot is being laid on


def head_band(n=72):
    """A ring of points around the head where a wreath sits, just behind the fringe: taut, so it rests on what stands out most."""
    tilt = Matrix.Rotation(rad(6), 3, "X")
    ring = [tilt @ Vector((sin(rad(40)) * cos(a), sin(rad(40)) * sin(a), cos(rad(40)))) for a in (2 * pi * k / n for k in range(n))]
    r = [1 - (BAND_ON.ray_cast(HEAD + d, -d)[3] or 0.7) for d in ring]
    step = 2 * pi / n
    across = lambda k, i, j: sin((i + j) * step) / (sin(j * step) / r[k - i] + sin(i * step) / r[(k + j) % n])  # where a cord from one point to another passes
    r = [max([r[k]] + [across(k, i, j) for i in range(1, n // 6) for j in range(1, n // 6)]) for k in range(n)]
    return [HEAD + d * (sum(r[(k + i) % n] for i in range(-2, 3)) / 5 + 0.003) for k, d in enumerate(ring)]


def perch(ways, wide, long, turn=0.0):
    """The flattest of some places, (az, el), on the head and hair, for something `wide` by `long` (halves) to lie on: a frame that looks forward, -Y,
    but for `turn` degrees to its left, and stands up from there."""
    best = None
    for az, el in ways:
        d = Vector((sin(rad(az)) * cos(rad(el)), -cos(rad(az)) * cos(rad(el)), sin(rad(el))))
        ahead = Vector((0, -1, 0)) if abs(d.y) < 0.95 else Vector((0, 0, 1))
        ahead = Matrix.Rotation(rad(turn), 3, d) @ (ahead - d * d.dot(ahead)).normalized()
        side = ahead.cross(d)
        rows, far = [], []
        for u in range(-3, 4):
            for v in range(-3, 4):
                hit = BAND_ON.ray_cast(HEAD + side * wide * u / 3 + ahead * long * v / 3 + d, -d) if u * u + v * v < 11 else (None,)
                if hit[0]:
                    rows.append((1, wide * u / 3, long * v / 3))
                    far.append(1 - hit[3])
        rows, far = np.array(rows), np.array(far)
        (h, a, b), *_ = np.linalg.lstsq(rows, far, rcond=None)
        off = far - rows @ (h, a, b)
        rough = np.abs(off).max() + 0.02 * math.hypot(a, b)
        if best is None or rough < best[0] - 0.003:  # the first ones are the ones to be preferred
            up = (d - side * a - ahead * b).normalized()
            ahead = (ahead - up * up.dot(ahead)).normalized()
            best = rough, Matrix.Translation(HEAD + d * (h + max(0, off.max() - 0.012))) @ Matrix((ahead.cross(up) * -1, -ahead, up)).transposed().to_4x4()
    return best[1]


@functools.cache
def daisy_():
    """Eight plump petals around a button, 1 dm across."""
    c = clay.Clay(0.0022)
    for k in range(8):
        a = 2 * pi * k / 8
        c.sweep([(r * cos(a), r * sin(a), z, w, h) for r, z, w, h in ((0.008, 0.006, 0.007, 0.006), (0.027, 0.0075, 0.0125, 0.0070), (0.040, 0.0085, 0.0118, 0.0062), (0.047, 0.009, 0.0060, 0.0040))], (0, 0, -9), 0.0012, least=0.003, per=2)
    eye = clay.Clay(0.002)
    eye.ball((0, 0, 0.0125), (0.0185, 0.0185, 0.0105))
    return [c.part("shine", 0.00030, ao=0, grad=0, smooth=0.0024, tone=lambda p, t: -0.20 + 0.20 * clay.ramp(0.012, 0.032, np.hypot(p[:, 0], p[:, 1]))),
            eye.part("brass", 0.00012, ao=0, smooth=0.0016, tone=lambda p, t: 0.5 * clay.ramp(0.012, 0.022, p[:, 2]) - 0.1)]


def daisy(at, normal, r, turn=0.0):
    f = facing(at, normal, turn) @ Matrix.Scale(r / 0.050, 4)
    return [moved(p, f) for p in daisy_()]


@functools.cache
def clover_():
    """Three plump hearts, each with a paler crescent, 1 dm across."""
    c = clay.Clay(0.0022)
    turned_ = lambda x, y, a: (x * cos(a) - y * sin(a), x * sin(a) + y * cos(a))
    for k in range(3):
        a = 2 * pi * k / 3 + pi / 2
        for s in (-1, 1):
            c.sweep([(*turned_(x, s * y, a), z, w, h) for x, y, z, w, h in ((0.004, 0.0015, 0.005, 0.005, 0.005), (0.022, 0.0075, 0.007, 0.0125, 0.0066), (0.036, 0.0110, 0.009, 0.0135, 0.0062))], (0, 0, -9), 0.0020, least=0.003, per=3)

    def pale_(p):
        a = (np.arctan2(p[:, 1], p[:, 0]) - pi / 2 + pi / 3) % (2 * pi / 3) - pi / 3
        r = np.hypot(p[:, 0], p[:, 1])
        return np.exp(-((r - 0.026 + 0.010 * np.abs(a)) / 0.0035) ** 2) * (p[:, 2] > 0.006)
    return [c.part("leaf", 0.00025, ao=0.1, grad=0, smooth=0.0020, tone=lambda p, t: 0.02 + 0.30 * pale_(p))]


def clover(at, normal, r, turn=0.0):
    f = facing(at, normal, turn) @ Matrix.Scale(r / 0.046, 4)
    return [moved(p, f) for p in clover_()]


@functools.cache
def clover_flower():
    """The plant's own round pink ones."""
    c = clay.Clay(0.0030)
    c.ball((0, 0, 0.020), (0.022, 0.022, 0.020))
    for i in range(26):
        z = 1 - 1.5 * (i + 0.5) / 26
        d = Vector((math.sqrt(1 - z * z) * cos(i * 2.399963), math.sqrt(1 - z * z) * sin(i * 2.399963), z))
        c.sweep([(*(Vector((0, 0, 0.018)) + d * r), w, w) for r, w in ((0.014, 0.0070), (0.024, 0.0080), (0.029, 0.0066))], None, 0.0015, least=0.003, per=1)
    return [c.part("pink", 0.00012, ao=0.3, grad=0, smooth=0.0020, tone=lambda p, t: -0.12 + 0.50 * clay.ramp(0.018, 0.031, np.linalg.norm(p - (0, 0, 0.018), axis=1)))]


@functools.cache
def leaf_():
    """A plump pointed leaf along X, 4 cm long."""
    c = clay.Clay(0.0020)
    c.sweep([(x, 0, z, w, h) for x, z, w, h in ((0, 0.002, 0.003, 0.003), (0.013, 0.006, 0.0105, 0.0045), (0.027, 0.007, 0.0085, 0.0038), (0.041, 0.004, 0.0020, 0.0020))], (0.02, 0, -9), least=0.002, per=3)
    return [c.part("leaf", 0.00012, ao=0.1, grad=0, smooth=0.0014, tone=lambda p, t: 0.10 * t - 0.14 * np.exp(-(p[:, 1] / 0.0016) ** 2) * (p[:, 2] > 0.006))]


def wreath(flowers=daisy):
    band = head_band()
    n = len(band)
    twist = lambda s: [p + ((p - HEAD).normalized() * cos(a) + (p - HEAD).cross(band[(k + 1) % n] - p).normalized() * sin(a)) * 0.0050 for k, p in enumerate(band) for a in (s + 2 * pi * k * 6 / n,)]
    add("Head", *(cuff([p + (p - HEAD).normalized() * 0.004 for p in twist(s)[::2]], 0.0070, "leaf", n=6, tone=t) for s, t in ((0, -0.10), (pi, 0.04))))
    places = ((3, 0.040), (8, 0.036), (13, 0.040), (19, 0.044), (23, 0.050), (27, 0.058), (31, 0.050), (35, 0.044))
    for k in range(0, n, 4):
        if any(min((k + 2 - q * 2) % n, (q * 2 - k - 2) % n) < 4 for q, _ in places):
            continue
        out, along = (band[k] - HEAD).normalized(), (band[(k + 1) % n] - band[k - 1]).normalized()
        up = out.cross(along) * (1 if k % 8 else -1)
        x = (along + up * 0.8 + out * 0.30).normalized()
        y = out.cross(x).normalized()
        add("Head", moved(leaf_()[0], Matrix.Translation(band[k] + out * 0.006) @ Matrix((x, y, x.cross(y))).transposed().to_4x4()))
    for k, r in places:
        p = band[k * 2]
        out = (p - HEAD).normalized()
        if flowers is clover and k in (8, 23, 31):
            add("Head", moved(clover_flower()[0], facing(p + out * 0.006, out) @ Matrix.Scale(1.15, 4)))
        else:
            add("Head", *flowers(p + out * 0.010, out, r, k * 0.7))


@functools.cache
def feather():
    """A soft one along Y, 1 dm long, with a notch in its edge."""
    c = clay.Clay(0.0025)
    c.sweep([(x, y, z, w, h) for x, y, z, w, h in ((0, 0.006, 0, 0.004, 0.004), (0.001, 0.024, 0.001, 0.0165, 0.0050), (0.003, 0.050, 0.001, 0.0225, 0.0052), (0.004, 0.078, -0.002, 0.0175, 0.0046), (0.001, 0.104, -0.008, 0.0040, 0.0030))], (0, 0.05, -9), least=0.003, per=4)
    c.sweep([(0.040, 0.050, 0, 0.007, 0.03), (0.014, 0.036, 0, 0.002, 0.03)], (0, 0.05, -9), 0.004, dig=True, least=0.002, per=2)
    quill = clay.Clay(0.0018)
    quill.sweep([(x, y, z, r, r) for x, y, z, r in ((0, -0.010, 0.002, 0.0030), (0.001, 0.024, 0.0050, 0.0028), (0.003, 0.050, 0.0052, 0.0024), (0.004, 0.084, 0.0010, 0.0015))], least=0.0015, per=3)
    return [c.part("player", 0.00012, ao=0.1, grad=0, smooth=0.0012, tone=lambda p, t: 0.06 - 0.20 * clay.ramp(0.074, 0.096, p[:, 1])), quill.part("straw", 0.00003, ao=0, grad=0, smooth=0.0008)]


def feather_band():
    """A woven band with two feathers before one ear."""
    band = head_band()
    add("Head", cuff([p + (p - HEAD).normalized() * 0.003 for p in band], 0.0185, lambda i, j: ("player", "player2", "shirt", "player2")[i // 2 % 4], n=6, flat=0.50))
    at = band[58] + (band[58] - HEAD).normalized() * 0.020
    for turn, size, color in ((-0.42, 1.65, "player"), (0.10, 1.35, "shirt")):
        blade, quill = (moved(p, facing(at + Vector((0, 0.004 if turn < 0 else -0.008, 0)), (0.45, -1, 0.1), turn) @ Matrix.Scale(size, 4)) for p in feather())
        blade.colors = [color] * len(blade.faces)
        add("Head", blade, quill)
    add("Head", ball(at + Vector((0, -0.014, 0)), (0.019, 0.015, 0.019), 10, 6, "brass", ao=0))


def tucked_carrot():
    """A whole carrot kept behind the ear, for later."""
    f = perch(((-66, 52), (-62, 46), (-70, 58), (-54, 50), (-74, 44)), 0.032, 0.095, -38) @ Matrix.Scale(1.12, 4)
    root = clay.Clay(0.004)
    root.sweep([(0, y, z, r, r) for y, z, r in ((-0.140, 0.020, 0.007), (-0.110, 0.021, 0.017), (-0.060, 0.024, 0.028), (-0.005, 0.026, 0.037), (0.035, 0.025, 0.036), (0.055, 0.025, 0.020))], None, least=0.006)
    for y, a, r in ((-0.088, 0.5, 0.0225), (-0.050, -0.7, 0.0300), (-0.020, 0.6, 0.0350), (0.016, -0.3, 0.0375)):  # the creases
        root.sweep([(sin(a + b) * r, y, 0.0245 + cos(a + b) * r, 0.0022, 0.0022) for b in (-0.6, -0.2, 0.2, 0.6)], None, 0.004, dig=True, least=0.0015, per=2)
    green = clay.Clay(0.004)
    for x, z, l in ((-0.030, 0.012, 0.075), (0.0, 0.034, 0.100), (0.030, 0.010, 0.082), (0.004, -0.004, 0.060)):
        green.sweep([(x * 0.2, 0.046, 0.025 + z * 0.2, 0.007, 0.007), (x * 0.9, 0.050 + l * 0.55, 0.025 + z * 0.8, 0.017, 0.012), (x * 1.5, 0.050 + l, 0.025 + z * 1.3, 0.005, 0.005)], (0, 0.09, -1), 0.004, least=0.004)
    add("Head", *(moved(p, f) for p in (root.part("carrot", 0.00010, ao=0.4, grad=0, smooth=0.0008), green.part("leaf", 0.00010, ao=0.3, grad=0, smooth=0.0009, tone=lambda p, t: 0.20 * t - 0.05))))


def sheep_cap(species, room):
    """A wolf in sheep's clothing: a cap of thick fleece, out of its sides a lamb's drooping ears."""
    add("Head", head_shell(species, -12, 50, 0.026 + room, "shirt", ao=0.6)[0])
    curls(species, cap_of(-12, 47), 140, 0.062, 0.020 + room, "shirt", lambda d: 0)
    for s in (-1, 1):
        at = on_head(species, s * 88, 43, 0.012 + room)
        ear, hollow, back = clay.Clay(0.003), clay.Clay(0.003), at + Vector((0, 0.5, 0.1))
        way = lambda x, y, z: (at.x + s * x, at.y + y, at.z + z)
        ear.sweep([(*way(-0.030, 0.0, 0.004), 0.026, 0.020), (*way(0.045, -0.004, 0.010), 0.040, 0.020), (*way(0.105, -0.010, -0.012), 0.044, 0.019), (*way(0.150, -0.014, -0.055), 0.022, 0.012)], back)
        hollow.sweep([(*way(0.030, -0.026, 0.008), 0.020, 0.012), (*way(0.100, -0.032, -0.012), 0.027, 0.013), (*way(0.136, -0.030, -0.044), 0.012, 0.009)], back)
        ear.join(hollow, 0.010, dig=True)
        add("Head", ear.part("shirt", 0.00016, [("pink", lambda p, h=hollow: 0.004 - h.far(p))], ao=0.6, smooth=0.0009))


def on_a_cord(color, r_=0.007):
    """A cord around the neck, down to a point on the chest."""
    ring = [Vector((0.150 * cos(a), 0.150 * sin(a) - 0.010 - 0.078 * max(0, -sin(a)) ** 3, 0.918 - 0.098 * max(0, -sin(a)) ** 2.2)) for a in (2 * pi * k / 48 for k in range(48))]
    add("Body", cuff(ring, r_, color, n=6, ao=0.2))
    return min(ring, key=lambda v: v.z)


def moon_pendant(species):
    """A fat crescent with a pearl."""
    at = on_a_cord("leather") + Vector((0, -0.014, -0.040))
    f = facing(at, (0, -1, 0.15), -0.5)
    moon, ring, pearl = clay.Clay(0.0025), clay.Clay(0.002), clay.Clay(0.002)
    moon.ball((0, 0, 0.004), (0.040, 0.040, 0.0145))
    moon.ball((0.0185, 0, 0.004), (0.0300, 0.0300, 0.09), 0.006, dig=True)
    pearl.ball((0.013, 0, 0.005), (0.0115,) * 3)
    ring.sweep([(0.0085 * cos(a), 0, 0.0085 * sin(a), 0.0032, 0.0032) for a in (2 * pi * k / 12 for k in range(13))], None, least=0.003, per=2)
    add("Body", *(moved(p, f) for p in (moon.part("brass", 0.00004, ao=0.1, smooth=0.0006, tone=lambda p, t: 0.25 * clay.ramp(0.010, 0.018, p[:, 2])), pearl.part("shine", 0.00003, ao=0.1, smooth=0.0006))),
        moved(ring.part("brass", 0.00003, ao=0.1, smooth=0.0006), Matrix.Translation(at + Vector((0, 0.004, 0.041)))))


def binoculars(species):
    at = on_a_cord("leather", 0.008) + Vector((0, -0.038, -0.030))
    for s in (-1, 1):
        f = Matrix.Translation(at + Vector((s * 0.036, 0, 0)))
        barrel = spline([(0.012, 0.051), (0.0215, 0.050), (0.0255, 0.045), (0.0255, 0.030), (0.0225, 0.020), (0.0255, 0.006), (0.0325, -0.014), (0.0345, -0.034), (0.0345, -0.046), (0.0310, -0.051), (0.0280, -0.050), (0.0265, -0.043), (0.010, -0.040)], 2)
        add("Body", turned(barrel, 18, f, lambda i, j: "iris" if i >= 22 else "sole", ao=0.2, tone=0.10))
        for z, q in ((0.036, 0.0258), (-0.040, 0.0348)):
            add("Body", cuff([f @ Vector((q * cos(a), q * sin(a), z)) for a in (2 * pi * k / 18 for k in range(18))], 0.0046, "brass", n=5, ao=0))
    add("Body", tube([(at.x - 0.030, at.y, at.z + 0.006, 0.013), (at.x + 0.030, at.y, at.z + 0.006, 0.013)], 8, "sole", ao=0.2),
        ball(at + Vector((0, -0.006, 0.006)), (0.012, 0.014, 0.014), 9, 6, "brass", ao=0))


def round_glasses(species, face):
    """They rest on the cheeks and the snout; the arms run along the head into the fur."""
    (x, z), n = FACES[species][-2], 28
    fur = FUR.skin(FUR.surface)
    for s in (-1, 1):
        look = Vector((-s * 0.30, 1, 0)).normalized()
        side = look.cross(Vector((0, 0, 1)))
        start = face.ray_cast(Vector((s * (x + 0.002), -0.8, z + 0.004)), Vector((0, 1, 0)))[0] - look * 0.4
        ring = [start + side * 0.093 * cos(a) + Vector((0, 0, 0.096 * sin(a))) for a in (2 * pi * k / n for k in range(n))]
        away = min([face.ray_cast(p, look)[3] or 9 for p in ring] + [face.ray_cast(start, look)[3] - 0.004]) - 0.013
        ring = [p + look * away for p in ring]
        add("Head", cuff(ring, 0.0105, "player2", n=8, ao=0))
        hinge = max(ring, key=lambda v: s * v.x + 0.45 * v.z)
        end, arm = on_head(species, s * 96, 15, -0.014), []
        for k in range(9):  # straight back, but around the cheeks
            p = hinge.lerp(end, k / 8) - HEAD
            out = 1 - fur.ray_cast(HEAD + p.normalized(), -p.normalized())[3]
            arm.append((*(HEAD + p.normalized() * (max(p.length, out + 0.011) if k < 7 else p.length)), 0.0085))
        add("Head", tube(arm, 5, "player2", ao=0), ball(hinge, (0.0125,) * 3, 8, 5, "player2", ao=0))
        if s < 0:
            inner = max(ring, key=lambda v: v.x + 0.35 * v.z)
    add("Head", tube(spline([(*inner, 0.0085), (inner.x * 0.4, inner.y - 0.008, inner.z + 0.013, 0.0095), (-inner.x * 0.4, inner.y - 0.008, inner.z + 0.013, 0.0095), (-inner.x, *inner.yz, 0.0085)], 3), 5, "player2", ao=0))


def bell_collar(species):
    """A sewn collar and a big round bell."""
    at = lambda a, r, z: Vector(((0.172 + r) * cos(a), (0.160 + r) * sin(a) - 0.004, 0.922 + z - 0.024 * max(0, -sin(a))))
    add("Body", cuff([at(2 * pi * k / 44, 0, 0) for k in range(44)], 0.024, "player2", flat=0.6, n=8, ao=0.4))
    for z in (-0.013, 0.013):
        stitched("Body", [at(2 * pi * k / 44, 0.0128, z) for k in range(44)], (0, 0, 1), "player2", closed=True)
    m = Vector((0, -0.204, 0.852))
    c = clay.Clay(0.003)
    c.ball(m, (0.042, 0.040, 0.041))
    c.sweep([(m.x + 0.0405 * cos(a), m.y + 0.0385 * sin(a), m.z + 0.002, 0.0060, 0.0060) for a in (2 * pi * k / 24 for k in range(25))], None, 0.004, least=0.004, per=1)
    c.sweep([(m.x + 0.013 * cos(a), m.y + 0.004, m.z + 0.047 + 0.013 * sin(a), 0.0050, 0.0050) for a in (2 * pi * k / 12 for k in range(13))], None, 0.003, least=0.004, per=2)

    def slit(p):
        x, z = np.abs(p[:, 0] - m.x), p[:, 2] - m.z + 0.020
        return np.where(p[:, 1] < m.y, np.maximum(0.0042 - np.hypot(np.maximum(x - 0.020, 0), z), 0.0078 - np.hypot(x - 0.021, z)), -1)
    add("Body", c.part("brass", 0.00007, [("dark", slit)], ao=0.2, line=0.0041, smooth=0.0010, tone=lambda p, t: 0.22 * clay.ramp(0.012, 0.034, p[:, 2] - m.z) * (p[:, 2] < m.z + 0.040)))


@functools.cache
def mouse_():
    """Curled up on its paws, eyes shut."""
    c = clay.Clay(0.0035)
    c.ball((0, 0.030, 0.040), (0.062, 0.078, 0.052))
    for s in (-1, 1):
        c.ball((s * 0.040, 0.055, 0.022), (0.034, 0.042, 0.032), 0.012)  # haunches
    c.ball((0, -0.056, 0.040), (0.053, 0.050, 0.044), 0.012)
    c.ball((0, -0.098, 0.030), (0.021, 0.021, 0.016), 0.026)
    ears = [Vector((s * 0.046, -0.036, 0.086)) for s in (-1, 1)]
    for q in ears:
        c.ball(q, (0.038, 0.0135, 0.038), 0.007)
        c.ball(q + Vector((0, -0.020, 0)), (0.029, 0.0150, 0.029), 0.006, dig=True)
    skin = c.skin()
    on = lambda x, z: skin.ray_cast(Vector((x, -0.3, z)), Vector((0, 1, 0)))[0]
    inner = lambda p: 0.0015 - np.min([clay.ellipsoid(p - np.array(q + Vector((0, -0.020, 0))), np.array((0.027, 0.0150, 0.027))) for q in ears], 0)
    parts = [c.part("shirt", 0.00015, [("pink", inner)], ao=0.7, smooth=0.0009, line=0.004)]
    eyes, nose, tail = clay.Clay(0.0018), clay.Clay(0.0025), clay.Clay(0.003)
    for s in (-1, 1):
        eyes.sweep([(*on(s * (0.0255 + 0.0115 * cos(a)), 0.046 - 0.0085 * sin(a)), r, r) for a, r in ((0, 0.0018), (pi / 4, 0.0026), (pi / 2, 0.0029), (3 * pi / 4, 0.0026), (pi, 0.0018))], None, least=0.0015, per=3)
    nose.ball(on(0, 0.036) + Vector((0, 0.001, 0)), (0.0082, 0.0070, 0.0066))
    paws = clay.Clay(0.0025)
    for s in (-1, 1):
        paws.ball((s * 0.026, -0.092, 0.008), (0.0130, 0.0165, 0.0095))
    tail.sweep([(x, y, z, r, r) for x, y, z, r in ((0.010, 0.095, 0.016, 0.0095), (0.050, 0.108, 0.010, 0.0088), (0.082, 0.080, 0.009, 0.0080), (0.086, 0.035, 0.009, 0.0070), (0.076, -0.005, 0.010, 0.0060), (0.070, -0.035, 0.013, 0.0045))], None, least=0.004)
    return parts + [eyes.part("dark", 0.00002, ao=0, smooth=0.0006), nose.part("pink", 0.00002, ao=0, smooth=0.0006), paws.part("pink", 0.00004, ao=0.3, smooth=0.0008), tail.part("pink", 0.00005, ao=0.3, smooth=0.0008)]


def mouse():
    """A little friend asleep between the ears."""
    f = perch(((8, 78), (0, 70), (0, 84), (0, 60), (180, 82)), 0.055, 0.090, -14)
    add("Head", *(moved(p, f @ Matrix.Translation((0, 0, -0.008)) @ Matrix.Scale(1.2, 4)) for p in mouse_()))


# ------------------------------------------------------------------ who can wear what

def hats(index, species, face):
    """The headgear any of them can wear, made to measure: (what of the hair it replaces, how it is made). BAND: it is laid on each hairstyle."""
    room = {4: 0.0, 5: 0.044}.get(index, 0.022)  # for the hair under it
    return {
        "Straw": (TOP, lambda: straw_hat(species, room)),
        "Cap": (TOP | FRINGE, lambda: flat_cap(species)),
        "Knit": (TOP, lambda: knitted_hat(species, room)),
        "Scarf": (TOP if species == "rabbit" else TOP | NAPE, lambda: headscarf(species, room)),
        "Daisies": (BAND, wreath),
        "Clover": (BAND, lambda: wreath(clover)),
        "Feathers": (BAND, feather_band),
        "Carrot": (BAND, tucked_carrot),
        "Sheep": (TOP, lambda: sheep_cap(species, room)),
        "Moon": (0, lambda: moon_pendant(species)),
        "Binoculars": (0, lambda: binoculars(species)),
        "Glasses": (0, lambda: round_glasses(species, face)),
        "Bell": (0, lambda: bell_collar(species)),
        "Mouse": (BAND, mouse),
        "": (0, None),
    }


# By model: features of its own, then what a look chooses between, in the order of the names in src/qcmp/Look.cs. An outfit says
# whether the feet are bare.
CAST = [
    (None, [cat_male_hair, cat_crest, cat_pompadour, cat_mop, None],
     [tabby, tuxedo, calico, siamese], [(dungarees, True), (oilskin, False), (fisher_jumper, False)], ["Straw", "", "Cap", "Knit", "Glasses", "Bell", "Mouse"]),
    (None, [cat_female_hair, cat_ponytail, cat_plaits, cat_pixie, None],
     [ginger, tuxedo, calico, siamese], [(pinafore, True), (oilskin, False), (berry_picker, False)], ["Scarf", "", "Straw", "Daisies", "Glasses", "Bell", "Mouse"]),
    (None, [rabbit_male_hair, rabbit_curls, rabbit_sweep, rabbit_topknot, None],
     [plain, dutch, english_spot, himalayan], [(waistcoat, True), (hoodie, True), (beekeeper, False)], ["Cap", "", "Straw", "Glasses", "Carrot", "Clover"]),
    (None, [rabbit_female_hair, rabbit_buns, rabbit_waves, rabbit_ringlets, None],
     [plain, dutch, english_spot, himalayan], [(summer_dress, False), (garden_apron, False), (cardigan, False)], ["Daisies", "", "Scarf", "Glasses", "Carrot", "Clover"]),
    (straw_chewer, [wolf_male_hair, wolf_mane, wolf_spikes, wolf_braid, None],
     [plain, plain, black_wolf, red_wolf], [(checked_shirt, False), (sheepskin_jacket, False), (smiths_apron, False)], ["Knit", "", "Cap", "Glasses", "Sheep", "Moon"]),
    (None, [wolf_female_hair, wolf_cut, wolf_ponytail, wolf_crown_braid, None],
     [plain, plain, black_wolf, red_wolf], [(hooded_cape, True), (sheepskin_jacket, False), (folk_dress, False)], ["", "Straw", "Knit", "Daisies", "Sheep", "Moon"]),
    (None, [lynx_male_hair, lynx_crop, lynx_dreadlocks, lynx_bun, None],
     [spotted_lynx, plain, snow_lynx, striped_lynx], [(padded_waistcoat, True), (parka, False), (backpacker, True)], ["", "Knit", "Cap", "Glasses", "Feathers", "Binoculars"]),
    (None, [lynx_female_hair, lynx_long, lynx_puffs, lynx_asymmetric, None],
     [spotted_lynx, plain, snow_lynx, striped_lynx], [(poncho, False), (parka, False), (forest_tunic, False)], ["", "Knit", "Scarf", "Daisies", "Feathers", "Binoculars"]),
]
SPECIES = ["cat", "rabbit", "wolf", "lynx"]
PAWS = {"lynx": 1.18}  # stronger ones


def model(index):
    """Fills PARTS with one model's parts. Returns its species and what each accessory covers."""
    global BAND_ON, FUR
    species = SPECIES[index // 2]
    features, hairs, coats, outfits, accessories = CAST[index]
    PARTS.clear()
    HAIRDOS.clear()
    shapes.FINE = 1.6
    bald = [k for k, make in enumerate(hairs) if not make]
    face, lump, FUR = clay_head(species)
    clay_arms(species)
    neck()
    clay_tail(species)
    clay_eyes(lump, species, index % 2 == 1)
    clay_ears(species, bald, index % 2 == 1)
    if features:
        features(face)
    with only("hair", *bald), under(TOP):
        clay_crown(species)
    for k, make in enumerate(coats):
        with only("coat", k), made_of("all plain"):
            make(face)
    for k, make in enumerate(hairs):
        with only("hair", k):
            if make:
                make()
    with only("outfit", *(k for k, (_, bare) in enumerate(outfits) if bare)):
        clay_feet(species)
    for k, (make, _) in enumerate(outfits):
        with only("outfit", k):
            make()
    made, covers = [hats(index, species, face)[name] for name in accessories], []
    spare = [b for b in (BAND, NAPE, FRINGE) if not any(cover & b for cover, _ in made if cover != BAND)]
    for k, (cover, make) in enumerate(made):
        covers.append(spare.pop(0) if cover == BAND else cover)
        if cover == BAND:  # laid on each hairstyle
            for h in range(len(hairs)):
                BAND_ON = bvh(*(p for (pivot, g), ps in PARTS.items() if pivot == "Head" and (g[0] == "always" or g[:2] == ("hair", 1 << h)) for p in ps))
                with only("hair", h), under(covers[k] * WITH):
                    make()
            BAND_ON = None
            continue
        with only("accessory", k):
            if make:
                make()
    caps = [k for k, cover in enumerate(covers) if cover & TOP and cover & FRINGE]  # their peak takes the room of the fringe
    scarves = [k for k, cover in enumerate(covers) if cover & TOP and cover & NAPE]  # and these of the hair at the nape
    others = [k for k, cover in enumerate(covers) if cover & TOP and not cover & (FRINGE | NAPE)]
    for worn, shown in ((others, TOP * WITH | FRINGE | NAPE), (caps, FRINGE * WITH), (scarves, NAPE * WITH)):
        room = room_in_hats(worn, *[lambda apart: 2.2 * apart - 0.012] * (worn is scarves))  # long hair hangs down from under them
        for (_, which, _), h in HAIRDOS if worn else ():
            with only("hair", *(k for k in range(len(hairs)) if which >> k & 1)), under(shown):
                h.under_hats(room)
    return species, covers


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


UNITY = np.array([(-1, 0, 0), (0, 0, -1), (0, 1, 0)], float)  # the same for rows of numbers


def read(things, name, size=1, kind=np.float32):
    """All of one property of a mesh's corners, faces..., a row for each."""
    out = np.empty(len(things) * size, kind)
    things.foreach_get(name, out)
    return out.reshape(-1, size) if size > 1 else out


def hidden(me, target):
    """The faces nobody will miss: from all over them, all but a sliver of the ways out is blocked by the target, which moves
    along with them. The undersides of fur, the body under its clothes..."""
    n, c, ends = read(me.polygons, "normal", 3), read(me.polygons, "center", 3)[:, None], read(me.loops, "vertex_index", 1, np.int32)  # triangles
    p = read(me.vertices, "co", 3)[ends.reshape(-1, 3)] * 0.9 + c * 0.1
    k = np.minimum(12, 1 + (np.linalg.norm(p - p[:, (1, 2, 0)], axis=2).max(1) / 0.010).astype(int))  # a spot every centimetre
    grid = [np.array([(a / k, e / k) for a in range(k + 1) for e in range(k + 1 - a)], np.float32) for k in range(1, 13)]
    ways, left = ways_out(n), np.arange(len(n))
    for first, last, every in ((0, 1, 5), (0, 1, 1), (1, 3, 1), (3, 91, 1)):  # most are seen from their first spot, by a few rays
        if not len(left):
            break
        of, spot = [], []
        for i in np.unique(k[left]):
            some, g = left[k[left] == i], grid[i - 1][first:last]
            q = p[some]
            spot.append((q[:, None, 0] + (q[:, 1] - q[:, 0])[:, None] * g[:, :1] + (q[:, 2] - q[:, 0])[:, None] * g[:, 1:] + n[some][:, None] * 0.0003).reshape(-1, 3))
            of.append(some.repeat(len(g)))
        of, spot = np.concatenate(of), np.concatenate(spot)
        seen, some = np.zeros(len(n), bool), ways[:, ::every]
        for i in range(0, len(of), 50000):
            far = target.far(spot[i:i + 50000].repeat(some.shape[1], 0), some[of[i:i + 50000]].reshape(-1, 3)).reshape(-1, some.shape[1])
            seen[of[i:i + 50000][np.isinf(far).sum(1) > int(0.04 * len(RAYS))]] = True
        left = left[~seen[left]]
    return set(left.tolist())


def mesh_record(me, skip):
    """What is left of a mesh: three corners for each triangle, (position * 2048, normal * 127, tone * 63, row, kind, chart, x, y)
    in Unity's axes, the last two in metres on the unrolled chart. Coarser than a byte allows, because it can't be seen and
    makes the file a fifth smaller."""
    ends = read(me.loops, "vertex_index", 1, np.int32)
    p, n = np.rint(read(me.vertices, "co", 3)[ends].astype(float) * 2048), read(me.corner_normals, "vector", 3).astype(float)
    a, b, c = p.reshape(-1, 3, 3).transpose(1, 0, 2)
    left = (np.cross(b - a, c - a) * n.reshape(-1, 3, 3).sum(1)).sum(1) > 0.05  # or there is nothing left of it once rounded, or it is a sliver that rounding turned over
    left[list(skip)] = False
    of = np.flatnonzero(left).repeat(3)
    at = of * 3 + np.tile((0, 2, 1), len(of) // 3)  # Unity's axes are mirrored, so the winding turns around
    numbers = np.concatenate([p[at] @ UNITY, np.rint(n[at] @ UNITY * 127), np.rint(read(me.attributes["tone"].data, "value")[ends[at]].astype(float) * 63)[:, None],
                              *(read(me.attributes[k].data, "value", 1, np.int32)[of][:, None] for k in ("row", "kind", "chart"))], 1).astype(int)
    return [(*a, *b) for a, b in zip(numbers.tolist(), read(me.uv_layers[0].data, "uv", 2)[at].tolist())]


ATLAS, CELL, PAD = 1024, 8, 2
FINE = ("ArmL", "ArmR")  # twice as many texels a metre: they fill the screen in first person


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


def with_fold(rec, pivot, species):
    """The record, and which of its vertices lie elsewhere while the thumb is folded: (vertex, place, normal)."""
    if pivot not in ("ArmL", "ArmR"):
        return (*rec, ())
    v, side = np.array(rec[0], float), np.array((1 if pivot == "ArmL" else -1, 1, 1))
    p, n = v[:, :3] @ UNITY.T / 2048 * side + np.array(ARM0), clay.unit(v[:, 3:6] @ UNITY.T * side)
    q, m = Thumb(PAWS.get(species, 1)).fold(p, n)
    q, m = np.rint((q - np.array(ARM0)) * side @ UNITY * 2048).astype(int), np.rint(m * side @ UNITY * 127).astype(int)
    moved = np.flatnonzero((q != v[:, :3]).any(1)).tolist()
    return (*rec, tuple((i, *q[i].tolist(), *m[i].tolist()) for i in moved))


def as_mod_shows(name, rec):
    """A mesh made from a record, so that the renders show what the game gets."""
    v, idx = np.array(rec[0], float), np.array(rec[1])
    for i, *folded in rec[3]:
        v[i, :6] = folded
    me = bpy.data.meshes.new(name)
    me.from_pydata((v[:, :3] @ UNITY.T / 2048).tolist(), [], idx.reshape(-1, 3)[:, (0, 2, 1)].tolist())
    me.uv_layers.new(name="UVMap").data.foreach_set("uv", (v[read(me.loops, "vertex_index", 1, np.int32), 6:8] / 4 / ATLAS).astype(np.float32).ravel())
    n = v[:, 3:6] @ UNITY.T
    me.normals_split_custom_set_from_vertices((n / np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]).tolist())
    me.materials.append(None)
    return me


def beside_blender(script, what):
    """What a script of this folder makes of that, in a Python of its own that can use every core."""
    python = glob.glob(os.path.join(os.path.dirname(bpy.app.binary_path), "*", "python", "bin", "python.exe"))[0]
    return subprocess.run([python, os.path.join(HERE, script)], input=pickle.dumps(what), stdout=subprocess.PIPE, check=True).stdout


def shown_with(a, b):
    """Whether the group b is on show whenever a is."""
    return (b[0] == "always" or b[0] == a[0] and a[1] & ~b[1] == 0) and b[2] & ~a[2] == 0


ROOM = 0.02 * 2048  # looking for other layers this near is enough: further ones are out of LIGHTER's reach
LIGHTER = 0.008  # how far the lighter meshes may be off, in metres
MESHES = []  # (pivot, mesh_record), of both models of a species


def finished(name, parts, beside, near, at):
    """The mesh_record of parts that turn together about `at`: painted, and without what is never seen. beside: what else moves along with
    them; near: what else shades them."""
    bm = painted(parts, beside + near, ROWS, kind_of)
    assert all(len(e.link_faces) % 2 == 0 for e in bm.edges) and bm.calc_volume(signed=True) > 0, f"{name}: not closed shells facing outwards"
    bmesh.ops.translate(bm, vec=-at, verts=bm.verts)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ends = read(me.loops, "vertex_index", 1, np.int32)
    below, own = read(me.attributes["soft"].data, "vector", 3)[ends], read(me.corner_normals, "vector", 3)
    clay_, face = (read(me.attributes["chart"].data, "value", 1, np.int32) & 2 > 0).repeat(3), read(me.polygons, "normal", 3).repeat(3, 0)
    n = np.where(clay_[:, None], below, np.where(below.any(1)[:, None], own * 0.2 + below * 0.8, own))
    normals = np.where((n * face).sum(1)[:, None] > 0.02, n / np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None], face)  # or a lock's hidden underside
    me.normals_split_custom_set(normals.tolist())
    # Its own triangles: a tree of its quads would fold them the other way and hide them from themselves.
    own = Part(read(me.vertices, "co", 3).tolist(), ends.reshape(-1, 3).tolist(), "fur")
    with Target(*joined(own, *(Part([v - at for v in p.verts], p.faces, p.colors) for p in beside))) as target:
        gone = hidden(me, target)
    corners = mesh_record(me, gone)
    bpy.data.meshes.remove(me)
    return corners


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
            at, looks = joints[from_][1], [{k: v for k, v in vars(p).items() if k != "twin"} for p in parts]
            corners = kept(lambda: finished(f"{pivot} {group}", parts, beside, near, at), at, looks, *([(p.verts, p.faces) for p in ps] for ps in (beside, near)),
                           ROWS, KINDS, MADE_OF, UNITY, [inspect.getsource(f) for f in (finished, hidden, mesh_record, read, kind_of)])
            cache[key] = len(MESHES)
            MESHES.append((from_, corners))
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
    u8 colour rows, their names from the bottom of the palette up; u8 materials and their names; the meshes (packer.py), each
    stored once; then for each model its palette (RGB24), f32 height, u8 joints with (name, parent, f32x3 place under the parent), u8 accessories with what each covers
    (u8), u8 pieces with (u8 joint, u16 mesh, u8 1 = its mirror image, u8 slot, u16 options, u8 what hides it and, times 16, what it only shows with, f32 how high
    above the neck a hand lies on it, 0 = not on top of the head). Texts have a u8 length.

    Each species is built by a Blender of its own, all at the same time. `-- cat` rebuilds only the cat and takes the others
    from the last time. Meshes whose parts did not change are taken from the temporary folder (kept() in shapes.py)."""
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
        limit = lambda pivot: LIGHTER * 0.12 * (0.25 if "Eyes" in pivot else 0.5 if pivot in FINE or pivot == "Head" else 1)
        made_lighter = pickle.loads(beside_blender("lighter.py", [(c, limit(p), r) for (p, c), r in zip(MESHES, rooms(together))]))
        records = atlas([(p, c) for (p, _), c in zip(MESHES, made_lighter)], together)
        records = [with_fold(r, p, args[1]) for r, (p, _) in zip(records, MESHES)]
        for m in made:
            m["pieces"] = [(p[0], records[p[1]], *p[2:]) for p in m["pieces"]]
        with open(store(args[1]), "wb") as f:
            pickle.dump(made, f)
        return
    for old in glob.glob(os.path.join(shapes.STORE, "*")):
        with contextlib.suppress(OSError):
            if time.time() - os.path.getmtime(old) > 3 * 86400:
                os.remove(old)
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
        tris = sum(len(p[1][1]) // 3 for p in m["pieces"] if p[0] not in ("HappyEyes", "SadEyes") and shows(p, m["covers"]))
        print(f"{title}: {tris} triangles, {len(m['pieces'])} pieces, {m['height']:.2f} m")
        if "-v" in args:
            for p in m["pieces"]:
                print(f"   {len(p[1][1]) // 3:5d} {p[0]:9s} {SLOTS[p[3]]} {p[4] if p[3] else '':b} {p[5] or ''}" if p[3] else f"   {len(p[1][1]) // 3:5d} {p[0]}")
    raw = struct.pack("<BBHBHB", TEX_W, ROW_H * len(ROWS), ATLAS, len(MODELS), len(records), len(ROWS)) + b"".join(map(text, ROWS)) + bytes((len(KINDS),)) + b"".join(map(text, KINDS)) + beside_blender("packer.py", list(records)) + models
    data = zlib.compress(raw, 9)
    with open(BIN, "wb") as f:
        f.write(data)
    print(f"avatars.bin: {len(data)} bytes ({len(raw)} unpacked), {len(records)} meshes")
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, "avatars.blend"), compress=True)


if __name__ == "__main__":
    main()

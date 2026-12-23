"""Builds the farm animals other players see: cat, rabbit, wolf and lynx, each in a male and a female version.
Original work, made from scratch by this script.

    blender -b --factory-startup -P assets/avatar/build_avatars.py

writes assets/avatar/avatars.blend (a collection per model, an object per pivot) and src/qcmp/avatars.bin (what the mod
embeds). render_avatars.py draws them in the mod's own poses; harness/avatarcheck checks the data without the game.
Why they look so: STYLE.md.

Blender space: metres, Z up, they look at -Y, so their right hand is at -X. Unity = (-x, z, -y).
"""
import math
import os
import random
import struct
import sys
import zlib

import bmesh
import bpy
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from shapes import (Part, ball, bvh, decal, ellipse, facing, flat_shape, lock, loft, mirrored, moved, oval, painted, poly, ribbon, spline,  # noqa: E402
                    RAYS, strand, tube, turned)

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
# What the head can wear, shown as the look asks (Worn in src/qcmp/Look.cs), and the hair that some of it replaces: Bare
# under any hat, Fringe under the cap, Nape under the headscarf.
WEAR = ["Bare", "Fringe", "Nape", "Straw", "Cap", "Knit", "Scarf", "Daisies", "Glasses"]
PIVOTS |= {n: ("Head", Vector((0, 0, 0.93))) for n in WEAR}
OWN = ["Straw", "Scarf", "Cap", "Daisies", "Knit", "", "", ""]  # each model's own headgear
EARS = {"cat": Vector((0.195, 0.045, 1.345)), "rabbit": Vector((0.085, 0.03, 1.42)), "wolf": Vector((0.175, 0.03, 1.36)), "lynx": Vector((0.185, 0.04, 1.35))}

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
ROWS = list(RAMPS)
TEX_W, ROW_H = 32, 4

PARTS = {}      # (pivot, layer) -> parts; "skin" is the animal, "wear" what the version adds
LAYER = "skin"


def add(pivot, *parts):
    PARTS.setdefault((pivot, LAYER), []).extend(parts)
    return parts[0]


def both(pivot, part):
    """The part and its mirror image: on the head and body in place, on limbs and ears on the other one."""
    add(pivot, part)
    add(pivot[:-1] + "R" if pivot[-1] == "L" else pivot, mirrored(part))


# ------------------------------------------------------------------ heads

HEAD = Vector((0, -0.01, 1.2))


def skull(species):
    rx, up, down, cheeks, narrow = {"cat": (0.325, 0.245, 0.27, 0.10, 0.08), "rabbit": (0.292, 0.262, 0.265, 0.17, 0.10), "wolf": (0.312, 0.250, 0.262, 0.12, 0.13), "lynx": (0.318, 0.248, 0.268, 0.12, 0.09)}[species]

    def f(d):
        n = 2.35
        k = (abs(d.x) ** n + abs(d.y) ** n + abs(d.z) ** n) ** (-1 / n)
        x, y, z = rx * d.x * k, 0.285 * d.y * k, (down if d.z < 0 else up) * d.z * k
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


def hair(species, *strands, color="hair", n=6, per=3, on="Head"):
    """Locks of hair combed over the skull, each through (az, el, lift, half width, half thickness)."""
    for rows in strands:
        add(on, strand([(*on_head(species, *q[:3]), *q[3:]) for q in rows], HEAD, color, n=n, per=per))


def cap_of(tilt, reach, wave=None):
    """Whether a direction from the middle of the head is under a head_shell like this."""
    turn = Matrix.Rotation(rad(-tilt), 3, "X")

    def under(d):
        d = turn @ d
        return math.acos(max(-1, min(1, d.z))) < rad(reach * (1 + (wave(math.atan2(d.y, d.x)) if wave else 0)) + 3)
    return under


def coat(face, under, count, length, width, lift, rise, color="fur"):
    """Fur over the back and sides of the head, combed away from the face, which stays clean."""
    rnd = random.Random(7)
    front = Vector((0, -1, -0.12)).normalized()
    for i in range(count):
        z = 1 - 2 * (i + 0.5) / count
        a = i * 2.399963 + rnd.uniform(-0.2, 0.2)
        d = Vector((math.sqrt(1 - z * z) * cos(a), math.sqrt(1 - z * z) * sin(a), z))
        off = math.degrees(math.acos(max(-1, min(1, d.dot(front)))))
        if off < 74 or z < -0.88 or under(d):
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
    line = spline(line, 3)
    for s in (-1, 1):
        path = []
        for i, (x, z) in enumerate(line):
            (x0, z0), (x1, z1) = line[max(i - 1, 0)], line[min(i + 1, len(line) - 1)]
            path.append(((s * x, -0.8, z), (0, 1, 0), (z1 - z0, 0, s * (x0 - x1)), 0.0065))
        add("Head", ribbon(surface, path, width, "dark", ao=0, tone=0.05))


def whiskers(y, rows, length, color):
    for z, back, dz in rows:
        a = Vector((0.085, y, z))
        both("Head", tube([(*(a + Vector((length * t, back * t, dz * t + 0.030 * t * (1 - t)))), 0.0034 * (1 - t) + 0.0006) for t in (0, 0.35, 0.7, 1)], 3, color, ao=0, tone=-0.15))


def head(species):
    shape = skull(species)
    solid = add("Head", ball(HEAD, None, 36, 21, "fur", shape=shape, ao=0.45))
    face = bvh(ball(HEAD, None, 96, 60, "fur", shape=shape))  # patches follow the smooth shape, not the facets
    if species == "wolf":
        def snout(d):
            t = 1 - 0.34 * max(0, -d.y)
            return Vector((0.108 * d.x * t, (0.150 if d.y < 0 else 0.10) * d.y, 0.068 * d.z * t - 0.012 * max(0, -d.y)))
        at = (0, -0.300, 1.108)
        muzzle = bvh(ball(at, None, 48, 24, "white", shape=snout), solid)
        add("Head", ball(at, None, 26, 15, lambda i, j: "fur" if i >= 10 else "white", shape=snout, ao=0.7))
        add("Head", ball((0, -0.446, 1.124), (0.036, 0.026, 0.027), 16, 10, "nose", ao=0))
        smile(muzzle, [(0, 1.110), (0.004, 1.082), (0.024, 1.064), (0.050, 1.066), (0.072, 1.086)])
        # The pale mask and the cheek ruff.
        for s in (-1, 1):
            add("Head", decal(face, (s * 0.165, 0, 1.095), (-s * 0.35, 1, 0), ellipse(0.165, 0.078, s * 0.30, 1.8), (0.005, 0.007), "white", n=30, rings=4))
            add("Head", decal(face, (s * 0.108, 0, 1.338), (-s * 0.1, 1, 0.1), ellipse(0.040, 0.020, -s * 0.25), (0.003, 0.009), "white", n=18, rings=1))
    else:
        r, y, z = {"cat": ((0.116, 0.050, 0.060), -0.292, 1.104), "rabbit": ((0.088, 0.050, 0.052), -0.282, 1.108), "lynx": ((0.128, 0.062, 0.066), -0.290, 1.100)}[species]

        def snout(d):
            return Vector((r[0] * d.x, r[1] * d.y * (1 - 0.16 * math.exp(-(d.x / 0.16) ** 2)), r[2] * d.z * (1 - 0.14 * math.exp(-(d.x / 0.2) ** 2))))
        muzzle = bvh(ball((0, y, z), None, 48, 24, "white", shape=snout))
        add("Head", ball((0, y, z), None, 26, 13, "white", shape=snout, ao=0.7))
        k = {"cat": 1, "rabbit": 0.78, "lynx": 1.25}[species]
        add("Head", decal(muzzle, (0, y - 0.028, z + r[2] * 0.76), (0, 1, -0.35), lambda a: (k * 0.036 * cos(a) * (1 + 0.32 * sin(a)), k * 0.024 * sin(a)), (0.003, 0.016), "nose", n=18, power=2, sink=0.02))
        if species != "rabbit":
            smile(muzzle, [(0, 1.135), (0.003, 1.104), (0.022, 1.086), (0.048, 1.085), (0.070, 1.101)])
            whiskers(-0.300, ((1.112, 0.03, 0.008), (1.095, 0.02, -0.026), (1.078, 0.04, -0.060)), 0.235, "mark")
        else:
            smile(muzzle, [(0, 1.135), (0.002, 1.104), (0.016, 1.090), (0.036, 1.090), (0.052, 1.104)], 0.0075)
            whiskers(-0.285, ((1.112, 0.03, 0.012), (1.092, 0.04, -0.030)), 0.17, "mark")
            both("Head", ball((0.0105, -0.314, 1.074), (0.0115, 0.008, 0.021), 10, 7, "shine", ao=0))
            for s in (-1, 1):
                add("Head", decal(face, (s * 0.215, 0, 1.110), (-s * 0.55, 1, 0), ellipse(0.040, 0.025), (0.002, 0.004), "pink", n=22, rings=1, tone=0.40))
    return face


def eyes(face, species, lashes):
    x, z, k = {"cat": (0.128, 1.222, 1.0), "rabbit": (0.128, 1.225, 0.97), "wolf": (0.126, 1.232, 0.90), "lynx": (0.130, 1.226, 0.95)}[species]
    for s in (-1, 1):
        look = Vector((-s * 0.20, 1, 0))
        e = Vector((s * x, 0, z))
        put = lambda pivot, at, shape, lift, color, n, **kw: add(pivot, decal(face, e + Vector(at), look, shape, lift, color, n=n, rings=1, **kw))
        put("Eyes", (0, 0, 0), ellipse(0.062 * k, 0.080 * k, 0, 2.2), (0.0065, 0.010), "dark", 28)
        put("Eyes", (0, 0, -0.009), ellipse(0.052 * k, 0.064 * k, 0, 2.2), (0.0105, 0.0135), "iris", 28, grad=-0.8, sink=0.0)
        put("Eyes", (-s * 0.004, 0, -0.001), ellipse(0.037 * k, 0.053 * k), (0.0140, 0.0160), "dark", 26, tone=-0.35, sink=0.0)
        put("Eyes", (0.016, 0, 0.028), ellipse(0.017, 0.020), (0.0165, 0.0185), "shine", 16, sink=0.0)
        put("Eyes", (-0.017, 0, -0.030), ellipse(0.009, 0.010), (0.0165, 0.0175), "shine", 12, sink=0.0)
        for name, up in (("HappyEyes", 1), ("SadEyes", -1)):
            path = []
            for t in range(13):  # an arch, or the same upside down
                a = rad(-15 + 210 * t / 12)
                p = e + Vector((0.050 * k * cos(a), 0, up * (0.046 * k * sin(a) - 0.018)))
                path.append((p - look * 0.6, look, (cos(a), 0, up * sin(a)), 0.009))
            add(name, ribbon(face, path, 0.017, "dark", ao=0))
        if lashes:
            for name, dz in (("Eyes", 0.0), ("HappyEyes", -0.040), ("SadEyes", -0.075)):
                for a, l in ((22, 0.040), (48, 0.036)):
                    d = Vector((s * cos(rad(a)), 0, sin(rad(a))))
                    p = face.ray_cast(e + Vector((d.x * 0.056 * k, 0, d.z * 0.074 * k + dz)) - look * 0.6, look)[0] - look * 0.006
                    q = p + d * l + Vector((0, 0.012, 0.006))
                    add(name, tube([(*p, 0.0085), (*((p + q) / 2 + Vector((0, 0, -0.004))), 0.006), (*q, 0.0012)], 4, "dark", ao=0))


def ear(rows, place, shear, inner, outer, upto, n_back=8, tip=None):
    """A scooped ear with a thick rim: rows of (t, half width, half depth) along place(t)."""
    back = [pi * k / n_back for k in range(n_back + 1)]
    front = [(-0.72, -0.72), (-0.44, 0.0), (0.0, 0.30), (0.44, 0.0), (0.72, -0.72)]
    rings, upto = [], upto * 2
    for t, w, th in spline(rows, 2):
        o = place(t)
        ahead = (place(min(t + 0.02, 1)) - place(max(t - 0.02, 0))).normalized()
        side = Vector((1, shear[0], shear[1]))
        side = (side - ahead * side.dot(ahead)).normalized()
        depth = ahead.cross(side)
        ring = [(w * cos(a), th * sin(a)) for a in back] + [(w * x, th * y) for x, y in front]
        rings.append([o + side * x + depth * y for x, y in ring])
    return loft(rings, lambda i, j: inner if n_back + 1 <= j <= n_back + 4 and i < upto else tip if tip and i >= 2 * len(rows) - 6 else outer)


def ear_tufts(x, y, z, size, color):
    """Soft hair in the opening of the ear."""
    for dx, l, lean in ((0.030, 0.72, 0.022), (0.0, 1.0, 0.004), (-0.030, 0.80, -0.010)):
        both("EarL", strand([(x + dx, y, z, 0.030 * size, 0.012), (x + dx * 1.1 + lean * 0.5, y - 0.020, z + 0.07 * l * size, 0.030 * size, 0.013), (x + dx * 1.2 + lean, y - 0.012, z + 0.155 * l * size, 0.001, 0.001)],
                            (x, y + 0.3, z), color, n=6, tones=(-0.05, 0.18)))


def cat_ears(hat):
    rows = [(0, 0.062, 0.040), (0.2, 0.098, 0.050), (0.42, 0.097, 0.047), (0.66, 0.074, 0.039), (0.86, 0.043, 0.027), (0.97, 0.020, 0.015), (1.0, 0.007, 0.006)]
    both("EarL", ear(rows, lambda t: Vector((0.185 + 0.105 * t, 0.045 - 0.02 * t, 1.295 + 0.335 * t)), (-0.18, -0.25), "pink", "mark", 4))
    if not hat:  # it would cut through them
        ear_tufts(0.212, 0.020, 1.330, 1.0, "fur")


def rabbit_ears(straight_up):
    rows = [(0, 0.034, 0.028), (0.12, 0.050, 0.032), (0.32, 0.066, 0.032), (0.55, 0.070, 0.031), (0.75, 0.060, 0.027), (0.90, 0.036, 0.020), (0.98, 0.014, 0.010), (1.0, 0.005, 0.004)]
    straight = lambda t: Vector((0.080 + 0.115 * t ** 1.4, 0.03 + 0.085 * t * t, 1.36 + 0.400 * t))

    def fold(t):
        if t <= 0.5:
            return straight(t)
        a = min(t - 0.5, 0.25) / 0.25 * rad(155)  # bends over forwards, the tip hangs down
        p = straight(0.5) + Vector((0.10 * (t - 0.5), -0.048 * (1 - cos(a)), 0.048 * sin(a)))
        return p + Vector((0.02, -0.12, -0.44)) * max(0, t - 0.75)
    one = ear(rows, straight, (-0.25, -0.2), "pink", "fur", 5)
    add("EarR", mirrored(one))
    if not straight_up:
        rows = [(0, 0.034, 0.028), (0.16, 0.054, 0.032), (0.36, 0.068, 0.030), (0.50, 0.070, 0.022), (0.58, 0.070, 0.018), (0.66, 0.070, 0.018), (0.75, 0.066, 0.020), (0.88, 0.046, 0.018), (1.0, 0.008, 0.006)]
        one = ear(rows, fold, (-0.1, -0.1), "pink", "fur", 3)
    add("EarL", one)


def wolf_ears(_):
    rows = [(0, 0.070, 0.045), (0.18, 0.092, 0.052), (0.40, 0.086, 0.048), (0.65, 0.062, 0.038), (0.86, 0.032, 0.024), (0.97, 0.013, 0.011), (1.0, 0.005, 0.005)]
    both("EarL", ear(rows, lambda t: Vector((0.160 + 0.050 * t, 0.04 - 0.005 * t, 1.30 + 0.335 * t)), (-0.15, -0.16), "white", "mark", 4))
    ear_tufts(0.180, 0.010, 1.335, 1.05, "fur")


def lynx_ears(_):
    """Broad ears, dark at the tip, each with the long black brush that tells a lynx from a cat."""
    rows = [(0, 0.070, 0.042), (0.2, 0.098, 0.050), (0.42, 0.092, 0.047), (0.66, 0.066, 0.038), (0.86, 0.036, 0.026), (0.97, 0.018, 0.015), (1.0, 0.008, 0.007)]
    both("EarL", ear(rows, lambda t: Vector((0.178 + 0.080 * t, 0.045 - 0.015 * t, 1.300 + 0.275 * t)), (-0.18, -0.22), "white", "fur", 4, tip="mark"))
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
    return loft(rings, color, **kw), rim


def cuff(ring, r, color, flat=1.0, n=6, **kw):
    """A roll of cloth along a closed line of points."""
    c = sum(ring, Vector()) / len(ring)
    out = []
    for i, p in enumerate(ring):
        along = (ring[(i + 1) % len(ring)] - ring[i - 1]).normalized()
        away = p - c
        away = (away - along * away.dot(along)).normalized()
        up = along.cross(away)
        out.append([p + away * r * flat * cos(2 * pi * k / n) + up * r * sin(2 * pi * k / n) for k in range(n)])
    return loft(out, color, closed=True, **kw)


def bow(frame, size, color, tails=0.0, **kw):
    """A tied bow in a frame's XY plane (Y up)."""
    parts = [ball((0, 0, 0.012), (0.024 * size, 0.026 * size, 0.018 * size), 12, 8, color, **kw)]
    soft = lambda *rows: spline(rows, 3)
    for s in (-1, 1):
        parts.append(tube(soft((0, 0, 0.004, 0.012 * size), (s * 0.045 * size, 0.008 * size, 0.010, 0.032 * size), (s * 0.085 * size, 0.018 * size, 0.012, 0.042 * size), (s * 0.108 * size, 0.022 * size, 0.008, 0.022 * size)), 10, color, flat=0.45, **kw))
        if tails:
            parts.append(tube(soft((s * 0.008, 0, 0.002, 0.012 * size), (s * 0.035 * size, -0.5 * tails, 0.006, 0.024 * size), (s * 0.055 * size, -tails, 0.004, 0.022 * size)), 10, color, flat=0.35, **kw))
    return [moved(p, frame) for p in parts]


def daisy(at, normal, r, turn=0.0):
    f = facing(at, normal, turn)
    petal = lambda a: r * (0.52 + 0.48 * abs(sin(4 * a)) ** 0.6)  # eight of them
    return [flat_shape(lambda a: (petal(a) * cos(a), petal(a) * sin(a)), 0.010, f, "shine", n=24, ao=0, tone=-0.05),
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


def top(color, n=32, per=2):
    add("Body", loft(torso_rings(n, per), color))


def trousers(color, band):
    rows = [(0.375, 0.160, 0.140, 0.0), (0.42, 0.224, 0.196, -0.003), (0.49, 0.254, 0.228, -0.010), (0.56, 0.262, 0.236, -0.015),
            (0.615, 0.257, 0.232, -0.014), (0.640, 0.254, 0.229, -0.014), (0.644, 0.238, 0.214, -0.014)]
    add("Body", loft([oval((0, cy, z), rx, ry, 36, 2.2) for z, rx, ry, cy in rows], lambda i, j: band if i == 4 else color))


def straps(x0, x1, width, color, lifts=(0.024, 0.022, 0.012), start=-9, stop=189, tone=-0.06):
    """Over both shoulders, x0 apart at the front and x1 at the back."""
    for s in (-1, 1):
        path = []
        for k in range(10):
            a = rad(start + (stop - start) * k / 9)
            x = s * (x0 + (x1 - x0) * (k / 9) ** 2)
            path.append(((x, -0.6 * cos(a), 0.76 + 0.6 * sin(a)), (0, cos(a), -sin(a)), (1, 0, 0), lifts[min(k, 9 - k, 2)]))
        add("Body", ribbon(SMOOTH, path, width, color, ao=0.5, tone=tone))


def on_front(x, z, shape, lift, color, n=20, back=False, **kw):
    kw.setdefault("rings", 1)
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


def round_collar(color):
    neck_ring(0.024, color)
    for s in (-1, 1):
        on_front(s * 0.062, 0.868, ellipse(0.058, 0.034, s * 0.45, 2.4), (0.014, 0.026), color, n=24, rings=2, power=2, ao=0.4)


def pointed_collar(color, lift=0.0):
    neck_ring(0.026, color)
    for s in (-1, 1):
        on_front(s * 0.052, 0.868, poly((-s * 0.048, 0.022), (s * 0.052, 0.036), (s * 0.064, 0.0), (s * 0.018, -0.052)), (0.018 + lift, 0.026 + lift), color, n=12, rings=2, power=3, ao=0.3, tone=0.12)


def waist(color, z0, z1, off, n=36):
    rows = []
    for z, o in ((z0, -0.004), (z0 + 0.003, off * 0.62), (z0 + 0.012, off * 0.94), ((z0 + z1) / 2, off), (z1 - 0.012, off * 0.78), (z1 - 0.003, off * 0.40), (z1, -0.010)):
        rows.append(oval((0, -0.014, z), 0.247 + o, 0.222 + o, n, 2.2))
    add("Body", loft(rows, color))


def skirt(color, hem=0.265, flare=0.31, folds=0.018, n=42):
    """A flared shell, open below, hung on the Skirt pivot. color: f(ring, segment); ring 5 is the hem."""
    rows = [(0.640, 0.245, 0.222), (0.600, 0.268, 0.246), (0.54, 0.284, 0.264), (0.45, 0.296, 0.280), (0.36, flare * 0.985, flare * 0.955), (hem + 0.028, flare, flare * 0.98),
            (hem, flare * 1.01, flare * 0.99), (hem + 0.004, flare * 0.93, flare * 0.91), (0.46, 0.262, 0.245), (0.58, 0.20, 0.18)]
    rings = []
    for i, (z, rx, ry) in enumerate(rows):
        f = folds * max(0, min(1, (0.6 - z) / 0.3))
        rings.append([Vector((p.x * (1 + f * cos(7 * 2 * pi * j / n) / 0.3), p.y * (1 + f * cos(7 * 2 * pi * j / n) / 0.3), z)) for j, p in enumerate(oval((0, 0, z), rx, ry, n, 2.1))])
    part = add("Skirt", loft([[p + Vector((0, -0.012, 0)) for p in r] for r in rings], color, ao=0.8))
    return bvh(part)


ARM0, ARM1 = PIVOTS["ArmL"][1], Vector((-PIVOTS["Grip"][1].x, PIVOTS["Grip"][1].y, PIVOTS["Grip"][1].z))


def arm_tube(rows, n, color, **kw):
    both("ArmL", tube([(*ARM0.lerp(ARM1, t), r) for t, r in rows], n, color, **kw))


def rolled_sleeves(color, cuff_color):
    arm_tube(((-0.17, 0.020), (-0.158, 0.038), (-0.13, 0.055), (-0.09, 0.068), (-0.03, 0.077), (0.04, 0.081), (0.10, 0.081), (0.20, 0.079), (0.26, 0.077), (0.42, 0.073)), 20, color)
    arm_tube(((0.385, 0.080), (0.45, 0.087), (0.51, 0.082), (0.52, 0.055)), 20, cuff_color)


def puff_sleeves(color, cuff_color):
    arm_tube(spline([(-0.19, 0.020), (-0.16, 0.058), (-0.06, 0.092), (0.08, 0.104), (0.20, 0.098), (0.28, 0.070)], 3), 22, color)
    arm_tube(((0.255, 0.062), (0.262, 0.074), (0.325, 0.076), (0.332, 0.050)), 20, cuff_color)


def long_sleeves(color, cuff_color):
    arm_tube(((-0.17, 0.022), (-0.14, 0.050), (-0.07, 0.073), (0.04, 0.083), (0.22, 0.080), (0.42, 0.076), (0.62, 0.074)), 20, color, ao=0.25)  # they swing out from under the cape
    arm_tube(((0.595, 0.064), (0.605, 0.080), (0.65, 0.076), (0.695, 0.080), (0.74, 0.078), (0.745, 0.052)), 20, cuff_color)


def paws(k=1.0):
    b = ARM1
    v = lambda *p: Vector(p) * k
    arm_tube(((0.28, 0.044), (0.47, 0.048), (0.58, 0.051), (0.65, 0.052), (0.71, 0.053), (0.78, 0.054), (0.95, 0.055)), 16, lambda i, j: "stripe" if i in (2, 4) else "fur")
    axis = (b - ARM0).normalized()
    arm = bvh(tube([(*ARM0.lerp(b, t), rr) for t, rr in ((0.28, 0.044), (0.65, 0.052), (0.95, 0.055))], 24, "fur"))
    fringe("ArmL", arm, ARM0.lerp(b, 0.79), axis, 0.054, 12, 0.062, 0.021, 0.008, "fur", 0.012)
    both("ArmL", ball(b, v(0.064, 0.076, 0.074), 18, 12, "fur"))
    for y, z in ((-0.046, -0.044), (0.0, -0.058), (0.046, -0.044)):
        both("ArmL", ball(b + v(-0.010, y, z), v(0.040, 0.029, 0.034), 11, 7, "fur"))
    both("ArmL", ball(b + v(-0.045, -0.050, 0.016), v(0.027, 0.030, 0.038), 11, 7, "fur"))
    g = PIVOTS["Grip"][1]  # stands up when the arm reaches forward
    add("Thumb", tube([(g.x + 0.030, g.y - 0.045, g.z + 0.005, 0.030), (g.x + 0.030, g.y - 0.085, g.z + 0.008, 0.031), (g.x + 0.030, g.y - 0.125, g.z + 0.014, 0.030), (g.x + 0.030, g.y - 0.143, g.z + 0.016, 0.018)], 9, "fur", ao=0))


LEG = PIVOTS["LegL"][1].x + 0.006


def foot(k=1.0):
    def f(d):
        z = 0.064 * d.z if d.z > 0 else -0.040 * min(1, -d.z * 1.8)
        return Vector((0.088 * k * d.x * (1 - 0.14 * d.y), 0.128 * k * d.y, z * (1 + (k - 1) * 2 if d.z > 0 else 1)))
    return f


def bare_feet(k=1.0):
    both("LegL", loft([oval((LEG, 0, z), r, r, 18) for z, r in ((0.29, 0.058), (0.17, 0.065), (0.10, 0.070), (0.05, 0.062))], "fur"))
    both("LegL", ball((LEG + 0.002, -0.045, 0.046), None, 22, 13, "fur", shape=foot(k)))
    for dx, y in ((-0.053 * k, 0.045 - 0.177 * k), (0.0, 0.045 - 0.195 * k), (0.053 * k, 0.045 - 0.177 * k)):
        both("LegL", ball((LEG + 0.002 + dx, y, 0.040 * k), (0.034 * k, 0.040 * k, 0.034 * k), 11, 7, "white"))
        both("LegL", ball((LEG + 0.002 + dx, y, 0.012), (0.017, 0.018, 0.009), 8, 4, "pink", ao=0))
    both("LegL", ball((LEG + 0.002, -0.05, 0.010), (0.044, 0.038, 0.009), 12, 4, "pink", ao=0))


def boots(color, trim, height=0.21):
    both("LegL", loft([oval((LEG, 0.002, z), r, r, 22) for z, r in ((height + 0.012, 0.070), (height + 0.014, 0.092), (height - 0.03, 0.095), (height - 0.034, 0.084), (min(0.13, height - 0.040), 0.078), (0.05, 0.060))],
                      lambda i, j: trim if i <= 2 else color))
    both("LegL", ball((LEG + 0.002, -0.050, 0.052), None, 24, 14, color, shape=foot(1.10)))
    both("LegL", loft([oval((LEG + 0.002, -0.050, z), rx, ry, 28, 2.3) for z, rx, ry in ((0.004, 0.088, 0.132), (0.010, 0.100, 0.145), (0.030, 0.099, 0.143), (0.036, 0.080, 0.12))], "sole"))


def trouser_legs(color, cuff_color, cuff_tone=0.15):
    both("LegL", loft([oval((LEG, 0, z), r, r, 24) for z, r in ((0.50, 0.095), (0.42, 0.121), (0.32, 0.113), (0.22, 0.106), (0.16, 0.104))], color))
    both("LegL", loft([oval((LEG, 0, z), r, r, 24) for z, r in ((0.209, 0.112), (0.182, 0.123), (0.150, 0.119), (0.147, 0.08))], cuff_color, tone=cuff_tone))


def shorts(color, cuff_color, cuff_tone=0.15):
    both("LegL", loft([oval((LEG, 0, z), r, r, 24) for z, r in ((0.50, 0.095), (0.42, 0.121), (0.34, 0.120), (0.28, 0.122))], color))
    both("LegL", loft([oval((LEG, 0, z), r, r, 24) for z, r in ((0.315, 0.120), (0.308, 0.131), (0.262, 0.130), (0.258, 0.09))], cuff_color, tone=cuff_tone))


def bloomers(color):
    trousers(color, color)
    both("LegL", loft([oval((LEG, 0, z), r, r, 22) for z, r in ((0.50, 0.095), (0.42, 0.115), (0.33, 0.112), (0.27, 0.082), (0.245, 0.088), (0.243, 0.06))], color))


# ------------------------------------------------------------------ the six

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
    furry_tail(path, lambda i: "white" if i >= 11 else "stripe" if i in (5, 6, 9) else "fur", 10, 0.066, 0.022, 0.007, 0.009)


def tabby():
    """Two stripes on each cheek."""
    for el, l in ((-4, 1.0), (-19, 0.8)):
        both("Head", strand([(*on_head("cat", 66 + 24 * t * l, el + 7 * t, 0.004), w, 0.009) for t, w in ((0, 0.002), (0.35, 0.017), (0.8, 0.020), (1.5, 0.001))], HEAD, "mark", n=6, tones=(0.0, 0.0)))


def cat_male(face):
    """Straw hat, sailor shirt, dungarees with a carrot in the bib, spotted neckerchief."""
    add("Head", decal(face, (0.15, 0, 1.232), (-0.3, 1, 0), lambda a: (0.106 * cos(a) * (1 + 0.10 * cos(3 * a + 1)), 0.122 * sin(a) * (1 + 0.08 * cos(2 * a))),
                      (0.003, 0.004), "mark", n=36, rings=4))
    coat(face, lambda d: d.z > 0.72, 360, 0.090, 0.020, 0.007, 0.006)
    tabby()
    hair("cat", *([(a, 54, 0.000, 0.034, 0.012), (a + b * 0.45, 46, 0.022, 0.054, 0.022), (a + b, e, 0.012, 0.002, 0.002)]
                  for a, b, e in ((-52, -8, 22), (-30, 6, 27), (-10, 12, 21), (10, 14, 29), (30, 12, 24), (50, 12, 20))), on="Fringe")
    hair("cat", *([(a, 44, -0.006, 0.040, 0.012), (a + b * 0.5, 22, 0.022, 0.060, 0.022), (a + b, e, 0.018, 0.002, 0.002)]
                  for a, b, e in ((102, -4, 4), (124, -4, -8), (145, -2, 0), (166, 2, -10), (187, 2, -2), (208, 4, -12), (229, 4, -2), (252, 6, 2))), on="Nape")
    top(lambda i, j: "cloth" if i % 2 == 1 else "shirt")
    rolled_sleeves(lambda i, j: "cloth" if i in (5, 7) else "shirt", "shirt")
    trousers("player", "player2")

    def bib(a):
        x, y = ellipse(0.128, 0.088, 0, 5)(a)
        return x * (1 - 0.9 * y), y
    on_front(0, 0.708, bib, (0.013, 0.0155), "player", n=36, ao=0.5)
    on_front(0, 0.675, ellipse(0.100, 0.075, 0, 4), (0.013, 0.0155), "player", n=28, ao=0.5, back=True)
    straps(0.090, 0.050, 0.044, "player")
    for s in (-1, 1):
        on_front(s * 0.088, 0.766, ellipse(0.018, 0.018), (0.025, 0.034), "brass", n=16, sink=0.0)
    add("Body", *carrot((0.01, -0.217, 0.728), 1))
    on_front(0, 0.683, ellipse(0.066, 0.040, 0, 4), (0.023, 0.032), "player2", ao=0.4, tone=0.12, sink=0.0)

    neck_ring(0.036, "player2")

    def fall(a):
        x, y = cos(a), sin(a)
        return (0.125 * x, 0.01 * y) if y > 0 else (0.125 * x * (1 + 0.80 * y), 0.090 * y)
    on_front(0, 0.882, fall, (0.018, 0.030), "player2", n=28, rings=3, power=2, ao=0.4, sink=0.0)
    for x, z in ((-0.052, 0.856), (0, 0.848), (0.052, 0.856), (-0.022, 0.822), (0.022, 0.822)):
        on_front(x, z, ellipse(0.0085, 0.0085), (0.031, 0.033), "white", n=12)
    add("Body", ball((0, 0.152, 0.908), (0.036, 0.028, 0.032), 14, 9, "player2"))
    for s in (-1, 1):
        add("Body", tube(spline([(s * 0.01, 0.16, 0.90, 0.012), (s * 0.045, 0.185, 0.865, 0.030), (s * 0.075, 0.198, 0.81, 0.022), (s * 0.08, 0.198, 0.79, 0.004)], 3), 10, "player2", flat=0.4))
    trouser_legs("player", "player2")
    leg = bvh(loft([oval((LEG, 0, z), r, r, 48) for z, r in ((0.42, 0.121), (0.32, 0.113), (0.22, 0.106))], "player"))
    add("LegL", decal(leg, (0.125, 0, 0.285), (0, 1, 0), ellipse(0.046, 0.042, 0.2, 5), (0.005, 0.009), "player2", n=20, rings=1, ao=0.3, tone=0.2))


def cat_female(face):
    """Knotted headscarf, puff-sleeved blouse, pinafore dress with an apron, a ribbon on the tail."""
    coat(face, lambda d: d.z > -0.2 or d.y > 0.1, 360, 0.090, 0.020, 0.007, 0.006)
    hair("cat", [(-8, 62, 0.004, 0.030, 0.012), (-22, 50, 0.026, 0.050, 0.022), (-44, 34, 0.026, 0.040, 0.020), (-62, 20, 0.014, 0.002, 0.002)],  # a parted fringe
         [(0, 62, 0.004, 0.030, 0.012), (12, 50, 0.028, 0.056, 0.024), (34, 36, 0.030, 0.046, 0.022), (56, 22, 0.014, 0.002, 0.002)],
         [(-6, 60, 0.004, 0.026, 0.012), (-10, 46, 0.026, 0.040, 0.020), (-22, 31, 0.012, 0.002, 0.002)],
         [(4, 60, 0.004, 0.022, 0.012), (4, 47, 0.024, 0.030, 0.018), (12, 32, 0.012, 0.002, 0.002)])
    nape = lambda a: 0.16 * max(0, sin(a))
    add("Head", head_shell("cat", -42, 92, 0.008, "hair", wave=nape, ao=0.5)[0])
    for s in (-1, 1):  # locks framing the cheeks, curling out
        hair("cat", [(s * 60, 36, 0.000, 0.022, 0.012), (s * 70, 16, 0.022, 0.046, 0.026), (s * 76, -10, 0.030, 0.052, 0.030), (s * 76, -34, 0.036, 0.042, 0.026), (s * 84, -50, 0.080, 0.002, 0.002)],
             [(s * 78, 28, 0.000, 0.022, 0.012), (s * 92, 4, 0.024, 0.056, 0.028), (s * 98, -22, 0.034, 0.050, 0.028), (s * 104, -44, 0.076, 0.002, 0.002)])
    hair("cat", *([(180 + a, -30, -0.024, 0.044, 0.012), (180 + a, -43, 0.018, 0.066, 0.026), (180 + a * 1.05, -53, 0.034, 0.048, 0.024), (180 + a * 1.15, e, 0.080, 0.002, 0.002)]
                  for a, e in ((-70, -58), (-46, -66), (-23, -61), (0, -68), (23, -61), (46, -66), (70, -58))))
    top("shirt")
    round_collar("shirt")
    on_front(0, 0.842, ellipse(0.016, 0.016), (0.026, 0.036), "player2", n=16)
    puff_sleeves("shirt", "player2")
    on_front(0, 0.700, ellipse(0.105, 0.080, 0, 4), (0.013, 0.0155), "player", n=32, ao=0.5)
    on_front(0, 0.700, ellipse(0.090, 0.075, 0, 4), (0.013, 0.0155), "player", n=28, ao=0.5, back=True)
    straps(0.082, 0.070, 0.050, "player", lifts=(0.018, 0.018, 0.012))
    for s in (-1, 1):
        on_front(s * 0.082, 0.752, ellipse(0.015, 0.015), (0.020, 0.028), "shine", n=16, sink=0.0)
    waist("player2", 0.610, 0.655, 0.026)
    bloomers("shirt")
    round_ = skirt(lambda i, j: "player2" if i == 5 else "player")
    add("Skirt", decal(round_, (0, 0, 0.480), (0, 1, 0), lambda a: ((lambda x, y: (x * (1 - 0.9 * y), y))(*ellipse(0.165, 0.145, 0, 3.6)(a))), (0.012, 0.016), "shirt", n=40, rings=4, ao=0.4))
    add("Skirt", decal(round_, (0.060, 0, 0.480), (0, 1, 0), ellipse(0.050, 0.040, 0, 4), (0.020, 0.027), "player", n=24, rings=1, ao=0.3))
    p = round_.ray_cast(Vector((0.060, -1, 0.524)), Vector((0, 1, 0)))[0]
    add("Skirt", *carrot(p + Vector((0, -0.018, 0)), 0.85, 0.2))
    add("Body", *bow(facing((0, 0.232, 0.635), (0, 1, 0)), 1.35, "player2", tails=0.15))
    add("Tail", cuff([Vector((0.165, 0.362, 0.715)) + Vector((0.066 * cos(a), 0.066 * sin(a), -0.024 * cos(a))) for a in (2 * pi * k / 18 for k in range(18))], 0.014, "player2", n=8))
    add("Tail", *bow(facing((0.150, 0.300, 0.705), (-0.15, -1, 0.1)), 0.7, "player2"))


def rabbit_tail():
    c = Vector((0, 0.255, 0.505))
    puff = add("Tail", ball(c, (0.090, 0.085, 0.090), 20, 12, "white"))
    skin = bvh(puff)
    for i in range(60):
        z = 1 - 2 * (i + 0.5) / 60
        a = i * 2.399963
        d = Vector((math.sqrt(1 - z * z) * cos(a), z, math.sqrt(1 - z * z) * sin(a)))  # whorls out from the middle
        if d.y > -0.55:
            flow = (Vector((d.x, -0.3, d.z)) - d * 0.2 + Vector((0, 0, -0.15))).normalized()
            add("Tail", lock(skin, c + d * 0.088, flow, 0.060, 0.030, 0.010, "white", 0.010))


def rabbit_male(face):
    """Flat cap, waistcoat over a shirt with a bow tie, corduroy trousers, a carrot in the pocket."""
    coat(face, cap_of(10, 46), 300, 0.105, 0.025, 0.009, 0.009)
    hair("rabbit", [(180, 50, -0.006, 0.032, 0.012), (180, 24, 0.026, 0.056, 0.022), (180, -10, 0.018, 0.002, 0.002)],
         *([(s * a, 50, -0.006, 0.032, 0.012), (s * (a + b * 0.5), 24, 0.024, 0.056, 0.022), (s * (a + b), e, 0.018, 0.002, 0.002)]
           for s in (-1, 1) for a, b, e in ((56, 4, 6), (67, 6, -8), (82, 6, 0), (102, 4, -12), (122, 4, -2), (142, 2, -14), (162, 0, -2))), on="Nape")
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


def rabbit_female(face):
    """Daisy crown, summer dress with a white collar and hem, a big sash, wellingtons."""
    coat(face, lambda d: d.z > -0.4 or d.y > 0, 300, 0.105, 0.025, 0.009, 0.009)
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


def wolf_tail():
    path = spline([(0, 0.12, 0.480, 0.036), (0.01, 0.235, 0.440, 0.056), (0.045, 0.345, 0.430, 0.086), (0.095, 0.440, 0.490, 0.103),
                   (0.140, 0.490, 0.590, 0.096), (0.165, 0.500, 0.690, 0.066), (0.170, 0.490, 0.765, 0.012)], 2)
    furry_tail(path, lambda i: "white" if i >= 8 else "mark" if i >= 6 else "fur", 9, 0.130, 0.040, 0.020, 0.040)


def wolf_coat(at, d):
    return "white" if at.z < 1.10 and d.y < 0.35 else "mark" if d.y > 0.1 and abs(at.x) < 0.10 else "fur"


def ruff():
    """The long fur on a wolf's cheeks."""
    for az, el, out, w, c in ((66, 6, 0.090, 0.040, "fur"), (76, -8, 0.125, 0.044, "fur"), (70, -20, 0.115, 0.044, "white"), (84, -26, 0.120, 0.042, "white"), (66, -36, 0.095, 0.040, "white"), (84, -44, 0.080, 0.036, "white")):
        a, b = on_head("wolf", az - 20, el + 6, -0.012), on_head("wolf", az + 6, el - 6, out)
        mid = on_head("wolf", az - 4, el + 2, 0.040)
        both("Head", strand([(*a, w * 0.7, 0.014), (*mid, w, 0.024), (*b, 0.001, 0.001)], HEAD, c, tones=(-0.10, 0.12)))


def wolf_male(face):
    """Knitted hat, checked shirt with rolled sleeves, braces, jeans, work boots, a straw to chew on."""
    coat(face, cap_of(-9, 52), 300, 0.120, 0.027, 0.012, 0.018, wolf_coat)
    ruff()
    hair("wolf", *([(a, 44, 0.004, 0.028, 0.014), (a + b * 0.4, 34, 0.034, 0.042, 0.022), (a + b, e, 0.022, 0.002, 0.002)]  # a shaggy fringe
                   for a, b, e in ((-50, -10, 14), (-30, -14, 21), (-12, 14, 22), (8, 14, 18), (30, 10, 24), (48, 14, 15))), on="Fringe")
    hair("wolf", *([(a, 40, -0.004, 0.032, 0.014), (a, 8, 0.034, 0.050, 0.024), (a + b, e, 0.050, 0.002, 0.002)]
                   for a, b, e in ((104, 4, -10), (128, 6, -22), (152, 6, -14), (176, 4, -28), (200, -4, -18), (226, -6, -24), (252, -6, -10))), on="Nape")
    add("Head", tube([(0.050, -0.395, 1.070, 0.0055), (0.120, -0.445, 1.075, 0.0055), (0.190, -0.480, 1.098, 0.005)], 4, "straw", ao=0))
    add("Head", tube([(0.185, -0.478, 1.096, 0.005), (0.215, -0.490, 1.112, 0.014), (0.250, -0.503, 1.130, 0.011), (0.272, -0.511, 1.142, 0.002)], 5, "straw2", ao=0))

    gingham = lambda i, j: ("player", "player3", "player2")[(i % 2) + (j % 4 > 1)]
    top(gingham, 40)
    rolled_sleeves(lambda i, j: gingham(max(0, i - 3), j), "player")
    pointed_collar("player")
    on_front(0, 0.76, ellipse(0.017, 0.130, 0, 6), (0.005, 0.007), "player", n=24, rings=4)
    for z in (0.825, 0.765, 0.705):
        on_front(0, z, ellipse(0.0115, 0.0115), (0.009, 0.017), "shirt", n=16)
    trousers("cloth", "leather")
    on_front(0, 0.628, ellipse(0.034, 0.024, 0, 6), (0.018, 0.026), "brass", n=24)
    straps(0.105, 0.060, 0.034, "leather", lifts=(0.012, 0.012, 0.012), start=-30, stop=210, tone=0.0)
    for s in (-1, 1):
        on_front(s * 0.106, 0.672, ellipse(0.017, 0.017), (0.014, 0.022), "brass", n=16)
    trouser_legs("cloth", "cloth2", 0.3)
    boots("leather", "leather", 0.13)


def wolf_female(face):
    """Hooded cape, knitted jumper, long skirt, a plait tied with a ribbon, leg warmers."""
    coat(face, lambda d: d.z > 0 or d.y > 0.1, 300, 0.120, 0.027, 0.012, 0.018, wolf_coat)
    ruff()
    add("Head", head_shell("wolf", -22, 70, 0.018, "hair", wave=lambda a: 0.80 * max(0, sin(a) + 0.1), ao=0.5)[0])
    hair("wolf", [(-24, 66, 0.012, 0.036, 0.014), (-2, 52, 0.040, 0.062, 0.026), (26, 38, 0.036, 0.052, 0.024), (52, 24, 0.018, 0.002, 0.002)],  # swept to the side of the plait
         [(-26, 64, 0.012, 0.034, 0.014), (-10, 46, 0.036, 0.050, 0.024), (10, 32, 0.028, 0.036, 0.020), (26, 24, 0.014, 0.002, 0.002)],
         [(-30, 64, 0.012, 0.034, 0.014), (-32, 48, 0.036, 0.050, 0.024), (-44, 34, 0.030, 0.040, 0.020), (-58, 18, 0.018, 0.002, 0.002)],
         [(-26, 62, 0.012, 0.028, 0.014), (-22, 46, 0.032, 0.038, 0.020), (-24, 32, 0.024, 0.026, 0.016), (-18, 24, 0.012, 0.002, 0.002)])
    hair("wolf", *([(a, 58, 0.012, 0.040, 0.016), (a + b * 0.4, 28, 0.030, 0.070, 0.028), (a + b * 0.8, -6, 0.036, 0.074, 0.030), (a + b, e - 6, 0.030, 0.004, 0.004)]  # combed over to it
                   for a, b, e in ((-68, -14, -20), (-92, -20, -34), (-114, -32, -44), (-138, -46, -50), (-162, -56, -50), (174, -58, -46), (150, -48, -40), (126, -32, -30), (100, -16, -22))))
    # The plait: three strands crossing over one another.
    line = spline([(0.292, 0.060, 1.13), (0.330, 0.000, 1.06), (0.322, -0.070, 0.985), (0.284, -0.140, 0.915), (0.240, -0.205, 0.835)], 6)
    for k in range(3):
        rows = []
        for i, q in enumerate(line):
            t, p = i / (len(line) - 1), Vector(q)
            ahead = (Vector(line[min(i + 1, len(line) - 1)]) - Vector(line[max(i - 1, 0)])).normalized()
            out = Vector((0.6, -0.8, 0))
            out = (out - ahead * out.dot(ahead)).normalized()
            f, thin = 2 * pi * (t * 2.3 + k / 3), 1 - 0.35 * t
            rows.append((*(p + (ahead.cross(out) * 0.030 * sin(f) + out * 0.018 * sin(2 * f)) * thin), 0.029 * thin))
        add("Head", tube(rows, 10, "hair", flat=0.85, ao=0.8, grad=0, tone=0.04))
    end = Vector(line[-1])
    for x, y in ((-0.022, 0.0), (0.004, -0.016), (0.026, 0.006)):
        add("Head", strand([(*end, 0.014, 0.012), (*(end + Vector((x * 0.8 - 0.008, y - 0.010, -0.045))), 0.024, 0.018), (*(end + Vector((x - 0.016, y - 0.014, -0.100))), 0.001, 0.001)], end + Vector((0, 0.3, 0)), "hair"))
    add("Head", *bow(facing((0.238, -0.232, 0.832), (0.35, -1, 0)), 0.72, "player2"))

    top(lambda i, j: "shirt")
    long_sleeves("shirt", "shirt")
    trousers("cloth2", "cloth2")
    round_ = skirt(lambda i, j: "player2" if i in (4,) else "cloth", hem=0.235, flare=0.30, folds=0.016)
    waist("leather", 0.612, 0.652, 0.026)
    on_front(0, 0.632, ellipse(0.030, 0.024, 0, 6), (0.026, 0.034), "brass", n=24)
    # The cape: closed under the chin, longer behind, short enough to clear the tail.
    n, rings = 48, []
    for k, (t, rx, ry) in enumerate(((0.0, 0.140, 0.130), (0.08, 0.235, 0.180), (0.25, 0.315, 0.232), (0.55, 0.350, 0.272), (1.0, 0.380, 0.310), (1.03, 0.378, 0.308), (1.0, 0.366, 0.296), (0.5, 0.335, 0.25), (0.12, 0.20, 0.15))):
        ring = []
        for j in range(n):
            a = 2 * pi * j / n
            low = 0.645 + 0.045 * max(0, -sin(a)) ** 2 - 0.035 * max(0, sin(a))
            f = 1 + 0.022 * t * cos(8 * a)
            ring.append(Vector((rx * f * cos(a), ry * f * sin(a), 0.925 + (low - 0.925) * t)))
        rings.append(ring)
    add("Body", loft(rings, lambda i, j: "player2" if i in (4, 5) else "player", ao=0.8))
    over = bvh(loft(rings[:5], "player"))
    add("Body", decal(over, (0, 0, 0.785), (0, 1, 0), ellipse(0.010, 0.082, 0, 6), (0.003, 0.005), "player2", n=20, rings=4, ao=0, tone=-0.2))
    for s in (-1, 1):  # two leaf-shaped clasps
        add("Body", decal(over, (s * 0.030, 0, 0.852), (0, 1, 0), leaf(-s * 0.036, 0.020), (0.004, 0.014), "brass", n=20, rings=1))
    add("Body", decal(over, (0, 0, 0.852), (0, 1, 0), ellipse(0.013, 0.013), (0.010, 0.020), "brass", n=16, rings=1))
    neck_ring(0.034, "player2")
    hood = []  # lies on the back, open towards the head
    for z, w, y, d in spline(((0.950, 0.150, 0.110, 0.040), (0.925, 0.175, 0.150, 0.075), (0.860, 0.165, 0.200, 0.085), (0.790, 0.115, 0.232, 0.062), (0.735, 0.050, 0.245, 0.030), (0.715, 0.010, 0.248, 0.008)), 2):
        hood.append([Vector((w * cos(b), y + d * sin(b) - 0.25 * abs(cos(b)) * w, z)) for b in (2 * pi * j / 26 for j in range(26))])
    add("Body", loft(hood, "player", ao=0.7))
    both("LegL", loft([oval((LEG, 0, z), r, r, 22) for z, r in ((0.44, 0.062), (0.262, 0.062), (0.256, 0.080), (0.225, 0.075), (0.195, 0.082), (0.165, 0.076), (0.135, 0.083), (0.110, 0.079), (0.104, 0.06))], "shirt"))


def lynx_tail():
    """A bobbed tail, as if dipped in ink."""
    path = spline([(0, 0.13, 0.480, 0.044), (0.005, 0.215, 0.490, 0.060), (0.012, 0.285, 0.530, 0.070), (0.020, 0.325, 0.590, 0.066), (0.024, 0.340, 0.635, 0.014)], 2)
    furry_tail(path, lambda i: "mark" if i >= 5 else "fur", 9, 0.075, 0.030, 0.012, 0.014)


def freckled(pivot, surface, places, color="mark"):
    """Spots: (where to look from, which way, half width, half height, turn)."""
    for at, towards, w, h, turn in places:
        part = decal(surface, at, towards, ellipse(w, h, turn, 1.8), (0.002, 0.0035), color, n=8, rings=1, power=2)
        (both if pivot[-1] == "L" else add)(pivot, part)


def lynx_spots():
    """On the arms; the head's are part of the face."""
    arm = bvh(tube([(*ARM0.lerp(ARM1, t), r) for t, r in ((0.28, 0.044), (0.47, 0.048), (0.65, 0.052), (0.95, 0.055))], 32, "fur"))
    along = (ARM1 - ARM0).normalized()
    side = along.orthogonal().normalized()
    freckled("ArmL", arm, [(ARM0.lerp(ARM1, t), -(side * cos(a) + along.cross(side) * sin(a)), 0.013, 0.017, 0.0)
                           for t, turns in ((0.56, (0.2, 1.5, 2.8, 4.1, 5.4)), (0.68, (0.9, 2.2, 3.5, 4.8, 6.0))) for a in turns])


def lynx_leg_spots():
    leg = bvh(loft([oval((LEG, 0, z), r, r, 32) for z, r in ((0.29, 0.058), (0.17, 0.065), (0.10, 0.070))], "fur"))
    freckled("LegL", leg, [((LEG, 0, z), (cos(a), sin(a), 0), 0.014, 0.018, 0.0) for z, turns in ((0.225, (0.3, 1.5, 2.8, 4.1, 5.3)), (0.155, (0.9, 2.2, 3.4, 4.7, 6.0))) for a in turns])


def lynx_face(face):
    """Pale eye surrounds, stripes over the brow, spots on the temples, and the cheek ruff that hangs like a forked beard."""
    for s in (-1, 1):
        add("Head", decal(face, (s * 0.132, 0, 1.218), (-s * 0.2, 1, 0), ellipse(0.086, 0.108, 0, 2.2), (0.002, 0.004), "white", n=26, rings=3))
        add("Head", decal(face, (s * 0.185, 0, 1.075), (-s * 0.45, 1, 0), ellipse(0.120, 0.070, s * 0.45, 1.8), (0.003, 0.006), "white", n=26, rings=4))
        for x, z, w, h, turn in ((0.022, 1.322, 0.008, 0.030, 0.12), (0.060, 1.345, 0.009, 0.026, -0.15)):
            add("Head", decal(face, (s * x, 0, z), (0, 1, -0.25), ellipse(w, h, s * turn, 1.6), (0.002, 0.004), "mark", n=10, rings=1))
    freckled("Head", face, [(on_head("lynx", s * az, el, -0.05), (HEAD - on_head("lynx", s * az, el)), w, w * 1.25, 0.0)
                            for s in (-1, 1) for az, el, w in ((52, 20, 0.014), (62, 32, 0.013), (66, 12, 0.015), (74, 24, 0.014), (80, 4, 0.013))])
    # From under the eye back to the ruff.
    both("Head", strand([(*on_head("lynx", az, el, 0.003), w, 0.008) for az, el, w in ((46, -4, 0.002), (56, -7, 0.012), (68, -13, 0.014), (80, -20, 0.002))], HEAD, "mark", n=6, tones=(0, 0)))
    for az, el, dz, out, w, c in ((76, 2, -0.060, 0.090, 0.046, "fur"), (84, -12, -0.100, 0.085, 0.052, "fur"), (70, -14, -0.120, 0.080, 0.054, "white"), (62, -26, -0.150, 0.058, 0.056, "white"),
                                  (80, -26, -0.130, 0.072, 0.052, "white"), (74, -20, -0.190, 0.094, 0.022, "mark"), (54, -36, -0.090, 0.034, 0.046, "white")):
        a, mid = on_head("lynx", az - 12, el + 12, -0.020), on_head("lynx", az - 1, el - 5, 0.026)
        tip = on_head("lynx", az + 2, el - 12, out) + Vector((0, 0, dz * 0.5))
        both("Head", strand([(*a, w * 0.5, 0.010), (*mid, w, 0.028), (*tip, 0.001, 0.001)], HEAD, c, n=6, per=3, tones=(-0.06, 0.12)))


def lynx_coat(at, d):
    return "mark" if d.y > 0.0 and math.sin(at.x * 52) * math.sin(at.z * 47 + 1.0) > 0.62 else "white" if at.z < 1.02 else "fur"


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


def lynx_male(face):
    """Padded waistcoat over a tee, a long scarf, shorts with turn-ups, bare spotted legs; a mane swept back."""
    lynx_face(face)
    coat(face, lambda d: d.z > 0.72 or d.y > 0.35 and d.z > -0.62, 300, 0.105, 0.025, 0.010, 0.012, lynx_coat)
    hair("lynx", *([(a, 58, 0.004, 0.036, 0.014), (a + b * 0.4, 48, 0.040, 0.056, 0.028), (a + b, e, 0.030, 0.002, 0.002)]  # brushed to one side
                   for a, b, e in ((-52, 14, 30), (-32, 22, 25), (-10, 26, 29), (14, 26, 23), (38, 18, 29))), on="Fringe")
    add("Nape", head_shell("lynx", -76, 62, 0.012, "hair", ao=0.5)[0])
    hair("lynx", *([(a, 46, -0.004, 0.038, 0.014), (a + b * 0.4, 18, 0.032, 0.062, 0.026), (a + b * 0.8, -14, 0.036, 0.050, 0.024), (a + b, e, 0.062, 0.002, 0.002)]
                   for a, b, e in ((112, 4, -30), (132, 5, -42), (152, 4, -36), (172, 3, -48), (192, -3, -40), (212, -4, -46), (232, -5, -34), (250, -4, -30))), on="Nape")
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


def lynx_female(face):
    """Pointed poncho with a woven border, culottes, striped stockings, boots; two pigtails with ribbons."""
    lynx_face(face)
    coat(face, lambda d: d.z > -0.1 or d.y > 0.25, 300, 0.105, 0.025, 0.010, 0.012, lynx_coat)
    add("Head", head_shell("lynx", -36, 88, 0.012, "hair", wave=lambda a: 0.16 * max(0, sin(a)), ao=0.5)[0])
    hair("lynx", [(-6, 64, 0.010, 0.034, 0.014), (-22, 50, 0.036, 0.052, 0.024), (-44, 38, 0.032, 0.040, 0.020), (-60, 26, 0.014, 0.002, 0.002)],
         [(-2, 64, 0.010, 0.030, 0.014), (-6, 48, 0.036, 0.046, 0.024), (-22, 34, 0.018, 0.002, 0.002)],
         [(2, 64, 0.010, 0.030, 0.014), (10, 48, 0.038, 0.046, 0.024), (6, 32, 0.018, 0.002, 0.002)],
         [(6, 64, 0.010, 0.034, 0.014), (26, 50, 0.036, 0.054, 0.024), (44, 38, 0.032, 0.040, 0.020), (58, 26, 0.014, 0.002, 0.002)])
    for s in (-1, 1):  # combed back to the ribbons, then hanging free
        hair("lynx", *([(s * a, e, -0.006, 0.010, 0.006), (s * (a * 0.8 + 118 * 0.2), e * 0.8 - 5, 0.020, 0.046, 0.018), (s * (a + 118) / 2, e / 2 - 8, 0.030, 0.062, 0.022), (s * 118, -24, 0.030, 0.030, 0.026)] for a, e in ((66, 42), (92, 46), (126, 48), (160, 40), (168, 12))))
        knot = on_head("lynx", s * 116, -25, 0.050)
        add("Head", ball(knot, (0.040, 0.040, 0.032), 12, 8, "player2"))
        add("Head", *bow(facing(knot + Vector((s * 0.020, -0.030, 0.012)), (s * 0.8, -1, 0.2)), 0.80, "player2"))
        for dx, dy, l in ((0.030, 0.000, 1.0), (0.060, 0.022, 0.92), (0.012, 0.034, 0.86)):
            p = knot + Vector((s * 0.012, 0, -0.012))
            add("Head", strand([(*p, 0.022, 0.018), (*(p + Vector((s * (0.030 + dx), dy, -0.055 * l))), 0.046, 0.034), (*(p + Vector((s * (0.022 + dx), dy - 0.010, -0.145 * l))), 0.040, 0.030), (*(p + Vector((s * (dx - 0.012), dy - 0.020, -0.225 * l))), 0.001, 0.001)],
                               p + Vector((-s * 0.3, 0, 0)), "hair", n=6, per=3))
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
    up = {"cat": 0.0, "rabbit": 0.018, "wolf": 0.006, "lynx": 0.002}[species] + room * 0.75
    frame = Matrix.Translation((0, 0.02, 1.415 + up)) @ Matrix.Rotation(rad(-8), 4, "X")
    wave = lambda a, r: (0.030 * cos(2 * a) + 0.008 * sin(3 * a)) * max(0, (r - 0.2) / 0.2) ** 1.5
    prof = [(0.05, 0.132), (0.110, 0.138), (0.145, 0.124), (0.163, 0.088), (0.176, 0.045), (0.190, 0.010), (0.25, 0.004), (0.32, 0.0),
            (0.385, -0.003), (0.396, -0.013), (0.384, -0.022), (0.27, -0.018), (0.10, -0.018)]
    add("Straw", turned(prof, 42, frame, lambda i, j: "straw2" if i in (2, 6, 8, 9) else "straw", wave=wave))
    add("Straw", turned([(0.199, 0.006), (0.201, 0.028), (0.190, 0.056), (0.150, 0.060)], 42, frame, "player"))


def flat_cap(species, room):
    ribs = lambda i, j: "player2" if j % 8 == 0 and i < 8 else "player"
    shell = lambda kind, extra: head_shell(kind, 10, 46, 0.036 + extra, ribs, n=40, crown=0.02, ao=0.6)
    hat, rim = shell(species, room)
    add("Cap", hat)
    top = max(hat.verts, key=lambda v: v.z)
    add("Cap", ball((0, top.y, top.z), (0.016, 0.016, 0.010), 14, 7, "player2"))
    was, now = (min(ring, key=lambda v: v.y) for ring in (shell("rabbit", 0)[1], rim))  # the visor was made for the rabbit
    wide = 0.200 * now.length / was.length + 0.4 * room
    visor = []
    for r, dz in ((0.80, 0.004), (1.0, 0.006), (1.34, -0.026), (1.36, -0.036), (1.0, -0.010), (0.80, -0.008)):
        visor.append([Vector((wide * r * cos(a), -0.125 - 0.150 * r * sin(a) + now.y - was.y, 1.348 + dz + 0.026 * cos(a) ** 2 + now.z - was.z)) for a in (rad(12 + 156 * j / 23) for j in range(24))])
    add("Cap", loft([list(r) for r in zip(*visor)], "player2", ao=0.5))


def knitted_hat(species, room):
    knit = lambda i, j: "player2" if j % 4 > 1 else "player"
    hat, rim = head_shell(species, -9, 52, 0.026 + room, knit, n=48, crown=0.055, ao=0.6)
    add("Knit", hat, cuff(rim, 0.030, "player2", n=10, flat=0.75))
    c = Vector((0, 0.035, max(v.z for v in hat.verts) + 0.024))
    pom = add("Knit", ball(c, (0.052, 0.052, 0.046), 16, 10, "shirt"))
    skin = bvh(pom)
    for i in range(34):
        z = 1 - 2 * (i + 0.5) / 44
        d = Vector((math.sqrt(1 - z * z) * cos(i * 2.399963), math.sqrt(1 - z * z) * sin(i * 2.399963), z))
        add("Knit", lock(skin, c + d * 0.05, Vector((d.x, d.y, -0.6)).normalized(), 0.038, 0.017, 0.010, "shirt", 0.016))


def headscarf(species, room, n=36, m=8):
    tip = lambda a: 0.30 * max(0, sin(a)) ** 5
    shell = lambda **kw: head_shell(species, -30, 74, 0.014 + room, "player", wave=tip, **kw)
    scarf, rim = shell(ao=0.6)
    add("Scarf", scarf, cuff(rim, 0.016, "player2", n=8))
    cloth = bvh(shell(n=48, m=16)[0])
    drop = lambda x, y: cloth.ray_cast(Vector((x, y, 2)), Vector((0, 0, -1)))[:2]
    knot = drop(0, -0.165)[0]
    add("Scarf", *bow(facing(knot + Vector((0, -0.004, 0.020)), (0, -1, 0.55)), 1.25, "player2"))
    for x, y in ((-0.10, -0.16), (0.10, -0.16), (0.0, -0.02), (-0.10, 0.10), (0.10, 0.10), (0.0, 0.17)):
        add("Scarf", moved(ball((0, 0, 0), (0.014, 0.014, 0.005), 12, 4, "shine", ao=0, tone=-0.1), facing(*drop(x, y))))


def daisy_crown(species, room):
    tilt = Matrix.Rotation(rad(6), 3, "X")
    ring = [tilt @ Vector((sin(rad(40)) * cos(a), sin(rad(40)) * sin(a), cos(rad(40)))) for a in (2 * pi * k / 36 for k in range(36))]
    band = [HEAD + skull(species)(d) + d * (0.040 + max(0, room - 0.036)) for d in ring]
    add("Daisies", cuff(band, 0.011, "leaf", n=6))
    for k, r in ((3, 0.040), (8, 0.036), (13, 0.040), (19, 0.044), (23, 0.050), (27, 0.058), (31, 0.050), (35, 0.044)):
        out = (band[k] - HEAD).normalized()
        add("Daisies", *daisy(band[k] + out * 0.010, out, r, k * 0.7))


def round_glasses(species, face):
    x, z = {"cat": (0.128, 1.222), "rabbit": (0.128, 1.225), "wolf": (0.126, 1.232), "lynx": (0.130, 1.226)}[species]
    for s in (-1, 1):
        look = Vector((-s * 0.20, 1, 0)).normalized()
        side = look.cross(Vector((0, 0, 1)))
        c = face.ray_cast(Vector((s * x, 0, z)) - look * 0.6, look)[0] - look * 0.040
        ring = [c + side * 0.094 * cos(a) + Vector((0, 0, 0.100 * sin(a))) for a in (2 * pi * k / 24 for k in range(24))]
        add("Glasses", cuff(ring, 0.0095, "player2", n=5, ao=0))
        hinge = max(ring, key=lambda v: s * v.x)
        ear = face.ray_cast(HEAD + Vector((0, 0.02, 0.03)), Vector((s, 0, 0)))[0] + Vector((s * 0.012, 0, 0))
        mid = (hinge + ear) / 2 + Vector((s * 0.022, -0.020, 0))
        add("Glasses", tube(spline([(*hinge, 0.008), (*mid, 0.008), (*ear, 0.007)], 2), 6, "player2", ao=0))
        if s < 0:
            inner = max(ring, key=lambda v: v.x)
    a, b = inner, Vector((-inner.x, inner.y, inner.z))
    add("Glasses", tube(spline([(*a, 0.008), (0, a.y - 0.012, a.z + 0.016, 0.009), (*b, 0.008)], 3), 6, "player2", ao=0))


def crown_hair(species, down, lift=0.0):
    """The top of a head whose hat came off: a whorl of locks down to where the fringe starts."""
    add("Head", head_shell(species, -12, 90 - down, 0.010, "hair", ao=0.5)[0])  # seen below the smaller hats
    for k in range(13):
        a = 360 * k / 13 + 8
        e = down - 9 - 5 * (k % 3)
        rows = [(a + 30, 89, 0.020 + lift * 0.8, 0.024, 0.012), (a + 16, 68, 0.022 + lift, 0.050, 0.022), (a + 4, (68 + e) / 2, 0.026 + lift, 0.052, 0.022), (a - 6, e, 0.024 + lift * (0.4 + 0.5 * (k % 2)), 0.002, 0.002)]
        add("Bare", strand([(*on_head(species, *q[:3]), *q[3:]) for q in rows], HEAD, "hair"))


def headgear(index, species, face):
    """Every hat fits every head: room is what the hair under it needs."""
    room = (0.004, 0.036, 0.004, 0.042, 0.006, 0.044, 0.030, 0.044)[index]
    straw_hat(species, room)
    flat_cap(species, (0, 0.046, 0, 0.054, 0, 0.048, 0, 0.050)[index])
    knitted_hat(species, (0.014, 0.036, 0.008, 0.042, 0, 0.044, 0.042, 0.046)[index])
    headscarf(species, (0.034, 0, 0.012, 0.066, 0.034, 0.070, 0.056, 0.060)[index])
    daisy_crown(species, 0.066 if index == 6 else room)
    round_glasses(species, face)
    if index % 2 == 0:
        crown_hair(species, {"cat": 52, "rabbit": 48, "wolf": 44, "lynx": 54}[species], 0.034 if species == "lynx" else 0)


SPECIES = {"cat": (cat_ears, cat_tail, (cat_male, cat_female)), "rabbit": (rabbit_ears, rabbit_tail, (rabbit_male, rabbit_female)), "wolf": (wolf_ears, wolf_tail, (wolf_male, wolf_female)), "lynx": (lynx_ears, lynx_tail, (lynx_male, lynx_female))}
BOOTED = {3, 4, 7}
PAWS = {"lynx": 1.18}  # stronger ones


def model(index):
    """Fills PARTS with one model's parts."""
    global LAYER
    species, (ears, tail, versions) = list(SPECIES.items())[index // 2]
    PARTS.clear()
    LAYER = "skin"
    face = head(species)
    paws(PAWS.get(species, 1))
    if species == "lynx":
        lynx_spots()
    tail()
    LAYER = "wear"
    eyes(face, species, index % 2 == 1)
    ears(index % 2 == 0)
    if index not in BOOTED:
        LAYER = "skin"
        bare_feet(PAWS.get(species, 1))
        if species == "lynx":
            lynx_leg_spots()
        LAYER = "wear"
    versions[index % 2](face)
    headgear(index, species, face)
    return species


# ------------------------------------------------------------------ export

def texture(coat):
    """RGB bytes, first row at the bottom (v = 0): one ramp per colour, ROW_H pixels tall so rows don't bleed."""
    data = bytearray()
    for name in ROWS:
        lo, mid, hi = coat.get(name, RAMPS[name])
        line = bytearray()
        for i in range(TEX_W):
            u = i / (TEX_W - 1)
            a, b, t = (lo, mid, u * 2) if u < 0.5 else (mid, hi, u * 2 - 1)
            line += bytes(round(255 * (x + (y - x) * t)) for x, y in zip(a, b))
        data += line * ROW_H
    return bytes(data)


def material(name, rgb):
    m = bpy.data.materials.new(name)
    m.use_nodes = m.use_backface_culling = True  # as in the game
    img = bpy.data.images.new(name, TEX_W, ROW_H * len(ROWS))
    img.pixels = [c for i in range(0, len(rgb), 3) for c in (rgb[i] / 255, rgb[i + 1] / 255, rgb[i + 2] / 255, 1)]
    img.pack()
    tex = m.node_tree.nodes.new("ShaderNodeTexImage")
    tex.image = img
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.8
    m.node_tree.links.new(tex.outputs[0], bsdf.inputs["Base Color"])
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
            if sum(tree.ray_cast(p + n * 0.0003, w)[0] is None for w in ways) > 0.10 * len(ways):
                break
        else:
            out.add(f.index)
    return out


def mesh_record(me, skip):
    """(vertices, triangles) with a vertex = position * 4096, normal * 127, u, v * 255, in Unity's axes."""
    normals, uvs = me.corner_normals, me.uv_layers[0].data
    seen, order, idx = {}, [], []
    for t in me.polygons:
        if t.index in skip:
            continue
        a, b, c = t.loop_indices
        if len({tuple(round(x * 4096) for x in me.vertices[me.loops[li].vertex_index].co) for li in (a, b, c)}) < 3:
            continue  # nothing left of it once rounded
        for li in (a, c, b):  # Unity's axes are mirrored, so the winding turns around
            p, n, uv = me.vertices[me.loops[li].vertex_index].co, normals[li].vector, uvs[li].uv
            key = (*(round(x * 4096) for x in unity(p)), *(round(x * 127) for x in unity(n)), round(uv[0] * 255), round(uv[1] * 255))
            if key not in seen:
                seen[key] = len(order)
                order.append(key)
            idx.append(seen[key])
    return tuple(order), tuple(idx)


def as_mod_shows(name, rec):
    """A mesh made from a record, so that the renders show what the game gets."""
    order, idx = rec
    back = lambda a: Vector((-a[0], -a[2], a[1]))
    me = bpy.data.meshes.new(name)
    me.from_pydata([back(v[:3]) / 4096 for v in order], [], [(idx[t], idx[t + 2], idx[t + 1]) for t in range(0, len(idx), 3)])
    uv = me.uv_layers.new(name="UVMap").data
    for l in me.loops:
        uv[l.index].uv = [c / 255 for c in order[l.vertex_index][6:]]
    me.normals_split_custom_set_from_vertices([back(v[3:6]).normalized() for v in order])
    me.materials.append(None)
    return me


def packed(records):
    """The meshes' numbers, sorted by kind so they compress well: each is stored as its difference from the one before,
    all low bytes, then all high bytes; an index as how far it lies behind the highest one so far."""
    columns = [[] for _ in range(9)]
    for order, idx in records:
        last = (0,) * 8
        for v in order:
            for k in range(8):
                columns[k].append(v[k] - last[k])
            last = v
        top = 0
        for i in idx:
            columns[8].append(top - i)
            top += i == top
    out = bytearray(b"".join(struct.pack("<HH", len(o), len(i)) for o, i in records))
    for k, c in enumerate(columns):
        out += bytes(x & 255 for x in c)
        if k in (0, 1, 2, 8):
            out += bytes(x >> 8 & 255 for x in c)
    return bytes(out)


def main():
    """avatars.bin, zlib-compressed, little endian: u8 texture width, u8 height, u8 models, u8 meshes; u8 colour rows, their
    names from the bottom of the texture up; the meshes (packed), each stored once; then for each model its texture
    (RGB24), f32 height, its own headgear, u8 pivots with (name, parent, f32x3 place under the parent, f32 how high above
    the neck a hand lies on it, 0 = not on top of the head), u8 pieces with (u8 pivot, u8 mesh, u8 1 = its mirror image). Texts have a u8 length."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    records, models, cache = [], bytearray(), {}
    text = lambda s: bytes((len(s),)) + s.encode()
    for index, title in enumerate(MODELS):
        species = model(index)
        rgb = texture(COATS[index])
        mat = material(title, rgb)
        group = bpy.data.collections.new(title)
        bpy.context.scene.collection.children.link(group)
        joints = {**PIVOTS, "EarL": ("Head", EARS[species]), "EarR": ("Head", Vector((-EARS[species].x, *EARS[species].yz)))}
        used = {p for p, _ in PARTS} | {"Grip", "View"}
        joints = {n: j for n, j in joints.items() if n in used}
        names, empties, pieces, tris, top_z = list(joints), {}, [], 0, 0
        for name, (parent, at) in joints.items():
            ob = empties[name] = bpy.data.objects.new(f"{name}.{index}", None)
            ob.empty_display_size = 0.05
            group.objects.link(ob)
            ob.parent = empties.get(parent)
            ob.location = at - (joints[parent][1] if parent else Vector())
        for (pivot, layer), parts in PARTS.items():
            twin = PARTS.get((pivot[:-1] + "L", layer), []) if pivot[-1] == "R" else []
            flip = len(twin) == len(parts) and all(p.twin is q for p, q in zip(parts, twin))  # the left one, mirrored
            from_ = pivot[:-1] + "L" if flip else pivot
            parts = twin if flip else parts
            other = [] if layer == "skin" else PARTS.get((from_, "skin"), [])
            if pivot in WEAR:
                other = PARTS[("Head", "skin")]
            near = [p for l in ("skin", "wear") for p in PARTS.get(("Body", l), [])] if layer == "wear" and pivot[:3] in ("Leg", "Arm") else []
            if pivot not in WEAR:
                top_z = max(top_z, max(v.z for p in parts for v in p.verts))
            key = (species, from_) if layer == "skin" else (index, from_, layer)
            if key not in cache:
                bm = painted(parts, other + near, ROWS)
                assert all(len(e.link_faces) == 2 for e in bm.edges) and bm.calc_volume(signed=True) > 0, f"{key}: not closed shells facing outwards"
                row, tone = bm.faces.layers.int["row"], bm.verts.layers.float["tone"]
                uv = bm.loops.layers.uv.new("UVMap")
                for f in bm.faces:
                    for l in f.loops:
                        l[uv].uv = ((0.5 + l.vert[tone] * (TEX_W - 1)) / TEX_W, (f[row] + 0.5) / len(ROWS))
                bmesh.ops.translate(bm, vec=-joints[from_][1], verts=bm.verts)
                bmesh.ops.triangulate(bm, faces=bm.faces)
                me = bpy.data.meshes.new("-".join(map(str, key)))
                bm.to_mesh(me)
                bm.free()
                soft = [Vector(d.vector) for d in me.attributes["soft"].data]
                own = [Vector(n.vector) for n in me.corner_normals]
                normals = list(own)
                for f in me.polygons:
                    for l in f.loop_indices:
                        under = soft[me.loops[l].vertex_index]
                        n = own[l] * 0.2 + under * 0.8 if under.length > 0 else own[l]
                        normals[l] = n.normalized() if n.dot(f.normal) > 0.02 else Vector(f.normal)  # a lock's hidden underside
                me.normals_split_custom_set(normals)
                with_it = [PARTS.get(("Head", l), []) for l in ("skin", "wear")] if pivot in WEAR else [other]
                gone = hidden(me, bvh(*(moved(p, Matrix.Translation(-joints[from_][1])) for p in sum(with_it, parts))))
                rec = mesh_record(me, gone)
                bpy.data.meshes.remove(me)
                cache[key] = as_mod_shows("-".join(map(str, key)), rec), rec
            me, rec = cache[key]
            ob = bpy.data.objects.new(f"{pivot}.{layer}.{index}", me)
            group.objects.link(ob)
            ob.parent, ob.scale.x = empties[pivot], -1 if flip else 1
            ob.material_slots[0].link, ob.material_slots[0].material = "OBJECT", mat
            if rec not in records:
                records.append(rec)
            pieces.append((names.index(pivot), records.index(rec), flip))
            if pivot not in ("HappyEyes", "SadEyes", "Thumb") and (pivot not in WEAR or pivot in ("Fringe", "Nape", OWN[index])):
                tris += len(rec[1]) // 3
        crown = {}
        for n in ["Head"] + WEAR:
            hit = bvh(*(p for l in ("skin", "wear") for p in PARTS.get((n, l), []))).ray_cast(Vector((0.06, -0.14, 3)), Vector((0, 0, -1)))[0] if n in names else None
            crown[n] = hit.z - PIVOTS["Head"][1].z if hit and n != "Glasses" else 0
        models += rgb + struct.pack("<f", top_z) + text(OWN[index]) + bytes((len(names),))
        for n in names:
            parent, at = joints[n]
            models += text(n) + text(parent) + struct.pack("<4f", *unity(at - (joints[parent][1] if parent else Vector())), crown.get(n, 0))
        models += bytes((len(pieces),)) + b"".join(bytes(p) for p in pieces)
        print(f"{title}: {tris} triangles, {len(pieces)} pieces, {top_z:.2f} m")
        if "-v" in sys.argv:
            count = {}
            for p, k, _ in pieces:
                count[names[p]] = count.get(names[p], 0) + len(records[k][1]) // 3
            print("   triangles by joint:", count)
    raw = bytes((TEX_W, ROW_H * len(ROWS), len(MODELS), len(records), len(ROWS))) + b"".join(map(text, ROWS)) + packed(records) + models
    data = zlib.compress(raw, 9)
    with open(BIN, "wb") as f:
        f.write(data)
    print(f"avatars.bin: {len(data)} bytes ({len(raw)} unpacked), {len(records)} meshes")
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, "avatars.blend"), compress=True)


if __name__ == "__main__":
    main()

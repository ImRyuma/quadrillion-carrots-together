"""Builds the farmer cat other players see (original work, made from scratch by this script).

    blender -b --factory-startup -P assets/avatar/build_cat.py

writes assets/avatar/cat.blend (one object per pivot, to look at or tweak) and src/qcmp/cat.bin (what the mod embeds).
render_cat.py draws it in the poses of Avatar.cs; harness/catcheck checks cat.bin without the game. Why it looks so: STYLE.md.

Blender space: metres, Z up, the cat looks at -Y, so its right hand is at -X. Unity = (-x, z, -y).
"""
import math
import os
import struct

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(HERE, "..", "..", "src", "qcmp", "cat.bin")

# Pivots, as in Avatar.cs (there in Unity space, relative to the parent pivot).
PIVOTS = {
    "Body": Vector((0, 0, 0)),
    "LegL": Vector((0.115, 0, 0.44)), "LegR": Vector((-0.115, 0, 0.44)),
    "ArmL": Vector((0.185, 0, 0.835)), "ArmR": Vector((-0.185, 0, 0.835)),
    "Head": Vector((0, 0, 0.93)),
    "Tail": Vector((0, 0.17, 0.47)),
}
GRIP = Vector((-0.325, -0.03, 0.44))  # centre of the right paw

# Each colour is a painted ramp (shadow, middle, light); a vertex picks a spot on it, so shading can shift hue.
RAMPS = {
    "fur": ((0.76, 0.52, 0.38), (0.97, 0.85, 0.66), (1.00, 0.95, 0.82)),
    "mark": ((0.38, 0.17, 0.10), (0.67, 0.36, 0.17), (0.84, 0.52, 0.27)),
    "white": ((0.80, 0.62, 0.52), (0.98, 0.90, 0.79), (1.00, 0.97, 0.90)),
    "pink": ((0.66, 0.27, 0.27), (0.95, 0.54, 0.50), (1.00, 0.72, 0.66)),
    "dark": ((0.07, 0.03, 0.05), (0.15, 0.08, 0.08), (0.30, 0.19, 0.17)),
    "iris": ((0.10, 0.30, 0.16), (0.36, 0.62, 0.20), (0.80, 0.86, 0.36)),
    "shine": ((1.0, 1.0, 1.0), (1.0, 1.0, 1.0), (1.0, 1.0, 1.0)),
    "straw": ((0.60, 0.34, 0.10), (0.93, 0.70, 0.27), (1.00, 0.87, 0.47)),
    "straw2": ((0.48, 0.25, 0.07), (0.80, 0.55, 0.18), (0.93, 0.72, 0.32)),
    "shirt": ((0.62, 0.56, 0.62), (0.95, 0.92, 0.87), (1.00, 1.00, 0.97)),
    "navy": ((0.10, 0.12, 0.25), (0.20, 0.27, 0.45), (0.33, 0.42, 0.62)),
    "brass": ((0.55, 0.30, 0.08), (0.95, 0.70, 0.22), (1.00, 0.92, 0.55)),
    "carrot": ((0.70, 0.20, 0.03), (0.98, 0.46, 0.08), (1.00, 0.66, 0.22)),
    "leaf": ((0.12, 0.33, 0.07), (0.36, 0.64, 0.12), (0.66, 0.85, 0.25)),
    # Multiplied by the player's colour in the game.
    "player": ((0.52, 0.46, 0.54), (0.95, 0.94, 0.95), (1.00, 1.00, 1.00)),
    "player2": ((0.36, 0.32, 0.40), (0.68, 0.66, 0.69), (0.84, 0.83, 0.84)),
}
ROWS = list(RAMPS)
TEX_W, ROW_H = 32, 4
PLAYER = {"player", "player2"}


# ------------------------------------------------------------------ shapes: every part is one closed shell

class Part:
    def __init__(self, verts, faces, colors, ao=1.0, tone=0.0, grad=0.16):
        self.verts, self.faces = verts, faces
        self.colors = [colors] * len(faces) if isinstance(colors, str) else colors
        self.ao, self.tone, self.grad = ao, tone, grad


PARTS = {k: [] for k in PIVOTS}


def add(pivot, part):
    PARTS[pivot].append(part)
    return part


def bvh(*parts):
    verts, faces = [], []
    for p in parts:
        n = len(verts)
        verts += p.verts
        faces += [tuple(i + n for i in f) for f in p.faces]
    return BVHTree.FromPolygons(verts, faces)


def spline(rows, per):
    """Catmull-Rom through rows of numbers, `per` steps between each two."""
    out = []
    for i in range(len(rows) - 1):
        p0, p1, p2, p3 = rows[max(i - 1, 0)], rows[i], rows[i + 1], rows[min(i + 2, len(rows) - 1)]
        for s in range(per):
            t = s / per
            out.append(tuple(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3)
                             for a, b, c, d in zip(p0, p1, p2, p3)))
    return out + [tuple(rows[-1])]


def loft(rings, color, closed=False, **kw):
    """Skin rings of points; the ends get a fan (or the last ring joins the first). color: name or f(ring, segment)."""
    n, verts, faces, cols = len(rings[0]), [v for r in rings for v in r], [], []
    pick = color if callable(color) else lambda i, j: color
    for i in range(len(rings) if closed else len(rings) - 1):
        a, b = i * n, (i + 1) % len(rings) * n
        for j in range(n):
            k = (j + 1) % n
            faces.append((a + j, a + k, b + k, b + j))
            cols.append(pick(i, j))
    if not closed:
        for i, base in ((0, 0), (len(rings) - 2, (len(rings) - 1) * n)):
            verts.append(sum(verts[base:base + n], Vector()) / n)
            for j in range(n):
                faces.append((base + j, base + (j + 1) % n, len(verts) - 1))
                cols.append(pick(i, j))
    return Part(verts, faces, cols, **kw)


def oval(c, rx, ry, n, e=2.0, phase=0.0):
    """A horizontal superellipse ring (e > 2 is boxier)."""
    out = []
    for j in range(n):
        a = 2 * math.pi * (j + phase) / n
        ca, sa = math.cos(a), math.sin(a)
        out.append(Vector((c[0] + rx * math.copysign(abs(ca) ** (2 / e), ca), c[1] + ry * math.copysign(abs(sa) ** (2 / e), sa), c[2])))
    return out


def tube(path, n, color, flat=1.0, **kw):
    """A round tube along (x, y, z, radius) points."""
    pts = [Vector(p[:3]) for p in path]
    rings, side = [], None
    for i, p in enumerate(pts):
        d = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        side = (Vector((1, 0, 0)) if abs(d.x) < 0.9 else Vector((0, 1, 0))) if side is None else side
        side = (side - d * side.dot(d)).normalized()
        up = d.cross(side)
        rings.append([p + path[i][3] * (side * math.cos(2 * math.pi * j / n) + up * flat * math.sin(2 * math.pi * j / n)) for j in range(n)])
    return loft(rings, color, **kw)


def ball(c, r, n, m, color, shape=None, rot=None, **kw):
    """An ellipsoid; shape(unit direction) -> point can sculpt it."""
    c, rings = Vector(c), []
    for i in range(1, m):
        t = math.pi * i / m
        ring = []
        for j in range(n):
            a = 2 * math.pi * j / n
            d = Vector((math.sin(t) * math.cos(a), math.sin(t) * math.sin(a), -math.cos(t)))
            p = shape(d) if shape else Vector((d.x * r[0], d.y * r[1], d.z * r[2]))
            ring.append(c + (rot @ p if rot else p))
        rings.append(ring)
    part = loft(rings, color, **kw)
    for k, z in ((-2, -1), (-1, 1)):  # true poles rather than flat ends
        p = shape(Vector((0, 0, z))) if shape else Vector((0, 0, z * r[2]))
        part.verts[k] = c + (rot @ p if rot else p)
    return part


def decal(surface, centre, towards, outline, lift, color, n=16, rings=2, power=4, sink=0.008, **kw):
    """A thin raised patch lying on a surface: cloth, stripes, eyes. outline(angle) -> (sideways, up) in metres.
    lift: how far it stands off the surface at its edge and at its middle."""
    d = Vector(towards).normalized()
    side = d.cross(Vector((0, 0, 1))).normalized()
    top = side.cross(d)
    c = Vector(centre) - d * 0.5
    kw.setdefault("ao", 0.0)

    def on(q, h):
        o = c + side * q[0] + top * q[1]
        hit = surface.ray_cast(o, d)
        if hit[0] is None:
            hit = surface.find_nearest(o + d * 0.5)
        return hit[0] - d * h

    pts = [outline(2 * math.pi * j / n) for j in range(n)]
    out = [[on((x * k / rings, y * k / rings), lift[1] + (lift[0] - lift[1]) * (k / rings) ** power) for x, y in pts] for k in range(1, rings + 1)]
    part = loft([[v + d * (lift[0] + sink) for v in out[-1]]] + out[::-1], color, **kw)
    part.verts[-1] = on((0, 0), lift[1])
    return part


def ellipse(w, h, turn=0.0, e=2.0):
    ct, st = math.cos(turn), math.sin(turn)

    def f(a):
        ca, sa = math.cos(a), math.sin(a)
        x, y = w * math.copysign(abs(ca) ** (2 / e), ca), h * math.copysign(abs(sa) ** (2 / e), sa)
        return x * ct - y * st, x * st + y * ct
    return f


def ribbon(surface, path, width, color, sink=0.01, **kw):
    """A flat strap over a surface. path: (point outside, direction to look for the surface, width axis, lift)."""
    rings = []
    for o, d, w, h in path:
        o, d, w = Vector(o), Vector(d).normalized(), Vector(w).normalized() * width / 2
        l, r = (surface.ray_cast(o + s * w, d)[0] for s in (-1, 1))
        rings.append([l + d * sink, l - d * h, r - d * h, r + d * sink])
    return loft(rings, color, **kw)


def turned(profile, n, frame, color, wave=None, **kw):
    """A profile of (radius, height) spun around the frame's Z."""
    rings = []
    for r, z in profile:
        rings.append([frame @ Vector((r * math.cos(a), r * math.sin(a), z + (wave(a, r) if wave else 0)))
                      for a in (2 * math.pi * j / n for j in range(n))])
    return loft(rings, color, **kw)


def mirrored(part):
    return Part([Vector((-v.x, v.y, v.z)) for v in part.verts], [f[::-1] for f in part.faces], part.colors, part.ao, part.tone, part.grad)


# ------------------------------------------------------------------ the cat

def build_head():
    c = Vector((0, -0.01, 1.2))

    def skull(d):
        n = 2.35
        k = (abs(d.x) ** n + abs(d.y) ** n + abs(d.z) ** n) ** (-1 / n)
        x, y, z = 0.325 * d.x * k, 0.285 * d.y * k, (0.27 if d.z < 0 else 0.245) * d.z * k
        x *= 1 + 0.10 * math.exp(-((d.z + 0.35) / 0.42) ** 2) - 0.08 * max(0, d.z)
        if d.y < 0:
            y *= 0.94
            y -= 0.03 * math.exp(-(d.x ** 2 / 0.16 + (d.z + 0.3) ** 2 / 0.10))
        return Vector((x, y, z))

    skull_p = add("Head", ball(c, None, 24, 13, "fur", shape=skull, ao=0.45))
    face = bvh(ball(c, None, 72, 44, "fur", shape=skull))  # patches follow the smooth shape, not the facets

    # Cinnamon markings: over the left eye, on the cheeks, down the back of the head.
    add("Head", decal(face, (0.15, 0, 1.232), (-0.3, 1, 0), lambda a: (0.106 * math.cos(a) * (1 + 0.10 * math.cos(3 * a + 1)), 0.122 * math.sin(a) * (1 + 0.08 * math.cos(2 * a))),
                      (0.003, 0.004), "mark", n=20, rings=3))
    leaf = lambda l, w, t: lambda a: (l * math.cos(a) - t * w * math.sin(a), w * math.sin(a) * (1 - 0.35 * math.cos(a)) + t * l * math.cos(a))
    for s in (-1, 1):
        for z, l, t in ((1.175, 0.075, 0.16), (1.115, 0.062, -0.10)):
            add("Head", decal(face, (s * 0.36, 0.045, z), (-s, 0.05, 0), leaf(-s * l, 0.019, -s * t), (0.003, 0.007), "mark", n=10, rings=1))
    for x, z, l in ((-0.125, 1.275, 0.085), (0, 1.25, 0.13), (0.125, 1.275, 0.085)):  # upright: flat ones read as a face from behind
        add("Head", decal(face, (x, 0.3, z), (-x * 1.5, -1, 0), lambda a, l=l: (0.024 * math.cos(a) * (1 + 0.45 * math.sin(a)), l * math.sin(a)), (0.003, 0.007), "mark", n=10, rings=2))

    # Muzzle with a crease down the middle, nose, smile.
    def snout(d):
        return Vector((0.116 * d.x, 0.050 * d.y * (1 - 0.16 * math.exp(-(d.x / 0.16) ** 2)), 0.060 * d.z * (1 - 0.14 * math.exp(-(d.x / 0.2) ** 2))))
    muzzle = bvh(ball((0, -0.292, 1.104), None, 48, 24, "white", shape=snout))
    add("Head", ball((0, -0.292, 1.104), None, 16, 8, "white", shape=snout, ao=0.7))
    add("Head", decal(muzzle, (0, -0.32, 1.150), (0, 1, -0.35), lambda a: (0.036 * math.cos(a) * (1 + 0.32 * math.sin(a)), 0.024 * math.sin(a)), (0.003, 0.016), "pink", n=10, power=2, sink=0.02))
    for s in (-1, 1):
        line = [(0, 1.135), (s * 0.003, 1.104), (s * 0.022, 1.086), (s * 0.048, 1.085), (s * 0.070, 1.101)]
        path = []
        for i, (x, z) in enumerate(line):
            (x0, z0), (x1, z1) = line[max(i - 1, 0)], line[min(i + 1, 4)]
            path.append(((x, -0.6, z), (0, 1, 0), (z1 - z0, 0, x0 - x1), 0.0065))
        add("Head", ribbon(muzzle, path, 0.0085, "dark", ao=0, tone=0.05))

    # Eyes: rim, iris, pupil, two shines; a short brow.
    for s in (-1, 1):
        look = Vector((-s * 0.20, 1, 0))
        e = Vector((s * 0.128, 0, 1.222))
        add("Head", decal(face, e, look, ellipse(0.062, 0.080, 0, 2.2), (0.0065, 0.010), "dark", n=14, rings=1))
        add("Head", decal(face, e + Vector((0, 0, -0.009)), look, ellipse(0.052, 0.064, 0, 2.2), (0.0105, 0.0135), "iris", n=14, rings=1, grad=-0.8, sink=0.0))
        add("Head", decal(face, e + Vector((-s * 0.004, 0, -0.001)), look, ellipse(0.037, 0.053), (0.0140, 0.0160), "dark", n=14, rings=1, tone=-0.35, sink=0.0))
        add("Head", decal(face, e + Vector((0.016, 0, 0.028)), look, ellipse(0.017, 0.020), (0.0165, 0.0185), "shine", n=8, rings=1, sink=0.0))
        add("Head", decal(face, e + Vector((-0.017, 0, -0.030)), look, ellipse(0.009, 0.010), (0.0165, 0.0175), "shine", n=6, rings=1, sink=0.0))
        for z, y, dz in ((1.112, 0.03, 0.008), (1.095, 0.02, -0.026), (1.078, 0.04, -0.060)):
            a = Vector((s * 0.085, -0.300, z))
            add("Head", tube([(*(a + Vector((s * 0.235 * t, y * t, dz * t + 0.030 * t * (1 - t)))), 0.0034 * (1 - t) + 0.0006) for t in (0, 0.35, 0.7, 1)], 3, "mark", ao=0, tone=-0.15))

    # Ears: scooped, with a thick rim, pink inside.
    def ear():
        back = [math.pi * k / 7 for k in range(8)]
        front = [(-0.72, -0.72), (-0.44, 0.0), (0.0, 0.30), (0.44, 0.0), (0.72, -0.72)]
        rings = []
        rows = [(0, 0.062, 0.040), (0.2, 0.098, 0.050), (0.42, 0.097, 0.047), (0.66, 0.074, 0.039), (0.86, 0.043, 0.027), (0.97, 0.020, 0.015), (1.0, 0.007, 0.006)]
        for t, w, th in rows:
            o = Vector((0.185 + 0.105 * t, 0.045 - 0.02 * t, 1.295 + 0.335 * t))
            ring = [(w * math.cos(a), th * math.sin(a)) for a in back] + [(w * x, th * y) for x, y in front]
            rings.append([o + Vector((x, y - 0.18 * x, -0.25 * x)) for x, y in ring])
        return loft(rings, lambda i, j: "pink" if 8 <= j <= 11 and i < 4 else "mark")
    e = ear()
    add("Head", e)
    add("Head", mirrored(e))

    # Straw hat, tipped back, the ears through its brim.
    frame = Matrix.Translation((0, 0.02, 1.415)) @ Matrix.Rotation(math.radians(-8), 4, "X")
    wave = lambda a, r: (0.030 * math.cos(2 * a) + 0.008 * math.sin(3 * a)) * max(0, (r - 0.2) / 0.2) ** 1.5
    prof = [(0.05, 0.132), (0.110, 0.138), (0.145, 0.124), (0.163, 0.088), (0.176, 0.045), (0.190, 0.010), (0.25, 0.004), (0.32, 0.0),
            (0.385, -0.003), (0.396, -0.013), (0.384, -0.022), (0.27, -0.018), (0.10, -0.018)]
    add("Head", turned(prof, 21, frame, lambda i, j: "straw2" if i in (2, 6, 8, 9) else "straw", wave=wave))
    band = [(0.199, 0.006), (0.201, 0.028), (0.190, 0.056), (0.150, 0.060)]
    add("Head", turned(band, 21, frame, "player"))


def build_body():
    rows = [(0.55, 0.246, 0.221, -0.015), (0.62, 0.240, 0.216, -0.014), (0.70, 0.221, 0.196, -0.006), (0.78, 0.202, 0.172, 0.0),
            (0.85, 0.176, 0.146, 0.0), (0.91, 0.130, 0.115, 0.0), (0.955, 0.085, 0.085, 0.0)]
    skin = lambda n, per: [oval((0, cy, z), rx, ry, n, 2.2) for z, rx, ry, cy in spline(rows, per)]
    add("Body", loft(skin(20, 2), lambda i, j: "navy" if i % 2 == 1 else "shirt"))
    torso = bvh(loft(skin(72, 8), "shirt"))
    legs = [(0.375, 0.160, 0.140, 0.0), (0.42, 0.224, 0.196, -0.003), (0.49, 0.254, 0.228, -0.010), (0.56, 0.262, 0.236, -0.015),
            (0.615, 0.257, 0.232, -0.014), (0.640, 0.254, 0.229, -0.014), (0.644, 0.238, 0.214, -0.014)]
    add("Body", loft([oval((0, cy, z), rx, ry, 20, 2.2) for z, rx, ry, cy in legs], lambda i, j: "player2" if i == 4 else "player"))

    def bib(a):
        x, y = ellipse(0.128, 0.088, 0, 5)(a)
        return x * (1 - 0.9 * y), y
    add("Body", decal(torso, (0, 0, 0.708), (0, 1, 0), bib, (0.013, 0.0155), "player", n=20, rings=1, ao=0.5))
    add("Body", decal(torso, (0, 0, 0.675), (0, -1, 0), ellipse(0.100, 0.075, 0, 4), (0.013, 0.0155), "player", n=16, rings=1, ao=0.5))
    for s in (-1, 1):
        path = []
        for k in range(10):
            a = math.radians(-9 + 198 * k / 9)  # from the bib, over the shoulder, to the back panel
            x = s * (0.090 - 0.040 * (k / 9) ** 2)
            path.append(((x, -0.6 * math.cos(a), 0.76 + 0.6 * math.sin(a)), (0, math.cos(a), -math.sin(a)), (1, 0, 0), (0.024, 0.022, 0.012)[min(k, 9 - k, 2)]))
        add("Body", ribbon(torso, path, 0.044, "player", ao=0.5, tone=-0.06))
        add("Body", decal(torso, (s * 0.088, 0, 0.766), (0, 1, 0), ellipse(0.018, 0.018), (0.025, 0.034), "brass", n=8, rings=1, sink=0.0))
    # A pocket with a carrot in it.
    for x, l, lean in ((-0.018, 0.052, -0.020), (0.0, 0.066, 0.0), (0.02, 0.050, 0.024)):
        add("Body", tube([(0.01 + x * 0.4, -0.219, 0.747, 0.005), (0.01 + x * 1.2, -0.222, 0.747 + l * 0.6, 0.012), (0.01 + x * 1.2 + lean, -0.226, 0.747 + l, 0.002)], 4, "leaf", ao=0.3))
    add("Body", ball((0.01, -0.217, 0.728), (0.027, 0.020, 0.030), 8, 5, "carrot", ao=0.3))
    add("Body", decal(torso, (0, 0, 0.683), (0, 1, 0), ellipse(0.066, 0.040, 0, 4), (0.023, 0.032), "player2", n=12, rings=1, ao=0.4, tone=0.12, sink=0.0))

    # Neckerchief: a rolled collar, a pointed fall at the front, a knot behind.
    ring = []
    for j in range(16):
        a = 2 * math.pi * j / 16
        ca, sa = math.cos(a), math.sin(a)
        r, z = 0.036 + 0.008 * max(0, -sa), 0.918 - 0.024 * max(0, -sa)
        o, out = Vector((0.125 * ca, 0.115 * sa, z)), Vector((ca, sa, 0))
        ring.append([o + out * r * math.cos(b) + Vector((0, 0, 1)) * r * 0.8 * math.sin(b) for b in (2 * math.pi * k / 6 for k in range(6))])
    add("Body", loft(ring, "player2", closed=True))

    def fall(a):
        x, y = math.cos(a), math.sin(a)
        return (0.125 * x, 0.01 * y) if y > 0 else (0.125 * x * (1 + 0.80 * y), 0.090 * y)
    add("Body", decal(torso, (0, 0, 0.882), (0, 1, 0), fall, (0.018, 0.030), "player2", n=14, power=2, ao=0.4, sink=0.0))
    for x, z in ((-0.052, 0.856), (0, 0.848), (0.052, 0.856), (-0.022, 0.822), (0.022, 0.822)):
        add("Body", decal(torso, (x, 0, z), (0, 1, 0), ellipse(0.0085, 0.0085), (0.031, 0.033), "white", n=6, rings=1, sink=0.008))
    add("Body", ball((0, 0.152, 0.908), (0.036, 0.028, 0.032), 7, 5, "player2"))
    for s in (-1, 1):
        add("Body", tube([(s * 0.01, 0.16, 0.90, 0.012), (s * 0.045, 0.185, 0.865, 0.030), (s * 0.075, 0.198, 0.81, 0.022), (s * 0.08, 0.198, 0.79, 0.004)], 6, "player2", flat=0.4))


def build_arm():
    a, b = PIVOTS["ArmL"], Vector((-GRIP.x, GRIP.y, GRIP.z))
    at = lambda t: a.lerp(b, t)
    sleeve = ((-0.17, 0.022), (-0.14, 0.050), (-0.07, 0.072), (0.04, 0.081), (0.10, 0.081), (0.20, 0.079), (0.26, 0.077), (0.42, 0.073))
    add("ArmL", tube([(*at(t), r) for t, r in sleeve], 12, lambda i, j: "navy" if i in (3, 5) else "shirt"))
    add("ArmL", tube([(*at(t), r) for t, r in ((0.385, 0.080), (0.45, 0.087), (0.51, 0.082), (0.52, 0.055))], 12, "shirt"))
    add("ArmL", tube([(*at(t), r) for t, r in ((0.47, 0.048), (0.58, 0.051), (0.65, 0.052), (0.71, 0.053), (0.78, 0.054), (0.95, 0.055))], 10,
                     lambda i, j: "mark" if i in (1, 3) else "fur"))
    add("ArmL", ball(b, (0.064, 0.076, 0.074), 12, 8, "fur"))
    for y, z in ((-0.046, -0.044), (0.0, -0.058), (0.046, -0.044)):
        add("ArmL", ball(b + Vector((-0.010, y, z)), (0.040, 0.028, 0.033), 7, 4, "fur"))
    add("ArmL", ball(b + Vector((-0.045, -0.050, 0.016)), (0.027, 0.030, 0.038), 7, 4, "fur"))


def build_leg():
    x = PIVOTS["LegL"].x
    rows = ((0.50, 0.095), (0.42, 0.121), (0.32, 0.113), (0.22, 0.106), (0.16, 0.104))
    add("LegL", loft([oval((x + 0.006, 0, z), r, r, 14) for z, r in rows], "player"))
    add("LegL", loft([oval((x + 0.006, 0, z), r, r, 14) for z, r in ((0.209, 0.112), (0.182, 0.123), (0.150, 0.119), (0.147, 0.08))], "player2", tone=0.15))
    add("LegL", loft([oval((x + 0.006, 0, z), r, r, 10) for z, r in ((0.17, 0.066), (0.10, 0.068), (0.05, 0.062))], "fur"))

    def foot(d):
        z = 0.064 * d.z if d.z > 0 else -0.040 * min(1, -d.z * 1.8)
        return Vector((0.088 * d.x * (1 - 0.14 * d.y), 0.128 * d.y, z))
    add("LegL", ball((x + 0.008, -0.045, 0.046), None, 12, 7, "fur", shape=foot))
    for dx, y in ((-0.053, -0.132), (0.0, -0.150), (0.053, -0.132)):
        add("LegL", ball((x + 0.008 + dx, y, 0.040), (0.035, 0.040, 0.034), 7, 4, "white"))
        add("LegL", ball((x + 0.008 + dx, y, 0.012), (0.017, 0.018, 0.009), 6, 3, "pink", ao=0))
    add("LegL", ball((x + 0.008, -0.05, 0.010), (0.044, 0.038, 0.009), 8, 3, "pink", ao=0))


def knee_patch():
    leg = bvh(loft([oval((PIVOTS["LegL"].x + 0.006, 0, z), r, r, 48) for z, r in ((0.42, 0.121), (0.32, 0.113), (0.22, 0.106))], "player"))
    add("LegL", decal(leg, (0.125, 0, 0.285), (0, 1, 0), ellipse(0.046, 0.042, 0.2, 5), (0.005, 0.009), "player2", n=12, rings=1, ao=0.3, tone=0.2))


def build_tail():
    path = spline([(0, 0.13, 0.475, 0.040), (0.01, 0.24, 0.455, 0.047), (0.045, 0.340, 0.495, 0.050), (0.105, 0.375, 0.60, 0.053),
                   (0.165, 0.360, 0.71, 0.056), (0.215, 0.365, 0.82, 0.056), (0.275, 0.390, 0.90, 0.044), (0.315, 0.400, 0.93, 0.012)], 2)
    add("Tail", tube(path, 10, lambda i, j: "white" if i >= 11 else "mark" if i in (5, 6, 9) else "fur"))


# ------------------------------------------------------------------ painting and export

def hemisphere(n=32):
    out = []
    for i in range(n):  # cosine-weighted Fibonacci spiral
        r, a = math.sqrt((i + 0.5) / n), i * 2.399963
        out.append((r * math.cos(a), r * math.sin(a), math.sqrt(max(0, 1 - r * r))))
    return out


RAYS = hemisphere()


def occlusion(tree, p, n, reach=0.22):
    t = n.orthogonal().normalized()
    b = n.cross(t)
    o = p + n * 0.004
    hit = 0
    for x, y, z in RAYS:
        d = tree.ray_cast(o, t * x + b * y + n * z, reach)[3]
        if d is not None:
            hit += 1 - 0.5 * d / reach
    return 1 - hit / len(RAYS)


def assemble(pivot):
    """All of a pivot's parts as one bmesh, with each face's colour row and each corner's spot on its ramp."""
    bm = bmesh.new()
    row, tone = bm.faces.layers.int.new("row"), bm.verts.layers.float.new("tone")
    near = {"LegL": ["Body"], "LegR": ["Body"], "ArmL": ["Body"], "ArmR": ["Body"], "Tail": ["Body"]}.get(pivot, [])
    tree = bvh(*PARTS[pivot], *(p for k in near for p in PARTS[k]))
    for p in PARTS[pivot]:
        one = bmesh.new()
        vs = [one.verts.new(v) for v in p.verts]
        fs = [one.faces.new([vs[i] for i in f]) for f in p.faces]
        bmesh.ops.recalc_face_normals(one, faces=fs)
        one.normal_update()
        lo, hi = min(v.z for v in p.verts), max(v.z for v in p.verts)
        new = []
        for v in vs:
            nv = bm.verts.new(v.co)
            u = 0.56 + p.tone + p.grad * ((v.co.z - lo) / max(hi - lo, 1e-6) - 0.5) + 0.07 * v.normal.z
            u += 0.22 * max(0, sum(e.calc_face_angle_signed(0) for e in v.link_edges) / len(v.link_edges) - 0.30)  # worn, lighter edges
            if p.ao:
                u -= 0.62 * p.ao * (1 - occlusion(tree, v.co, v.normal)) ** 1.3
            nv[tone] = min(max(u, 0.02), 0.98)
            new.append(nv)
        one.verts.index_update()
        for f, c in zip(fs, p.colors):
            nf = bm.faces.new([new[v.index] for v in f.verts])
            nf[row] = ROWS.index(c)
            nf.smooth = True
        one.free()
    bm.normal_update()
    for e in bm.edges:
        e.smooth = e.calc_face_angle(0) < math.radians(48)
    return bm


def texture():
    """RGB bytes, first row at the bottom (v = 0): one ramp per colour, ROW_H pixels tall so rows don't bleed."""
    data = bytearray()
    for name in ROWS:
        lo, mid, hi = RAMPS[name]
        line = bytearray()
        for i in range(TEX_W):
            u = i / (TEX_W - 1)
            a, b, t = (lo, mid, u * 2) if u < 0.5 else (mid, hi, u * 2 - 1)
            line += bytes(round(255 * (x + (y - x) * t)) for x, y in zip(a, b))
        data += line * ROW_H
    return bytes(data)


def material(name, player):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    img = bpy.data.images.get("cat_ramps")
    if img is None:
        h = ROW_H * len(ROWS)
        img = bpy.data.images.new("cat_ramps", TEX_W, h)
        rgb = texture()
        img.pixels = [c for i in range(TEX_W * h) for c in (rgb[i * 3] / 255, rgb[i * 3 + 1] / 255, rgb[i * 3 + 2] / 255, 1)]
        img.pack()
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.8
    out = tex.outputs[0]
    if player:
        mix = nt.nodes.new("ShaderNodeMix")
        mix.name, mix.data_type, mix.blend_type = "Tint", "RGBA", "MULTIPLY"
        mix.inputs["Factor"].default_value = 1
        nt.links.new(out, mix.inputs["A"])
        mix.inputs["B"].default_value = (1, 0.262, 0.010, 1)  # the host's orange, linear
        out = mix.outputs["Result"]
    nt.links.new(out, bsdf.inputs["Base Color"])
    return m


def make_objects():
    mats = [material("Cat", False), material("Cat player colour", True)]
    objs = {}
    for name, pivot in PIVOTS.items():
        bm = assemble(name)
        row, tone = bm.faces.layers.int["row"], bm.verts.layers.float["tone"]
        uv = bm.loops.layers.uv.new("UVMap")
        for f in bm.faces:
            f.material_index = int(ROWS[f[row]] in PLAYER)
            for l in f.loops:
                l[uv].uv = ((0.5 + l.vert[tone] * (TEX_W - 1)) / TEX_W, (f[row] + 0.5) / len(ROWS))
        bmesh.ops.translate(bm, vec=-pivot, verts=bm.verts)
        bmesh.ops.triangulate(bm, faces=bm.faces)
        me = bpy.data.meshes.new(name)
        bm.to_mesh(me)
        bm.free()
        for m in mats:
            me.materials.append(m)
        ob = objs[name] = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(ob)
        ob.location = pivot
    for name, ob in objs.items():
        if name != "Body":
            ob.parent = objs["Body"]
    return objs


def export(objs, path):
    """cat.bin, little endian: "QCAT", u8 texture width, u8 height, RGB24 rows, u8 meshes; then for each: u8 name length,
    name, u8 1 = player colour, u16 vertices, u16 indices, i16x3 positions / 16384, i8x3 normals / 127, u8x2 uvs / 255, u16 indices."""
    meshes, tris = [], {}
    for name, ob in objs.items():
        me = ob.data
        normals = me.corner_normals
        uvs = me.uv_layers[0].data
        for mat in (0, 1):
            seen, order, idx = {}, [], []
            for t in me.polygons:
                if t.material_index != mat:
                    continue
                a, b, c = t.loop_indices
                for li in (a, c, b):  # Unity's axes are mirrored, so the winding turns around
                    p, n, uv = me.vertices[me.loops[li].vertex_index].co, normals[li].vector, uvs[li].uv
                    key = (*(round(x * 16384) for x in (-p.x, p.z, -p.y)), *(round(x * 127) for x in (-n.x, n.z, -n.y)),
                           round(uv[0] * 255), round(uv[1] * 255))
                    if key not in seen:
                        seen[key] = len(order)
                        order.append(key)
                    idx.append(seen[key])
            if idx:
                meshes.append((name, mat, order, idx))
                tris[name] = tris.get(name, 0) + len(idx) // 3
    out = bytearray(b"QCAT" + bytes((TEX_W, ROW_H * len(ROWS))) + texture() + bytes((len(meshes),)))
    for name, mat, order, idx in meshes:
        out += bytes((len(name),)) + name.encode() + struct.pack("<BHH", mat, len(order), len(idx))
        for part, fmt in ((slice(0, 3), "<3h"), (slice(3, 6), "<3b"), (slice(6, 8), "<2B")):
            for v in order:
                out += struct.pack(fmt, *v[part])
        out += struct.pack(f"<{len(idx)}H", *idx)
    with open(path, "wb") as f:
        f.write(out)
    print(f"{os.path.normpath(path)}: {len(out)} bytes, {len(meshes)} meshes, {sum(len(m[2]) for m in meshes)} vertices, {sum(tris.values())} triangles {tris}")


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for f in (build_head, build_body, build_arm, build_leg, build_tail):
        f()
    for l, r in (("ArmL", "ArmR"), ("LegL", "LegR")):
        PARTS[r] = [mirrored(p) for p in PARTS[l]]
    knee_patch()
    return make_objects()


if __name__ == "__main__":
    objs = build()
    export(objs, BIN)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, "cat.blend"), compress=True)

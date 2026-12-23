"""Shapes the farm animals are made of. Every part is one closed shell with a painted colour per face."""
import math

import bmesh
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree


class Part:
    def __init__(self, verts, faces, colors, ao=1.0, tone=0.0, grad=0.16):
        self.verts, self.faces = verts, faces
        self.colors = [colors] * len(faces) if isinstance(colors, str) else colors
        self.ao, self.tone, self.grad = ao, tone, grad
        self.tones = None  # more tone, vertex by vertex
        self.twin = None   # what it is the mirror image of
        self.soft = None   # normals of the surface underneath, so fur shades as one coat


def coarse(n, k, least):
    """How many segments a round shape gets away with: the counts at the calls are for a close-up."""
    return max(least, round(n * k))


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
    n = n if callable(color) or n > 30 else coarse(n, 0.7, 4)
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
    if not callable(color) and n <= 36:
        n, m = coarse(n, 0.7, 6), coarse(m, 0.7, 4)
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
    n = coarse(n, 0.7, 8) if n % 4 or n > 12 else n  # 12 is for polygons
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


def poly(*corners):
    """An outline along straight edges; use n = a multiple of the number of corners."""
    m = len(corners)

    def f(a):
        t = a / (2 * math.pi) * m
        i, k = int(t + 1e-6) % m, (t + 1e-6) % 1
        (x0, y0), (x1, y1) = corners[i], corners[(i + 1) % m]
        return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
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
    flip = lambda vs: vs and [Vector((-v.x, v.y, v.z)) for v in vs]
    out = Part(flip(part.verts), [f[::-1] for f in part.faces], part.colors, part.ao, part.tone, part.grad)
    out.tones, out.soft, out.twin = part.tones, flip(part.soft), part
    return out


def moved(part, matrix):
    return Part([matrix @ v for v in part.verts], part.faces, part.colors, part.ao, part.tone, part.grad)


def facing(at, normal, turn=0.0):
    """A frame at a point whose Z looks along normal and whose Y is as upright as it can be."""
    z = Vector(normal).normalized()
    x = Vector((0, 0, 1)).cross(z)
    x = x.normalized() if x.length > 1e-4 else Vector((1, 0, 0))
    y = z.cross(x)
    return Matrix.Translation(at) @ Matrix((x, y, z)).transposed().to_4x4() @ Matrix.Rotation(turn, 4, "Z")


def flat_shape(outline, thick, frame, color, n=16, **kw):
    """A thin flat piece lying in a frame's XY plane, slightly domed: petals, leaves."""
    rings = [[frame @ Vector((x * k, y * k, z)) for x, y in (outline(2 * math.pi * j / n) for j in range(n))] for k, z in ((0.9, 0), (1, thick * 0.5), (0.5, thick))]
    return loft(rings, color, **kw)


# ------------------------------------------------------------------ fur and hair

def lock(surface, root, flow, length, width, lift, color, rise=0.0, tone=0.0):
    """A small pointed lock of fur lying along a surface. rise: how far its tip stands off."""
    root, flow = Vector(root), Vector(flow)
    rings, soft = [], []
    for t, w, h in ((0.0, 0.55, 0.15), (0.48, 1.0, 1.0), (1.0, 0.0, 0.0)):
        p, n = surface.find_nearest(root + flow * length * t)[:2]
        ahead = (flow - n * flow.dot(n)).normalized()
        side = ahead.cross(n)
        up = p + n * (rise * t * t)
        if t == 1.0:
            tip = up + n * 0.002
            soft += [n, n]
            break
        rings.append([up - side * w * width - n * 0.005, up + n * lift * h, up + side * w * width - n * 0.005])
        soft += [n] * 3
    part = loft(rings, color, ao=0.35, tone=tone, grad=0)
    part.verts[-1] = tip
    part.tones = [-0.12] * 3 + [-0.01, 0.04, -0.01] + [-0.12, 0.10]
    part.soft = soft
    return part


def strand(rows, centre, color, n=6, per=2, tones=(-0.20, 0.10), **kw):
    """A thick smooth lock of hair along (x, y, z, half width, half thickness); its flat side faces the centre."""
    rows, centre = spline(rows, per), Vector(centre)
    pts, rings, shade = [Vector(q[:3]) for q in rows], [], []
    for i, p in enumerate(pts):
        d = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        out = p - centre
        out = (out - d * out.dot(d)).normalized()
        side = d.cross(out)
        w, h, t = max(rows[i][3], 0.001), max(rows[i][4], 0.001), i / (len(pts) - 1)
        for j in range(n):
            a = 2 * math.pi * j / n
            shade.append(tones[0] + (tones[1] - tones[0]) * t + 0.10 * math.sin(a) + 0.10 * math.exp(-((t - 0.38) / 0.13) ** 2) * max(0, math.sin(a)))
        rings.append([p + side * w * math.cos(2 * math.pi * j / n) + out * h * math.sin(2 * math.pi * j / n) * (1 if j < n / 2 else 0.5) for j in range(n)])
    kw.setdefault("ao", 0.45)
    part = loft(rings, color, grad=0, **kw)
    part.tones = shade + [tones[0], tones[1]]
    return part


# ------------------------------------------------------------------ painting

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


def painted(parts, near, rows):
    """Parts as one bmesh, with each face's colour row and each corner's spot on its ramp. near: what else shades them."""
    bm = bmesh.new()
    row, tone, soft = bm.faces.layers.int.new("row"), bm.verts.layers.float.new("tone"), bm.verts.layers.float_vector.new("soft")
    tree = bvh(*parts, *near)
    for p in parts:
        one = bmesh.new()
        vs = [one.verts.new(v) for v in p.verts]
        fs = [one.faces.new([vs[i] for i in f]) for f in p.faces]
        bmesh.ops.recalc_face_normals(one, faces=fs)
        one.normal_update()
        lo, hi = min(v.z for v in p.verts), max(v.z for v in p.verts)
        new = []
        for k, v in enumerate(vs):
            nv = bm.verts.new(v.co)
            if p.soft:
                nv[soft] = p.soft[k]
            u = 0.56 + p.tone + (p.tones[k] if p.tones else 0) + p.grad * ((v.co.z - lo) / max(hi - lo, 1e-6) - 0.5) + 0.07 * v.normal.z
            u += 0.22 * max(0, sum(e.calc_face_angle_signed(0) for e in v.link_edges) / len(v.link_edges) - 0.30)  # worn, lighter edges
            if p.ao:
                u -= 0.62 * p.ao * (1 - occlusion(tree, v.co, v.normal)) ** 1.3
            nv[tone] = min(max(u, 0.02), 0.98)
            new.append(nv)
        one.verts.index_update()
        for f, c in zip(fs, p.colors):
            nf = bm.faces.new([new[v.index] for v in f.verts])
            nf[row] = rows.index(c)
            nf.smooth = True
        one.free()
    bm.normal_update()
    for e in bm.edges:
        e.smooth = e.calc_face_angle(0) < math.radians(48)
    return bm

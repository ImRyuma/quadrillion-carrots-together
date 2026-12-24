"""Shapes the farm animals are made of. Every part is one closed shell with a painted colour per face."""
import copyreg
import hashlib
import math
import os
import pickle
import random
import tempfile

import bmesh
import bpy
import numpy as np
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
        self.uvs = None    # by face, where its corners lie on the unrolled part, in metres: y runs along it
        self.kind = None   # what it is made of, if its colour doesn't say
        self.pooled = False  # so many alike that those with about the same tone share their place in the texture
        self.charts = None   # by face, the patch of the unrolled part it is on, for one made of clay: finished as it is


STORE = os.path.join(tempfile.gettempdir(), "qcmp-avatar-made")
CODE = [bpy.app.version_string]
for name in ("clay.py", "shapes.py"):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), name), "rb") as f:
        CODE.append(f.read())


copyreg.pickle(Vector, lambda v: (tuple, (tuple(v),)))  # for the hashes below, which is all they need


def kept(make, *what):
    """make(), or what it made the last time from the same: `what` is everything that goes into it, but for the code of shapes.py and
    clay.py."""
    path = os.path.join(STORE, hashlib.sha256(pickle.dumps((CODE, what))).hexdigest())
    try:
        with open(path, "rb") as f:
            made = pickle.load(f)
        os.utime(path)  # main() in build_avatars.py throws away what was not used for long
        return made
    except (OSError, EOFError, pickle.UnpicklingError):
        pass
    made = make()
    os.makedirs(STORE, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=STORE, delete=False) as f:
        pickle.dump(made, f)
    try:
        os.replace(f.name, path)
    except OSError:  # another Blender made the same, and is reading it
        os.remove(f.name)
    return made


FINE = 1.0


def coarse(n, k, least):
    """How many segments a round shape gets away with: the counts at the calls are for a close-up."""
    return max(least, round(n * k * FINE))


def joined(*parts):
    """The corners and the faces of them all."""
    verts, faces = [], []
    for p in parts:
        n = len(verts)
        verts += p.verts
        faces += [tuple(i + n for i in f) for f in p.faces] if n else p.faces
    return verts, faces


def bvh(*parts):
    return BVHTree.FromPolygons(*joined(*parts))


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
    n, verts, faces, cols, uvs = len(rings[0]), [v for r in rings for v in r], [], [], []
    pick = color if callable(color) else lambda i, j: color
    # Unrolled: x around the widest ring, y from ring to ring.
    x, y, wide = [0.0], [0.0], max(rings, key=lambda r: sum((r[j] - r[j - 1]).length for j in range(n)))
    for j in range(n):
        x.append(x[-1] + (wide[(j + 1) % n] - wide[j]).length)
    for i in range(len(rings) if closed else len(rings) - 1):
        y.append(y[-1] + sum((p - q).length for p, q in zip(rings[i], rings[(i + 1) % len(rings)])) / n)
        a, b = i * n, (i + 1) % len(rings) * n
        for j in range(n):
            k = (j + 1) % n
            faces.append((a + j, a + k, b + k, b + j))
            uvs.append(((x[j], y[i]), (x[j + 1], y[i]), (x[j + 1], y[i + 1]), (x[j], y[i + 1])))
            cols.append(pick(i, j))
    if not closed:
        for i, base, end, way in ((0, 0, y[0], -1), (len(rings) - 2, (len(rings) - 1) * n, y[-1], 1)):
            verts.append(sum(verts[base:base + n], Vector()) / n)
            far = end + way * sum((v - verts[-1]).length for v in verts[base:base + n]) / n
            for j in range(n):
                faces.append((base + j, base + (j + 1) % n, len(verts) - 1))
                uvs.append(((x[j], end), (x[j + 1], end), ((x[j] + x[j + 1]) / 2, far)))
                cols.append(pick(i, j))
    part = Part(verts, faces, cols, **kw)
    part.uvs = uvs
    return part


def flattened(part, places):
    """Unrolled as seen from the front instead, by the place (x, y) of each vertex: for patches and panels."""
    part.uvs = [tuple(places[i] for i in f) for f in part.faces]
    return part


def oval(c, rx, ry, n, e=2.0, phase=0.0):
    """A horizontal superellipse ring (e > 2 is boxier)."""
    out = []
    for j in range(n):
        a = 2 * math.pi * (j + phase) / n
        ca, sa = math.cos(a), math.sin(a)
        out.append(Vector((c[0] + rx * math.copysign(abs(ca) ** (2 / e), ca), c[1] + ry * math.copysign(abs(sa) ** (2 / e), sa), c[2])))
    return out


def tube(path, n, color, flat=1.0, creases=None, **kw):
    """A round tube along (x, y, z, radius) points. creases: arguments for creased."""
    n = n if callable(color) or n > 30 else coarse(n, 1, 4)
    pts = [Vector(p[:3]) for p in path]
    rings, side = [], None
    for i, p in enumerate(pts):
        d = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        side = (Vector((1, 0, 0)) if abs(d.x) < 0.9 else Vector((0, 1, 0))) if side is None else side
        side = (side - d * side.dot(d)).normalized()
        up = d.cross(side)
        rings.append([p + path[i][3] * (side * math.cos(2 * math.pi * j / n) + up * flat * math.sin(2 * math.pi * j / n)) for j in range(n)])
    part = loft(creased(rings, **creases) if creases else rings, color, **kw)
    return part


def ball(c, r, n, m, color, shape=None, rot=None, **kw):
    """An ellipsoid; shape(unit direction) -> point can sculpt it."""
    if not callable(color) and n <= 36:
        n, m = coarse(n, 1, 6), coarse(m, 1, 4)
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


def sculpted(c, lumps, n, m, color, reach=0.3, poles=None, **kw):
    """One skin around lumps that flow into one another, all of it in sight of c. A lump: ("rod", from, to, radius, blend) or
    ("ball", middle, radii, blend). color: a name, or f(point). poles: the axis."""
    def far(p):
        d = 9.0
        for kind, a, b, *more in lumps:
            q = p - a
            if kind == "rod":
                t = max(0, min(1, q.dot(b) / max(b.dot(b), 1e-9)))
                e = (q - b * t).length - more[0]
            else:
                u, v = math.hypot(q.x / b[0], q.y / b[1], q.z / b[2]), math.hypot(q.x / b[0] ** 2, q.y / b[1] ** 2, q.z / b[2] ** 2)
                e = u * (u - 1) / max(v, 1e-9)
            k = more[-1]
            h = max(k - abs(d - e), 0) / k
            d = min(d, e) - h * h * k / 4
        return d
    lumps = [(kind, Vector(a), Vector(b) - Vector(a) if kind == "rod" else b, *more) for kind, a, b, *more in lumps]
    c = Vector(c)

    def shape(d):
        t = reach
        for _ in range(60):
            e = far(c + d * t)
            if e < 2e-4:
                break
            t -= e * 0.8
        return d * max(t, 0.002)
    turn = Vector((0, 0, 1)).rotation_difference(Vector(poles)).to_matrix() if poles else Matrix.Identity(3)
    rings = [[c + shape(turn @ Vector((math.sin(t) * math.cos(a), math.sin(t) * math.sin(a), -math.cos(t)))) for a in (2 * math.pi * j / n for j in range(n))]
             for t in (math.pi * i / m for i in range(1, m))]
    part = loft(rings, "fur", **kw)
    part.verts[-2], part.verts[-1] = c + shape(turn @ Vector((0, 0, -1))), c + shape(turn @ Vector((0, 0, 1)))
    part.colors = [color(sum((part.verts[i] for i in f), Vector()) / len(f)) if callable(color) else color for f in part.faces]
    return part


def creased(rings, depth, seed=0, count=3, steep=16.0, where=None):
    """Rings of cloth with soft folds pressed into them, never out. steep: how fast they run around; where(t): how deep, 0 to 1
    along the rings."""
    rnd = random.Random(seed)
    folds = [(rnd.choice((-1, 1)) * rnd.randint(1, 3), rnd.uniform(0.6, 1.4) * steep, rnd.uniform(0, 6.28)) for _ in range(count)]
    out, y = [], 0.0
    for i, ring in enumerate(rings):
        middle = sum(ring, Vector()) / len(ring)
        if i:
            y += sum((p - q).length for p, q in zip(ring, rings[i - 1])) / len(ring)
        k = depth * (where(i / (len(rings) - 1)) if where else 1)
        row = []
        for j, p in enumerate(ring):
            a = 2 * math.pi * j / len(ring)
            v = sum(math.exp(-(math.sin((m * a + s * y + f) / 2) / 0.30) ** 2) for m, s, f in folds)
            away = p - middle
            row.append(p - away.normalized() * min(k * v, 0.6 * away.length))
        out.append(row)
    return out


def decal(surface, centre, towards, outline, lift, color, n=16, rings=2, power=4, sink=0.008, **kw):
    """A thin raised patch lying on a surface: cloth, stripes, eyes. outline(angle) -> (sideways, up) in metres.
    lift: how far it stands off the surface at its edge and at its middle."""
    n = coarse(n, 1, 8) if n % 4 or n > 12 else n  # 12 is for polygons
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
    rim = lambda q: (lambda l: (q[0] * (1 + (lift[0] + sink) / l), q[1] * (1 + (lift[0] + sink) / l)))(max(math.hypot(*q), 1e-6))
    return flattened(part, [rim(q) for q in pts] + [(q[0] * k / rings, q[1] * k / rings) for k in range(rings, 0, -1) for q in pts] + [(0, 0)] * 2)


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
    flip = lambda vs: vs and [Vector((-v.x, v.y, v.z)) for v in vs]
    out = Part(flip(part.verts), [f[::-1] for f in part.faces], part.colors, part.ao, part.tone, part.grad)
    out.tones, out.soft, out.twin, out.charts = part.tones, flip(part.soft), part, part.charts
    out.uvs, out.kind, out.pooled = [q[::-1] for q in part.uvs], part.kind, part.pooled
    return out


def moved(part, matrix):
    out = Part([matrix @ v for v in part.verts], part.faces, part.colors, part.ao, part.tone, part.grad)
    k, turn = matrix.median_scale, matrix.to_quaternion()
    out.soft, out.charts = part.soft and [turn @ n for n in part.soft], part.charts
    out.tones, out.uvs, out.kind, out.pooled = part.tones, [tuple((x * k, y * k) for x, y in q) for q in part.uvs], part.kind, part.pooled
    return out


def facing(at, normal, turn=0.0):
    """A frame at a point whose Z looks along normal and whose Y is as upright as it can be."""
    z = Vector(normal).normalized()
    x = Vector((0, 0, 1)).cross(z)
    x = x.normalized() if x.length > 1e-4 else Vector((1, 0, 0))
    y = z.cross(x)
    return Matrix.Translation(at) @ Matrix((x, y, z)).transposed().to_4x4() @ Matrix.Rotation(turn, 4, "Z")


def flat_shape(outline, thick, frame, color, n=16, **kw):
    """A thin flat piece lying in a frame's XY plane, slightly domed: petals, leaves."""
    flat = [(x * k, y * k, z) for k, z in ((0.9, 0), (1, thick * 0.5), (0.5, thick)) for x, y in (outline(2 * math.pi * j / n) for j in range(n))]
    part = loft([[frame @ Vector(q) for q in flat[i:i + n]] for i in range(0, 3 * n, n)], color, **kw)
    return flattened(part, [q[:2] for q in flat] + [(0, 0)] * 2)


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
    part.soft, part.pooled = soft, True
    grid = [(0.02 * j, 0.085 * i / 2) for i in (0, 1) for j in range(3)]
    part.uvs = [tuple((0.02 * 3 if x == 0 and j == 2 else x, y) for x, y in (grid[f[k]] for k in range(4))) if len(f) == 4 else
                tuple((0.02 * 3 if k == 1 and j == 2 else grid[f[k]][0], grid[f[k]][1]) if k < 2 else (0.02 * (j + 0.5), 0.085 if f[2] == 7 else -0.01) for k in range(3))
                for f, j in ((f, f[0] % 3) for f in part.faces)]
    return part


def strand(rows, centre, color, n=6, per=2, tones=(-0.20, 0.10), **kw):
    """A thick lock of hair along (x, y, z, half width, half thickness), with a groove along it; its flat side faces the
    centre."""
    groove, n = (0.30, 9) if n == 6 else (0, n)
    rows, centre = spline(rows, per), Vector(centre)
    pts, rings, shade = [Vector(q[:3]) for q in rows], [], []
    for i, p in enumerate(pts):
        d = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        out = p - centre
        out = (out - d * out.dot(d)).normalized()
        side = d.cross(out)
        w, h, t = max(rows[i][3], 0.001), max(rows[i][4], 0.001), i / (len(pts) - 1)
        for j in range(n):
            a = 2 * math.pi * j / n + (math.pi / 18 if groove else 0)
            shade.append(-0.5 * groove * math.exp(-((a - 1.75) / 0.3) ** 2) + tones[0] + (tones[1] - tones[0]) * t + 0.10 * math.sin(a) + 0.10 * math.exp(-((t - 0.38) / 0.13) ** 2) * max(0, math.sin(a)))
        ring = []
        for j in range(n):
            a = 2 * math.pi * j / n + (math.pi / 18 if groove else 0)
            ring.append(p + side * w * math.cos(a) + out * h * math.sin(a) * (0.5 if math.sin(a) < -0.01 else 1 - groove * math.exp(-((a - 1.75) / 0.3) ** 2)))
        rings.append(ring)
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


def mesh_object(name, verts, faces=()):
    me = bpy.data.meshes.new(name)
    if faces:
        me.from_pydata(verts, [], faces)
    else:
        me.vertices.add(len(verts))
        me.vertices.foreach_set("co", np.asarray(verts, np.float32).ravel())
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


class Target:
    """What rays are cast at, very many at a time: by geometry nodes, on all threads. Like BVHTree.ray_cast otherwise."""

    def __init__(self, verts, faces):
        self.ob = mesh_object("target", verts, [(*f[1:], f[0]) if len(f) == 4 else f for f in faces])  # halved as BVHTree does

    def __enter__(self):
        return self

    def __exit__(self, *_):
        me = self.ob.data
        bpy.data.objects.remove(self.ob)
        bpy.data.meshes.remove(me)

    def far(self, at, ways, reach=1000.0):
        """How far from each place the ray in its direction hits, infinite where it doesn't."""
        nodes = bpy.data.node_groups.get("rays")
        if not nodes:
            nodes = bpy.data.node_groups.new("rays", "GeometryNodeTree")
            for way in ("INPUT", "OUTPUT"):
                nodes.interface.new_socket("Geometry", in_out=way, socket_type="NodeSocketGeometry")
            start, end, target, rays, way, store = (nodes.nodes.new(k) for k in ("NodeGroupInput", "NodeGroupOutput", "GeometryNodeObjectInfo", "GeometryNodeRaycast", "GeometryNodeInputNamedAttribute", "GeometryNodeStoreNamedAttribute"))
            target.name, rays.name, way.data_type, store.data_type, store.domain = "target", "rays", "FLOAT_VECTOR", "FLOAT", "POINT"
            way.inputs["Name"].default_value, store.inputs["Name"].default_value = "way", "far"
            for a, b in ((start.outputs[0], store.inputs["Geometry"]), (target.outputs["Geometry"], rays.inputs["Target Geometry"]), (way.outputs["Attribute"], rays.inputs["Ray Direction"]),
                         (rays.outputs["Is Hit"], store.inputs["Selection"]), (rays.outputs["Hit Distance"], store.inputs["Value"]), (store.outputs["Geometry"], end.inputs[0])):
                nodes.links.new(a, b)
        nodes.nodes["target"].inputs["Object"].default_value, nodes.nodes["rays"].inputs["Ray Length"].default_value = self.ob, reach
        ob, out = mesh_object("rays", at), np.empty(len(at), np.float32)
        me = ob.data
        me.attributes.new("way", "FLOAT_VECTOR", "POINT").data.foreach_set("vector", np.asarray(ways, np.float32).ravel())
        me.attributes.new("far", "FLOAT", "POINT").data.foreach_set("value", np.full(len(at), np.inf, np.float32))
        ob.modifiers.new("rays", "NODES").node_group = nodes
        ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.attributes["far"].data.foreach_get("value", out)
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
        return out


def ways_out(n):
    """The RAYS around each of the directions n: (how many, RAYS, 3)."""
    n = np.asarray(n, np.float32)
    x, y, z = n.T
    most = np.where(abs(x) > abs(y), np.where(abs(x) > abs(z), 0, 2), np.where(abs(y) > abs(z), 1, 2))
    t = np.choose(most, np.array([(-y - z, x, x), (y, -x - z, y), (z, z, -x - y)])).T  # Vector.orthogonal
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-20)
    return np.einsum("rk,knc->nrc", np.array(RAYS, np.float32), np.array([t, np.cross(n, t), n]))


def occlusion(target, p, n, reach=0.22):
    """How much of the sky each place p sees, looking along its n."""
    p, n = np.asarray(p, np.float32), np.asarray(n, np.float32)
    d = target.far((p + n * 0.004).repeat(len(RAYS), 0), ways_out(n).reshape(-1, 3), reach).reshape(-1, len(RAYS)).astype(float)
    return 1 - np.where(d <= reach, 1 - 0.5 * np.minimum(d, reach) / reach, 0).sum(1) / len(RAYS)


def painted(parts, near, rows, kinds):
    """Parts as one bmesh, with each face's colour row, material and part, each vertex' spot on its ramp, and each corner's
    place on the unrolled part. near: what else shades them. kinds: by colour, what is made of what."""
    bm = bmesh.new()
    row, kind, chart = (bm.faces.layers.int.new(k) for k in ("row", "kind", "chart"))
    tone, soft = bm.verts.layers.float.new("tone"), bm.verts.layers.float_vector.new("soft")
    unrolled = bm.loops.layers.uv.new("UVMap")
    number, ones, sky = -1, [], []
    for p in parts:
        one = bmesh.new()
        vs = [one.verts.new(v) for v in p.verts]
        fs = [one.faces.new([vs[i] for i in f]) for f in p.faces]
        bmesh.ops.recalc_face_normals(one, faces=fs)
        if one.calc_volume(signed=True) < 0:  # it guesses, and wrong for the thin peak of a cap
            bmesh.ops.reverse_faces(one, faces=fs)
        one.normal_update()
        ones.append((one, vs, fs))
        sky += [(v.co, v.normal) for v in vs] if p.ao else []
    if sky:
        with Target(*joined(*parts, *near)) as target:
            sky = iter(occlusion(target, *zip(*sky)).tolist())
    for p, (one, vs, fs) in zip(parts, ones):
        number += 1
        lo, hi = min(v.z for v in p.verts), max(v.z for v in p.verts)
        new = []
        for k, v in enumerate(vs):
            nv = bm.verts.new(v.co)
            if p.soft:
                nv[soft] = p.soft[k]
            u = 0.56 + p.tone + (p.tones[k] if p.tones else 0) + p.grad * ((v.co.z - lo) / max(hi - lo, 1e-6) - 0.5) + 0.07 * v.normal.z
            if not p.charts:
                u += 0.22 * max(0, sum(e.calc_face_angle_signed(0) for e in v.link_edges) / len(v.link_edges) - 0.30)  # worn, lighter edges
            if p.ao:
                u -= 0.62 * p.ao * (1 - next(sky)) ** 1.3
            nv[tone] = min(max(u, 0.02), 0.98)
            new.append(nv)
        one.verts.index_update()
        for f, corners, places, c, patch in zip(fs, p.faces, p.uvs, p.colors, p.charts or [0] * len(fs)):
            nf = bm.faces.new([new[v.index] for v in f.verts])
            nf[row], nf[kind], nf[chart] = rows.index(c), kinds(c, p.kind), (number + patch) * 4 + bool(p.charts) * 2 + p.pooled
            nf.smooth = True
            where = dict(zip(corners, places))
            for l, v in zip(nf.loops, f.verts):
                l[unrolled].uv = where[v.index]
        number += max(p.charts or [0])
        one.free()
    bm.normal_update()
    for e in bm.edges:
        e.smooth = e.calc_face_angle(0) < math.radians(48)
    return bm

"""Sculpting in one piece: soft volumes that flow into one another, instead of parts stuck onto one another. The surface is taken
from the exact shape, and so is the direction it faces at each corner, so that few triangles look perfectly round."""
import concurrent.futures
import math
import threading

import bpy
import numpy as np
import openvdb
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from shapes import kept, Part, spline

FAR = 9.0
COARSE = 1.0  # how many times larger the triangles are
POOL = concurrent.futures.ThreadPoolExecutor(4)  # numpy lets go of the lock; each model has its own
dot = lambda a, b: np.einsum("...i,...i->...", a, b)
dot3 = lambda a, b: a[0] * b[0] + a[2] * b[2] + a[1] * b[1]  # the same for (3, n), added up in the same order
unit = lambda v: v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def melted(a, b, k):
    """The nearer of two surfaces, with a fillet about k wide between them."""
    h = np.maximum(k - np.abs(a - b), 0) / k if k else 0
    return np.minimum(a, b) - h * h * k / 4


def ellipsoid(q, r):
    u, v = np.linalg.norm(q / r, axis=-1), np.linalg.norm(q / (r * r), axis=-1)
    return u * (u - 1) / np.maximum(v, 1e-9)


def ramp(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


class Clay:
    def __init__(self, grain=0.005):
        self.grain, self.lumps, self.sweeps, self.reach = grain, [], [], 0.0

    def add(self, far, lo, hi, melt=0.0, dig=False):
        """far(points) -> how far they are outside of this lump, which lies between lo and hi. melt: how softly it joins what
        is there; dig: takes it away instead."""
        self.lumps.append((far, np.array(lo, float), np.array(hi, float), melt, dig))
        return far

    def join(self, other, melt=0.0, dig=False):
        """Another piece of clay, as one lump."""
        other.reach = melt
        self.sweeps += [] if dig else other.sweeps
        self.add(other.far, np.min([l[1] for l in other.lumps], 0), np.max([l[2] for l in other.lumps], 0), melt, dig)

    def ball(self, c, r, melt=0.0, dig=False):
        c, r = np.array(c, float), np.array(r, float)
        return self.add(lambda p: ellipsoid(p - c, r), c - r, c + r, melt, dig)

    def sweep(self, rows, centre=None, melt=0.0, dig=False, least=0.006, per=4):
        """Along (x, y, z, half width, half thickness), flat towards the centre and round at both ends."""
        rows = np.array(spline([tuple(r) for r in rows], per))
        at, size = rows[:, :3], np.maximum(rows[:, 3:5], least)
        ahead = unit(np.gradient(at, axis=0))
        out = at - (np.array(centre(at) if callable(centre) else centre, float) if centre is not None else at.mean(0) + (0.3, 3, 0.2))
        out = unit(out - ahead * dot(out, ahead)[:, None])
        side = np.cross(ahead, out)
        joints, ways, legs, sizes, sides, outs = (v.T for v in (at, ahead, np.diff(at, axis=0), size, side, out))

        def both(p):
            """How far, and how far along."""
            p, n = p.T, len(p)
            a = dot3(p[:, None] - joints[:, :, None], ways[:, :, None])  # past the plane across the path at each joint
            a, b = a[:-1], -a[1:]
            here = a + b > 1e-9  # between the planes at either end of a piece, which its neighbours share
            here[1:] &= a[1:] >= 0
            here[:-1] &= b[:-1] >= 0
            here = np.flatnonzero(here)
            i, k = np.divmod(here, n)
            a, b = a.ravel()[here], b.ravel()[here]
            t = np.clip(a / (a + b), 0, 1)
            q, s, j = p[:, k] - joints[:, i] - t * legs[:, i], 1 - t, i + 1
            r0, r1 = sizes[:, i] * s + sizes[:, j] * t
            x, y = dot3(q, sides[:, i] * s + sides[:, j] * t), dot3(q, outs[:, i] * s + outs[:, j] * t)
            z, r2 = np.sqrt(np.maximum(dot3(q, q) - x * x - y * y, 0)), np.minimum(r0, r1)
            u = np.sqrt((x / r0) ** 2 + (y / r1) ** 2 + (z / r2) ** 2)
            v = np.sqrt((x / (r0 * r0)) ** 2 + (y / (r1 * r1)) ** 2 + (z / (r2 * r2)) ** 2)
            far, along = np.full((len(at) - 1, n), FAR), np.zeros((len(at) - 1, n))
            far.ravel()[here], along.ravel()[here] = u * (u - 1) / np.maximum(v, 1e-9), (i + t) / (len(at) - 1)
            i, k = far.argmin(0), np.arange(n)
            return far[i, k], along[i, k]
        wide = size.max(1)[:, None]
        lo, hi = (at - wide).min(0), (at + wide).max(0)
        if not dig:
            self.sweeps.append((both, lo, hi))
        return self.add(lambda p: both(p)[0], lo, hi, melt, dig)

    def far(self, p):
        d = np.full(len(p), FAR)
        for far, lo, hi, melt, dig in self.lumps:
            m = melt + self.reach + 3 * self.grain
            near = np.all((p > lo - m) & (p < hi + m), axis=1)
            if near.any():
                e = far(p[near])
                d[near] = -melted(-d[near], e, melt) if dig else melted(d[near], e, melt)
        return d

    def along(self, p):
        """How far along the nearest sweep each point is, 0 at its root and 1 at its tip."""
        best, t = np.full(len(p), FAR), np.zeros(len(p))
        for both, lo, hi in self.sweeps:
            near = np.flatnonzero(np.all((p > lo - 0.02) & (p < hi + 0.02), axis=1))
            if len(near):
                d, a = both(p[near])
                win = d < best[near]
                best[near[win]], t[near[win]] = d[win], a[win]
        return t

    def furrow(self, p):
        """How far each point is from the furrow between two locks, or from the locks themselves where there is none."""
        near = np.full((2, len(p)), FAR)
        for both, lo, hi in self.sweeps:
            i = np.flatnonzero(np.all((p > lo - 0.02) & (p < hi + 0.02), axis=1))
            if len(i):
                d = both(p[i])[0]
                near[1, i] = np.minimum(near[1, i], np.maximum(near[0, i], d))
                near[0, i] = np.minimum(near[0, i], d)
        return near[1] - near[0] + np.maximum(near[0] - 0.004, 0)

    def facing(self, p, h=0.0012):
        far = self.far_all(np.concatenate([p + e for e in np.eye(3) * h] + [p - e for e in np.eye(3) * h])).reshape(6, -1)
        return unit(np.stack(far[:3] - far[3:], -1))

    def onto(self, p):
        for _ in range(3):
            p = p - self.facing(p) * np.clip(self.far_all(p), -0.004, 0.004)[:, None]
        return p

    def far_all(self, p):
        """The same for very many, a bit at a time."""
        if len(p) < 32000 or threading.current_thread() is not threading.main_thread():  # a thread of the pool must not wait for the others
            return self.far(p)
        return np.concatenate(list(POOL.map(self.far, np.array_split(p, len(p) // 32000 + 1))))

    def fine(self):
        """The surface, a spot every grain: looked for everywhere in steps of three grains, then closely where it is."""
        solid, step = [l for l in self.lumps if not l[4]], 3 * self.grain
        lo = np.floor(np.min([l[1] - l[3] for l in solid], 0) / step - 2)
        hi = np.ceil(np.max([l[2] + l[3] for l in solid], 0) / step + 2)
        size = (hi - lo).astype(int)
        spots = lambda n: np.stack(np.meshgrid(*(np.arange(k) for k in n), indexing="ij"), -1).reshape(-1, 3)
        rough = self.far_all((spots(size) + lo + 1 / 3) * step).reshape(size)
        d = rough.repeat(3, 0).repeat(3, 1).repeat(3, 2).astype(np.float32)
        near = np.abs(d) < 1.3 * step
        d = np.where(near, d, np.sign(d) * FAR)
        d[near] = self.far_all((np.argwhere(near) / 3 + lo) * step)
        grid = openvdb.FloatGrid(FAR)
        grid.copyFromArray(np.minimum(d, FAR))
        points, quads = grid.convertToQuads(0.0)
        return (points / 3 + lo) * step, quads.astype(int)

    def skin(self, surface=None):
        """What patches can lie on."""
        points, quads = surface or self.fine()
        return BVHTree.FromPolygons(points.tolist(), quads.tolist())

    def rounder(self, points, tris, smooth):
        """Halves the edges that cut a curve short."""
        return self.halved(points, tris, lambda ends, middle, long: np.abs(self.far_all(middle)) > smooth)[:2]

    def drawn(self, points, tris, colors, name, f, line):
        """Paints where f(points) > 0, with small enough triangles along its edge, and where it is narrow."""
        def where(ends, middle, long):
            a, b, least = ends[:, 0], ends[:, 1], 0.15 * line
            at, way = np.array([f(a), f(b)]), np.array([f(a + (b - a) * t) for t in (0.2, 0.35, 0.5, 0.65, 0.8)])
            through = (at.max(0) < least) & (way.max(0) > least) | (at.min(0) > -least) & (way.min(0) < -least)
            return (long > 0.5 * line) & through | (line > 0.0025) & (long > 2.8 * line) & ((np.abs(f(middle)) < 0.30 * long) | (at.min(0) < 0) & (at.max(0) > 0))
        for _ in range(4):
            points, tris, of = self.halved(points, tris, where)
            colors = [colors[k] for k in of]
        return cut(points, tris, colors, name, f, line, self.onto)

    def halved(self, points, tris, where):
        """where(ends of the edges, their middles, their lengths) -> which to halve. Returns also which triangle each comes from."""
        edges, which = edges_of(tris)
        middle = points[edges].mean(1)
        off = where(points[edges], middle, np.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1))
        halves, split = {tuple(e): len(points) + k for k, e in enumerate(edges[off].tolist())}, off[which].any(1).tolist()
        points = np.concatenate([points, self.onto(self.onto(middle[off]))])
        out, of, long = [], [], lambda a, b: math.dist(points[a], points[b])
        for i, t in enumerate(tris.tolist()):
            if not split[i]:
                out.append(t)
                of.append(i)
                continue
            ring = [v for k in range(3) for v in (t[k], halves.get((min(t[k], t[k - 2]), max(t[k], t[k - 2])))) if v is not None]
            while len(ring) > 3:  # takes off a corner next to a new one, the one that leaves the shortest edge
                n = len(ring)
                k = min((k for k in range(n) if ring[k] in t and not (ring[k - 1] in t and ring[(k + 1) % n] in t)), key=lambda k: long(ring[k - 1], ring[(k + 1) % n]))
                out.append((ring[k - 1], ring[k], ring[(k + 1) % n]))
                del ring[k]
            out.append(tuple(ring))
            of += [i] * (len(out) - len(of))
        return points, np.array(out), of

    def part(self, color, spot=0.0004, paints=(), tone=None, line=0.008, smooth=0.0014, **kw):
        """spot: about how large a triangle is, in square metres, but smaller where an edge would run more than `smooth`
        off the surface. paints: (color, f), each painted over what is there where f(points) > 0, with a
        clean edge that bends where pieces of it would be longer than `line` (or f.line, for something narrow). tone(points, how far along the lock they are) -> more light."""
        spot, smooth = spot * COARSE, smooth * COARSE
        points, quads = self.fine()
        self.surface = points, quads
        a, b, c, d = (points[quads[:, k]] for k in range(4))
        area = np.linalg.norm(np.cross(c - a, d - b), axis=1).sum() / 2
        points, tris = fewer(points, quads, min(1, area / spot / (2 * len(quads))))
        points = self.onto(points)
        for _ in range(2):
            points, tris = self.rounder(points, tris, smooth)
        colors = [color] * len(tris)
        for name, f in paints:
            points, tris, colors = self.drawn(points, tris, colors, name, f, getattr(f, "line", line))
        # Which way round openvdb goes is its own business.
        n = self.facing(points)
        p, q, r = (points[tris[:, k]] for k in range(3))
        if (dot(np.cross(q - p, r - p), n[tris].sum(1)) > 0).mean() < 0.5:
            tris = tris[:, ::-1]
        part = Part([Vector(p) for p in points.tolist()], [tuple(t) for t in tris.tolist()], colors, **{"grad": 0.10, **kw})
        part.soft = [Vector(v) for v in n.tolist()]
        part.tones = tone(points, self.along(points)).tolist() if tone else None
        part.charts, part.uvs = unrolled(points, tris, colors)
        part.kind = "all plain"
        return part


    def patch(self, paints, lift=0.0024, spot=0.0004, line=0.008, smooth=0.0008):
        """Coloured areas of the surface as a thin sheet that lies on it, for what only some coats have. paints: as in part()."""
        points, quads = self.surface = getattr(self, "surface", None) or self.fine()
        near = np.max([f(points) for _, f in paints], 0) > -0.015
        points, quads = used(points, quads[near[quads].any(1)])
        a, b, c, d = (points[quads[:, k]] for k in range(4))
        points, tris = fewer(points, quads, min(1, np.linalg.norm(np.cross(c - a, d - b), axis=1).sum() / 2 / spot / (2 * len(quads))))
        points = self.onto(points)
        for _ in range(2):
            points, tris = self.rounder(points, tris, smooth)
        colors = [None] * len(tris)
        for name, f in paints:
            points, tris, colors = self.drawn(points, tris, colors, name, f, getattr(f, "line", line))
        points, tris = used(points, tris[[c is not None for c in colors]])
        colors, n = [c for c in colors if c is not None], self.facing(points)
        p, q, r = (points[tris[:, k]] for k in range(3))
        if (dot(np.cross(q - p, r - p), n[tris].sum(1)) > 0).mean() < 0.5:
            tris = tris[:, ::-1]
        charts, uvs = unrolled(points, tris, colors)
        # Closed: the same below the surface, and a wall around, which borrow their places in the texture.
        m, faces, tints, patches, places = len(points), [], [], [], []
        edges = {(t[k], t[(k + 1) % 3]) for t in tris.tolist() for k in range(3)}
        for t, c, chart, uv in zip(tris.tolist(), colors, charts, uvs):
            for f, u in [(t, uv), ([v + m for v in t[::-1]], uv[::-1])] + [
                    ([t[(k + 1) % 3], t[k], t[k] + m, t[(k + 1) % 3] + m], (uv[(k + 1) % 3], uv[k], uv[k], uv[(k + 1) % 3])) for k in range(3) if (t[(k + 1) % 3], t[k]) not in edges]:
                faces.append(tuple(f))
                tints.append(c)
                patches.append(chart)
                places.append(u)
        part = Part([Vector(v) for v in np.concatenate([points + n * lift, points - n * 0.002]).tolist()], faces, tints, grad=0.10, ao=0.6)
        part.soft = [Vector(v) for v in np.concatenate([n, n]).tolist()]
        part.charts, part.uvs, part.kind = patches, places, "all plain"
        return part


def edges_of(tris):
    """The edges, low corner first, in order; which of them each triangle has: from its corner 0 to 1, 1 to 2, 2 to 0."""
    ends = np.sort(tris[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), 1)
    n = int(tris.max()) + 1
    edges, which = np.unique(ends[:, 0] * n + ends[:, 1], return_inverse=True)
    return np.stack(np.divmod(edges, n), -1), which.reshape(-1, 3)


def used(points, faces):
    """Without the points no face has."""
    at, faces_ = np.unique(faces, return_inverse=True)
    return points[at], faces_.reshape(faces.shape)


def fewer(points, quads, ratio):
    return kept(lambda: decimated(points, quads, ratio), "fewer", points, quads, ratio)


def decimated(points, quads, ratio):
    me = bpy.data.meshes.new("clay")
    me.from_pydata(points.tolist(), [], quads.tolist())
    ob = bpy.data.objects.new("clay", me)
    bpy.context.scene.collection.objects.link(ob)
    m = ob.modifiers.new("fewer", "DECIMATE")
    m.ratio, m.use_collapse_triangulate = ratio, True
    seen = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    less = seen.to_mesh()
    less.calc_loop_triangles()
    p, t = np.empty(len(less.vertices) * 3), np.empty(len(less.loop_triangles) * 3, int)
    less.vertices.foreach_get("co", p)
    less.loop_triangles.foreach_get("vertices", t)
    seen.to_mesh_clear()
    bpy.data.objects.remove(ob)
    bpy.data.meshes.remove(me)
    t = t.reshape(-1, 3)
    # Now and then it leaves two triangles back to back.
    _, which, times = np.unique(np.sort(t, 1), axis=0, return_inverse=True, return_counts=True)
    return p.reshape(-1, 3), t[times[which.ravel()] == 1]


def cut(points, tris, colors, name, f, line, onto):
    """Splits the triangles along f = 0 and paints those where it is more."""
    s, p = f(points), points.copy()
    s[np.abs(s) < 1e-7] = 0
    moved = set()

    def where(a, b):
        """How far from each a to its b the line is."""
        lo, hi, x, y, t, busy = np.zeros(len(a)), np.ones(len(a)), s[a], s[b], np.zeros(len(a)), np.arange(len(a))
        for _ in range(4):
            if not len(i := busy):
                break
            t[i] = lo[i] + (hi[i] - lo[i]) * x[i] / (x[i] - y[i])
            z = f(p[a[i]] + (p[b[i]] - p[a[i]]) * t[i][:, None])
            left, right = z * x[i] > 0, z * y[i] > 0
            lo[i[left]], x[i[left]] = t[i[left]], z[left]
            right &= ~left
            hi[i[right]], y[i[right]] = t[i[right]], z[right]
            busy = i[left | right]
        return t
    edges = edges_of(tris)[0]
    a, b = edges[s[edges[:, 0]] * s[edges[:, 1]] < 0].T
    for a, b, t in zip(a.tolist(), b.tolist(), where(a, b).tolist()):  # a corner close to the line goes onto it, or there would be slivers
        k = a if t < 0.15 else b if t > 0.85 else None
        if k is not None and k not in moved and s[a] * s[b] < 0:
            p[k], s[k] = points[a] + (points[b] - points[a]) * t, 0
            moved.add(k)
    a, b = edges[s[edges[:, 0]] * s[edges[:, 1]] < 0].T
    a, b = np.concatenate([a, b]), np.concatenate([b, a])  # each from either end
    t = where(a, b)
    halfway = dict(zip(zip(a.tolist(), b.tolist()), (p[a] + (p[b] - p[a]) * t[:, None]).tolist()))
    new, halves = p.tolist(), {}

    def half(a, b):
        key = (min(a, b), max(a, b))
        if key not in halves:
            halves[key] = len(new)
            new.append(halfway[a, b])
        return halves[key]
    bends = []  # (its place among the new, the two places it is between, the triangle)

    def bend(m, n, tri):
        """Where the line runs between two places on it, within a triangle: found for all at once, below."""
        bends.append((len(new), m, n, *tri))
        new.append(None)
        return bends[-1][0]
    out, tint = [], []
    for t, c, signs in zip(tris.tolist(), colors, np.sign(s[tris]).astype(int).tolist()):
        if 1 in signs and -1 in signs:
            far = lambda i, j: math.dist(new[i], new[j])
            if 0 in signs:
                k = signs.index(0)
                o, a, b = t[k], t[(k + 1) % 3], t[(k + 2) % 3]
                m = half(a, b)
                one, two = [(o, a, m)], [(o, m, b)]
                if far(o, m) > line:
                    e = bend(o, m, t)
                    one, two = [(o, a, e), (e, a, m)], [(o, e, b), (e, m, b)]
                k = (k + 1) % 3
            else:
                k = next(i for i in range(3) if signs.count(signs[i]) == 1)
                o, a, b = t[k], t[(k + 1) % 3], t[(k + 2) % 3]
                m, n = half(o, a), half(o, b)
                one, two = [(o, m, n)], [(m, a, b), (m, b, n)] if far(m, b) < far(a, n) else [(m, a, n), (a, b, n)]
                if far(m, n) > line:
                    e = bend(m, n, t)
                    one, two = [(o, m, e), (o, e, n)], [(e, m, a), (e, a, b), (e, b, n)]
            pieces = [(q, signs[k]) for q in one] + [(q, -signs[k]) for q in two]
        else:
            sign = sum(signs) or (1 if f(p[t].mean(0)[None])[0] > 0 else -1)
            pieces = [(tuple(t), sign)]
        for q, sign in pieces:
            out.append(q)
            tint.append(name if sign > 0 else c)
    if bends:
        at, *ends = np.array(bends).T
        new = np.array([q or (0.0, 0.0, 0.0) for q in new])
        a, b, q0, q1, q2 = (new[k] for k in ends)
        way = np.cross(np.cross(q1 - q0, q2 - q0), b - a)
        way *= (0.25 * np.linalg.norm(b - a, axis=1) / np.maximum(np.linalg.norm(way, axis=1), 1e-12))[:, None]
        middle = (a + b) / 2
        x, y, z = f(np.concatenate([middle - way, middle, middle + way])).reshape(3, -1)
        with np.errstate(divide="ignore", invalid="ignore"):
            k = np.where(y == 0, 0.0, np.where(y * z < 0, -y / (z - y), np.where(x * y < 0, y / (x - y), 0.0)))
        new[at] = middle + way * k[:, None]
    new = np.array(new)
    on = sorted({*moved, *halves.values(), *(q[0] for q in bends)})
    if on:
        new[on] = onto(new[on])
    return new, np.array(out), tint


AXES = np.array([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)], float)


def unrolled(points, tris, colors):
    """Cut into patches of one colour, each seen from the side it faces most: (its patch, its corners there) for each
    triangle."""
    a, b, c = (points[tris[:, k]] for k in range(3))
    n = np.cross(b - a, c - a)
    area = np.linalg.norm(n, axis=1) / 2
    fits = unit(n) @ AXES.T
    side = fits.argmax(1)
    beside, at = [[] for _ in tris], {}
    for i, t in enumerate(edges_of(tris)[1][:, [2, 0, 1]].tolist()):
        for k in t:
            at.setdefault(k, []).append(i)
    for e in at.values():
        for i in e:
            beside[i] += [j for j in e if j != i and colors[i] == colors[j]]
    side, steep = side.tolist(), (fits > 0.35).tolist()
    for _ in range(4):
        for i, near in enumerate(beside):
            near = [side[j] for j in near]
            for k in set(near):
                if near.count(k) >= 2 and k != side[i] and steep[i][k]:
                    side[i] = k
    for _ in range(3):
        patch, patches = [-1] * len(tris), []
        for i in range(len(tris)):
            if patch[i] < 0:
                patch[i], todo, mine = len(patches), [i], [i]
                while todo:
                    for j in beside[todo.pop()]:
                        if patch[j] < 0 and side[j] == side[i]:
                            patch[j] = patch[i]
                            todo.append(j)
                            mine.append(j)
                patches.append(mine)
        for mine in patches:  # a crumb joins the patch it touches most, if it can be seen from there
            if len(mine) < 8 or area[mine].sum() < 0.0006:
                near = [side[j] for i in mine for j in beside[i] if patch[j] != patch[i]]
                for k in sorted(set(near), key=near.count, reverse=True):
                    if fits[mine, k].min() > 0.12:
                        for i in mine:
                            side[i] = k
                        break
    flat = np.array([[(0, 1, 0), (0, 0, 1)], [(0, -1, 0), (0, 0, 1)], [(-1, 0, 0), (0, 0, 1)], [(1, 0, 0), (0, 0, 1)], [(1, 0, 0), (0, 1, 0)], [(-1, 0, 0), (0, 1, 0)]], float)
    uvs = np.einsum("nij,nkj->nki", flat[side], points[tris])
    # Seen from one side, a lock may lie in front of what is behind it: that is another patch.
    patch, count = np.array(patch), len(patches)
    for mine in patches:
        mine = np.array(mine)
        over = overlaps(uvs[mine])
        if not over:
            continue
        place, left = {int(t): i for i, t in enumerate(mine)}, set(range(len(mine)))
        fresh = False
        while left:
            todo, taken = [min(left)], set()
            left.discard(todo[0])
            taken.add(todo[0])
            while todo:
                for t in beside[mine[todo.pop(0)]]:
                    i = place.get(t)
                    if i in left and over.get(i, set()).isdisjoint(taken):
                        left.discard(i)
                        taken.add(i)
                        todo.append(i)
            if fresh:
                patch[mine[list(taken)]] = count
                count += 1
            fresh = True
    return patch.tolist(), [tuple(map(tuple, t)) for t in uvs.tolist()]


def overlaps(uv):
    """Which triangles of the plane lie over one another: for each that does, the others."""
    a, b, c = uv[:, 0], uv[:, 1], uv[:, 2]
    size = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    size = np.where(np.abs(size) < 1e-12, np.nan, size)
    middle, found, ab, ac = uv.mean(1), {}, b - a, c - a
    lo, hi = uv.min(1).T, uv.max(1).T
    cell = 8 * np.maximum((hi - lo).mean(1), 1e-9)
    for spot in (middle, *(middle * 0.3 + uv[:, k] * 0.7 for k in range(3))):
        order = np.lexsort((spot[:, 1], np.floor(spot[:, 0] / cell[0])))
        for first in range(0, len(uv), 64):  # neighbours, so that few triangles are near them
            some = order[first:first + 64]
            p = spot[some]
            x0, y0, x1, y1 = *p.min(0), *p.max(0)
            near = np.flatnonzero((hi[0] >= x0) & (lo[0] <= x1) & (hi[1] >= y0) & (lo[1] <= y1))
            p, u, v = p[:, None] - a[near], ab[near], ac[near]
            v, w = (p[..., 0] * v[:, 1] - p[..., 1] * v[:, 0]) / size[near], (u[:, 0] * p[..., 1] - u[:, 1] * p[..., 0]) / size[near]
            i, j = np.nonzero((v > 1e-3) & (w > 1e-3) & (v + w < 0.999))
            for i, j in zip(some[i].tolist(), near[j].tolist()):
                if i != j:
                    found.setdefault(i, set()).add(j)
                    found.setdefault(j, set()).add(i)
    return found

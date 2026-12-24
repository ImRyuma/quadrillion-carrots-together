"""Sculpting in one piece: soft volumes that flow into one another, instead of parts stuck onto one another. The surface is taken
from the exact shape, and so is the direction it faces at each corner, so that few triangles look perfectly round."""
import concurrent.futures
import math

import bpy
import numpy as np
import openvdb
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from shapes import Part, spline

FAR = 9.0
POOL = concurrent.futures.ThreadPoolExecutor(16)  # numpy lets go of the lock; each species has its own
dot = lambda a, b: np.einsum("...i,...i->...", a, b)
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
        out = at - (np.array(centre, float) if centre is not None else at.mean(0) + (0.3, 3, 0.2))
        out = unit(out - ahead * dot(out, ahead)[:, None])
        side = np.cross(ahead, out)

        def both(p):
            """How far, and how far along."""
            best, along = np.full(len(p), FAR), np.zeros(len(p))
            last = len(at) - 2
            for i in range(last + 1):  # between the planes across the path at either end of a piece, which its neighbours share
                a, b = dot(p - at[i], ahead[i]), dot(at[i + 1] - p, ahead[i + 1])
                here = np.flatnonzero((a + b > 1e-9) & ((a >= 0) | (i == 0)) & ((b >= 0) | (i == last)))
                if not len(here):
                    continue
                a, b = a[here], b[here]
                t = np.clip(a / (a + b), 0, 1)
                q, t_ = p[here] - at[i] - t[:, None] * (at[i + 1] - at[i]), t[:, None]
                r = size[i] * (1 - t_) + size[i + 1] * t_
                x, y = dot(q, side[i] * (1 - t_) + side[i + 1] * t_), dot(q, out[i] * (1 - t_) + out[i + 1] * t_)
                z = np.sqrt(np.maximum(dot(q, q) - x * x - y * y, 0))
                e = ellipsoid(np.stack([x, y, z], -1), np.stack([r[:, 0], r[:, 1], r.min(1)], -1))
                near = e < best[here]
                best[here[near]], along[here[near]] = e[near], (i + t[near]) / (last + 1)
            return best, along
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
        """How far each point is from the furrow between two locks."""
        near = np.full((2, len(p)), FAR)
        for both, lo, hi in self.sweeps:
            i = np.flatnonzero(np.all((p > lo - 0.02) & (p < hi + 0.02), axis=1))
            if len(i):
                d = both(p[i])[0]
                near[1, i] = np.minimum(near[1, i], np.maximum(near[0, i], d))
                near[0, i] = np.minimum(near[0, i], d)
        return near[1] - near[0]

    def facing(self, p, h=0.0012):
        return unit(np.stack([self.far(p + e) - self.far(p - e) for e in np.eye(3) * h], -1))

    def onto(self, p):
        for _ in range(3):
            p = p - self.facing(p) * np.clip(self.far(p), -0.004, 0.004)[:, None]
        return p

    def far_all(self, p):
        """The same for very many, a bit at a time."""
        return np.concatenate(list(POOL.map(self.far, np.array_split(p, len(p) // 8000 + 1))))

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
        edges = np.unique(np.sort(tris[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), 1), axis=0)
        middle = points[edges].mean(1)
        off = np.abs(self.far(middle)) > smooth
        halves = {tuple(e): len(points) + k for k, e in enumerate(edges[off].tolist())}
        points = np.concatenate([points, self.onto(self.onto(middle[off]))])
        out, long = [], lambda a, b: math.dist(points[a], points[b])
        for t in tris.tolist():
            ring = [v for k in range(3) for v in (t[k], halves.get((min(t[k], t[k - 2]), max(t[k], t[k - 2])))) if v is not None]
            while len(ring) > 3:  # takes off a corner next to a new one, the one that leaves the shortest edge
                n = len(ring)
                k = min((k for k in range(n) if ring[k] in t and not (ring[k - 1] in t and ring[(k + 1) % n] in t)), key=lambda k: long(ring[k - 1], ring[(k + 1) % n]))
                out.append((ring[k - 1], ring[k], ring[(k + 1) % n]))
                del ring[k]
            out.append(tuple(ring))
        return points, np.array(out)

    def part(self, color, spot=0.0004, paints=(), tone=None, line=0.006, smooth=0.0014, **kw):
        """spot: about how large a triangle is, in square metres, but smaller where an edge would run more than `smooth`
        off the surface. paints: (color, f), each painted over what is there where f(points) > 0, with a
        clean edge that bends where pieces of it would be longer than `line`. tone(points, how far along the lock they are) -> more light."""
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
            points, tris, colors = cut(points, tris, colors, name, f, line, self.onto)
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


def fewer(points, quads, ratio):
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
        """How far from a to b the line is."""
        lo, hi, x, y = 0.0, 1.0, s[a], s[b]
        for _ in range(4):
            t = lo + (hi - lo) * x / (x - y)
            z = f((p[a] + (p[b] - p[a]) * t)[None])[0]
            if z * x > 0:
                lo, x = t, z
            elif z * y > 0:
                hi, y = t, z
            else:
                break
        return t
    edges = {tuple(sorted((t[i], t[i - 1]))) for t in tris.tolist() for i in range(3)}
    for a, b in sorted(edges):  # a corner close to the line goes onto it, or there would be slivers
        if s[a] * s[b] < 0:
            t = where(a, b)
            k = a if t < 0.15 else b if t > 0.85 else None
            if k is not None and k not in moved:
                p[k], s[k] = points[a] + (points[b] - points[a]) * t, 0
                moved.add(k)
    new, halves = p.tolist(), {}

    def half(a, b):
        key = (min(a, b), max(a, b))
        if key not in halves:
            t = where(a, b)
            halves[key] = len(new)
            new.append((p[a] + (p[b] - p[a]) * t).tolist())
        return halves[key]
    bends = []

    def bend(m, n, tri):
        """Where the line runs between two places on it, within a triangle."""
        a, b = np.array(new[m]), np.array(new[n])
        u, v = np.array(new[tri[1]]) - new[tri[0]], np.array(new[tri[2]]) - new[tri[0]]
        long = np.linalg.norm(b - a)
        way = np.cross(np.cross(u, v), b - a)
        way *= 0.25 * long / max(np.linalg.norm(way), 1e-12)
        middle = (a + b) / 2
        x, y, z = f(np.array([middle - way, middle, middle + way]))
        k = 0.0 if y == 0 else -y / (z - y) if y * z < 0 else y / (x - y) if x * y < 0 else 0.0
        bends.append(len(new))
        new.append((middle + way * k).tolist())
        return bends[-1]
    out, tint = [], []
    for t, c in zip(tris.tolist(), colors):
        signs = [int(np.sign(s[v])) for v in t]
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
    new = np.array(new)
    on = sorted({*moved, *halves.values(), *bends})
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
    at = {}
    for i, t in enumerate(tris.tolist()):
        for k in range(3):
            at.setdefault(frozenset((t[k], t[k - 1])), []).append(i)
    beside = [[] for _ in tris]
    for e in at.values():
        for i in e:
            beside[i] += [j for j in e if j != i and colors[i] == colors[j]]
    for _ in range(4):
        for i in range(len(tris)):
            near = [side[j] for j in beside[i]]
            for k in set(near):
                if near.count(k) >= 2 and k != side[i] and fits[i, k] > 0.35:
                    side[i] = k
    for _ in range(3):
        patch, patches = np.full(len(tris), -1), []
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
                        side[mine] = k
                        break
    flat = np.array([[(0, 1, 0), (0, 0, 1)], [(0, -1, 0), (0, 0, 1)], [(-1, 0, 0), (0, 0, 1)], [(1, 0, 0), (0, 0, 1)], [(1, 0, 0), (0, 1, 0)], [(-1, 0, 0), (0, 1, 0)]], float)
    uvs = np.einsum("nij,nkj->nki", flat[side], points[tris])
    # Seen from one side, a lock may lie in front of what is behind it: that is another patch.
    count = len(patches)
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
    middle, found = uv.mean(1), {}
    for spot in (middle, *(middle * 0.3 + uv[:, k] * 0.7 for k in range(3))):
        for first in range(0, len(uv), 256):
            p = spot[first:first + 256, None] - a[None]
            v = (p[..., 0] * (c - a)[None, :, 1] - p[..., 1] * (c - a)[None, :, 0]) / size
            w = ((b - a)[None, :, 0] * p[..., 1] - (b - a)[None, :, 1] * p[..., 0]) / size
            for i, j in np.argwhere((v > 1e-3) & (w > 1e-3) & (v + w < 0.999)).tolist():
                if first + i != j:
                    found.setdefault(first + i, set()).add(j)
                    found.setdefault(j, set()).add(first + i)
    return found

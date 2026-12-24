"""Fewer triangles for the same look: takes out the corners of a mesh that hardly change its surface. Plain Python, which
build_avatars.py runs beside Blender: a pickled list of (corners, limit, room) in, the list of their corners out."""
import concurrent.futures
import heapq
import math
import pickle
import sys


def sub(a, b): return a[0] - b[0], a[1] - b[1], a[2] - b[2]
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def cross(a, b): return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def nearest(p, a, b, c):
    """The parts of a, b and c in the point of their triangle nearest to p."""
    ab, ac, ap = sub(b, a), sub(c, a), sub(p, a)
    d1, d2 = dot(ab, ap), dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        return 1, 0, 0
    bp = sub(p, b)
    d3, d4 = dot(ab, bp), dot(ac, bp)
    if d3 >= 0 and d4 <= d3:
        return 0, 1, 0
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        t = d1 / (d1 - d3)
        return 1 - t, t, 0
    cp = sub(p, c)
    d5, d6 = dot(ab, cp), dot(ac, cp)
    if d6 >= 0 and d5 <= d6:
        return 0, 0, 1
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        t = d2 / (d2 - d6)
        return 1 - t, 0, t
    va = d3 * d6 - d5 * d4
    if va <= 0 and d4 >= d3 and d5 >= d6:
        t = (d4 - d3) / (d4 - d3 + d5 - d6)
        return 0, 1 - t, t
    n = 1 / (va + vb + vc)
    return 1 - (vb + vc) * n, vb * n, vc * n


def lighter(corners, limit, room={}, tone=0.025, slide=0.1):
    """corners: three for each triangle, as mesh_record in build_avatars.py makes them. One corner after the other moves onto
    a neighbour, the least change first, until the next would be off by more than `limit` metres, or `room` for the points
    that have one, in the corners' unit. Off is how far the surface
    moves, plus `tone` metres for the whole ramp of colour and `slide` for each metre the painted texture moves along it.
    A corner is only taken out with all that is said about it there (colour row, material, crease, seam of the texture),
    so edges between those stay. Locks of fur, already as simple as can be, are left alone."""
    limit *= 2048  # the corners' unit
    tone, slide = tone * 2048 / 63, slide * 2048
    kept = [c for t in range(0, len(corners), 3) if corners[t][9] & 1 for c in corners[t:t + 3]]
    tris, around = [], {}  # triangles of corners; by point (its part and place), the triangles there
    spot = lambda c: (c[9], c[:3])
    for t in range(0, len(corners), 3):
        if not corners[t][9] & 1:
            for c in corners[t:t + 3]:
                around.setdefault(spot(c), set()).add(len(tris))
            tris.append(tuple(corners[t:t + 3]))
    off = dict.fromkeys(around, 0.0)  # what was already lost at a point

    # A seam or a whisker is lost with much less than a belly: a part may be off by an eighth of its width at most.
    parts = {}
    for t in tris:
        parts.setdefault(t[0][9], []).append(t)
    most = {}
    for n, ts in parts.items():
        area = sum(math.hypot(*cross(sub(b, a), sub(c, a))) / 2 for a, b, c in ts)
        points = [c[:3] for t in ts for c in t]
        edges = {}
        for t in ts:
            for i in (0, 1, 2):
                e = frozenset((t[i][:3], t[i - 1][:3]))
                edges[e] = edges.get(e, 0) + 1
        rim = sum(math.dist(*e) for e, k in edges.items() if k == 1 and len(e) == 2)
        long = math.dist([min(p[i] for p in points) for i in (0, 1, 2)], [max(p[i] for p in points) for i in (0, 1, 2)])
        most[n] = min(limit, 0.12 * area / max(long, rim / 2, 1))
    beside = lambda u: {spot(c) for t in around[u] for c in tris[t]} - {u}

    def cost(u, v):
        """Of moving u onto v, and the triangles it leaves; None if it can't."""
        here = around[u]
        both = here & around[v]
        if not both or len(beside(u) & beside(v)) != len(both):
            return None  # it would fold the surface
        if len(both) > 2 or len(both) == 2 and any(len(here & around[w]) == 1 for w in beside(u)):
            return None  # an open edge only shrinks along itself
        to = {}
        for t in both:
            a = next(c for c in tris[t] if spot(c) == u)
            b = next(c for c in tris[t] if spot(c) == v)
            if to.setdefault(a, b) != b:
                return None
        best, new, near = None, [], {}  # near: by colour, how far what is left of it is from u
        for t in here - both:
            old = tris[t]
            k = next(i for i in (0, 1, 2) if spot(old[i]) == u)
            if old[k] not in to:
                return None
            a, b, c = tri = tuple(to[old[k]] if i == k else old[i] for i in (0, 1, 2))
            e, f = sub(b, a), sub(c, a)
            n, m = cross(e, f), cross(sub(old[1], old[0]), sub(old[2], old[0]))
            size = dot(n, n)
            g = sub(c, b)
            if size == 0 or size < 0.0016 * max(dot(e, e), dot(f, f), dot(g, g)) ** 2 or dot(n, m) <= 0.5 * math.sqrt(size * dot(m, m)):
                return None  # a needle, or turned too far
            # Unity's triangles run clockwise, but these normals point the same way as the corners' or there is a fold.
            side = [dot(m, q[3:6]) for q in old]
            if any(dot(n, q[3:6]) * s <= 0 for q, s in zip(tri, side) if s):
                return None
            x, y, z = nearest(u[1], a, b, c)
            gap = math.dist(u[1], [x * a[i] + y * b[i] + z * c[i] for i in (0, 1, 2)])
            near[a[7]] = min(near.get(a[7], gap), gap)
            if best is None or gap < best[0]:
                best = gap, old[k], tri, (x, y, z)
            new.append((t, tri))
        if best is None:
            return None
        _, was, (a, b, c), (x, y, z) = best
        rows = {tris[t][0][7] for t in here}
        gap = max(near.get(row, math.dist(u[1], v[1])) for row in rows)
        # The eye follows the line between two colours.
        seen = 4 if len(rows) > 1 else 1
        gap *= seen
        less = abs(x * a[6] + y * b[6] + z * c[6] - was[6]) * tone
        moved = math.hypot(*(x * a[i] + y * b[i] + z * c[i] - was[i] for i in (10, 11))) * slide
        top = min(most[u[0]], room.get(u, limit))
        price = off[u] + gap + less + moved
        if price > top:
            return None
        # And the other way around: a new edge far from where its colour was closes a loop, of stitches for example.
        old = [tris[t] for t in here]
        for w, row in {(c[:3], c[7]) for _, tri in new for c in tri if spot(c) != v}:
            p = [(a + b) / 2 for a, b in zip(v[1], w)]
            far = min(math.dist(p, [x * a[i] + y * b[i] + z * c[i] for i in (0, 1, 2)]) for a, b, c in old if a[7] == row for x, y, z in (nearest(p, a, b, c),)) * seen
            if off[u] + max(gap, far) + less + moved > top:
                return None
            price = max(price, off[u] + far + less + moved)
        return price, both, new

    queue = []

    def look(u):
        if room.get(u, limit) < 0:
            return  # not to be touched: clay
        made = [(c[0], v) for v in beside(u) if (c := cost(u, v))]
        if made:
            heapq.heappush(queue, (*min(made), u))
    for u in around:
        look(u)
    while queue:
        price, v, u = heapq.heappop(queue)
        if u not in around:
            continue
        now = cost(u, v) if v in around else None
        if now is None or now[0] > price + 1e-9:
            look(u)
            continue
        _, both, new = now
        near = beside(u)
        for t in both:
            for c in tris[t]:
                around[spot(c)].discard(t)
            tris[t] = None
        for t, tri in new:
            around[v].add(t)
            tris[t] = tri
        del around[u]
        off[v] = max(off[v], price)
        for w in near:
            if around[w]:
                look(w)
            else:
                del around[w]
    return [c for t in tris if t for c in t] + kept


if __name__ == "__main__":
    meshes = pickle.load(sys.stdin.buffer)
    order = sorted(range(len(meshes)), key=lambda i: -len(meshes[i][0]))  # the longest first
    with concurrent.futures.ProcessPoolExecutor(8) as pool:  # each of the four species has its own
        made = dict(zip(order, pool.map(lighter, *zip(*(meshes[i] for i in order)))))
    pickle.dump([made[i] for i in range(len(meshes))], sys.stdout.buffer)

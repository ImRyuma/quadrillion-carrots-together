"""Packs the meshes of the farm animals for avatars.bin, on several cores: build_avatars.py runs it beside Blender, a pickled
list of (vertices, triangles, texels a metre / 4, what the folded thumb moves) in, bytes out, which AvatarUnpacker in src/qcmp/AvatarData.cs reads:

for each mesh u16 vertices, u32 triangles, u16 texels a metre / 4; u8 blocks; for each its length (u32) and bytes. The first
block holds the first mesh and every BLOCKS-th after it, and so on, so that the mod reads them side by side. Then u8 meshes
with a thumb, each stored with it out: u16 mesh, u16 vertices, and for all of these their numbers (u16), then how far folding
the thumb moves them, x, y and z after one another (i16), then their normals so (i8).

A mesh is a walk over its triangles, from each over an edge to the one beside. So a triangle has one new corner at most, and
only how far that lies from where the last triangle lets one expect it is written (walk, unrolled), as numbers that are mostly
small, so they take few bits (Coder). The mod guesses the same way: both sides have to calculate alike to the last bit.
Exact, but for the normals: a third of a degree off on average, one at most. The order of vertices and triangles changes.
"""
import collections
import concurrent.futures
import math
import pickle
import struct
import sys

BLOCKS = 16
FINE = 127  # steps of a normal's two numbers
# Contexts: numbers of a kind, in like circumstances, share how common each is. Where each kind begins:
STEP, SAME, NORMAL, PLACE, UV, TONE, NEAR, OTHER, CONTEXTS = 0, 8, 48, 88, 132, 148, 156, 188, 196
NEW, BEFORE, AFTER, NONE, FAR = range(5)  # what lies over an edge


class Coder:
    """Entropy coding (rANS): what is common takes a fraction of a bit. All is said first, because the shares are counted from
    it, and written from the end, because the reader takes last what was written first."""

    def __init__(self):
        self.said = []  # (context, symbol) or (bits, plain number), by whether the third is set

    def symbol(self, context, v):
        self.said.append((context, v, False))

    def number(self, context, v):
        """A symbol for how long it is and its first two digits (0, 1, 2, 3, 4-5, 6-7, 8-11, 12-15...), the others and the sign as they are."""
        n = abs(v)
        rest = max(n.bit_length() - 2, 0)
        self.symbol(context, n if rest == 0 else 2 * rest + (n >> rest))
        if n:
            self.said.append((rest + 1, (n & (1 << rest) - 1) * 2 + (v < 0), True))

    def written(self):
        counts = [0] * (CONTEXTS * 32)
        for context, v, plain in self.said:
            if not plain:
                counts[context * 32 + v] += 1
        shares, first = [], []  # of 1024, for each context
        for c in range(0, len(counts), 32):
            all_ = sum(counts[c:c + 32])
            some = [max(1, n * 1024 // all_) if n else 0 for n in counts[c:c + 32]]
            if all_:
                some[some.index(max(some))] += 1024 - sum(some)
            first += [sum(some[:k]) for k in range(32)]
            shares += some
        x, words = 1 << 16, []
        for context, v, plain in reversed(self.said):
            share = 0 if plain else shares[context * 32 + v]
            if x >= (1 << 32 - context if plain else share << 22):
                words.append(x & 0xFFFF)
                x >>= 16
            x = x << context | v if plain else x // share << 10 | x % share + first[context * 32 + v]
        return struct.pack(f"<{len(shares)}HI{len(words)}H", *shares, x, *reversed(words))


def flat(x, y, z):
    """A direction as two numbers: the ball pressed onto an octahedron, that unfolded to a square."""
    s = abs(x) + abs(y) + abs(z)
    x, y = x / s, y / s
    if z < 0:
        x, y = (1 - abs(y)) * (1 if x >= 0 else -1), (1 - abs(x)) * (1 if y >= 0 else -1)
    return nearest(x * FINE), nearest(y * FINE)


def round_again(u, v):
    x, y = u / FINE, v / FINE
    z = 1 - abs(x) - abs(y)
    if z < 0:
        x, y = x + z if x >= 0 else x - z, y + z if y >= 0 else y - z
    s = math.sqrt(x * x + y * y + z * z)
    return x / s, y / s, z / s


nearest = lambda x: math.floor(x + 0.5)
turn = lambda d: (d + FINE) % (2 * FINE + 1) - FINE  # the short way round
size = lambda v: min(7, abs(int(v)).bit_length())


class Corner:
    """A vertex. n: its number in the file, -1 = not there yet."""
    __slots__ = "n place flat normal uv tone paint".split()

    def __init__(self, v):
        self.n, self.place, self.flat, self.uv, self.tone, self.paint = -1, v[:3], flat(*v[3:6]), v[6:8], v[8], v[9:11]
        self.normal = round_again(*self.flat)


def walk(record, coder):
    """Writes a mesh; returns how many vertices it has, and each one's number in the file. The rim is the edges with a triangle on one side so far, each
    [from, to, that triangle's third corner, the edge before it, the one after it, whether it is still on the rim]."""
    number, symbol = coder.number, coder.symbol
    same = {}
    corners = [same.setdefault((c.place, c.flat, c.uv, c.tone, c.paint), c) for c in map(Corner, record[0])]
    triangles = [[corners[i] for i in record[1][t:t + 3]] for t in range(0, len(record[1]), 3)]
    assert all(a.paint == b.paint == c.paint for a, b, c in triangles), "a triangle of two colours"
    over = collections.defaultdict(list)
    for t, (a, b, c) in enumerate(triangles):
        for a, b, c in ((a, b, c), (b, c, a), (c, a, b)):
            over[b.place, a.place].append((t, a, b, c))
    done, at, rim, todo = [False] * len(triangles), {}, {}, []  # at: the corners at a place, the latest first
    count = 0

    def born(c):
        nonlocal count
        c.n = count
        count += 1
        at.setdefault(c.place, []).insert(0, c)

    def near(c, like, uv, which):
        """A new corner, by one that is like it."""
        d = [turn(p - q) for p, q in zip(c.flat, like.flat)]
        number(NEAR + which * 8, d[0])
        number(NEAR + which * 8 + (1 if d[0] else 2), d[1])
        number(NEAR + which * 8 + 3, c.uv[0] - uv[0])
        number(NEAR + which * 8 + 4, c.uv[1] - uv[1])
        number(NEAR + which * 8 + 5, c.tone - like.tone)
        born(c)

    def known(c, like, context, uv, which):
        """A corner at a place that has some: 0 = that one, 1 = another, 2 = a new one."""
        kind = 0 if c is like else 1 if c.n >= 0 else 2
        symbol(SAME + context, kind)
        if kind == 1:
            number(OTHER, [k for k in at[c.place] if k is not like].index(c))
        elif kind == 2:
            if which == 0:
                paint(c, like)
            near(c, like, uv() if callable(uv) else uv, which)
        return kind

    def paint(c, like):  # a triangle has one: its other corners don't say it again
        number(OTHER + 4, c.paint[0] - like.paint[0])
        number(OTHER + 5, c.paint[1] - like.paint[1])

    last = Corner((0, 0, 0, 0, 0, 127, 0, 0, 0, 0, 0))
    for start, (a, b, c) in enumerate(triangles):
        if done[start]:
            continue
        done[start], step = True, 5
        paint(a, last)
        for k in (a, b, c):
            symbol(OTHER + 1, k.place in at)
            if k.place in at:
                number(OTHER + 2, count - at[k.place][-1].n)
                known(k, at[k.place][0], 0, last.uv, 3)
            else:
                for p, q in zip(k.place, last.place):
                    number(OTHER + 3, p - q)
                near(k, last, last.uv, 3)
            last = k
        edges = [[a, b, c, None, None, True], [b, c, a, None, None, True], [c, a, b, None, None, True]]
        for k, e in enumerate(edges):
            e[3], e[4] = edges[k - 1], edges[k - 2]
            rim[e[0].place] = e
        todo += edges
        while todo:
            edge = todo.pop()
            a, b, o, before, after, on = edge
            if not on:
                continue
            edge[5] = False
            if after[4] is edge:  # two edges are left of this rim: one and the same
                after[5] = False
                continue
            found = next((f for f in over[a.place, b.place] if not done[f[0]]), None)
            p = before[0] if before[5] and before[1].place == a.place else None
            q = after[1] if after[5] and after[0].place == b.place else None
            was, step = step, NONE
            if found:
                t, b1, a1, x = found
                step = NEW if x.place not in at else AFTER if q and q.place == x.place else BEFORE if p and p.place == x.place else FAR
            symbol(STEP + was, step)
            if not found:
                continue
            done[t] = True
            seams = (len(at[a.place]) > 1) + 2 * (len(at[b.place]) > 1)
            if step == FAR:
                number(OTHER + 2, count - at[x.place][-1].n)
            na = known(a1, a, seams, a.uv, 0)
            nb = known(b1, b, 4 + seams * 3 + na, (a1.uv[0] + b.uv[0] - a.uv[0], a1.uv[1] + b.uv[1] - a.uv[1]), 1)
            follow = lambda: unrolled(a, b, o, a1, b1, x.place)
            if step == NEW:
                turned = 0.0
                for k in range(3):  # not sum(): later Pythons round it otherwise than the mod would
                    turned += abs(a1.normal[k] - b1.normal[k]) + abs(a1.normal[k] - o.normal[k])
                turned = size(32 * turned)
                n = flat(*(0.75 * (a1.normal[k] + b1.normal[k]) - 0.5 * o.normal[k] for k in range(3)))
                d = turn(x.flat[0] - n[0])
                number(NORMAL + turned, d)
                number(NORMAL + 8 + turned * 4 + size(d) // 2, turn(x.flat[1] - n[1]))
                # Two of its coordinates mirror o over the middle of the edge; the third lies where a surface comes by that bends evenly from normal to normal.
                to_a, to_b = [p + q for p, q in zip(a1.normal, x.normal)], [p + q for p, q in zip(b1.normal, x.normal)]
                third = max(range(3), key=lambda k: abs(to_a[k] + to_b[k]))
                k, l = (third + 1) % 3, (third + 2) % 3
                long = min(6, sum((p - q) ** 2 for p, q in zip(a.place, b.place)).bit_length() // 2)
                guess = [p + q - r for p, q, r in zip(a.place, b.place, o.place)]
                d = x.place[k] - guess[k]
                number(PLACE + long, d)
                number(PLACE + 8 + long * 4 + size(d) // 2, x.place[l] - guess[l])
                high = 0
                for c, m in ((a, to_a), (b, to_b)):
                    high += guess[third] if abs(m[third]) < 0.3 else c.place[third] - ((x.place[k] - c.place[k]) * m[k] + (x.place[l] - c.place[l]) * m[l]) / m[third]
                number(PLACE + 36 + long, x.place[third] - nearest(high / 2))
                uv = follow()
                number(UV + long, x.uv[0] - uv[0])
                number(UV + 8 + size(x.uv[0] - uv[0]), x.uv[1] - uv[1])
                number(TONE + size(abs(a1.tone - b1.tone) + abs(a1.tone - o.tone)), x.tone - nearest(0.75 * (a1.tone + b1.tone) - 0.5 * o.tone))
                born(x)
            else:
                known(x, p if step == BEFORE else q if step == AFTER else at[x.place][0], 16 + (step == FAR) * 16 + (step == AFTER) * 8 + (len(at[x.place]) > 1) * 4 + (na > 0) * 2 + (nb > 0), follow, 2)
            first, second = [a1, x, b1, before, after, True], [x, b1, a1, before, after, True]
            if step == BEFORE:
                before[5] = False
                second[3] = before[3]
                new = [second]
            elif step == AFTER:
                after[5] = False
                first[4] = after[4]
                new = [first]
            else:
                first[4], second[3] = second, first
                touched = rim[x.place] if step == FAR else None
                if touched and touched[5]:  # the rim meets itself there: from now on two rims
                    first[4], second[3] = touched, touched[3]
                new = [first, second]
            for e in new:
                e[3][4] = e[4][3] = e
                rim[e[0].place] = e
            todo += new
    return count, [c.n for c in corners]


def unrolled(a, b, o, a1, b1, x):
    """Where x comes to lie in the texture: beside the edge a-b as o does on its other side. a1, b1: the edge's ends on x's side of a seam."""
    e, g, h = ([q - p for p, q in zip(a.place, to)] for to in (b.place, x, o.place))
    ee = e[0] * e[0] + e[1] * e[1] + e[2] * e[2]
    along = (g[0] * e[0] + g[1] * e[1] + g[2] * e[2]) / ee
    along_o = (h[0] * e[0] + h[1] * e[1] + h[2] * e[2]) / ee
    beside = math.sqrt(max(0, (g[0] * g[0] + g[1] * g[1] + g[2] * g[2]) / ee - along * along))
    beside_o = math.sqrt(max(0, (h[0] * h[0] + h[1] * h[1] + h[2] * h[2]) / ee - along_o * along_o))
    u, v, u1, v1 = b.uv[0] - a.uv[0], b.uv[1] - a.uv[1], b1.uv[0] - a1.uv[0], b1.uv[1] - a1.uv[1]
    s, t, uu = o.uv[0] - a.uv[0] - along_o * u, o.uv[1] - a.uv[1] - along_o * v, max(1, u * u + v * v)
    k = beside / max(beside_o, 0.05) / uu
    p, q = k * (s * u + t * v), k * (t * u - s * v)
    return nearest(a1.uv[0] + along * u1 - (p * u1 - q * v1)), nearest(a1.uv[1] + along * v1 - (p * v1 + q * u1))


def block(records):
    coder = Coder()
    return [walk(r, coder) for r in records], coder.written()


def packed(records):
    with concurrent.futures.ProcessPoolExecutor() as pool:
        blocks = list(pool.map(block, [records[k::BLOCKS] for k in range(BLOCKS)]))
    walked = [blocks[n % BLOCKS][0][n // BLOCKS] for n in range(len(records))]
    heads = b"".join(struct.pack("<HIH", walked[n][0], len(r[1]) // 3, r[2]) for n, r in enumerate(records))
    return heads + bytes((BLOCKS,)) + b"".join(struct.pack("<I", len(b)) + b for _, b in blocks) + folds(records, walked)


def folds(records, walked):
    out, thumbs = b"", 0
    for n, (vertices, _, _, folded) in enumerate(records):
        if folded:
            order = walked[n][1]
            rows = sorted({order[i]: (order[i], *(p - q for p, q in zip(to[:3], vertices[i])), *to[3:]) for i, *to in folded}.values())
            columns = list(zip(*rows))
            flat = lambda some: [x for c in some for x in c]
            out += struct.pack(f"<HH{len(rows)}H{3 * len(rows)}h{3 * len(rows)}b", n, len(rows), *columns[0], *flat(columns[1:4]), *flat(columns[4:]))
            thumbs += 1
    return bytes((thumbs,)) + out


if __name__ == "__main__":
    sys.stdout.buffer.write(packed(pickle.load(sys.stdin.buffer)))

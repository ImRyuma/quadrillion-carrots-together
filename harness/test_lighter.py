"""assets/avatar/lighter.py on small shapes: python harness/test_lighter.py"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "avatar"))
from lighter import lighter  # noqa: E402

M = 2048  # the corners' unit, in a metre


def corner(x, y, row=1):  # place, normal, tone, colour row, material, part, place in the texture
    return (round(x * M), round(y * M), 0, 0, 0, 127, 40, row, 0, 0, x, y)


def grid(place, columns, rows, colour=lambda j: 1):
    out = []
    for i in range(columns):
        for j in range(rows):
            a, b, c, d = (corner(*place(i + k, j + n), colour(j)) for k, n in ((0, 0), (1, 0), (1, 1), (0, 1)))
            out += [a, b, c, a, c, d]
    return out


def area(corners, row=1):
    t = [corners[i:i + 3] for i in range(0, len(corners), 3) if corners[i][7] == row]
    return sum(abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) for a, b, c in t) / 2 / M ** 2


def same(a, b, k):
    return abs(a - b) <= k * b


flat = grid(lambda i, j: (i * 0.02, j * 0.02), 10, 10)
less = lighter(flat, 0.006)
assert len(less) < len(flat) / 10 and same(area(less), area(flat), 0.01), len(less)

# A closed row of stitches must not fill up.
ring = grid(lambda i, j: tuple((0.05 + 0.006 * j) * f(2 * math.pi * (i % 96) / 96) for f in (math.cos, math.sin)), 96, 1)
less = lighter(ring, 0.006)
assert len(less) < len(ring) and same(area(less), area(ring), 0.15), (len(less), area(less), area(ring))

# A narrow stripe keeps its width.
striped = grid(lambda i, j: (i * 0.02, j * 0.01), 10, 12, lambda j: 2 if j == 5 else 1)
less = lighter(striped, 0.006)
assert len(less) < len(striped) / 3 and same(area(less, 2), area(striped, 2), 0.05), (len(less), area(less, 2))

# Nothing moves where there is no room.
bump = grid(lambda i, j: (i * 0.02 + 0.002 * (j % 2), j * 0.02), 6, 6)
assert len(lighter(bump, 0.006, {(0, c[:3]): 0 for c in bump})) >= len(lighter(bump, 0.006))
print("PASS")

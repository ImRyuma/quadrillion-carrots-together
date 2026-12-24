"""The fast ways of assets/avatar against the plain ones: blender -b --factory-startup --python-exit-code 1 -P harness/test_clay.py"""
import os
import sys
import tempfile

import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "avatar"))
import clay  # noqa: E402
import shapes  # noqa: E402

rng = np.random.default_rng(1)

# Rays cast by geometry nodes hit what BVHTree's do, quads folded the same way.
parts = [shapes.ball((x, 0, 0), (0.1, 0.07, 0.12), 14, 9, "fur") for x in (0, 0.15)]
at, ways = rng.uniform(-0.25, 0.25, (4000, 3)).astype(np.float32), rng.normal(size=(4000, 3)).astype(np.float32)
tree = shapes.bvh(*parts)
for reach in (0.1, 1000.0):
    old = np.array([np.inf if (d := tree.ray_cast(Vector(p), Vector(w), reach)[3]) is None else d for p, w in zip(at.tolist(), ways.tolist())])
    with shapes.Target(*shapes.joined(*parts)) as target:
        new = target.far(at, ways, reach)
    assert (np.isinf(old) == np.isinf(new)).all() and np.isfinite(old).any() and np.abs(old - new)[np.isfinite(old)].max() < 1e-5

# The directions around a normal are those of Vector.orthogonal.
for n in [Vector(v).normalized() for v in ((1, 0, 0), (0, -1, 0), (0, 0, 1), *rng.normal(size=(50, 3)).tolist())]:
    t = n.orthogonal().normalized()
    assert np.abs(np.array([t * x + n.cross(t) * y + n * z for x, y, z in shapes.RAYS]) - shapes.ways_out([n])[0]).max() < 1e-5

# Triangles that lie over one another, looked for among neighbours only.
uv = (rng.uniform(0, 1, (400, 1, 2)) + rng.uniform(-0.05, 0.05, (400, 3, 2)))
inside = lambda p, t: min(k := [np.cross(t[i - 2] - t[i], p - t[i]) / np.cross(t[1] - t[0], t[2] - t[0]) for i in range(3)]) > 1e-3 and max(k) < 1
plain = {frozenset((i, j)) for i in range(400) for p in (uv[i].mean(0), *(uv[i].mean(0) * 0.3 + uv[i] * 0.7)) for j in range(400) if i != j and inside(p, uv[j])}
assert plain == {frozenset((i, j)) for i, them in clay.overlaps(uv).items() for j in them} and plain

# What is kept depends on all that went into it.
with tempfile.TemporaryDirectory() as shapes.STORE:
    made = []
    make = lambda k: lambda: made.append(k) or [k]
    assert shapes.kept(make(1), Vector((1, 2, 3)), at) == shapes.kept(make(2), Vector((1, 2, 3)), at) == [1]
    at[7, 1] += 1e-6
    assert shapes.kept(make(3), Vector((1, 2, 3)), at) == [3] and shapes.kept(make(4), Vector((1, 2, 4)), at) == [4] and made == [1, 3, 4]
print("PASS")

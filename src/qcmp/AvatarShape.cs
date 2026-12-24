namespace Qcmp;

/// <summary>
/// How much room a dressed animal takes, measured on its meshes: what its arms have to stay out of (AvatarPose.KeepClear).
/// No game calls here: harness/avatarcheck compiles this file.
/// </summary>
internal sealed class AvatarShape
{
    public const float Lowest = 0.2f, Slice = 0.025f;
    public const int Slices = 30;

    /// <summary>By height above the feet: how far body and clothes reach to the sides, to the front and to the back.</summary>
    public readonly float[] Side = new float[Slices], Front = new float[Slices], Back = new float[Slices];
    /// <summary>How thick a leg is with what it wears.</summary>
    public readonly float Leg;
    /// <summary>Points all over the head with its hair and hat, from its joint, the lowest first.</summary>
    public readonly Vec3[] Head;
    /// <summary>How far from its joint the head reaches.</summary>
    public readonly float HeadSize;
    /// <summary>In degrees, how far head and tail turn before they sink into the clothes: down, and down, up, aside and rolled.</summary>
    public readonly float HeadDown, TailDown, TailUp, TailAside, TailRoll;
    /// <summary>What sways (AvatarSway), tail, left and right ear: its joint, from the feet or from the neck, and its tip from there.</summary>
    public readonly (Vec3 Joint, Vec3 Tip)[] Swings;
    public readonly Vec3 Neck;
    /// <summary>How far the sole reaches from under the hip.</summary>
    public readonly float SoleSide, SoleBack, SoleFront;
    /// <summary>For each ball of AvatarPose.Limb, how deep it is in body, head and leg when the arm hangs as it was made: cloth gives that much.</summary>
    public readonly (float Body, float Head, float Leg)[] Touch = new (float, float, float)[AvatarPose.Limb.Length];

    public AvatarShape(AvatarData data, Look look)
    {
        var animal = data.Animals[look.Model];
        float leg = 0, soleSide = 0, soleBack = 0, soleFront = 0;
        foreach (var p in animal.Pieces)
        {
            var (name, _, at) = animal.Joints[p.Joint];
            if (name is not ("Body" or "Skirt" or "LegL") || !look.Shows(p, animal.Covers)) continue;
            var (v, triangles) = (data.Meshes[p.Mesh].Vertices, data.Meshes[p.Mesh].Triangles);
            for (int i = 0; i < triangles.Length; i++)
            {
                // Along each edge, as corners alone may be further apart than the slices are thick.
                int a = triangles[i] * 3, b = triangles[i % 3 == 2 ? i - 2 : i + 1] * 3;
                int steps = 1 + (int)(MathF.Abs(v[a + 1] - v[b + 1]) / (Slice / 2));
                for (int n = 0; n < steps; n++) Take(name, at.Y, Mix(v[a], v[b], n / (float)steps), Mix(v[a + 1], v[b + 1], n / (float)steps), Mix(v[a + 2], v[b + 2], n / (float)steps));
            }
        }

        void Take(string name, float up, float x, float y, float z)
        {
            (x, y) = (MathF.Abs(x), y + up);
            if (name == "LegL")
            {
                if (y < 0.012f) (soleSide, soleBack, soleFront) = (MathF.Max(soleSide, x), MathF.Max(soleBack, -z), MathF.Max(soleFront, z));
                if (y is > 0.22f and < 0.42f) leg = MathF.Max(leg, x); // the legs' joints are in their middle
                return;
            }
            int k = (int)((y - Lowest) / Slice);
            if (k is < 0 or >= Slices || y > 0.90f) return; // the collar is above where an arm gets
            // Only what is well to a side says how wide it is there, so that a bow on the back doesn't make it wider.
            // Wider than this above the belly is a cape: it hangs over the arms, which would else stick out sideways.
            if (x > MathF.Abs(z)) Side[k] = MathF.Max(Side[k], y > 0.64f ? MathF.Min(x, 0.30f) : x);
            else if (z > 0) Front[k] = MathF.Max(Front[k], z);
            else if (x < 0.12f) Back[k] = MathF.Max(Back[k], MathF.Min(-z, 0.30f));
        }
        Leg = leg;
        (SoleSide, SoleBack, SoleFront) = (soleSide, soleBack, soleFront);

        Vec3 neck = animal.Joints[Array.FindIndex(animal.Joints, j => j.Name == "Head")].At, rump = animal.Joints[Array.FindIndex(animal.Joints, j => j.Name == "Tail")].At;
        Head = On("Head", 0.03f);
        Array.Sort(Head, (a, b) => a.Y.CompareTo(b.Y));
        HeadSize = Head.Max(Length);
        var tail = On("Tail", 0.02f).Where(p => Length(p) > 0.09f).ToArray();
        HeadDown = Free(Head.Where(p => p.Y < 0.05f).ToArray(), neck, a => new Vec3(a, 0, 0), 70, 0.015f);
        TailDown = Free(tail, rump, a => new Vec3(-a, 0, 0), 40);
        TailUp = Free(tail, rump, a => new Vec3(a, 0, 0), 40);
        TailAside = MathF.Min(Free(tail, rump, a => new Vec3(0, a, 0), 40), Free(tail, rump, a => new Vec3(0, -a, 0), 40));
        TailRoll = MathF.Min(Free(tail, rump, a => new Vec3(0, 0, a), 40), Free(tail, rump, a => new Vec3(0, 0, -a), 40));
        Neck = neck;
        Swings = [.. new[] { "Tail", "EarL", "EarR" }.Select(name => (animal.Joints.First(j => j.Name == name).At, On(name, 0.02f).MaxBy(Length)))];

        var made = new AvatarPose { Skirt = 1 };
        for (int k = 0; k < Touch.Length; k++)
        {
            var (at, radius, inwards) = AvatarPose.Limb[k];
            var p = new Vec3(AvatarPose.Shoulder.X + AvatarPose.Paw.X * at - inwards, AvatarPose.Shoulder.Y + AvatarPose.Paw.Y * at, AvatarPose.Shoulder.Z + AvatarPose.Paw.Z * at);
            Touch[k] = (made.InBody(this, p, radius).Depth, made.InHead(this, p, radius).Depth, made.InLeg(this, p, radius, false).Depth);
        }

        Vec3[] On(string joint, float cell) => Spread(animal.Pieces.Where(p => animal.Joints[p.Joint].Name == joint && look.Shows(p, animal.Covers)).Select(p => (data.Meshes[p.Mesh], p.Mirrored)), cell);

        // The turn at which the first point goes that much deeper into body or skirt (a tail: or head) than it is anyway.
        float Free(Vec3[] points, Vec3 joint, Func<float, Vec3> turn, float most, float deeper = 0.003f)
        {
            var pose = new AvatarPose { Skirt = 1 };
            float Deep(Vec3 p)
            {
                p = new Vec3(p.X + joint.X, p.Y + joint.Y, p.Z + joint.Z);
                float depth = pose.InBody(this, p, 0).Depth;
                return points == tail && p.Y > 0.85f ? MathF.Max(depth, pose.InHead(this, p, 0.03f).Depth) : depth;
            }
            var rest = points.Select(Deep).ToArray();
            for (float a = 2; a <= most; a += 2)
            {
                var t = turn(a);
                var q = Unity.Euler(t.X, t.Y, t.Z);
                for (int i = 0; i < points.Length; i++)
                    if (Deep(AvatarPose.Turn(q, points[i])) > rest[i] + deeper) return a - 2;
            }
            return most;
        }
    }

    /// <summary>The first of the head's points that is at least this high.</summary>
    public int HeadFrom(float y)
    {
        int from = 0, to = Head.Length;
        while (from < to)
        {
            int middle = (from + to) / 2;
            if (Head[middle].Y < y) from = middle + 1;
            else to = middle;
        }
        return from;
    }

    /// <summary>Points all over the surface of some meshes, one in every cell of that size.</summary>
    public static Vec3[] Spread(IEnumerable<(AvatarData.Mesh Mesh, bool Mirrored)> parts, float cell)
    {
        var points = new Dictionary<(int, int, int), Vec3>();
        foreach (var (m, mirrored) in parts)
        {
            Vec3 Of(float[] v, int i) => new(mirrored ? -v[i * 3] : v[i * 3], v[i * 3 + 1], v[i * 3 + 2]);
            for (int t = 0; t < m.Triangles.Length; t += 3)
            {
                var (i, j, k) = (m.Triangles[t], m.Triangles[t + 1], m.Triangles[t + 2]);
                Vec3 a = Of(m.Vertices, i), b = Of(m.Vertices, j), c = Of(m.Vertices, k);
                int n = 1 + (int)(MathF.Max(a.DistanceTo(b), MathF.Max(b.DistanceTo(c), c.DistanceTo(a))) / cell);
                for (int u = 0; u <= n; u++)
                    for (int v = 0; u + v <= n; v++)
                    {
                        float x = u / (float)n, y = v / (float)n;
                        var p = new Vec3(a.X + (b.X - a.X) * x + (c.X - a.X) * y, a.Y + (b.Y - a.Y) * x + (c.Y - a.Y) * y, a.Z + (b.Z - a.Z) * x + (c.Z - a.Z) * y);
                        points.TryAdd(((int)MathF.Floor(p.X / cell), (int)MathF.Floor(p.Y / cell), (int)MathF.Floor(p.Z / cell)), p);
                    }
            }
        }
        return [.. points.Values];
    }

    private static float Length(Vec3 v) => v.DistanceTo(default);

    private static float Mix(float a, float b, float k) => a + (b - a) * k;
}

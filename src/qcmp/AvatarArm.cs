namespace Qcmp;

/// <summary>
/// The elbow. An arm is one mesh from shoulder to paw, so a bent one is another mesh, as for the knee (AvatarLeg): the
/// forearm turns forwards in steps, and each step is made when first needed and shared by all avatars (AvatarModel.Bend).
/// All in the right arm's space, hanging from its shoulder; the left one mirrors it. No game calls here: harness/avatarcheck
/// compiles this file.
/// </summary>
internal static class AvatarArm
{
    public const int Steps = 57;                 // the last one: 140 degrees
    public const float Degrees = 2.5f;           // of the elbow, a step
    public const float Elbow = 0.47f;            // where along the arm (1 = the paw)
    private const float Soft = 0.085f;           // how far above and below the bend is spread, metres
    private const float Deg = 180f / MathF.PI;

    private static readonly float Length = MathF.Sqrt(Dot(AvatarPose.Paw, AvatarPose.Paw));
    /// <summary>Along the arm; forwards, which is where the forearm goes; and what it turns around.</summary>
    private static readonly Vec3 Along = Times(AvatarPose.Paw, 1 / Length), Ahead = Unit(Less(new Vec3(0, 0, 1), Times(Along, Along.Z))), Axis = Cross(Along, Ahead);
    /// <summary>By step: where the paw is, along and ahead.</summary>
    private static readonly (float U, float F)[] Paws = [.. Enumerable.Range(0, Steps).Select(s => Middle(Length, s * Degrees))];

    /// <summary>How far the arm is turned at a distance from the shoulder, in degrees.</summary>
    private static float Turned(float along, float elbow)
    {
        float t = Math.Clamp((along - (Elbow * Length - Soft)) / (2 * Soft), 0f, 1f);
        return elbow * t * t * (3 - 2 * t);
    }

    /// <summary>Where the middle of the arm is at that distance, once bent.</summary>
    private static (float U, float F) Middle(float along, float elbow)
    {
        float start = Elbow * Length - Soft;
        if (along <= start) return (along, 0);
        float u = start, f = 0, bent = MathF.Min(along, start + 2 * Soft);
        const int parts = 24;
        float d = (bent - start) / parts;
        for (int i = 0; i < parts; i++)
        {
            var (s, c) = MathF.SinCos(Turned(start + (i + 0.5f) * d, elbow) / Deg);
            (u, f) = (u + c * d, f + s * d);
        }
        var (sin, cos) = MathF.SinCos(elbow / Deg);
        return (u + cos * (along - bent), f + sin * (along - bent));
    }

    public static int Step(float elbow) => Math.Clamp((int)MathF.Round(elbow / Degrees), 0, Steps - 1);

    private static (float U, float F) PawOf(float elbow)
    {
        float at = Math.Clamp(elbow / Degrees, 0, Steps - 1.001f);
        var (a, b) = (Paws[(int)at], Paws[(int)at + 1]);
        return (a.U + (b.U - a.U) * (at - (int)at), a.F + (b.F - a.F) * (at - (int)at));
    }

    /// <summary>Where a point of the straight arm goes.</summary>
    public static Vec3 Bent(Vec3 p, float elbow)
    {
        float along = Dot(p, Along), ahead = Dot(p, Ahead), aside = Dot(p, Axis);
        // In the crook, cloth is squeezed rather than turned inside out: no further in than the bend is round.
        float round = (Turned(along + 0.004f, elbow) - Turned(along - 0.004f, elbow)) / 0.008f / Deg;
        if (round > 1) ahead = MathF.Min(ahead, 0.85f / round);
        var (u, f) = Middle(along, elbow);
        var (s, c) = MathF.SinCos(Turned(along, elbow) / Deg);
        return Add(Add(Times(Along, u - ahead * s), Times(Ahead, f + ahead * c)), Times(Axis, aside));
    }

    /// <summary>Where the middle of the paw is, from the shoulder, in the arm's space.</summary>
    public static Vec3 Paw(float elbow, bool left)
    {
        var (u, f) = PawOf(elbow);
        return Mirrored(Add(Times(Along, u), Times(Ahead, f)), left);
    }

    public const int ThumbSteps = 10; // the last one: all the way out

    /// <summary>The mesh's corners and normals with the arm bent and the thumb that many steps out. left: it is made for the left side.</summary>
    public static (float[] Vertices, float[] Normals) Bend(AvatarData.Mesh mesh, int step, bool left, int thumb = 0)
    {
        float elbow = step * Degrees;
        var (v, n) = ((float[])mesh.Vertices.Clone(), (float[])mesh.Normals.Clone());
        if (thumb > 0 && mesh.ThumbOut is { } o)
            for (int i = 0; i < o.Corners.Length; i++)
            {
                int c = o.Corners[i] * 3;
                float k = thumb / (float)ThumbSteps;
                var p = Vec3.Lerp(new Vec3(v[c], v[c + 1], v[c + 2]), o.Places[i], k);
                var normal = Vec3.Lerp(new Vec3(n[c], n[c + 1], n[c + 2]), o.Normals[i], k);
                normal = Dot(normal, normal) < 1e-4f ? o.Normals[i] : Unit(normal);
                (v[c], v[c + 1], v[c + 2], n[c], n[c + 1], n[c + 2]) = (p.X, p.Y, p.Z, normal.X, normal.Y, normal.Z);
            }
        for (int i = 0; i < v.Length; i += 3)
        {
            var p = Mirrored(new Vec3(v[i], v[i + 1], v[i + 2]), left);
            var normal = Mirrored(new Vec3(n[i], n[i + 1], n[i + 2]), left);
            normal = Mirrored(AvatarPose.Turn(Around(Axis, Turned(Dot(p, Along), elbow), false), normal), left);
            p = Mirrored(Bent(p, elbow), left);
            (v[i], v[i + 1], v[i + 2], n[i], n[i + 1], n[i + 2]) = (p.X, p.Y, p.Z, normal.X, normal.Y, normal.Z);
        }
        return (v, n);
    }

    /// <summary>
    /// Bends and turns an arm so that its paw is at a point, from the shoulder; as near as it gets, if that is out of reach.
    /// The elbow goes towards pole, which is given for the right arm.
    /// </summary>
    public static (Quat Arm, float Elbow) Reach(Vec3 to, bool left, Vec3 pole)
    {
        to = Mirrored(to, left);
        float far = MathF.Sqrt(Dot(to, to));
        if (far < 0.02f) (to, far) = (new Vec3(0, 0, 0.02f), 0.02f);
        // The more it is bent, the nearer the paw.
        int step = 0;
        static float Far(int s) => MathF.Sqrt(Paws[s].U * Paws[s].U + Paws[s].F * Paws[s].F);
        while (step < Steps - 2 && Far(step + 1) > far) step++;
        float near = Far(step + 1), most = Far(step);
        float elbow = (step + Math.Clamp((most - far) / MathF.Max(1e-5f, most - near), 0, 1)) * Degrees;
        // Brings the line from shoulder to paw onto the point, and the elbow's side of it towards the pole.
        var (u, f) = PawOf(elbow);
        var a1 = Unit(Add(Times(Along, u), Times(Ahead, f)));
        var a2 = Unit(Add(Times(Along, f), Times(Ahead, -u)));
        var b1 = Times(to, 1 / far);
        var b2 = Less(pole, Times(b1, Dot(pole, b1)));
        if (Dot(b2, b2) < 1e-4f) b2 = Less(new Vec3(1, 0, 0), Times(b1, b1.X));
        b2 = Unit(b2);
        return (MirroredTurn(Basis(a1, a2, b1, b2), left), elbow);
    }

    /// <summary>How the arm is turned for its forearm to go one way and the back of its paw to face another, as nearly as can be.</summary>
    public static Quat Forearm(Vec3 along, Vec3 back, float elbow, bool left)
    {
        (along, back) = (Unit(Mirrored(along, left)), Mirrored(back, left));
        var thumb = Cross(along, back); // on the side the elbow bends to
        thumb = Dot(thumb, thumb) < 1e-4f ? Cross(along, new Vec3(along.Y, along.Z, along.X)) : thumb;
        var (s, c) = MathF.SinCos(elbow / Deg);
        return MirroredTurn(Basis(Add(Times(Along, c), Times(Ahead, s)), Add(Times(Along, -s), Times(Ahead, c)), along, Unit(thumb)), left);
    }

    /// <summary>The same with an elbow that there is a mesh for (figure: straight): the paw stays in its direction.</summary>
    public static (Quat Arm, float Elbow) Settled(Quat arm, float elbow, bool left, bool figure)
    {
        float made = figure ? 0 : Step(elbow) * Degrees;
        var ((u, f), (u1, f1)) = (PawOf(elbow), PawOf(made));
        return (Times(arm, Around(Axis, (MathF.Atan2(f, u) - MathF.Atan2(f1, u1)) * Deg, left)), made);
    }

    // ---------------------------------------------------------------- turns

    private static Vec3 Mirrored(Vec3 v, bool left) => left ? new Vec3(-v.X, v.Y, v.Z) : v;
    private static Quat MirroredTurn(Quat q, bool left) => left ? new Quat(q.X, -q.Y, -q.Z, q.W) : q;

    /// <summary>Degrees around an axis of length 1.</summary>
    public static Quat Around(Vec3 axis, float angle, bool left = false)
    {
        var (s, c) = MathF.SinCos(angle / Deg / 2);
        return MirroredTurn(new Quat(axis.X * s, axis.Y * s, axis.Z * s, c), left);
    }

    /// <summary>The turn whose axis is this vector's direction and whose angle, in degrees, is its length.</summary>
    public static Quat By(Vec3 turn) => MathF.Sqrt(Dot(turn, turn)) is > 1e-5f and var a ? Around(Times(turn, 1 / a), a) : new Quat(0, 0, 0, 1);

    /// <summary>The other way around, the short way.</summary>
    public static Vec3 Turned(Quat q)
    {
        if (q.W < 0) q = new Quat(-q.X, -q.Y, -q.Z, -q.W);
        float s = MathF.Sqrt(q.X * q.X + q.Y * q.Y + q.Z * q.Z);
        return s < 1e-6f ? default : Times(new Vec3(q.X, q.Y, q.Z), 2 * MathF.Atan2(s, q.W) * Deg / s);
    }

    public static Quat Back(Quat q) => new(-q.X, -q.Y, -q.Z, q.W);

    public static Quat Times(Quat a, Quat b) => new(
        a.W * b.X + a.X * b.W + a.Y * b.Z - a.Z * b.Y, a.W * b.Y - a.X * b.Z + a.Y * b.W + a.Z * b.X,
        a.W * b.Z + a.X * b.Y - a.Y * b.X + a.Z * b.W, a.W * b.W - a.X * b.X - a.Y * b.Y - a.Z * b.Z);

    /// <summary>From a to b the short way.</summary>
    public static Quat Mix(Quat a, Quat b, float k) => Times(By(Times(Turned(Times(b, Back(a))), k)), a);

    /// <summary>The turn that takes two directions, square to each other, to two others.</summary>
    private static Quat Basis(Vec3 a1, Vec3 a2, Vec3 b1, Vec3 b2)
    {
        Vec3 a3 = Cross(a1, a2), b3 = Cross(b1, b2);
        // The matrix b * a transposed, as a quaternion.
        float M(Func<Vec3, float> row, Func<Vec3, float> column) => row(b1) * column(a1) + row(b2) * column(a2) + row(b3) * column(a3);
        float X(Vec3 v) => v.X;
        float Y(Vec3 v) => v.Y;
        float Z(Vec3 v) => v.Z;
        float xx = M(X, X), yy = M(Y, Y), zz = M(Z, Z), yz = M(Y, Z), zy = M(Z, Y), xz = M(X, Z), zx = M(Z, X), xy = M(X, Y), yx = M(Y, X), t = xx + yy + zz;
        var q = t > 0 ? new Quat(zy - yz, xz - zx, yx - xy, t + 1)
            : xx >= yy && xx >= zz ? new Quat(1 + xx - yy - zz, yx + xy, xz + zx, zy - yz)
            : yy >= zz ? new Quat(yx + xy, 1 + yy - xx - zz, zy + yz, xz - zx)
            : new Quat(xz + zx, zy + yz, 1 + zz - xx - yy, yx - xy);
        float n = 1 / MathF.Sqrt(q.X * q.X + q.Y * q.Y + q.Z * q.Z + q.W * q.W);
        return new Quat(q.X * n, q.Y * n, q.Z * n, q.W * n);
    }

    /// <summary>As Unity.Euler takes them.</summary>
    public static Vec3 Euler(Quat q)
    {
        float sin = Math.Clamp(2 * (q.W * q.X - q.Y * q.Z), -1, 1);
        if (MathF.Abs(sin) > 0.9999f) return new Vec3(MathF.CopySign(90, sin), 2 * MathF.Atan2(q.Y, q.W) * Deg, 0);
        return new Vec3(MathF.Asin(sin) * Deg, MathF.Atan2(2 * (q.X * q.Z + q.W * q.Y), 1 - 2 * (q.X * q.X + q.Y * q.Y)) * Deg,
            MathF.Atan2(2 * (q.X * q.Y + q.W * q.Z), 1 - 2 * (q.X * q.X + q.Z * q.Z)) * Deg);
    }

    private static float Dot(Vec3 a, Vec3 b) => a.X * b.X + a.Y * b.Y + a.Z * b.Z;
    private static Vec3 Cross(Vec3 a, Vec3 b) => new(a.Y * b.Z - a.Z * b.Y, a.Z * b.X - a.X * b.Z, a.X * b.Y - a.Y * b.X);
    private static Vec3 Add(Vec3 a, Vec3 b) => new(a.X + b.X, a.Y + b.Y, a.Z + b.Z);
    private static Vec3 Less(Vec3 a, Vec3 b) => new(a.X - b.X, a.Y - b.Y, a.Z - b.Z);
    private static Vec3 Times(Vec3 a, float k) => new(a.X * k, a.Y * k, a.Z * k);
    private static Vec3 Unit(Vec3 a) => Times(a, 1 / MathF.Sqrt(Dot(a, a)));
}

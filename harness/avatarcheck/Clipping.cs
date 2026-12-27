using System.Collections.Concurrent;
using System.Numerics;
using Qcmp;

/// <summary>
/// How deep the parts of a dressed animal sink into one another, over every animation from start to end:
///   dotnet run -c Release --project harness/avatarcheck -- --clip [model...]
/// Parts on one joint don't move against each other, so what is measured is joint against joint: each vertex of one in the
/// solid of the other. Where a limb goes into its socket is left out, and so is what is buried when standing still.
/// </summary>
internal sealed class Clipping(AvatarData data)
{
    private const float Cell = 0.007f, Band = 0.028f;
    private const float Step = 1 / 20f; // seconds between two frames looked at

    /// <summary>How far a point is from the surface of some meshes, below 0 inside.</summary>
    private sealed class Solid
    {
        private readonly Vector3 _min;
        private readonly int _x, _y, _z;
        private readonly float[] _far;

        public Solid(IEnumerable<(AvatarData.Mesh Mesh, bool Mirrored)> parts)
        {
            var tris = new List<(Vector3 A, Vector3 B, Vector3 C, Vector3 Na, Vector3 Nb, Vector3 Nc)>();
            foreach (var (m, mirrored) in parts)
            {
                Vector3 At(float[] v, int i) => new(mirrored ? -v[i * 3] : v[i * 3], v[i * 3 + 1], v[i * 3 + 2]);
                for (int t = 0; t < m.Triangles.Length; t += 3)
                {
                    var (a, b, c) = (m.Triangles[t], m.Triangles[t + 1], m.Triangles[t + 2]);
                    tris.Add((At(m.Vertices, a), At(m.Vertices, b), At(m.Vertices, c), At(m.Normals, a), At(m.Normals, b), At(m.Normals, c)));
                }
            }
            Vector3 lo = new(9), hi = new(-9);
            foreach (var t in tris) (lo, hi) = (Vector3.Min(lo, Vector3.Min(t.A, Vector3.Min(t.B, t.C))), Vector3.Max(hi, Vector3.Max(t.A, Vector3.Max(t.B, t.C))));
            _min = lo - new Vector3(Band + 2 * Cell);
            var size = (hi - _min + new Vector3(Band + 2 * Cell)) / Cell;
            (_x, _y, _z) = ((int)size.X + 1, (int)size.Y + 1, (int)size.Z + 1);
            _far = new float[_x * _y * _z];
            Array.Fill(_far, 9f);
            foreach (var t in tris)
            {
                var from = (Vector3.Min(t.A, Vector3.Min(t.B, t.C)) - new Vector3(Band) - _min) / Cell;
                var to = (Vector3.Max(t.A, Vector3.Max(t.B, t.C)) + new Vector3(Band) - _min) / Cell;
                for (int z = (int)from.Z; z <= to.Z; z++)
                    for (int y = (int)from.Y; y <= to.Y; y++)
                        for (int x = (int)from.X; x <= to.X; x++)
                        {
                            var p = _min + new Vector3(x, y, z) * Cell;
                            var (q, wb, wc) = Nearest(p, t.A, t.B, t.C);
                            float d = Vector3.Distance(p, q);
                            ref var f = ref _far[(z * _y + y) * _x + x];
                            if (d > Band || d >= MathF.Abs(f)) continue;
                            f = Vector3.Dot(p - q, t.Na * (1 - wb - wc) + t.Nb * wb + t.Nc * wc) < 0 ? -d : d;
                        }
            }
            // What can't be reached from outside without passing the surface is inside, whatever the nearest triangle says.
            var open = new bool[_far.Length];
            var next = new Queue<int>();
            next.Enqueue(0);
            open[0] = true;
            int[] steps = [1, -1, _x, -_x, _x * _y, -_x * _y];
            while (next.TryDequeue(out int i))
                foreach (int s in steps)
                    if (i + s is >= 0 and var j && j < _far.Length && !open[j] && (_far[j] > Cell || MathF.Abs(_far[j]) > 1.5f * Cell)) { open[j] = true; next.Enqueue(j); }
            var edge = new Queue<int>();
            for (int i = 0; i < _far.Length; i++)
            {
                if (open[i]) _far[i] = MathF.Abs(_far[i]);
                else if (_far[i] is > 1.5f * Cell and < 9) _far[i] = -_far[i];
                if (!open[i] && _far[i] < 0) edge.Enqueue(i);
            }
            while (edge.TryDequeue(out int i)) // further in: a cell deeper at each step
                foreach (int s in steps)
                    if (i + s is >= 0 and var j && j < _far.Length && !open[j] && _far[j] == 9f) { _far[j] = _far[i] - Cell * 0.8f; edge.Enqueue(j); }
            for (int i = 0; i < _far.Length; i++) if (_far[i] == 9f && !open[i]) _far[i] = 0;
        }

        /// <summary>Whether a ball is all outside of the box around this.</summary>
        public bool Beyond(Vector3 p, float radius) => Vector3.Distance(p, Vector3.Clamp(p, _min, _min + new Vector3(_x, _y, _z) * Cell)) > radius;

        public float At(Vector3 p)
        {
            p = (p - _min) / Cell;
            if (!(p.X >= 0 && p.Y >= 0 && p.Z >= 0 && p.X < _x - 1 && p.Y < _y - 1 && p.Z < _z - 1)) return 1;
            int x = (int)p.X, y = (int)p.Y, z = (int)p.Z, i = (z * _y + y) * _x + x;
            float u = p.X - x, v = p.Y - y, w = p.Z - z;
            float Row(int k) => _far[k] + (_far[k + 1] - _far[k]) * u;
            float Face(int k) => Row(k) + (Row(k + _x) - Row(k)) * v;
            return Face(i) + (Face(i + _x * _y) - Face(i)) * w;
        }

        private static (Vector3, float, float) Nearest(Vector3 p, Vector3 a, Vector3 b, Vector3 c)
        {
            Vector3 ab = b - a, ac = c - a, ap = p - a;
            float d1 = Vector3.Dot(ab, ap), d2 = Vector3.Dot(ac, ap);
            if (d1 <= 0 && d2 <= 0) return (a, 0, 0);
            var bp = p - b;
            float d3 = Vector3.Dot(ab, bp), d4 = Vector3.Dot(ac, bp);
            if (d3 >= 0 && d4 <= d3) return (b, 1, 0);
            float vc = d1 * d4 - d3 * d2;
            if (vc <= 0 && d1 >= 0 && d3 <= 0) return (a + ab * (d1 / (d1 - d3)), d1 / (d1 - d3), 0);
            var cp = p - c;
            float d5 = Vector3.Dot(ab, cp), d6 = Vector3.Dot(ac, cp);
            if (d6 >= 0 && d5 <= d6) return (c, 0, 1);
            float vb = d5 * d2 - d1 * d6;
            if (vb <= 0 && d2 >= 0 && d6 <= 0) return (a + ac * (d2 / (d2 - d6)), 0, d2 / (d2 - d6));
            float va = d3 * d6 - d5 * d4;
            if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) { float w = (d4 - d3) / (d4 - d3 + d5 - d6); return (b + (c - b) * w, 1 - w, w); }
            float n = 1 / (va + vb + vc);
            return (a + ab * (vb * n) + ac * (vc * n), vb * n, vc * n);
        }
    }

    private readonly record struct Frame(string Name, float Time, byte Emote, AvatarPose Pose);
    /// <summary>What one joint of a dressed animal carries. Key: which meshes.</summary>
    private sealed record Part(string Joint, string Key, Vector3[] Points, Lazy<Solid> Solid)
    {
        public readonly (Vector3, float) Ball = Clipping.Ball(Points);
    }

    /// <summary>One around all the points.</summary>
    private static (Vector3, float) Ball(Vector3[] points)
    {
        if (points.Length == 0) return default;
        var middle = (points.Aggregate(Vector3.Min) + points.Aggregate(Vector3.Max)) / 2;
        return (middle, points.Max(p => Vector3.Distance(p, middle)));
    }


    private readonly ConcurrentDictionary<string, Lazy<Part>> _parts = new();

    /// <summary>How far this joint's knee is bent (AvatarLeg), in coarser steps than in the game: each one takes memory.</summary>
    private static int Knee(float rise) => AvatarLeg.For(rise).Step / 5 * 5;
    private static int Elbow(float bent) => AvatarArm.Step(bent) / 3 * 3;
    private static int Knee(string joint, in AvatarPose p) => joint switch { "LegL" => Knee(p.RiseL), "LegR" => Knee(p.RiseR), "ArmL" => Elbow(p.ElbowL), "ArmR" => Elbow(p.ElbowR), _ => 0 };

    private static Vector3[] Bent(Vector3[] points, int knee, string joint)
    {
        if (knee == 0) return points;
        float[] flat = [.. points.SelectMany(p => new[] { p.X, p.Y, p.Z })];
        var mesh = new AvatarData.Mesh(flat, new float[flat.Length], [], [], [], [], [], 0);
        var v = joint.StartsWith("Arm") ? AvatarArm.Bend(mesh, knee, joint == "ArmL").Vertices : AvatarLeg.Bend(mesh, knee).Vertices;
        return [.. points.Select((_, i) => new Vector3(v[i * 3], v[i * 3 + 1], v[i * 3 + 2]))];
    }

    private static int Thumb(string joint, in AvatarPose p) => joint == "ArmR" ? (int)MathF.Round(p.Thumb * 2) * AvatarArm.ThumbSteps / 2 : 0;

    private Part Carried(Look look, string joint, int knee = 0, int thumb = 0)
    {
        var animal = data.Animals[look.Model];
        var on = animal.Pieces.Where(p => animal.Joints[p.Joint].Name == joint && look.Shows(p, animal.Covers) && p.Slot != 2).ToArray();
        string key = $"{joint} {string.Join(",", on.Select(p => p.Mesh + (p.Mirrored ? "m" : "")))} {knee} {thumb}";
        return _parts.GetOrAdd(key, _ => new(() =>
        {
            AvatarData.Mesh Mesh(AvatarData.Piece p)
            {
                var m = data.Meshes[p.Mesh];
                if (knee == 0 && thumb == 0) return m;
                var (v, n) = joint.StartsWith("Arm") ? AvatarArm.Bend(m, knee, joint == "ArmL" != p.Mirrored, thumb) : AvatarLeg.Bend(m, knee);
                return m with { Vertices = v, Normals = n };
            }
            return new Part(joint, key, [.. AvatarShape.Spread(on.Select(p => (Mesh(p), p.Mirrored)), 0.015f).Select(p => new Vector3(p.X, p.Y, p.Z))], new(() => new Solid(on.Select(p => (Mesh(p), p.Mirrored)))));
        })).Value;
    }

    private static Quaternion Q(Vec3 euler) => Unity.Euler(euler.X, euler.Y, euler.Z) is var q ? new(q.X, q.Y, q.Z, q.W) : default;

    /// <summary>From the joint's space to where the player stands. As RemoteAvatar.Apply does it.</summary>
    private Matrix4x4 Place(int model, string joint, in AvatarPose p) => Place(data, model, joint, p, coarse: true);

    public static Matrix4x4 Place(AvatarData data, int model, string joint, in AvatarPose p, bool coarse = false)
    {
        Vec3 at = data.Animals[model].Joints.First(j => j.Name == joint).At;
        Matrix4x4 M(Vec3 turn, Vector3 to) => Matrix4x4.CreateFromQuaternion(Q(turn)) * Matrix4x4.CreateTranslation(to);
        Matrix4x4 T(Quat turn, Vector3 to) => Matrix4x4.CreateFromQuaternion(new(turn.X, turn.Y, turn.Z, turn.W)) * Matrix4x4.CreateTranslation(to);
        float Slide(float rise) => coarse ? rise - AvatarLeg.Shorter[Knee(rise)] : AvatarLeg.For(rise).Slide;
        Vector3 v = new(at.X, at.Y, at.Z), riseL = new(0, Slide(p.RiseL), 0), riseR = new(0, Slide(p.RiseR), 0);
        var paw = AvatarArm.Paw(p.ElbowR, false);
        var body = M(p.Body, new(p.At.X, p.At.Y, p.At.Z));
        return joint switch
        {
            "Body" => body,
            "ArmL" => T(p.ArmL, v) * body, "ArmR" => T(p.ArmR, v) * body,
            "Grip" => T(p.Grip(), new(paw.X, paw.Y, paw.Z)) * T(p.ArmR, new(0.185f, 0.835f, 0)) * body,
            "Eyes" or "HappyEyes" or "SadEyes" => M(default, v) * M(p.Head, new(0, 0.93f, 0)) * body,
            "LegL" => M(p.LegL, v + riseL) * body, "LegR" => M(p.LegR, v + riseR) * body,
            "Head" => M(p.Head, v) * body, "Tail" => M(p.Tail, v) * body,
            "EarL" => M(p.EarL, v) * M(p.Head, new(0, 0.93f, 0)) * body, "EarR" => M(p.EarR, v) * M(p.Head, new(0, 0.93f, 0)) * body,
            "Skirt" => Matrix4x4.CreateScale(p.SkirtWidth, p.Skirt, p.SkirtWidth) * Matrix4x4.CreateTranslation(v) * body,
            _ => throw new ArgumentException(joint),
        };
    }

    private static readonly string[] Names = ["", "wave", "dance", "clap", "laugh", "sit", "sad", "thumbs up", "high five", "pat", "hug", "give", "patted"];

    private static IEnumerable<Frame> Emote(byte e, float crown, float step = Step)
    {
        var still = AvatarPose.Moving(new AvatarMotion { Tool = 255 });
        for (float t = 0; t < (AvatarPose.Loops(e) ? 8 : AvatarPose.Seconds(e)); t += step) yield return new(Names[e], t, e, still.With(e, t, crown, false));
    }

    private static List<Frame> Frames(float crown, float step = Step)
    {
        var all = new List<Frame>();
        void Cycle(string name, AvatarMotion m, float seconds = 4)
        {
            for (float t = 0; t < seconds; t += step)
            {
                m.Time = t * 2.9f; // the slow sways of standing still, all of them in the time there is
                m.Phase = t * AvatarPose.Pace(m.Speed);
                m.UseTime = t;
                all.Add(new(name, t, 0, AvatarPose.Moving(m)));
            }
        }
        Cycle("idle", new() { Tool = 255 });
        Cycle("walk", new() { Tool = 255, Speed = 3 });
        Cycle("backwards", new() { Tool = 255, Speed = 3, Way = -1 }, 2);
        foreach (int to in (int[])[-1, 1])
        {
            Cycle("sideways", new() { Tool = 255, Speed = 3, FeetL = 90 * to, FeetR = 90 * to }, 2);
            Cycle("aslant", new() { Tool = 255, Speed = 8, FeetL = 45 * to, FeetR = 45 * to }, 2);
            Cycle("turned", new() { Tool = 255, FeetL = 60 * to, FeetR = 60 * to }, 2);
        }
        Cycle("sprint", new() { Tool = 255, Speed = 8 }, 2);
        Cycle("crouch", new() { Tool = 255, Crouch = 1 });
        Cycle("crouched walk", new() { Tool = 255, Crouch = 1, Speed = 2 });
        Cycle("jump", new() { Tool = 255, Air = 1 }, 2);
        Cycle("rising", new() { Tool = 255, Air = 1, Rise = 1 }, 2);
        Cycle("falling", new() { Tool = 255, Air = 1, Rise = -1 }, 2);
        Cycle("landing", new() { Tool = 255, Land = 1 }, 2);
        for (float k = 0; k < 1; k += 0.1f) Cycle("taking off", new() { Tool = 255, Air = k, Speed = 6 }, 1);
        foreach (float pitch in (float[])[-70, -35, 0, 35, 70])
        {
            Cycle($"looking {-pitch}", new() { Tool = 255, Pitch = pitch }, 2);
            Cycle($"tool, looking {-pitch}", new() { Tool = 1, Holding = true, Pitch = pitch, Speed = 3 }, 2);
            Cycle($"digging, looking {-pitch}", new() { Tool = 1, Holding = true, Pitch = pitch, Use = 1 }, 1);
            Cycle($"pulling, looking {-pitch}", new() { Tool = 0, Pitch = pitch, Use = 1 }, 1);
        }
        // Ears and tail swung as far as they get, each way (AvatarSway): standing and at a run.
        var ways = from x in new[] { -1, 0, 1 } from y in new[] { -1, 0, 1 } from z in new[] { -1, 0, 1 } where x != 0 || y != 0 || z != 0 select Vector3.Normalize(new(x, y, z));
        foreach (var (way, k) in ways.Select((w, k) => (w, k)))
            foreach (float speed in new[] { 0f, 8f })
            {
                var p = AvatarPose.Moving(new AvatarMotion { Tool = 255, Speed = speed });
                p.Tail = new Vec3(p.Tail.X + way.X * AvatarSway.TailMost, p.Tail.Y + way.Y * AvatarSway.TailMost, way.Z * AvatarSway.TailMost);
                p.EarL = p.EarR = new Vec3(way.X * AvatarSway.EarMost, way.Y * AvatarSway.EarMost, way.Z * AvatarSway.EarMost);
                all.Add(new("swinging", k * step, 0, p));
            }
        for (byte e = 1; e <= AvatarPose.Patted; e++) all.AddRange(Emote(e, crown, step));
        return all;
    }

    // Moving part, solid, and the socket: how far around the moving part's joint it is no wonder that they meet.
    private static readonly (string Moving, string Solid, float Socket)[] Pairs =
    [
        ("ArmR", "Body", 0.19f), ("ArmL", "Body", 0.19f), ("ArmR", "Skirt", 0), ("ArmL", "Skirt", 0), ("ArmR", "Head", 0), ("ArmL", "Head", 0),
        ("ArmR", "ArmL", 0), ("ArmR", "LegR", 0), ("ArmR", "LegL", 0), ("ArmL", "LegL", 0), ("Head", "Body", 0.20f), ("Head", "ArmR", 0), ("Head", "ArmL", 0), ("Tail", "Body", 0.09f), ("Tail", "Skirt", 0.13f),
        ("Tail", "Head", 0), ("Tail", "LegL", 0), ("LegL", "LegR", 0.12f), ("EarL", "Head", 0), ("EarR", "Head", 0),
    ];

    private sealed class Worst { public float Depth; public int Points; public string Where = ""; }

    private static void Note(ConcurrentDictionary<string, Worst> found, string key, float depth, int points, Func<string> where)
    {
        var w = found.GetOrAdd(key, _ => new());
        lock (w)
        {
            if (depth > w.Depth) (w.Depth, w.Where) = (depth, where());
            w.Points = Math.Max(w.Points, points);
        }
    }

    /// <summary>The deepest of the points in the solid, and how many are deeper than `least`.</summary>
    private static (float Depth, int Count, Vector3 Where) Sunk(Vector3[] points, Vector3 middle, float size, in Matrix4x4 place, Solid solid, in Matrix4x4 solidPlace, float least)
    {
        Matrix4x4.Invert(solidPlace, out var back);
        var m = place * back;
        (float depth, int count, Vector3 where) = (0, 0, default);
        if (points.Length == 0 || solid.Beyond(Vector3.Transform(middle, m), size)) return default;
        foreach (var p in points)
        {
            float d = -solid.At(Vector3.Transform(p, m));
            if (d > least) count++;
            if (d > depth) (depth, where) = (d, Vector3.Transform(p, place));
        }
        return (depth, count, where);
    }

    /// <summary>
    /// That AvatarPose.KeepClear doesn't make an arm jump: how much further than in the pose it corrects a paw goes in a
    /// frame, at 60 a second. In metres, at most, and when.
    /// </summary>
    public (float Jump, string When) Smooth()
    {
        (float, string) worst = (0, "");
        var frames = Frames(0.55f, 1 / 60f);
        foreach (var look in Enumerable.Range(0, 8).SelectMany(m => Enumerable.Range(0, Look.Outfits((byte)m).Length).Select(o => new Look { Model = (byte)m, Outfit = (byte)o })))
        {
            var shape = new AvatarShape(data, look);
            Frame last = default;
            (Vec3 L, Vec3 R) was = default;
            AvatarPose.Kept turned = default;
            foreach (var f in frames)
            {
                var p = f.Pose;
                p.KeepClear(shape, ref turned, f.Name == last.Name && f.Time > last.Time ? 1 / 60f : 9);
                (Vec3 L, Vec3 R) paws = (p.PawAt(true), p.PawAt(false));
                if (f.Name == last.Name && f.Time > last.Time)
                    foreach (float more in new[] { paws.L.DistanceTo(was.L) - f.Pose.PawAt(true).DistanceTo(last.Pose.PawAt(true)), paws.R.DistanceTo(was.R) - f.Pose.PawAt(false).DistanceTo(last.Pose.PawAt(false)) })
                        if (more > worst.Item1) worst = (more, $"{Look.Models[look.Model]}, {Look.Outfits(look.Model)[look.Outfit]}, {f.Name} at {f.Time:F2} s");
                (last, was) = (f, paws);
            }
        }
        return worst;
    }

    /// <summary>
    /// In every outfit: the feet are on the ground, neither above nor in it, in all but the jumps and the leaps of a sprint;
    /// and the arms hang down when standing still, however wide the clothes are.
    /// </summary>
    public IEnumerable<(bool Ok, string What)> Stance()
    {
        (float Up, string When) high = (0, ""), deep = (0, "");
        (float Out, string Who) arms = default;
        foreach (var look in Enumerable.Range(0, 8).SelectMany(m => Enumerable.Range(0, Look.Outfits((byte)m).Length).Select(o => new Look { Model = (byte)m, Outfit = (byte)o })))
        {
            var shape = new AvatarShape(data, look);
            var legs = new[] { "LegL", "LegR" }.Select(j => (j, Carried(look, j).Points.Where(p => p.Y < -0.35f).ToArray())).ToArray();
            var bent = new Dictionary<(string, int), Vector3[]>();
            Vector3[] Sole(string leg, Vector3[] points, int knee) => bent.TryGetValue((leg, knee), out var made) ? made : bent[(leg, knee)] = Bent(points, knee, leg);
            string who = $"{Look.Models[look.Model]}, {Look.Outfits(look.Model)[look.Outfit]}";
            foreach (var f in Frames(0.55f))
            {
                if (f.Pose.Stand < 1) continue;
                var p = f.Pose;
                AvatarPose.Kept turned = default;
                p.KeepClear(shape, ref turned, 9);
                float low = legs.Min(l => { var at = Place(look.Model, l.j, p); return Sole(l.j, l.Item2, Knee(l.j, p)).Min(v => Vector3.Transform(v, at).Y); });
                if (low > high.Up && f.Name is not ("sprint" or "aslant" or "taking off")) high = (low, $"{who}, {f.Name} at {f.Time:F2} s"); // both leap
                if (low < deep.Up) deep = (low, $"{who}, {f.Name} at {f.Time:F2} s");
                if (f.Name == "idle" && MathF.Max(p.ArmR.Z, -p.ArmL.Z) is var z && z > arms.Out) arms = (z, who);
            }
        }
        yield return (high.Up < 0.025f && deep.Up > -0.02f, $"feet at most {high.Up * 1000:F0} mm above the ground ({high.When}) and {-deep.Up * 1000:F0} mm in it ({deep.When})");
        yield return (arms.Out < 6, $"standing still, arms at most {arms.Out:F1} degrees further out than they were made ({arms.Who})");
    }

    /// <summary>Prints what sinks in deeper than `least` metres, worst first. Returns how many combinations do.</summary>
    public int Run(byte[] models, float least)
    {
        var found = new ConcurrentDictionary<string, Worst>();
        var still = AvatarPose.Moving(new AvatarMotion { Tool = 255 });
        var looks = models.SelectMany(m => from h in Enumerable.Range(0, Look.Hairs(m).Length) from o in Enumerable.Range(0, Look.Outfits(m).Length) from a in Enumerable.Range(0, Look.Accessories(m).Length)
            select new Look { Model = m, Hair = (byte)h, Outfit = (byte)o, Accessory = (byte)a }).ToArray();
        float Crown(Look l) => data.Animals[l.Model] is var animal ? animal.Pieces.Where(p => l.Shows(p, animal.Covers)).Max(p => p.Crown) : 0;
        var done = new ConcurrentDictionary<string, bool>();
        long frames = 0;
        var shapes = looks.AsParallel().ToDictionary(l => l, l => new AvatarShape(data, l));
        AvatarShape Shape(Look l) => shapes[l];
        // The frames as RemoteAvatar shows them: each animation starts from standing still.
        Frame[] Shown(IEnumerable<Frame> of, Look l)
        {
            AvatarPose.Kept turned = default;
            string name = "";
            return [.. of.Select(f =>
            {
                var p = f.Pose;
                p.KeepClear(Shape(l), ref turned, f.Name == name ? Step : 9);
                name = f.Name;
                return f with { Pose = p };
            })];
        }
        Parallel.ForEach(looks, look =>
        {
            Frame[]? all = null;
            foreach (var (moving, into, socket) in Pairs)
            {
                Part a = Carried(look, moving), b = Carried(look, into);
                if (a.Points.Length == 0 || b.Points.Length == 0 || !done.TryAdd($"{look.Model} {a.Key} {b.Key} {(moving[0] == 'A' || into[0] == 'A' || moving == "Head" ? look : look with { Hair = 0, Accessory = 0 })}", true)) continue; // how the arms are held depends on all it wears
                // Buried when it stands as it was made, or in the socket: not counted.
                Matrix4x4 rest = Place(look.Model, moving, still with { ArmL = default, ArmR = default }), restB = Place(look.Model, into, still);
                Matrix4x4.Invert(restB, out var back);
                var free = a.Points.Where(p => p.Length() > socket && b.Solid.Value.At(Vector3.Transform(p, rest * back)) > -0.002f).ToArray();
                var bent = new Dictionary<int, (Vector3[] Points, (Vector3, float) Ball)>();
                foreach (var f in all ??= Shown(Frames(Crown(look)), look))
                {
                    Interlocked.Increment(ref frames);
                    var solid = Carried(look, into, Knee(into, f.Pose), Thumb(into, f.Pose)).Solid.Value;
                    int knee = Knee(moving, f.Pose);
                    if (!bent.TryGetValue(knee, out var made)) made = bent[knee] = (Bent(free, knee, moving), Ball(Bent(free, knee, moving)));
                    var (points, (middle, size)) = made;
                    var (depth, count, where) = Sunk(points, middle, size, Place(look.Model, moving, f.Pose), solid, Place(look.Model, into, f.Pose), least);
                    if (depth > least && moving[0] == 'A' && into[0] == 'L') // the shoulder's end and the top of a leg pulled up meet inside the body, where nobody sees them
                    {
                        Matrix4x4.Invert(Place(look.Model, "Body", f.Pose), out var toBody);
                        var arm = Place(look.Model, moving, f.Pose) * toBody;
                        (depth, count, where) = Sunk([.. free.Where(p => Carried(look, "Body").Solid.Value.At(Vector3.Transform(p, arm)) > -0.002f)], middle, size, Place(look.Model, moving, f.Pose), solid, Place(look.Model, into, f.Pose), least);
                    }
                    if (depth > least)
                        Note(found, $"{Look.Models[look.Model]}: {moving} in {into}, {f.Name}", depth, count, () => $"at {f.Time:F2} s, {where:F2}, {Look.Outfits(look.Model)[look.Outfit]}, {Look.Hairs(look.Model)[look.Hair]}, {Look.Accessories(look.Model)[look.Accessory]}");
                }
            }
        });
        // Two players, 1.2 m apart and face to face: a point (x, y, z) of one is (-x, y, 1.2 - z) for the other.
        var across = Matrix4x4.CreateRotationY(MathF.PI) * Matrix4x4.CreateTranslation(0, 0, 1.2f);
        string[] joints = ["ArmL", "ArmR", "Head", "Body", "Skirt", "LegL", "LegR"];
        foreach (var (e, other) in new (byte, byte)[] { (AvatarPose.HighFive, AvatarPose.HighFive), (AvatarPose.Pat, AvatarPose.Patted), (AvatarPose.Hug, AvatarPose.Hug), (AvatarPose.Give, 0) })
        {
            var pairs = from x in looks from y in looks
                where (x.Hair == 0 && x.Accessory == 0 || x.Outfit == 0) && (y.Hair == 0 && y.Accessory == 0 || y.Outfit == 0) && ((x.Hair + x.Accessory * 3 + y.Hair * 5 + y.Accessory + x.Outfit + y.Outfit) % 4 == 0 || x is { Hair: 0, Accessory: 0 } && y is { Hair: 0, Accessory: 0 })
                select (x, y);
            Parallel.ForEach(pairs, pair =>
            {
                var (x, y) = pair;
                var ours = Shown(Emote(e, Crown(x)), x);
                var theirs = Shown(other == 0 ? ours.Select(f => f with { Pose = still }) : Emote(other, Crown(y)), y);
                for (int i = 0; i < Math.Min(ours.Length, theirs.Length); i++)
                    foreach (var j in joints)
                        foreach (var k in joints)
                        {
                            Part a = Carried(x, j, Knee(j, ours[i].Pose), Thumb(j, ours[i].Pose)), b = Carried(y, k, Knee(k, theirs[i].Pose), Thumb(k, theirs[i].Pose));
                            if (a.Points.Length == 0 || b.Points.Length == 0) continue;
                            if (!done.TryAdd($"{e} {i} {x.Model} {y.Model} {a.Key} {b.Key} {(e == AvatarPose.Pat ? Crown(y) : 0)}", true)) continue;
                            Interlocked.Increment(ref frames);
                            var (depth, count, where) = Sunk(a.Points, a.Ball.Item1, a.Ball.Item2, Place(x.Model, j, ours[i].Pose), b.Solid.Value, Place(y.Model, k, theirs[i].Pose) * across, least);
                            if (depth > least)
                                Note(found, $"{Look.Models[x.Model]} and {Look.Models[y.Model]}, {Names[e]}: {j} in the other's {k}", depth, count, () => $"at {ours[i].Time:F2} s, {where:F2}, {Look.Outfits(x.Model)[x.Outfit]} / {Look.Outfits(y.Model)[y.Outfit]}, {Look.Hairs(x.Model)[x.Hair]} / {Look.Hairs(y.Model)[y.Hair]}, {Look.Accessories(x.Model)[x.Accessory]} / {Look.Accessories(y.Model)[y.Accessory]}");
                        }
            });
        }
        foreach (var (key, w) in found.OrderByDescending(f => f.Value.Depth)) Console.WriteLine($"{w.Depth * 1000,4:F0} mm {w.Points,5} points  {key}: {w.Where}");
        Console.WriteLine($"{looks.Length} dressed animals, {frames} pairs of parts and moments; {found.Count} sink in deeper than {least * 1000:F0} mm");
        return found.Count;
    }
}

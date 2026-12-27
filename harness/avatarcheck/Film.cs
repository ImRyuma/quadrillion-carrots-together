using System.Collections.Concurrent;
using System.Numerics;
using System.Runtime.InteropServices;
using Qcmp;

/// <summary>
/// The animations as they are in the game, drawn without it: the same code moves the same meshes, over a floor of squares
/// that shows whether the feet slide. --film out.raw [clip[:model[:view]]...]; harness/film.py makes pictures of the result.
/// Clips that start with "eyes-" are what the player sees: eyes-wave and so on, eyes-pull, eyes-tool1 (a tool's number) and
/// eyes-use1. Their view is how far they look down. The tools are the game's own and not in this repository: QCMP_FILM_TOOLS
/// names a file with them (see Tools below), without it only the paws are drawn.
/// </summary>
internal sealed unsafe class Film(AvatarData data)
{
    private static readonly int Zoom = int.Parse(Environment.GetEnvironmentVariable("QCMP_FILM_ZOOM") ?? "1");
    private int W = 280 * Zoom, H = 330 * Zoom;
    private const int Fine = 2, Rate = 30;
    private const float Scale = 1.39f; // as in the game (OwnBody.StandingEye)
    private const float Fov = 70; // degrees, top to bottom

    /// <summary>What a player does at a moment. Ahead, Aside: metres a second.</summary>
    private record struct Input(float Ahead = 0, float Aside = 0, float Yaw = 0, float Up = 0, bool Air = false, bool Crouch = false, bool Use = false, float Pitch = 0, byte Tool = 255, byte Emote = 0);

    private static float Wave(float t, float seconds) => MathF.Sin(t / seconds * MathF.Tau);

    private static readonly Dictionary<string, (float Seconds, Func<float, Input> Do)> Clips = Make();

    private static Dictionary<string, (float, Func<float, Input>)> Make()
    {
        var all = new Dictionary<string, (float, Func<float, Input>)>
        {
            ["idle"] = (6, _ => new()),
            ["walk"] = (3, _ => new(3)),
            ["run"] = (2, _ => new(8)),
            ["back"] = (2, _ => new(-3)),
            ["right"] = (2, _ => new(0, 3)),
            ["left"] = (2, _ => new(0, -3)),
            ["runaside"] = (2, _ => new(6, 5)),
            ["start"] = (4, t => new(t is > 0.6f and < 2.4f ? 8 : 0)),
            ["bend"] = (4, t => new(7, Yaw: 60 * Wave(t, 3))),
            ["turn"] = (4, t => new(Yaw: t < 0.5f ? 0 : t < 2.2f ? 110 * MathF.Min(1, (t - 0.5f) * 1.6f) : 110 - 130 * MathF.Min(1, (t - 2.2f) * 1.6f))),
            ["jump"] = (3, t => t is > 0.5f and < 1.3f ? new(Up: 1.8f - 9f * (t - 0.5f) + 1.8f, Air: true) : new()),
            ["runjump"] = (3, t => t is > 0.8f and < 1.6f ? new(6, Up: 3.6f - 9f * (t - 0.8f), Air: true) : new(6)),
            ["crouch"] = (4, t => new(Crouch: t is > 0.5f and < 3)),
            ["crouchwalk"] = (3, _ => new(2, Crouch: true)),
            ["hold"] = (3, t => new(Tool: 1, Pitch: 35 * Wave(t, 3))),
            ["holdwalk"] = (2, _ => new(3, Tool: 1)),
            ["holdrun"] = (2, _ => new(8, Tool: 1)),
            ["dig"] = (3, t => new(Tool: 1, Use: t is > 0.3f and < 2.6f, Pitch: 25)),
            ["pull"] = (3, t => new(Tool: 0, Use: t is > 0.3f and < 2.6f, Pitch: 45)),
        };
        string[] emotes = ["", "wave", "dance", "clap", "laugh", "sit", "sad", "thumbs", "highfive", "pat", "hug", "give", "patted"];
        for (byte e = 1; e < emotes.Length; e++)
        {
            byte id = e;
            float end = AvatarPose.Loops(e) ? 8 : AvatarPose.Seconds(e) + 0.2f;
            all[emotes[e]] = (end + 0.6f, t => new(Emote: t >= 0.2f && t < 0.2f + end ? id : (byte)0));
        }
        return all;
    }

    private readonly ConcurrentDictionary<(int Mesh, int Bent, bool Arm, bool Left), (float[] V, float[] N)> _bent = new();

    public void Run(string to, string[] wanted)
    {
        System.Diagnostics.Process.GetCurrentProcess().PriorityClass = System.Diagnostics.ProcessPriorityClass.BelowNormal;
        if (wanted.Length == 0) wanted = [.. Clips.Keys];
        using var file = File.Create(to);
        using var w = new BinaryWriter(file);
        if (wanted.Any(x => x.StartsWith("eyes-"))) (W, H) = (480 * Zoom, 270 * Zoom);
        w.Write(W); w.Write(H); w.Write(Rate); w.Write(wanted.Length);
        foreach (var want in wanted)
        {
            var parts = want.Split(':');
            bool own = parts[0].StartsWith("eyes-");
            var look = new Look { Model = parts.Length > 1 ? byte.Parse(parts[1]) : (byte)0 };
            float view = parts.Length > 2 ? float.Parse(parts[2]) : own ? 0 : 50; // degrees from straight in front
            var frames = own ? Own(parts[0][5..], view) : Frames(look, Clips[parts[0]].Seconds, Clips[parts[0]].Do);
            var texture = new byte[AvatarPaint.Bytes(data.Atlas)];
            fixed (byte* p = texture) AvatarPaint.Paint(data, look, PlayerColors.Palette[look.Model % 8], p);
            var pictures = new byte[frames.Count][];
            Parallel.For(0, frames.Count, new ParallelOptions { MaxDegreeOfParallelism = Math.Max(1, Environment.ProcessorCount / 3) }, i => pictures[i] = Draw(look, frames[i], texture, view));
            w.Write(want);
            w.Write(frames.Count);
            foreach (var picture in pictures) w.Write(picture);
        }
    }

    private readonly record struct Frame(AvatarPose Pose, Vector3 At, float Yaw, byte Emote, bool Tool, AvatarView.Arms? Arms = null, Tool? Held = null, Matrix4x4 Place = default);

    // ---------------------------------------------------------------- in first person

    /// <summary>A tool's model and where it is, from the camera, in every frame of being held and of being used.</summary>
    private sealed record Tool(Vector3[] Points, Vector3[] Colors, int[] Triangles, Matrix4x4[] Idle, Matrix4x4[] Use);
    private Dictionary<int, Tool>? _tools;

    private Dictionary<int, Tool> Tools()
    {
        var all = new Dictionary<int, Tool>();
        if (Environment.GetEnvironmentVariable("QCMP_FILM_TOOLS") is not { } path) return all;
        using var r = new BinaryReader(File.OpenRead(path));
        Vector3[] Vectors(int n) => [.. Enumerable.Range(0, n).Select(_ => new Vector3(r.ReadSingle(), r.ReadSingle(), r.ReadSingle()))];
        Matrix4x4[] Places()
        {
            var made = new Matrix4x4[r.ReadInt32()];
            foreach (ref var m in made.AsSpan())
            {
                var v = Enumerable.Range(0, 16).Select(_ => r.ReadSingle()).ToArray();
                m = new(v[0], v[4], v[8], 0, v[1], v[5], v[9], 0, v[2], v[6], v[10], 0, v[3], v[7], v[11], 1);
            }
            return made;
        }
        for (int left = r.ReadInt32(); left > 0; left--)
        {
            int id = r.ReadInt32(), n = r.ReadInt32();
            var (points, colors) = (Vectors(n), Vectors(n));
            all[id] = new(points, colors, [.. Enumerable.Range(0, r.ReadInt32()).Select(_ => r.ReadInt32())], Places(), Places());
        }
        return all;
    }

    /// <summary>As OwnBody does it.</summary>
    private List<Frame> Own(string clip, float down)
    {
        _tools ??= Tools();
        var frames = new List<Frame>();
        bool use = clip.StartsWith("use");
        int id = use || clip.StartsWith("tool") ? int.Parse(clip[(use ? 3 : 4)..]) : 0;
        byte emote = id == 0 && clip is not ("pull" or "carry") ? Clips[clip].Do(1).Emote : (byte)0;
        float seconds = emote != 0 ? Clips[clip].Seconds : 2;
        var tool = _tools.GetValueOrDefault(id);
        var shown = new AvatarView.Shown();
        for (int i = 0; i < seconds * Rate; i++)
        {
            float t = (float)i / Rate;
            var pose = AvatarPose.Moving(new AvatarMotion { Tool = 255, Time = t });
            (pose.Body, pose.Head, pose.At) = (default, default, default);
            var place = tool == null ? default : (use ? tool.Use : tool.Idle)[i % (use ? tool.Use.Length : tool.Idle.Length)];
            AvatarView.Arms arms = default;
            if (clip == "pull") arms = AvatarView.Pulling(t);
            else if (clip == "carry") arms = AvatarView.Carrying;
            else if (emote != 0) arms = t < 0.2f || t > 0.2f + (AvatarPose.Loops(emote) ? 7.4f : AvatarPose.Seconds(emote)) ? default : AvatarView.Emote(emote, t - 0.2f) ?? default;
            else if (tool != null)
            {
                var (right, left) = AvatarView.Grips[id switch { 1 => 0, 6 => 1, 2 => 2, 3 => 3, 4 => 4, _ => 5 }];
                AvatarView.Arm At(AvatarView.Grip g)
                {
                    Vector3 X = Vector3.Normalize(Vector3.TransformNormal(Vector3.UnitX, place)), Y = Vector3.Normalize(Vector3.TransformNormal(Vector3.UnitY, place)), Z = Vector3.Normalize(Vector3.TransformNormal(Vector3.UnitZ, place));
                    Vector3 paw = place.Translation + X * g.At.X + Y * g.At.Y + Z * g.At.Z, along = X * g.Along.X + Y * g.Along.Y + Z * g.Along.Z;
                    return AvatarView.Hold(g, new(paw.X, paw.Y, paw.Z), new(along.X, along.Y, along.Z));
                }
                arms = new(left is { } l ? At(l) : default, At(right));
            }
            frames.Add(new(pose, new(0, 0, -0.27f), 0, emote, false, shown.Step(emote + 1, arms, i == 0 ? 1 : 1f / Rate), tool, place) { });
        }
        return frames;
    }

    /// <summary>As RemoteAvatar.Update does it.</summary>
    private List<Frame> Frames(Look look, float seconds, Func<float, Input> act)
    {
        var shape = new AvatarShape(data, look);
        var mover = new AvatarMover();
        var sway = new AvatarSway();
        AvatarPose.Kept turned = default;
        var frames = new List<Frame>();
        Vec3 at = default;
        byte emote = 0;
        float since = 0, blend = 1;
        AvatarPose shown = new() { Skirt = 1 }, from = shown;
        const float dt = 1f / 60;
        for (int i = -60; i < seconds * 60; i++) // a second to get going
        {
            var x = act(MathF.Max(0, i * dt));
            var (sin, cos) = MathF.SinCos(x.Yaw * MathF.PI / 180);
            at = new(at.X + (x.Ahead * sin + x.Aside * cos) * dt, x.Air ? MathF.Max(0, at.Y + x.Up * dt) : 0, at.Z + (x.Ahead * cos - x.Aside * sin) * dt);
            if (x.Emote != emote) (emote, since, from, blend) = (x.Emote, 0, shown, 0);
            var m = mover.Step(at, x.Yaw, x.Air, x.Crouch, x.Use, emote != 0, Scale, dt);
            (m.Pitch, m.Tool, m.Holding) = (x.Pitch, x.Tool, x.Tool is not (0 or 255));
            var p = AvatarPose.Moving(m);
            since += dt;
            if (emote != 0) p = p.With(emote, since, 0.55f, false);
            if (blend < 1) (blend, p) = (blend = MathF.Min(1, blend + dt / 0.2f), AvatarPose.Blend(from, p, blend * blend * (3 - 2 * blend)));
            sway.Step(ref p, shape, at, x.Yaw, Scale, dt);
            p.KeepClear(shape, ref turned, dt);
            shown = p;
            if (i >= 0 && i % (60 / Rate) == 0) frames.Add(new(p, new(at.X, at.Y, at.Z), x.Yaw, emote, m.Holding));
        }
        return frames;
    }

    private byte[] Draw(Look look, in Frame f, byte[] texture, float view)
    {
        int w = W * Fine, h = H * Fine;
        var color = new Vector3[w * h];
        var depth = new float[w * h];
        var shade = new bool[w * h];
        Array.Fill(depth, float.MaxValue);
        // The camera goes along, a little above, looking down a little.
        float a = view * MathF.PI / 180;
        var target = new Vector3(f.At.X, 1.02f, f.At.Z);
        var eye = target + new Vector3(MathF.Sin(a), 0.22f, MathF.Cos(a)) * 6.2f;
        var ahead = Vector3.Normalize(target - eye);
        if (f.Arms != null) (eye, ahead) = (new(0, 1.7f, 0), new(0, -MathF.Sin(a), MathF.Cos(a)));
        var right = Vector3.Normalize(Vector3.Cross(Vector3.UnitY, ahead));
        var up = Vector3.Cross(ahead, right);
        float zoom = f.Arms == null ? h * 2.35f : h / 2f / MathF.Tan(Fov / 2 * MathF.PI / 180);
        var camera = new Matrix4x4(right.X, right.Y, right.Z, 0, up.X, up.Y, up.Z, 0, ahead.X, ahead.Y, ahead.Z, 0, eye.X, eye.Y, eye.Z, 1);
        Vector3 See(Vector3 p) { p -= eye; float z = Vector3.Dot(p, ahead); return new(w / 2f + Vector3.Dot(p, right) / z * zoom, h / 2f - Vector3.Dot(p, up) / z * zoom, z); }
        var light = Vector3.Normalize(new(0.35f, 0.85f, 0.55f));

        var root = Matrix4x4.CreateScale(Scale) * Matrix4x4.CreateRotationY(f.Yaw * MathF.PI / 180) * Matrix4x4.CreateTranslation(f.At);
        var animal = data.Animals[look.Model];
        int size = data.Atlas, eyes = AvatarPose.Eyes(f.Emote);
        foreach (var piece in animal.Pieces)
        {
            var joint = animal.Joints[piece.Joint].Name;
            if (!look.Shows(piece, animal.Covers) || joint == "Eyes" && eyes != 0 || joint == "HappyEyes" && eyes != 1 || joint == "SadEyes" && eyes != 2 || joint == "Thumb" && f.Emote != AvatarPose.ThumbsUp) continue;
            if (f.Arms != null && joint is not ("Body" or "Skirt" or "Tail" or "LegL" or "LegR" or "ArmL" or "ArmR" or "Thumb")) continue; // only its shadow is there
            var mesh = data.Meshes[piece.Mesh];
            bool arm = joint.StartsWith("Arm"), left = joint == "ArmL" != piece.Mirrored;
            int step = joint switch { "LegL" => AvatarLeg.For(f.Pose.RiseL).Step, "LegR" => AvatarLeg.For(f.Pose.RiseR).Step, "ArmL" => AvatarArm.Step(f.Pose.ElbowL), "ArmR" => AvatarArm.Step(f.Pose.ElbowR), _ => 0 };
            var place = (piece.Mirrored ? Matrix4x4.CreateScale(-1, 1, 1) : Matrix4x4.Identity) * Clipping.Place(data, look.Model, joint, f.Pose) * root;
            if (f.Arms != null && joint is ("ArmL" or "ArmR" or "Thumb"))
            {
                bool l = joint == "ArmL";
                var a1 = l ? f.Arms.Value.L : f.Arms.Value.R;
                if (a1.Shown <= 0) continue; // it hangs, out of view: not drawn
                var (shoulder, turn, elbow) = AvatarView.Place(a1, l, Scale);
                shoulder = new(shoulder.X, shoulder.Y - 0.5f * (1 - a1.Shown), shoulder.Z); // about as from hanging
                if (joint == "Thumb")
                {
                    var (at, wrist) = (AvatarPose.Turn(turn, AvatarArm.Thumb(elbow)), AvatarArm.Times(turn, AvatarArm.Wrist(elbow, false)));
                    place = Matrix4x4.CreateScale(AvatarArm.ThumbSize.X, AvatarArm.ThumbSize.Y, AvatarArm.ThumbSize.Z) * Matrix4x4.CreateFromQuaternion(new(wrist.X, wrist.Y, wrist.Z, wrist.W)) * Matrix4x4.CreateTranslation(at.X, at.Y, at.Z);
                }
                else
                {
                    step = AvatarArm.Step(elbow);
                    place = (piece.Mirrored ? Matrix4x4.CreateScale(-1, 1, 1) : Matrix4x4.Identity) * Matrix4x4.CreateFromQuaternion(new(turn.X, turn.Y, turn.Z, turn.W));
                }
                place = place * Matrix4x4.CreateScale(Scale) * Matrix4x4.CreateTranslation(shoulder.X, shoulder.Y, shoulder.Z) * camera;
            }
            var (v, n) = step == 0 ? (mesh.Vertices, mesh.Normals) : _bent.GetOrAdd((piece.Mesh, step, arm, left), _ => arm ? AvatarArm.Bend(mesh, step, left) : AvatarLeg.Bend(mesh, step));
            int count = v.Length / 3;
            var seen = new Vector3[count];
            var dark = new Vector3[count];
            var lit = new float[count];
            for (int i = 0; i < count; i++)
            {
                var p = Vector3.Transform(new Vector3(v[i * 3], v[i * 3 + 1], v[i * 3 + 2]), place);
                var normal = Vector3.Normalize(Vector3.TransformNormal(new(n[i * 3], n[i * 3 + 1], n[i * 3 + 2]), place));
                seen[i] = See(p);
                dark[i] = See(p - light * (p.Y / light.Y));
                lit[i] = 0.62f + 0.48f * MathF.Max(0, Vector3.Dot(normal, light)) + 0.08f * normal.Y;
            }
            for (int t = 0; t < mesh.Triangles.Length; t += 3)
            {
                var (i, j, k) = (mesh.Triangles[t], mesh.Triangles[t + 1], mesh.Triangles[t + 2]);
                if (f.Arms == null) Fill(dark[i], dark[j], dark[k], w, h, (at, _, _, _, _) => shade[at] = true);
                Fill(seen[i], seen[j], seen[k], w, h, (at, z, b, c, d) =>
                {
                    if (z >= depth[at]) return;
                    depth[at] = z;
                    int x = Math.Clamp((int)((mesh.Uvs[i * 2] * b + mesh.Uvs[j * 2] * c + mesh.Uvs[k * 2] * d) * size), 0, size - 1), y = Math.Clamp((int)((mesh.Uvs[i * 2 + 1] * b + mesh.Uvs[j * 2 + 1] * c + mesh.Uvs[k * 2 + 1] * d) * size), 0, size - 1);
                    int at4 = (y * size + x) * 4;
                    color[at] = new Vector3(texture[at4], texture[at4 + 1], texture[at4 + 2]) * (lit[i] * b + lit[j] * c + lit[k] * d);
                });
            }
        }
        if (f.Held is { } held)
        {
            var place = f.Place * camera;
            Vector3[] world = [.. held.Points.Select(p => Vector3.Transform(p, place))], seen = [.. world.Select(See)];
            for (int t = 0; t < held.Triangles.Length; t += 3)
            {
                var (i, j, k) = (held.Triangles[t], held.Triangles[t + 1], held.Triangles[t + 2]);
                float lit = 0.62f + 0.45f * MathF.Max(0, Vector3.Dot(Vector3.Normalize(Vector3.Cross(world[j] - world[i], world[k] - world[i])), light));
                Fill(seen[i], seen[j], seen[k], w, h, (at, z, _, _, _) => { if (z < depth[at]) (depth[at], color[at]) = (z, held.Colors[i] * lit); });
            }
        }
        if (f.Tool) // a stick stands in for the tools
        {
            var grip = Clipping.Place(data, look.Model, "Grip", f.Pose) * root;
            Vector3[] box = [.. from z in new[] { -0.35f, 0.75f } from y in new[] { -0.015f, 0.015f } from x in new[] { -0.015f, 0.015f } select See(Vector3.Transform(new Vector3(x, y, z), grip))];
            foreach (var (i, j, k) in new[] { (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 3, 7), (1, 7, 5) })
                Fill(box[i], box[j], box[k], w, h, (at, z, _, _, _) => { if (z < depth[at]) (depth[at], color[at]) = (z, new(120, 80, 45)); });
        }
        var picture = new byte[W * H * 3];
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++)
            {
                int at = y * w + x;
                var c = color[at];
                if (depth[at] == float.MaxValue)
                {
                    var ray = ahead + right * ((x - w / 2f) / zoom) + up * ((h / 2f - y) / zoom);
                    c = new(214, 232, 244);
                    if (ray.Y < -0.01f)
                    {
                        var p = eye + ray * (eye.Y / -ray.Y);
                        bool odd = ((int)MathF.Floor(p.X * 2) + (int)MathF.Floor(p.Z * 2) & 1) != 0;
                        c = (odd ? new Vector3(150, 190, 112) : new Vector3(166, 204, 126)) * (shade[at] ? 0.68f : 1);
                    }
                }
                int q = (y / Fine * W + x / Fine) * 3;
                for (int i = 0; i < 3; i++) picture[q + i] += (byte)(MathF.Min(255, c[i]) / (Fine * Fine));
            }
        return picture;
    }

    private static void Fill(Vector3 a, Vector3 b, Vector3 c, int w, int h, Action<int, float, float, float, float> put)
    {
        if (MathF.Min(a.Z, MathF.Min(b.Z, c.Z)) < 0.05f) return; // behind the camera
        float area = (b.X - a.X) * (c.Y - a.Y) - (c.X - a.X) * (b.Y - a.Y);
        if (MathF.Abs(area) < 1e-6f) return;
        int x0 = Math.Max(0, (int)MathF.Min(a.X, MathF.Min(b.X, c.X))), x1 = Math.Min(w - 1, (int)MathF.Max(a.X, MathF.Max(b.X, c.X)) + 1);
        int y0 = Math.Max(0, (int)MathF.Min(a.Y, MathF.Min(b.Y, c.Y))), y1 = Math.Min(h - 1, (int)MathF.Max(a.Y, MathF.Max(b.Y, c.Y)) + 1);
        for (int y = y0; y <= y1; y++)
            for (int x = x0; x <= x1; x++)
            {
                float px = x + 0.5f, py = y + 0.5f;
                float u = ((b.X - px) * (c.Y - py) - (c.X - px) * (b.Y - py)) / area, v = ((c.X - px) * (a.Y - py) - (a.X - px) * (c.Y - py)) / area, q = 1 - u - v;
                if (u >= 0 && v >= 0 && q >= 0) put(y * w + x, a.Z * u + b.Z * v + c.Z * q, u, v, q);
            }
    }
}

// Checks the farm animals other players see, as the mod reads and moves them. No game needed:
//   dotnet run -c Release --project harness/avatarcheck [-- build/qcmp/qcmp.dll]   checks (and that the built mod holds this data)
//   dotnet run -c Release --project harness/avatarcheck -- --poses poses.json      poses for assets/avatar/render_avatars.py
using System.Numerics;
using System.Reflection;
using System.Text.Json;
using Qcmp;

int bad = 0;
void Check(bool ok, string what) { Console.WriteLine((ok ? "ok   " : "FAIL ") + what); if (!ok) bad++; }

var data = new AvatarData();
string[] names = ["", "wave", "dance", "clap", "laugh", "sit", "sad", "thumbs up", "high five", "pat", "hug", "give", "patted"];
var still = AvatarPose.Moving(new AvatarMotion { Tool = 255 });
if (args is ["--poses", var file]) { WritePoses(file); return 0; }

// ---------------- meshes

Check(data.TextureWidth == 32 && data.Looks.All(l => l.Pixels.Length == data.TextureWidth * data.TextureHeight * 4), $"textures {data.TextureWidth}x{data.TextureHeight}");
for (int k = 0; k < data.Meshes.Length; k++)
{
    var m = data.Meshes[k];
    int n = m.Vertices.Length / 3;
    Vector3 At(float[] a, int i) => new(a[i * 3], a[i * 3 + 1], a[i * 3 + 2]);
    // Unity: clockwise seen from the front, so (b - a) x (c - a) points out, the way the normals do.
    int flipped = 0, thin = 0;
    for (int t = 0; t < m.Triangles.Length; t += 3)
    {
        var (a, b, c) = (m.Triangles[t], m.Triangles[t + 1], m.Triangles[t + 2]);
        if (a >= n || b >= n || c >= n) continue;
        var face = Vector3.Cross(At(m.Vertices, b) - At(m.Vertices, a), At(m.Vertices, c) - At(m.Vertices, a));
        if (face.Length() < 1e-9f) thin++;
        else if (Vector3.Dot(face, At(m.Normals, a) + At(m.Normals, b) + At(m.Normals, c)) < 0) flipped++;
    }
    bool sound = n is > 0 and < 65536 && m.Triangles.Length % 3 == 0 && m.Triangles.All(i => i >= 0 && i < n) && m.Triangles.Distinct().Count() == n
                 && Enumerable.Range(0, n).All(i => MathF.Abs(At(m.Normals, i).Length() - 1) < 0.02f) && m.Uvs.All(u => u is > 0 and < 1);
    if (!sound || flipped > 0 || thin > 0)
        Check(false, $"mesh {k}: indices, unit normals, uvs {(sound ? "fine" : "wrong")}, {flipped} triangles against their normals, {thin} without area");
}
Check(true, $"{data.Meshes.Length} meshes looked at");

string[] always = ["Body", "LegL", "LegR", "ArmL", "ArmR", "Head", "Tail", "Grip", "View", "EarL", "EarR", "Eyes", "HappyEyes", "SadEyes", "Thumb"];
for (int id = 0; id < data.Looks.Length; id++)
{
    var look = data.Looks[id];
    var joints = look.Joints.ToDictionary(j => j.Name);
    Vec3 Place(string j) => j == "" ? default : Add(joints[j].At, Place(joints[j].Parent));
    Check(always.All(joints.ContainsKey) && look.Joints.Select((j, i) => j.Parent == "" || Array.FindIndex(look.Joints, x => x.Name == j.Parent) < i).All(x => x),
        $"model {id}: joints {string.Join(" ", joints.Keys)}");
    Check(Near(Place("ArmR"), AvatarPose.Shoulder) && Near(joints["Grip"].At, AvatarPose.Paw), $"model {id}: shoulder and paw where AvatarPose has them");
    int tris = 0;
    // Every part is a closed shell: each edge is used as often one way as the other. A shell can wear both materials, so
    // look at a joint's meshes together. The volume is positive when the shells face outwards.
    foreach (var group in look.Parts.GroupBy(p => look.Joints[p.Joint].Name))
    {
        var edges = new Dictionary<(Vector3, Vector3), int>();
        float volume = 0;
        Vector3 lo = new(9), hi = new(-9);
        foreach (var m in group.Select(p => data.Meshes[p.Mesh]))
        {
            if (group.Key is not ("HappyEyes" or "SadEyes" or "Thumb")) tris += m.Triangles.Length / 3;
            for (int t = 0; t < m.Triangles.Length; t += 3)
            {
                var p = Enumerable.Range(0, 3).Select(k => m.Triangles[t + k] * 3).Select(i => new Vector3(m.Vertices[i], m.Vertices[i + 1], m.Vertices[i + 2])).ToArray();
                volume += Vector3.Dot(p[0], Vector3.Cross(p[1], p[2])) / 6;
                for (int k = 0; k < 3; k++)
                {
                    var (a, b) = (p[k], p[(k + 1) % 3]);
                    (lo, hi) = (Vector3.Min(lo, a), Vector3.Max(hi, a));
                    edges[(a, b)] = edges.GetValueOrDefault((a, b)) + 1;
                    edges[(b, a)] = edges.GetValueOrDefault((b, a)) - 1;
                }
            }
        }
        int openEdges = edges.Values.Count(v => v > 0);
        var at = Place(group.Key);
        bool inside = lo.X + at.X > -0.6f && hi.X + at.X < 0.6f && lo.Y + at.Y > -0.01f && hi.Y + at.Y < 1.9f && lo.Z + at.Z > -0.7f && hi.Z + at.Z < 0.65f;
        if (openEdges > 0 || volume <= 0 || !inside)
            Check(false, $"model {id} {group.Key}: {openEdges} open edges, {volume * 1000:F1} l, from {lo:F2} to {hi:F2}");
    }
    Check(tris is > 15000 and < 30000, $"model {id}: {tris} triangles in {look.Parts.Length} pieces, {look.Height:F2} m");
}

// ---------------- emotes

for (byte e = 1; e <= AvatarPose.LastEmote; e++)
{
    // No jumps: at 60 frames a second no joint turns more than 25 degrees in a frame, no body moves more than 5 cm.
    float worst = 0, step = 0, end = AvatarPose.Loops(e) ? 8f : AvatarPose.Seconds(e);
    var last = still.With(e, 0, 0.55f, false);
    for (float t = 1 / 60f; t < end; t += 1 / 60f)
    {
        var p = still.With(e, t, 0.55f, false);
        foreach (var (a, b) in new[] { (p.Body, last.Body), (p.LegL, last.LegL), (p.LegR, last.LegR), (p.ArmL, last.ArmL), (p.ArmR, last.ArmR), (p.Head, last.Head), (p.Tail, last.Tail), (p.EarL, last.EarL), (p.EarR, last.EarR) })
            worst = MathF.Max(worst, MathF.Max(MathF.Abs(a.X - b.X), MathF.Max(MathF.Abs(a.Y - b.Y), MathF.Abs(a.Z - b.Z))));
        step = MathF.Max(step, p.At.DistanceTo(last.At));
        last = p;
    }
    Check(worst < 25 && step < 0.05f && float.IsFinite(worst), $"{names[e]}: at most {worst:F1} degrees and {step * 100:F1} cm a frame{(AvatarPose.Loops(e) ? ", loops" : $", {end} s")}");
}
// Two avatars 1.2 m apart, face to face: a point (x, y, z) of one is (-x, y, 1.2 - z) for the other.
{
    var paw = still.With(AvatarPose.HighFive, 0.6f, 0.55f, false).PawAt(false);
    float gap = new Vec3(-paw.X, paw.Y, 1.2f - paw.Z).DistanceTo(paw);
    Check(gap is > 0.10f and < 0.17f, $"high five: paws' centres {gap * 100:F1} cm apart at {paw.Y:F2} m (each is 7 cm thick each way)");
}
foreach (var (look, id) in data.Looks.Select((l, i) => (l, i)))
{
    var p = still.With(AvatarPose.Patted, 1.2f, look.Crown, false);
    var hand = still.With(AvatarPose.Pat, 1.2f, 0.55f, false).PawAt(false);
    var other = new Vec3(-hand.X, hand.Y, 1.2f - hand.Z);
    var top = HeadPoint(p, new Vec3(-0.06f, look.Crown, 0.13f));
    Check(top.DistanceTo(other) < 0.17f, $"pat: paw {top.DistanceTo(other) * 100:F1} cm from the top of model {id}'s head ({other.Y - top.Y:F2} m above, {other.Z - top.Z:F2} in front)");
}

if (args.Length > 0)
{
    using var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("avatars.bin")!;
    var bytes = new byte[s.Length];
    s.ReadExactly(bytes);
    Check(File.ReadAllBytes(args[0]).AsSpan().IndexOf(bytes) >= 0, $"{args[0]} holds this avatars.bin ({bytes.Length} bytes)");
}
Console.WriteLine(bad == 0 ? "PASS" : $"FAIL ({bad})");
return bad == 0 ? 0 : 1;

static Vec3 Add(Vec3 a, Vec3 b) => new(a.X + b.X, a.Y + b.Y, a.Z + b.Z);
static bool Near(Vec3 a, Vec3 b) => a.DistanceTo(b) < 0.001f;

static Vec3 HeadPoint(in AvatarPose p, Vec3 v)
{
    v = Add(AvatarPose.Turn(Unity.Euler(p.Head.X, p.Head.Y, p.Head.Z), v), new Vec3(0, 0.93f, 0));
    return Add(AvatarPose.Turn(Unity.Euler(p.Body.X, p.Body.Y, p.Body.Z), v), p.At);
}

void WritePoses(string path)
{
    var all = new SortedDictionary<string, object>(StringComparer.Ordinal);
    int order = 0;
    void Put(string kind, string name, AvatarPose p, byte emote = 0, bool tool = false)
    {
        float[] J(Vec3 r, float x = 0, float y = 0, float z = 0) => [x, y, z, r.X, r.Y, r.Z];
        all[$"{kind} {order++:D2} {name}"] = new Dictionary<string, object>
        {
            ["Body"] = J(p.Body, p.At.X, p.At.Y, p.At.Z), ["LegL"] = J(p.LegL, -0.115f, 0.44f + p.LegRise), ["LegR"] = J(p.LegR, 0.115f, 0.44f + p.LegRise),
            ["ArmL"] = J(p.ArmL, -0.185f, 0.835f), ["ArmR"] = J(p.ArmR, 0.185f, 0.835f), ["Head"] = J(p.Head, 0, 0.93f), ["Tail"] = J(p.Tail, 0, 0.47f, -0.17f),
            ["Grip"] = J(p.Grip, 0.14f, -0.395f, 0.03f), ["EarL"] = J(p.EarL), ["EarR"] = J(p.EarR), ["Skirt"] = J(default, 0, 0.62f), ["skirt"] = p.Skirt,
            ["eyes"] = AvatarPose.Eyes(emote) switch { 1 => "HappyEyes", 2 => "SadEyes", _ => "Eyes" }, ["thumb"] = emote == AvatarPose.ThumbsUp, ["tool"] = tool,
        };
    }
    AvatarMotion M(float speed = 0, float phase = 0, float crouch = 0, float air = 0, float use = 0, float useTime = 0, byte tool = 255, float pitch = 0) =>
        new() { Time = 0.7f, Speed = speed, Phase = phase, Crouch = crouch, Air = air, Use = use, UseTime = useTime, Tool = tool, Holding = tool is not (0 or 255), Pitch = pitch };
    foreach (var (name, m) in new[]
             {
                 ("idle", M()), ("walk", M(3, 1.5f)), ("run", M(8, 1.5f)), ("run2", M(8, -1.5f)), ("crouch", M(crouch: 1)), ("jump", M(air: 1)), ("up", M(pitch: -60)), ("down", M(pitch: 60)),
                 ("fork", M(tool: 1)), ("dig", M(tool: 1, use: 1, useTime: 0.17f, pitch: 25)), ("pull", M(tool: 0, use: 1, pitch: 45)), ("fork up", M(tool: 1, pitch: -50)),
             }) Put("move", name, AvatarPose.Moving(m), tool: m.Holding);
    order = 0;
    foreach (var (e, t) in new (byte, float)[]
             {
                 (1, 0.6f), (1, 0.82f), (2, 0.25f), (2, 0.5f), (2, 0.75f), (3, 0.62f), (3, 0.78f), (4, 0.75f), (5, 1f), (6, 0.6f), (7, 0.9f), (8, 0.2f), (8, 0.6f), (9, 1.2f), (10, 1.2f), (11, 0.9f), (12, 1.2f),
             }) Put("emote", $"{names[e]} {t}", still.With(e, t, 0.55f, false), e);
    order = 0;
    foreach (var (a, b, t) in new (byte, byte, float)[] { (8, 8, 0.25f), (8, 8, 0.6f), (9, 12, 0.6f), (9, 12, 1.33f), (10, 10, 0.3f), (10, 10, 1.2f), (11, 0, 0.9f) })
    {
        for (int id = 0; id < data.Looks.Length; id++)
        {
            order = 0;
            Put($"pair A {t:F2}", names[a], still.With(a, t, 0, false), a);
            order = 0;
            Put($"pair B {id} {t:F2}", names[a], still.With(b, t, data.Looks[id].Crown, false), b);
        }
    }
    File.WriteAllText(path, JsonSerializer.Serialize(all));
}

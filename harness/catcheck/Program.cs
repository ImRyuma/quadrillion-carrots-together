// Checks the cat other players see, as the mod reads it. No game needed:
//   dotnet run -c Release --project harness/catcheck [-- build/qcmp/qcmp.dll]
// With the built mod's path, also checks that it holds this same data.
using System.Numerics;
using System.Reflection;
using Qcmp;

int bad = 0;
void Check(bool ok, string what) { Console.WriteLine((ok ? "ok   " : "FAIL ") + what); if (!ok) bad++; }

var (width, height, pixels, meshes) = CatMesh.Load();
string[] pivots = ["ArmL", "ArmR", "Body", "Head", "LegL", "LegR", "Tail"];
Check(pixels.Length == width * height * 4 && width == 32, $"texture {width}x{height}");
Check(meshes.Select(m => m.Pivot).Distinct().Order().SequenceEqual(pivots), $"{meshes.Count} meshes for the pivots {string.Join(", ", pivots)}");
int triangles = meshes.Sum(m => m.Triangles.Length) / 3;
Check(triangles is > 4000 and < 9000, $"{triangles} triangles, {meshes.Sum(m => m.Vertices.Length) / 3} vertices");

foreach (var m in meshes)
{
    int n = m.Vertices.Length / 3;
    Vector3 At(float[] a, int i) => new(a[i * 3], a[i * 3 + 1], a[i * 3 + 2]);
    var name = $"{m.Pivot}{(m.PlayerColor ? " (player colour)" : "")}: ";
    Check(n is > 0 and < 65536 && m.Triangles.Length % 3 == 0 && m.Triangles.All(i => i >= 0 && i < n)
          && m.Triangles.Distinct().Count() == n, name + $"{n} vertices all used, {m.Triangles.Length / 3} triangles in range");
    Check(Enumerable.Range(0, n).All(i => MathF.Abs(At(m.Normals, i).Length() - 1) < 0.02f), name + "unit normals");
    Check(m.Uvs.All(u => u is > 0 and < 1), name + "uvs inside the texture");
    // Unity: clockwise seen from the front, so (b - a) x (c - a) points out, the way the normals do.
    int flipped = 0, thin = 0;
    for (int t = 0; t < m.Triangles.Length; t += 3)
    {
        var (a, b, c) = (m.Triangles[t], m.Triangles[t + 1], m.Triangles[t + 2]);
        var face = Vector3.Cross(At(m.Vertices, b) - At(m.Vertices, a), At(m.Vertices, c) - At(m.Vertices, a));
        if (face.Length() < 1e-9f) thin++;
        else if (Vector3.Dot(face, At(m.Normals, a) + At(m.Normals, b) + At(m.Normals, c)) < 0) flipped++;
    }
    Check(flipped == 0 && thin == 0, name + $"{flipped} triangles against their normals, {thin} without area");
}

// Every part is a closed shell: each edge is used as often one way as the other. Parts wear one or both materials, so
// look at a pivot's meshes together. The volume is positive when the shells face outwards.
foreach (var group in meshes.GroupBy(m => m.Pivot))
{
    var edges = new Dictionary<(Vector3, Vector3), int>();
    float volume = 0;
    Vector3 lo = new(9), hi = new(-9);
    foreach (var m in group)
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
    Check(edges.Values.All(v => v == 0) && volume > 0, $"{group.Key}: closed shells facing out, {edges.Values.Count(v => v > 0)} open edges, {volume * 1000:F1} l");
    Check(lo.X > -0.6f && lo.Y > -0.5f && lo.Z > -0.6f && hi.X < 0.6f && hi.Y < 1f && hi.Z < 0.6f, $"{group.Key}: from {lo:F2} to {hi:F2}");
}

if (args.Length > 0)
{
    using var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("cat.bin")!;
    var data = new byte[s.Length];
    s.ReadExactly(data);
    Check(File.ReadAllBytes(args[0]).AsSpan().IndexOf(data) >= 0, $"{args[0]} holds this cat.bin ({data.Length} bytes)");
}
Console.WriteLine(bad == 0 ? "PASS" : $"FAIL ({bad})");
return bad == 0 ? 0 : 1;

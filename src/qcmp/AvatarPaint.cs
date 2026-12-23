using System.Numerics;

namespace Qcmp;

/// <summary>
/// Paints a dressed animal's texture: every triangle on show at its place in it, as light as its corners say, with the
/// surface of what it is made of (fur, denim, straw...), in the colours of the look. Only painting depends on the colours, so
/// they change without touching a mesh. No game calls here: harness/avatarcheck compiles this file for the renders.
/// </summary>
internal static class AvatarPaint
{
    private const int Tile = 256, Shades = 256;

    /// <summary>A texture's size in bytes with all its smaller versions (mipmaps) behind it.</summary>
    public static int Bytes(int size)
    {
        int all = 0;
        for (; size > 0; size /= 2) all += size * size * 4;
        return all;
    }

    /// <summary>RGBA, bottom row first, then each mipmap, into `to` (Bytes long). Any thread.</summary>
    public static unsafe void Paint(AvatarData data, Look look, Unity.Color player, byte* to)
    {
        int size = data.Atlas;
        var colors = Shaded(data, look.Paint(data, player));
        var animal = data.Animals[look.Model];
        var worn = animal.Pieces.Where(p => look.Shows(p, animal.Covers)).Select(p => p.Mesh).Distinct().Select(m => data.Meshes[m]).ToArray();
        // What nothing covers takes the colour of the fur, which is what bleeds in from far away.
        var all = new Span<uint>(to, size * size);
        all.Fill(colors[Array.IndexOf(data.Rows, "fur") * Shades + Shades / 2]);
        var held = new byte[size * size]; // how near the triangle is that painted a texel: 255 = the texel is its own
        var target = (nint)to;
        Parallel.ForEach(worn, mesh =>
        {
            for (int t = 0; t < mesh.Triangles.Length; t += 3)
                if (mesh.Kinds[mesh.Triangles[t]] != AvatarData.Painted)
                    Triangle(mesh, mesh.Triangles[t], mesh.Triangles[t + 1], mesh.Triangles[t + 2], Surface(data, mesh.Kinds[mesh.Triangles[t]], mesh.Density), colors, (uint*)target, held, size);
        });
        for (byte* from = to; size > 1; size /= 2)
        {
            var next = from + size * size * 4;
            Halve((uint*)from, (uint*)next, size);
            from = next;
        }
    }

    /// <summary>The palette, finer: Shades colours for each of its rows.</summary>
    private static uint[] Shaded(AvatarData data, byte[] palette)
    {
        var all = new uint[data.Rows.Length * Shades];
        int width = data.TextureWidth, stride = width * 4 * (data.TextureHeight / data.Rows.Length);
        for (int i = 0; i < all.Length; i++)
        {
            float x = i % Shades / (float)(Shades - 1) * (width - 1);
            int at = Math.Min((int)x, width - 2), from = i / Shades * stride + at * 4;
            uint color = 0xFF000000;
            for (int c = 0; c < 3; c++) color |= (uint)(palette[from + c] + (palette[from + 4 + c] - palette[from + c]) * (x - at) + 0.5f) << c * 8;
            all[i] = color;
        }
        return all;
    }

    private static unsafe void Triangle(AvatarData.Mesh m, int a, int b, int c, sbyte[] surface, uint[] colors, uint* to, byte[] held, int size)
    {
        float ax = m.Uvs[a * 2] * size, ay = m.Uvs[a * 2 + 1] * size, bx = m.Uvs[b * 2] * size, by = m.Uvs[b * 2 + 1] * size, cx = m.Uvs[c * 2] * size, cy = m.Uvs[c * 2 + 1] * size;
        float area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay);
        if (MathF.Abs(area) < 1e-3f) return;
        // How much of each corner is in a texel, and how that changes from one to the next.
        float bdx = (cy - ay) / area, bdy = (ax - cx) / area, cdx = (ay - by) / area, cdy = (bx - ax) / area;
        // Drawn a texel and a half too large, so that the mipmaps and the filtering find no gap at the edges.
        const float over = 1.5f;
        float adx = -bdx - cdx, ady = -bdy - cdy;
        float aFar = 1 / MathF.Sqrt(adx * adx + ady * ady), bFar = 1 / MathF.Sqrt(bdx * bdx + bdy * bdy), cFar = 1 / MathF.Sqrt(cdx * cdx + cdy * cdy); // texels from an edge to its corner
        int x0 = Math.Max(0, (int)(MathF.Min(ax, MathF.Min(bx, cx)) - 1.5f)), x1 = Math.Min(size - 1, (int)(MathF.Max(ax, MathF.Max(bx, cx)) + 1.5f));
        int y0 = Math.Max(0, (int)(MathF.Min(ay, MathF.Min(by, cy)) - 1.5f)), y1 = Math.Min(size - 1, (int)(MathF.Max(ay, MathF.Max(by, cy)) + 1.5f));
        float scale = (Shades - 1) / 63f, light = m.Tones[a] * scale, db = (m.Tones[b] - m.Tones[a]) * scale, dc = (m.Tones[c] - m.Tones[a]) * scale;
        int row = m.Rows[a] * Shades;
        ax -= 0.51f; // the middle of a texel, but never quite on an edge: corners lie on quarters of one
        ay -= 0.52f;
        for (int y = y0; y <= y1; y++)
        {
            float wb = (x0 - ax) * bdx + (y - ay) * bdy, wc = (x0 - ax) * cdx + (y - ay) * cdy;
            for (int x = x0; x <= x1; x++, wb += bdx, wc += cdx)
            {
                float wa = 1 - wb - wc, away = -MathF.Min(wa * aFar, MathF.Min(wb * bFar, wc * cFar));
                if (away > over) continue;
                int at = y * size + x;
                byte near = away <= 0 ? (byte)255 : (byte)(1 + (over - away) * 100);
                if (near < held[at]) continue;
                held[at] = near;
                int shade = (int)(light + wb * db + wc * dc) + surface[(y & Tile - 1) * Tile + (x & Tile - 1)];
                to[at] = colors[row + Math.Clamp(shade, 0, Shades - 1)];
            }
        }
    }

    private static unsafe void Halve(uint* from, uint* to, int size)
    {
        // Two texels of one row at a time, red and blue apart from green and alpha, so that the sums don't run into each other.
        const uint odd = 0x00FF00FF;
        for (int y = 0; y < size; y += 2)
            for (int x = 0; x < size; x += 2)
            {
                uint p = from[y * size + x], q = from[y * size + x + 1], r = from[(y + 1) * size + x], s = from[(y + 1) * size + x + 1];
                uint low = (p & odd) + (q & odd) + (r & odd) + (s & odd) + 0x00020002, high = (p >> 8 & odd) + (q >> 8 & odd) + (r >> 8 & odd) + (s >> 8 & odd) + 0x00020002;
                *to++ = low >> 2 & odd | (high >> 2 & odd) << 8;
            }
    }

    // ---------------------------------------------------------------- surfaces

    private static readonly Dictionary<(int Kind, int Density), sbyte[]> Surfaces = new();

    /// <summary>What a material adds to the light, texel by texel, on a tile that repeats. y runs along a limb or a lock.</summary>
    private static sbyte[] Surface(AvatarData data, int kind, int density)
    {
        lock (Surfaces)
        {
            if (Surfaces.TryGetValue((kind, density), out var made)) return made;
            var drawn = Drawn(data.Kinds[kind], density / 1000f);
            return Surfaces[(kind, density)] = Array.ConvertAll(drawn, v => (sbyte)Math.Clamp(v * Shades, -120, 120));
        }
    }

    /// <summary>k: texels a millimetre. In parts of the whole range from shadow to light.</summary>
    private static float[] Drawn(string kind, float k)
    {
        var t = new float[Tile * Tile];
        var rnd = new Random(kind.Length * 31 + kind[0]);
        Blotches(t, rnd, 60 * k, 0.035f); // as if by a broad brush
        switch (kind)
        {
            case "fur":
                Strokes(t, rnd, 34 * k, 3.4f * k, 0.22f, 3.0f, 0.18f);
                Strokes(t, rnd, 22 * k, 2.0f * k, 0.24f, 1.0f, 0.24f);
                break;
            case "hair":
                Strokes(t, rnd, 130 * k, 5.0f * k, 0.18f, 2.5f, 0.04f);
                Strokes(t, rnd, 80 * k, 2.2f * k, 0.22f, 1.4f, 0.05f);
                break;
            case "wool":
                Curls(t, rnd, 7 * k, 0.16f);
                break;
            case "straw":
                Strokes(t, rnd, 60 * k, 4.2f * k, 0.24f, 2.5f, 0.02f);
                Weave(t, 26 * k, 0.09f, 0);
                break;
            case "linen":
                Weave(t, 9 * k, 0.05f, 0);
                Strokes(t, rnd, 40 * k, 2.2f * k, 0.09f, 0.5f, 0.02f);
                break;
            case "denim":
                Twill(t, 11 * k, 0.085f);
                Strokes(t, rnd, 36 * k, 2.2f * k, 0.17f, 0.7f, 0.02f);
                Blotches(t, rnd, 26 * k, 0.05f);
                break;
            case "knit":
                Knit(t, 17 * k, 14 * k, 0.17f);
                break;
            case "leather":
                Blotches(t, rnd, 16 * k, 0.05f);
                Cells(t, rnd, 6 * k, 0.07f);
                Strokes(t, rnd, 24 * k, 1.4f * k, 0.10f, 0.12f, 1.2f);
                break;
            case "oilskin":
                Blotches(t, rnd, 30 * k, 0.045f);
                break;
            case "stitch":
                Weave(t, 16 * k, 0.24f, 1);
                break;
            case "metal":
                Strokes(t, rnd, 40 * k, 2 * k, 0.06f, 0.8f, 0.1f);
                break;
        }
        return t;
    }

    /// <summary>The number of whole repeats on a tile that comes nearest to that size.</summary>
    private static float Fit(float period) => MathF.Max(1, MathF.Round(Tile / period));

    /// <summary>Soft light and dark spots about that wide.</summary>
    private static void Blotches(float[] t, Random rnd, float wide, float depth)
    {
        int n = Math.Max(2, (int)Fit(wide));
        var at = new float[n * n];
        for (int i = 0; i < at.Length; i++) at[i] = rnd.NextSingle() * 2 - 1;
        for (int y = 0; y < Tile; y++)
            for (int x = 0; x < Tile; x++)
            {
                float u = x * n / (float)Tile, v = y * n / (float)Tile, fu = u % 1, fv = v % 1;
                (fu, fv) = (fu * fu * (3 - 2 * fu), fv * fv * (3 - 2 * fv));
                int i = (int)u, j = (int)v, i1 = (i + 1) % n, j1 = (j + 1) % n * n;
                j *= n;
                t[y * Tile + x] += depth * float.Lerp(float.Lerp(at[j + i], at[j + i1], fu), float.Lerp(at[j1 + i], at[j1 + i1], fu), fv);
            }
    }

    /// <summary>Tapering brush strokes along y, light and dark. cover: how often they go over the tile; lean: how far from y.</summary>
    private static void Strokes(float[] t, Random rnd, float length, float width, float depth, float cover, float lean)
    {
        width = MathF.Max(width, 1.1f);
        int count = (int)(Tile * Tile * cover / (length * width * 0.6f));
        for (int n = 0; n < count; n++)
        {
            float x = rnd.NextSingle() * Tile, y = rnd.NextSingle() * Tile, l = length * (0.7f + 0.6f * rnd.NextSingle()), slope = (rnd.NextSingle() * 2 - 1) * lean, bend = (rnd.NextSingle() * 2 - 1) * lean;
            float d = depth * (rnd.NextSingle() * 1.6f - 0.8f);
            for (int j = 0; j < l; j++)
            {
                float s = j / l, half = width * 0.5f * MathF.Min(1, MathF.Min(s * 6, (1 - s) * 1.6f)), mid = x + (slope + bend * s) * j;
                for (int i = (int)MathF.Floor(mid - half - 1); i <= mid + half + 1; i++)
                {
                    float over = Math.Clamp(half - MathF.Abs(i + 0.5f - mid) + 0.5f, 0, 1);
                    ref var p = ref t[((int)y + j & Tile - 1) * Tile + (i & Tile - 1)];
                    p += (d - p) * over * 0.55f; // covers what is under it, like paint
                }
            }
        }
    }

    /// <summary>Threads over and under each other; with dashes, one row of long stitches.</summary>
    private static void Weave(float[] t, float period, float depth, int dashes)
    {
        float n = Fit(period) * MathF.PI * 2 / Tile;
        for (int i = 0; i < t.Length; i++)
        {
            float x = i % Tile * n, y = i / Tile * n;
            t[i] += dashes == 1 ? (MathF.Sin(y) > -0.45f ? depth * 0.6f : -depth * 1.6f) : depth * MathF.Sin(x) * MathF.Sin(y);
        }
    }

    private static void Twill(float[] t, float period, float depth)
    {
        float n = Fit(period) * MathF.PI * 2 / Tile;
        for (int i = 0; i < t.Length; i++) t[i] += depth * MathF.Sin((i % Tile + i / Tile) * n) * (0.75f + 0.25f * MathF.Sin(i / Tile * n * 2));
    }

    /// <summary>Columns of V-shaped stitches.</summary>
    private static void Knit(float[] t, float wide, float high, float depth)
    {
        float columns = Fit(wide), rows = Fit(high);
        for (int i = 0; i < t.Length; i++)
        {
            float x = i % Tile * columns / Tile % 1, y = i / Tile * rows / Tile, across = MathF.Abs(x - 0.5f) * 2; // 0 in the middle of a V, 1 between two
            float along = (y + across * 0.8f) % 1;
            t[i] += depth * (MathF.Sin(along * MathF.PI) * 1.5f * MathF.Min(1, MathF.Min(across * 5, (1 - across) * 4) + 0.15f) - 0.85f);
        }
    }

    /// <summary>The nearest and the second nearest of points spread over the tile: grain where they are equally far.</summary>
    private static void Cells(float[] t, Random rnd, float wide, float depth) =>
        Nearest(t, rnd, wide, (d1, d2) => (d2 - d1 < 0.22f ? -1f : 0.35f) * depth);

    private static void Curls(float[] t, Random rnd, float wide, float depth) =>
        Nearest(t, rnd, wide, (d1, _) => depth * (0.9f - 1.9f * d1 + 0.35f * MathF.Sin(d1 * 14)));

    private static void Nearest(float[] t, Random rnd, float wide, Func<float, float, float> light)
    {
        int n = Math.Max(3, (int)Fit(wide));
        var at = new Vector2[n * n];
        for (int i = 0; i < at.Length; i++) at[i] = new(rnd.NextSingle(), rnd.NextSingle());
        for (int i = 0; i < t.Length; i++)
        {
            float x = i % Tile * n / (float)Tile, y = i / Tile * n / (float)Tile, d1 = 9, d2 = 9;
            for (int v = -1; v <= 1; v++)
                for (int u = -1; u <= 1; u++)
                {
                    int cx = (int)x + u, cy = (int)y + v;
                    float d = Vector2.Distance(at[(cy + n) % n * n + (cx + n) % n] + new Vector2(cx, cy), new(x, y));
                    if (d < d1) (d1, d2) = (d, d1); else if (d < d2) d2 = d;
                }
            t[i] += light(d1, d2);
        }
    }
}

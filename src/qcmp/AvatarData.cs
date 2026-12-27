using System.Buffers.Binary;
using System.IO.Compression;
using System.Reflection;

namespace Qcmp;

/// <summary>
/// The farm animals' meshes, joints and colours, read from avatars.bin (made by assets/avatar/build_avatars.py, which
/// describes the format). No game calls here: harness/avatarcheck compiles this file to check the data.
/// </summary>
internal sealed class AvatarData
{
    /// <summary>For AvatarPaint, by vertex: Tones, how light (0 to 63); Rows, of which colour; Kinds, of which material, or
    /// Painted. Density: texels a metre.</summary>
    public sealed record Mesh(float[] Vertices, float[] Normals, float[] Uvs, int[] Triangles, byte[] Tones, byte[] Rows, byte[] Kinds, int Density)
    {
        /// <summary>A paw's thumb, folded in Vertices and Normals, sticking out: the corners that moves, where they are then and their normals.</summary>
        public (int[] Corners, Vec3[] Places, Vec3[] Normals)? ThumbOut { get; init; }
    }
    /// <summary>A kind: shares its place in the texture with something that paints it.</summary>
    public const byte Painted = 255;
    /// <summary>
    /// One mesh on a joint. Slot, Options and Under say when it shows (Look.Shows): 0 always, or for the options (a bit each) of
    /// 1 hair, 2 coat, 3 outfit, 4 accessory, unless the accessory covers something in the low half of Under; with something in
    /// its high half, only if the accessory covers that. Mirrored: as in a mirror.
    /// Crown: how high above the neck a hand lies on it, 0 for what isn't on top of the head.
    /// </summary>
    public readonly record struct Piece(byte Joint, ushort Mesh, bool Mirrored, byte Slot, ushort Options, byte Under, float Crown);
    /// <summary>Joints parents first. Covers: by accessory, what it hides.</summary>
    public sealed record Animal(byte[] Pixels, float Height, (string Name, string Parent, Vec3 At)[] Joints, byte[] Covers, Piece[] Pieces);

    public readonly int TextureWidth, TextureHeight; // of the palettes (Animal.Pixels)
    public readonly int Atlas; // width and height of the texture a palette is painted into
    public readonly Mesh[] Meshes;
    public readonly Animal[] Animals;
    public readonly string[] Rows; // what each row of colour in the palettes is for, bottom first
    public readonly string[] Kinds; // materials

    public AvatarData()
    {
        using var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("avatars.bin")
                      ?? throw new InvalidOperationException("avatars.bin is missing from the mod");
        using var r = new BinaryReader(new ZLibStream(s, CompressionMode.Decompress));
        TextureWidth = r.ReadByte();
        TextureHeight = r.ReadByte();
        Atlas = r.ReadUInt16();
        Animals = new Animal[r.ReadByte()];
        Meshes = new Mesh[r.ReadUInt16()];
        Rows = new string[r.ReadByte()];
        for (int i = 0; i < Rows.Length; i++) Rows[i] = r.ReadString();
        Kinds = new string[r.ReadByte()];
        for (int i = 0; i < Kinds.Length; i++) Kinds[i] = r.ReadString();
        for (int n = 0; n < Meshes.Length; n++)
        {
            int vertices = r.ReadUInt16(), triangles = r.ReadInt32();
            Meshes[n] = new Mesh(new float[vertices * 3], new float[vertices * 3], new float[vertices * 2], new int[triangles * 3],
                new byte[vertices], new byte[vertices], new byte[vertices], r.ReadUInt16() * 4);
        }
        // Packed side by side, to be read side by side: the meshes take turns.
        var blocks = new byte[r.ReadByte()][];
        for (int k = 0; k < blocks.Length; k++) blocks[k] = r.ReadBytes(r.ReadInt32());
        Parallel.For(0, blocks.Length, k =>
        {
            var unpacker = new AvatarUnpacker(blocks[k]);
            for (int n = k; n < Meshes.Length; n += blocks.Length) unpacker.Read(Meshes[n], Atlas);
        });
        for (int left = r.ReadByte(); left > 0; left--)
        {
            int n = r.ReadUInt16();
            var corners = new int[r.ReadUInt16()];
            var (m, places, normals) = (Meshes[n], new Vec3[corners.Length], new Vec3[corners.Length]);
            for (int i = 0; i < corners.Length; i++) corners[i] = r.ReadUInt16();
            for (int i = 0; i < corners.Length; i++)
            {
                int c = corners[i] * 3;
                places[i] = new Vec3(m.Vertices[c], m.Vertices[c + 1], m.Vertices[c + 2]);
                normals[i] = new Vec3(m.Normals[c], m.Normals[c + 1], m.Normals[c + 2]);
            }
            for (int axis = 0; axis < 3; axis++)
                foreach (int c in corners) m.Vertices[c * 3 + axis] += r.ReadInt16() / 2048f;
            for (int axis = 0; axis < 3; axis++)
                foreach (int c in corners) m.Normals[c * 3 + axis] = r.ReadSByte();
            foreach (int c in corners)
            {
                var normal = new Vec3(m.Normals[c * 3], m.Normals[c * 3 + 1], m.Normals[c * 3 + 2]);
                float k = 1 / normal.DistanceTo(default);
                (m.Normals[c * 3], m.Normals[c * 3 + 1], m.Normals[c * 3 + 2]) = (normal.X * k, normal.Y * k, normal.Z * k);
            }
            Meshes[n] = m with { ThumbOut = (corners, places, normals) };
        }
        for (int n = 0; n < Animals.Length; n++)
        {
            var pixels = new byte[TextureWidth * TextureHeight * 4]; // RGBA, bottom row first
            for (int i = 0; i < pixels.Length; i++) pixels[i] = i % 4 == 3 ? (byte)255 : r.ReadByte();
            float height = r.ReadSingle();
            var joints = new (string, string, Vec3)[r.ReadByte()];
            for (int i = 0; i < joints.Length; i++)
                joints[i] = (r.ReadString(), r.ReadString(), new Vec3(r.ReadSingle(), r.ReadSingle(), r.ReadSingle()));
            var covers = r.ReadBytes(r.ReadByte());
            var pieces = new Piece[r.ReadByte()];
            for (int i = 0; i < pieces.Length; i++)
                pieces[i] = new Piece(r.ReadByte(), r.ReadUInt16(), r.ReadBoolean(), r.ReadByte(), r.ReadUInt16(), r.ReadByte(), r.ReadSingle());
            Animals[n] = new Animal(pixels, height, joints, covers, pieces);
        }
    }
}

/// <summary>
/// Reads the meshes of a block that assets/avatar/packer.py packed, which explains how: whatever this does has to be what that
/// does, down to the order of the sums, because both guess each number from what came before and only the difference is stored.
/// </summary>
internal sealed class AvatarUnpacker
{
    private const int Fine = 127, Contexts = 196;
    private const int Step = 0, Same = 8, Normal = 48, Place = 88, Uv = 132, Tone = 148, Near = 156, Other = 188;
    private const int New = 0, Before = 1, After = 2, None = 3, Far = 4;

    private struct Corner
    {
        public int X, Y, Z, FlatX, FlatY, U, V, Tone, Row, Kind;
        public double Nx, Ny, Nz;
        public int First, Older; // at the same place: the first of them, and the one before this or -1
        public readonly int At(int axis) => axis == 0 ? X : axis == 1 ? Y : Z;
        public readonly double N(int axis) => axis == 0 ? Nx : axis == 1 ? Ny : Nz;
    }

    private struct Edge
    {
        public int From, To, Opposite, Before, After;
        public bool On;
    }

    private readonly byte[] _from;
    private readonly byte[] _symbols = new byte[Contexts * 1024];
    private readonly ushort[] _shares = new ushort[Contexts * 32], _first = new ushort[Contexts * 32];
    private uint _state;
    private int _next;

    private Corner[] _corners = [];
    private int[] _latest = [], _rim = []; // by the first corner at a place: the latest one there, an edge of the rim from there
    private Edge[] _edges = [];
    private int _count, _edgeCount, _triangle, _row, _kind; // the last two: of the triangle being read
    private int[] _triangles = [];

    public AvatarUnpacker(byte[] from)
    {
        _from = from;
        for (int k = 0, slot = 0; k < _shares.Length; k++, _next += 2)
        {
            if (k % 32 == 0) slot = 0;
            _first[k] = (ushort)slot;
            _shares[k] = BinaryPrimitives.ReadUInt16LittleEndian(from.AsSpan(_next));
            _symbols.AsSpan(k / 32 * 1024 + slot, _shares[k]).Fill((byte)(k % 32));
            slot += _shares[k];
        }
        _state = BinaryPrimitives.ReadUInt32LittleEndian(from.AsSpan(_next));
        _next += 4;
    }

    // ---------------------------------------------------------------- numbers

    private int Symbol(int context)
    {
        int slot = (int)(_state & 1023), symbol = _symbols[context * 1024 + slot], at = context * 32 + symbol;
        _state = (_state >> 10) * _shares[at] + (uint)(slot - _first[at]);
        if (_state < 1 << 16) Refill();
        return symbol;
    }

    private void Refill()
    {
        _state = _state << 16 | BinaryPrimitives.ReadUInt16LittleEndian(_from.AsSpan(_next));
        _next += 2;
    }

    private int Number(int context)
    {
        int v = Symbol(context);
        if (v == 0) return 0;
        int rest = v < 4 ? 0 : v / 2 - 1, plain = (int)(_state & (2u << rest) - 1);
        _state >>= rest + 1;
        if (_state < 1 << 16) Refill();
        if (rest > 0) v = (2 + v % 2) << rest | plain >> 1;
        return (plain & 1) == 0 ? v : -v;
    }

    private static int Size(int v) => Math.Min(7, 32 - System.Numerics.BitOperations.LeadingZeroCount((uint)Math.Abs(v)));
    private static int Nearest(double x) => (int)Math.Floor(x + 0.5);
    private static int Turned(int flat) => flat > Fine ? flat - 2 * Fine - 1 : flat < -Fine ? flat + 2 * Fine + 1 : flat;

    private static (int, int) Flat(double x, double y, double z)
    {
        double s = Math.Abs(x) + Math.Abs(y) + Math.Abs(z);
        (x, y) = (x / s, y / s);
        if (z < 0) (x, y) = ((1 - Math.Abs(y)) * (x >= 0 ? 1 : -1), (1 - Math.Abs(x)) * (y >= 0 ? 1 : -1));
        return (Nearest(x * Fine), Nearest(y * Fine));
    }

    private static void Round(ref Corner c)
    {
        double x = c.FlatX / (double)Fine, y = c.FlatY / (double)Fine, z = 1 - Math.Abs(x) - Math.Abs(y);
        if (z < 0) (x, y) = (x >= 0 ? x + z : x - z, y >= 0 ? y + z : y - z);
        double s = Math.Sqrt(x * x + y * y + z * z);
        (c.Nx, c.Ny, c.Nz) = (x / s, y / s, z / s);
    }

    // ---------------------------------------------------------------- the walk

    /// <summary>Puts a corner whose numbers are all known at the end. first: of those at its place, -1 = it is the first.</summary>
    private int Born(ref Corner c, int first)
    {
        c.First = first < 0 ? _count : first;
        c.Older = first < 0 ? -1 : _latest[first];
        _latest[c.First] = _count;
        _corners[_count] = c;
        return _count++;
    }

    private void ReadNear(ref Corner c, int u, int v, int which)
    {
        int d = Number(Near + which * 8);
        c.FlatX = Turned(c.FlatX + d);
        c.FlatY = Turned(c.FlatY + Number(Near + which * 8 + (d != 0 ? 1 : 2)));
        Round(ref c);
        c.U = u + Number(Near + which * 8 + 3);
        c.V = v + Number(Near + which * 8 + 4);
        c.Tone += Number(Near + which * 8 + 5);
        (c.Row, c.Kind) = (_row, _kind);
    }

    /// <summary>A corner at a place that has some: that one, another or a new one, which kind says.</summary>
    private int Known(int like, int context, int u, int v, int which, out int kind)
    {
        kind = Symbol(Same + context);
        if (kind == 0) return like;
        int first = _corners[like].First;
        if (kind == 1)
        {
            int c = _latest[first];
            for (int skip = Number(Other); c == like || skip-- > 0; c = _corners[c].Older) { }
            return c;
        }
        var made = _corners[like];
        if (which == 0) ReadPaint(made);
        ReadNear(ref made, u, v, which);
        return Born(ref made, first);
    }

    private void ReadPaint(in Corner like) => (_row, _kind) = (like.Row + Number(Other + 4), like.Kind + Number(Other + 5));

    private int Add(int from, int to, int opposite, int before, int after)
    {
        _edges[_edgeCount] = new Edge { From = from, To = to, Opposite = opposite, Before = before, After = after, On = true };
        return _edgeCount++;
    }

    private int Link(int e)
    {
        _edges[_edges[e].Before].After = _edges[_edges[e].After].Before = e;
        _rim[_corners[_edges[e].From].First] = e;
        return e;
    }

    private void Triangle(int a, int b, int c)
    {
        (_triangles[_triangle], _triangles[_triangle + 1], _triangles[_triangle + 2]) = (a, b, c);
        _triangle += 3;
    }

    public void Read(AvatarData.Mesh mesh, int atlas)
    {
        int vertices = mesh.Tones.Length;
        if (vertices > _corners.Length) (_corners, _latest, _rim) = (new Corner[vertices], new int[vertices], new int[vertices]);
        if (mesh.Triangles.Length > _edges.Length) _edges = new Edge[mesh.Triangles.Length];
        _triangles = mesh.Triangles;
        _count = _edgeCount = _triangle = 0;
        var todo = new Stack<int>();
        Span<int> t = stackalloc int[3];
        var last = new Corner();
        while (_triangle < _triangles.Length)
        {
            ReadPaint(last);
            foreach (ref int k in t)
            {
                if (Symbol(Other + 1) == 1) k = Known(_latest[_count - Number(Other + 2)], 0, last.U, last.V, 3, out _);
                else
                {
                    last.X += Number(Other + 3);
                    last.Y += Number(Other + 3);
                    last.Z += Number(Other + 3);
                    ReadNear(ref last, last.U, last.V, 3);
                    k = Born(ref last, -1);
                }
                last = _corners[k];
            }
            Triangle(t[0], t[1], t[2]);
            for (int k = 0, e = _edgeCount; k < 3; k++) Add(t[k], t[(k + 1) % 3], t[(k + 2) % 3], e + (k + 2) % 3, e + (k + 1) % 3);
            for (int k = _edgeCount - 3; k < _edgeCount; k++)
                todo.Push(Link(k));
            int step = 5;
            while (todo.TryPop(out int e)) if (_edges[e].On) step = Over(e, step, todo);
        }
        for (int i = 0; i < vertices; i++)
        {
            ref var c = ref _corners[i];
            (mesh.Vertices[i * 3], mesh.Vertices[i * 3 + 1], mesh.Vertices[i * 3 + 2]) = (c.X / 2048f, c.Y / 2048f, c.Z / 2048f);
            (mesh.Normals[i * 3], mesh.Normals[i * 3 + 1], mesh.Normals[i * 3 + 2]) = ((float)c.Nx, (float)c.Ny, (float)c.Nz);
            (mesh.Uvs[i * 2], mesh.Uvs[i * 2 + 1]) = (c.U / (4f * atlas), c.V / (4f * atlas));
            (mesh.Tones[i], mesh.Rows[i], mesh.Kinds[i]) = ((byte)c.Tone, (byte)c.Row, (byte)c.Kind);
        }
    }

    /// <summary>What lies over an edge, which is off the rim then.</summary>
    private int Over(int edge, int was, Stack<int> todo)
    {
        var e = _edges[edge];
        _edges[edge].On = false;
        ref Edge before = ref _edges[e.Before], after = ref _edges[e.After];
        if (after.After == edge)
        {
            after.On = false;
            return was;
        }
        int step = Symbol(Step + was);
        if (step == None) return step;
        int firstA = _corners[e.From].First, firstB = _corners[e.To].First;
        int seams = (_latest[firstA] != firstA ? 1 : 0) + (_latest[firstB] != firstB ? 2 : 0);
        int x = step == Far ? _latest[_count - Number(Other + 2)] : step == Before ? before.From : step == After ? after.To : -1;
        int a1 = Known(e.From, seams, _corners[e.From].U, _corners[e.From].V, 0, out int na);
        ref Corner a = ref _corners[e.From], b = ref _corners[e.To], o = ref _corners[e.Opposite], a2 = ref _corners[a1];
        (_row, _kind) = (a2.Row, a2.Kind);
        int b1 = Known(e.To, 4 + seams * 3 + na, a2.U + b.U - a.U, a2.V + b.V - a.V, 1, out int nb);
        ref var b2 = ref _corners[b1];
        if (step == New)
        {
            var c = new Corner();
            double bend = 0;
            for (int k = 0; k < 3; k++) bend += Math.Abs(a2.N(k) - b2.N(k)) + Math.Abs(a2.N(k) - o.N(k));
            int turned = Size((int)(32 * bend));
            var (fx, fy) = Flat(0.75 * (a2.Nx + b2.Nx) - 0.5 * o.Nx, 0.75 * (a2.Ny + b2.Ny) - 0.5 * o.Ny, 0.75 * (a2.Nz + b2.Nz) - 0.5 * o.Nz);
            int d = Number(Normal + turned);
            c.FlatX = Turned(fx + d);
            c.FlatY = Turned(fy + Number(Normal + 8 + turned * 4 + Size(d) / 2));
            Round(ref c);
            int third = 0;
            for (int k = 1; k < 3; k++)
                if (Math.Abs(a2.N(k) + c.N(k) + (b2.N(k) + c.N(k))) > Math.Abs(a2.N(third) + c.N(third) + (b2.N(third) + c.N(third)))) third = k;
            int i = (third + 1) % 3, j = (third + 2) % 3;
            var (ex, ey, ez) = (a.X - b.X, a.Y - b.Y, a.Z - b.Z);
            int length = Math.Min(6, (32 - System.Numerics.BitOperations.LeadingZeroCount((uint)(ex * ex + ey * ey + ez * ez))) / 2);
            int Guess(in Corner a, in Corner b, in Corner o, int axis) => a.At(axis) + b.At(axis) - o.At(axis);
            d = Number(Place + length);
            int pi = Guess(a, b, o, i) + d, pj = Guess(a, b, o, j) + Number(Place + 8 + length * 4 + Size(d) / 2), pt = Guess(a, b, o, third);
            double High(in Corner f, double mi, double mj, double mt) => Math.Abs(mt) < 0.3 ? pt : f.At(third) - ((pi - f.At(i)) * mi + (pj - f.At(j)) * mj) / mt;
            double high = High(a, a2.N(i) + c.N(i), a2.N(j) + c.N(j), a2.N(third) + c.N(third));
            high += High(b, b2.N(i) + c.N(i), b2.N(j) + c.N(j), b2.N(third) + c.N(third));
            pt = Number(Place + 36 + length) + Nearest(high / 2);
            (c.X, c.Y, c.Z) = third == 0 ? (pt, pi, pj) : third == 1 ? (pj, pt, pi) : (pi, pj, pt);
            var (u, v) = Unrolled(a, b, o, a2, b2, c);
            d = Number(Uv + length);
            (c.U, c.V) = (u + d, v + Number(Uv + 8 + Size(d)));
            c.Tone = Nearest(0.75 * (a2.Tone + b2.Tone) - 0.5 * o.Tone) + Number(Tone + Size(Math.Abs(a2.Tone - b2.Tone) + Math.Abs(a2.Tone - o.Tone)));
            (c.Row, c.Kind) = (_row, _kind);
            x = Born(ref c, -1);
        }
        else
        {
            int first = _corners[x].First;
            var (u, v) = Unrolled(a, b, o, a2, b2, _corners[x]);
            x = Known(x, 16 + (step == Far ? 16 : 0) + (step == After ? 8 : 0) + (_latest[first] != first ? 4 : 0) + (na > 0 ? 2 : 0) + (nb > 0 ? 1 : 0), u, v, 2, out _);
        }
        Triangle(b1, a1, x);
        if (step == Before)
        {
            before.On = false;
            todo.Push(Link(Add(x, b1, a1, before.Before, e.After)));
        }
        else if (step == After)
        {
            after.On = false;
            todo.Push(Link(Add(a1, x, b1, e.Before, after.After)));
        }
        else
        {
            int first = Add(a1, x, b1, e.Before, _edgeCount + 1), second = Add(x, b1, a1, first, e.After);
            int touched = step == Far ? _rim[_corners[x].First] : -1;
            if (touched >= 0 && _edges[touched].On) (_edges[first].After, _edges[second].Before) = (touched, _edges[touched].Before); // the rim meets itself there: from now on two rims
            todo.Push(Link(first));
            todo.Push(Link(second));
        }
        return step;
    }

    private static (int, int) Unrolled(in Corner a, in Corner b, in Corner o, in Corner a1, in Corner b1, in Corner x)
    {
        double ex = b.X - a.X, ey = b.Y - a.Y, ez = b.Z - a.Z, gx = x.X - a.X, gy = x.Y - a.Y, gz = x.Z - a.Z, hx = o.X - a.X, hy = o.Y - a.Y, hz = o.Z - a.Z;
        double ee = ex * ex + ey * ey + ez * ez, along = (gx * ex + gy * ey + gz * ez) / ee, alongO = (hx * ex + hy * ey + hz * ez) / ee;
        double beside = Math.Sqrt(Math.Max(0, (gx * gx + gy * gy + gz * gz) / ee - along * along)), besideO = Math.Sqrt(Math.Max(0, (hx * hx + hy * hy + hz * hz) / ee - alongO * alongO));
        double u = b.U - a.U, v = b.V - a.V, u1 = b1.U - a1.U, v1 = b1.V - a1.V;
        double s = o.U - a.U - alongO * u, t = o.V - a.V - alongO * v, uu = Math.Max(1, u * u + v * v), k = beside / Math.Max(besideO, 0.05) / uu;
        double p = k * (s * u + t * v), q = k * (t * u - s * v);
        return (Nearest(a1.U + along * u1 - (p * u1 - q * v1)), Nearest(a1.V + along * v1 - (p * v1 + q * u1)));
    }
}

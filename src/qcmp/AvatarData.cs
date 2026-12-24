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
    public sealed record Mesh(float[] Vertices, float[] Normals, float[] Uvs, int[] Triangles, byte[] Tones, byte[] Rows, byte[] Kinds, int Density);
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
            int vertices = r.ReadUInt16(), indices = r.ReadInt32();
            Meshes[n] = new Mesh(new float[vertices * 3], new float[vertices * 3], new float[vertices * 2], new int[indices],
                new byte[vertices], new byte[vertices], new byte[vertices], r.ReadUInt16() * 4);
        }
        // Column by column through all meshes, each number as its difference from the one before (packed in the script).
        for (int k = 0; k < 11; k++)
        {
            var steps = Column(r, Meshes.Sum(m => m.Tones.Length), wide: k is < 3 or 6 or 7);
            int at = 0;
            foreach (var m in Meshes)
            {
                int v = 0;
                if (k < 8)
                {
                    var (to, size, first, scale) = k < 3 ? (m.Vertices, 3, k, 2048f) : k < 6 ? (m.Normals, 3, k - 3, 127f) : (m.Uvs, 2, k - 6, 4f * Atlas);
                    for (int i = first; i < to.Length; i += size)
                    {
                        v += steps[at++];
                        if (k is >= 3 and < 6) v = (sbyte)v; // one-byte columns wrap around
                        to[i] = v / scale;
                    }
                }
                else
                {
                    var to = k == 8 ? m.Tones : k == 9 ? m.Rows : m.Kinds;
                    for (int i = 0; i < to.Length; i++) to[i] = (byte)(v += steps[at++]);
                }
            }
        }
        foreach (var n in Meshes.Select(m => m.Normals)) // stored coarsely, so not quite of length 1
            for (int i = 0; i < n.Length; i += 3)
            {
                float length = MathF.Sqrt(n[i] * n[i] + n[i + 1] * n[i + 1] + n[i + 2] * n[i + 2]);
                (n[i], n[i + 1], n[i + 2]) = (n[i] / length, n[i + 1] / length, n[i + 2] / length);
            }
        var behind = Column(r, Meshes.Sum(m => m.Triangles.Length), wide: true);
        int next = 0;
        foreach (var m in Meshes)
            for (int i = 0, top = 0; i < m.Triangles.Length; i++)
                if ((m.Triangles[i] = top - behind[next++]) == top) top++;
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

    private static int[] Column(BinaryReader r, int count, bool wide)
    {
        var low = r.ReadBytes(count);
        var high = wide ? r.ReadBytes(count) : null;
        var all = new int[count];
        for (int i = 0; i < count; i++) all[i] = high == null ? low[i] : (short)(low[i] | high[i] << 8);
        return all;
    }
}

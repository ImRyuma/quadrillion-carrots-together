using System.IO.Compression;
using System.Reflection;

namespace Qcmp;

/// <summary>
/// The farm animals' meshes, joints and colours, read from avatars.bin (made by assets/avatar/build_avatars.py, which
/// describes the format). No game calls here: harness/avatarcheck compiles this file to check the data.
/// </summary>
internal sealed class AvatarData
{
    public sealed record Mesh(float[] Vertices, float[] Normals, float[] Uvs, int[] Triangles);
    /// <summary>
    /// Joints parents first; Parts are (joint, mesh) indices, Mirrored: to be shown as in a mirror. OwnHat: the joint of the headgear it was designed with.
    /// Crown: how high above the neck a hand lies on that joint's mesh, 0 for those that aren't on top of the head.
    /// </summary>
    public sealed record Animal(byte[] Pixels, float Height, string OwnHat, (string Name, string Parent, Vec3 At, float Crown)[] Joints, (byte Joint, byte Mesh, bool Mirrored)[] Parts);

    public readonly int TextureWidth, TextureHeight;
    public readonly Mesh[] Meshes;
    public readonly Animal[] Animals;
    public readonly string[] Rows; // what each row of colour in the textures is for, bottom first

    public AvatarData()
    {
        using var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("avatars.bin")
                      ?? throw new InvalidOperationException("avatars.bin is missing from the mod");
        using var r = new BinaryReader(new ZLibStream(s, CompressionMode.Decompress));
        TextureWidth = r.ReadByte();
        TextureHeight = r.ReadByte();
        Animals = new Animal[r.ReadByte()];
        Meshes = new Mesh[r.ReadByte()];
        Rows = new string[r.ReadByte()];
        for (int i = 0; i < Rows.Length; i++) Rows[i] = r.ReadString();
        for (int n = 0; n < Meshes.Length; n++)
        {
            int vertices = r.ReadUInt16(), indices = r.ReadUInt16();
            Meshes[n] = new Mesh(new float[vertices * 3], new float[vertices * 3], new float[vertices * 2], new int[indices]);
        }
        // Column by column through all meshes, each number as its difference from the one before (packed in the script).
        for (int k = 0; k < 8; k++)
        {
            var steps = Column(r, Meshes.Sum(m => m.Uvs.Length / 2), wide: k < 3);
            int at = 0;
            foreach (var m in Meshes)
            {
                var (to, size, first, scale) = k < 3 ? (m.Vertices, 3, k, 4096f) : k < 6 ? (m.Normals, 3, k - 3, 127f) : (m.Uvs, 2, k - 6, 255f);
                int v = 0;
                for (int i = first; i < to.Length; i += size)
                {
                    v += steps[at++];
                    if (k is >= 3 and < 6) v = (sbyte)v; else if (k >= 6) v = (byte)v; // one-byte columns wrap around
                    to[i] = v / scale;
                }
            }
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
            string ownHat = r.ReadString();
            var joints = new (string, string, Vec3, float)[r.ReadByte()];
            for (int i = 0; i < joints.Length; i++)
                joints[i] = (r.ReadString(), r.ReadString(), new Vec3(r.ReadSingle(), r.ReadSingle(), r.ReadSingle()), r.ReadSingle());
            var parts = new (byte, byte, bool)[r.ReadByte()];
            for (int i = 0; i < parts.Length; i++) parts[i] = (r.ReadByte(), r.ReadByte(), r.ReadBoolean());
            Animals[n] = new Animal(pixels, height, ownHat, joints, parts);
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

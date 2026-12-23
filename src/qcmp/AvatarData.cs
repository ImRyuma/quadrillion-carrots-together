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
    /// Joints parents first; Parts are (joint, mesh) indices. OwnHat: the joint of the headgear it was designed with.
    /// Crown: how high above the neck a hand lies on that joint's mesh, 0 for those that aren't on top of the head.
    /// </summary>
    public sealed record Animal(byte[] Pixels, float Height, string OwnHat, (string Name, string Parent, Vec3 At, float Crown)[] Joints, (byte Joint, byte Mesh)[] Parts);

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
            var m = Meshes[n] = new Mesh(new float[vertices * 3], new float[vertices * 3], new float[vertices * 2], new int[indices]);
            for (int i = 0; i < m.Vertices.Length; i++) m.Vertices[i] = r.ReadInt16() / 16384f;
            for (int i = 0; i < m.Normals.Length; i++) m.Normals[i] = r.ReadSByte() / 127f;
            for (int i = 0; i < m.Uvs.Length; i++) m.Uvs[i] = r.ReadByte() / 255f;
            for (int i = 0; i < indices; i++) m.Triangles[i] = r.ReadUInt16();
        }
        for (int n = 0; n < Animals.Length; n++)
        {
            var pixels = new byte[TextureWidth * TextureHeight * 4]; // RGBA, bottom row first
            for (int i = 0; i < pixels.Length; i++) pixels[i] = i % 4 == 3 ? (byte)255 : r.ReadByte();
            float height = r.ReadSingle();
            string ownHat = r.ReadString();
            var joints = new (string, string, Vec3, float)[r.ReadByte()];
            for (int i = 0; i < joints.Length; i++)
                joints[i] = (r.ReadString(), r.ReadString(), new Vec3(r.ReadSingle(), r.ReadSingle(), r.ReadSingle()), r.ReadSingle());
            var parts = new (byte, byte)[r.ReadByte()];
            for (int i = 0; i < parts.Length; i++) parts[i] = (r.ReadByte(), r.ReadByte());
            Animals[n] = new Animal(pixels, height, ownHat, joints, parts);
        }
    }
}

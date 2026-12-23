using System.Reflection;

namespace Qcmp;

/// <summary>
/// One mesh of the farmer cat, in its pivot's space, read from cat.bin (made by assets/avatar/build_cat.py, which
/// describes the format). No game calls here: harness/catcheck compiles this file to check the data.
/// </summary>
internal sealed record CatMesh(string Pivot, bool PlayerColor, float[] Vertices, float[] Normals, float[] Uvs, int[] Triangles)
{
    /// <summary>The shared texture (RGBA, bottom row first) and every mesh.</summary>
    public static (int Width, int Height, byte[] Pixels, List<CatMesh> Meshes) Load()
    {
        using var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("cat.bin")
                      ?? throw new InvalidOperationException("cat.bin is missing from the mod");
        using var r = new BinaryReader(s);
        if (r.ReadUInt32() != 0x54414351) throw new InvalidDataException("cat.bin: not a cat"); // "QCAT"
        int width = r.ReadByte(), height = r.ReadByte();
        var pixels = new byte[width * height * 4];
        for (int i = 0; i < pixels.Length; i++) pixels[i] = i % 4 == 3 ? (byte)255 : r.ReadByte();
        var meshes = new List<CatMesh>();
        for (int n = r.ReadByte(); n > 0; n--)
        {
            var pivot = r.ReadString();
            bool player = r.ReadByte() != 0;
            int vertices = r.ReadUInt16(), indices = r.ReadUInt16();
            var m = new CatMesh(pivot, player, new float[vertices * 3], new float[vertices * 3], new float[vertices * 2], new int[indices]);
            for (int i = 0; i < m.Vertices.Length; i++) m.Vertices[i] = r.ReadInt16() / 16384f;
            for (int i = 0; i < m.Normals.Length; i++) m.Normals[i] = r.ReadSByte() / 127f;
            for (int i = 0; i < m.Uvs.Length; i++) m.Uvs[i] = r.ReadByte() / 255f;
            for (int i = 0; i < indices; i++) m.Triangles[i] = r.ReadUInt16();
            meshes.Add(m);
        }
        return (width, height, pixels, meshes);
    }
}

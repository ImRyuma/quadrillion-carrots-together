namespace Qcmp;

/// <summary>
/// The farmer cat as Unity objects: meshes, texture and materials made once and shared by every avatar. Main thread only.
/// </summary>
internal static unsafe class CatModel
{
    private const string Core = "UnityEngine.CoreModule";

    private static readonly List<(string pivot, bool player, nint mesh)> Meshes = new(); // gchandles, as the ones below
    private static readonly Dictionary<int, nint> PlayerMats = new();
    private static nint _texture, _material;
    private static nint _meshFilterClass, _meshRendererClass, _setSharedMesh;

    /// <summary>Hangs the cat's meshes on these pivots, dressed in the player's colour. Throws if anything is missing.</summary>
    public static void Attach(Dictionary<string, nint> pivots, byte id)
    {
        if (Meshes.Count == 0 || !Unity.Alive(Il2Cpp.Target(_texture)) || !Unity.Alive(Il2Cpp.Target(_material))
            || Meshes.Any(m => !Unity.Alive(Il2Cpp.Target(m.mesh)))) Build();
        int ci = PlayerColors.Index(id);
        if (!PlayerMats.TryGetValue(ci, out var mine) || !Unity.Alive(Il2Cpp.Target(mine)))
            PlayerMats[ci] = mine = Material(PlayerColors.For(id));
        foreach (var (pivot, player, mesh) in Meshes)
        {
            var go = Unity.NewGameObject(player ? "Clothes" : "Cat");
            Unity.SetParent(Unity.GameObjectTransform(go), pivots[pivot], false);
            Il2Cpp.Invoke(_setSharedMesh, Unity.AddComponent(go, _meshFilterClass), Il2Cpp.Target(mesh));
            Unity.AddComponent(go, _meshRendererClass);
            Unity.SetMaterial(go, Il2Cpp.Target(player ? mine : _material));
        }
    }

    private static void Build()
    {
        foreach (var m in Meshes) Il2Cpp.Free(m.mesh);
        foreach (var h in PlayerMats.Values) Il2Cpp.Free(h);
        Il2Cpp.Free(_texture);
        Il2Cpp.Free(_material);
        Meshes.Clear();
        PlayerMats.Clear();
        _texture = _material = 0;

        var meshClass = Il2Cpp.Class(Core, "UnityEngine", "Mesh");
        _meshFilterClass = Il2Cpp.Class(Core, "UnityEngine", "MeshFilter");
        _meshRendererClass = Il2Cpp.Class(Core, "UnityEngine", "MeshRenderer");
        _setSharedMesh = Il2Cpp.Method(_meshFilterClass, "set_sharedMesh", "UnityEngine.Mesh");
        var ctor = Il2Cpp.Method(meshClass, ".ctor", 0);
        var setVertices = Il2Cpp.Method(meshClass, "set_vertices", "UnityEngine.Vector3[]");
        var setNormals = Il2Cpp.Method(meshClass, "set_normals", "UnityEngine.Vector3[]");
        var setUv = Il2Cpp.Method(meshClass, "set_uv", "UnityEngine.Vector2[]");
        var setTriangles = Il2Cpp.Method(meshClass, "set_triangles", "System.Int32[]"); // also sets the bounds
        var vector3 = Il2Cpp.Class(Core, "UnityEngine", "Vector3");
        var vector2 = Il2Cpp.Class(Core, "UnityEngine", "Vector2");

        var (width, height, pixels, meshes) = CatMesh.Load();
        _texture = Texture(width, height, pixels);
        _material = Material(new Unity.Color(1f, 1f, 1f));
        var built = new List<(string, bool, nint)>();
        foreach (var m in meshes)
        {
            var mesh = Il2Cpp.New(meshClass);
            Il2Cpp.Invoke(ctor, mesh);
            built.Add((m.Pivot, m.PlayerColor, Keep(mesh)));
            Il2Cpp.Invoke(setVertices, mesh, Unity.NewArray(vector3, m.Vertices.Length / 3, m.Vertices));
            Il2Cpp.Invoke(setNormals, mesh, Unity.NewArray(vector3, m.Normals.Length / 3, m.Normals));
            Il2Cpp.Invoke(setUv, mesh, Unity.NewArray(vector2, m.Uvs.Length / 2, m.Uvs));
            Il2Cpp.Invoke(setTriangles, mesh, Il2Cpp.NewIntArray(m.Triangles));
        }
        Meshes.AddRange(built);
        Log.Info($"avatar: cat model, {meshes.Count} meshes, {meshes.Sum(m => m.Triangles.Length) / 3} triangles");
    }

    private static nint Texture(int width, int height, byte[] pixels)
    {
        var klass = Il2Cpp.Class(Core, "UnityEngine", "Texture2D");
        var texture = Il2Cpp.New(klass);
        int rgba32 = 4;
        byte no = 0;
        Il2Cpp.Invoke(Il2Cpp.Method(klass, ".ctor", "System.Int32", "System.Int32", "UnityEngine.TextureFormat", "System.Boolean"),
            texture, (nint)(&width), (nint)(&height), (nint)(&rgba32), (nint)(&no)); // no mipmaps: they would mix the colour rows
        var handle = Keep(texture);
        Il2Cpp.Invoke(Il2Cpp.Method(klass, "LoadRawTextureData", "System.Byte[]"), texture,
            Unity.NewArray(Il2Cpp.Class("mscorlib", "System", "Byte"), pixels.Length, pixels));
        Il2Cpp.Invoke(Il2Cpp.Method(klass, "Apply", "System.Boolean", "System.Boolean"), texture, (nint)(&no), (nint)(&no));
        return handle;
    }

    private static nint Material(Unity.Color color)
    {
        var klass = Il2Cpp.Class(Core, "UnityEngine", "Material");
        var material = Unity.MakeMaterial(color);
        var handle = Keep(material);
        Il2Cpp.Invoke(Il2Cpp.Method(klass, "SetTexture", "System.String", "UnityEngine.Texture"), material,
            Il2Cpp.NewString("_BaseMap"), Il2Cpp.Target(_texture));
        float smoothness = 0.15f; // matt, like the game's own props
        Il2Cpp.Invoke(Il2Cpp.Method(klass, "SetFloat", "System.String", "System.Single"), material,
            Il2Cpp.NewString("_Smoothness"), (nint)(&smoothness));
        return handle;
    }

    /// <summary>A gchandle, and the flag that keeps Unity from unloading the asset when a scene loads.</summary>
    private static nint Keep(nint asset)
    {
        int dontUnloadUnusedAsset = 32;
        Il2Cpp.Invoke(Il2Cpp.Method(Il2Cpp.Class(Core, "UnityEngine", "Object"), "set_hideFlags", "UnityEngine.HideFlags"),
            asset, (nint)(&dontUnloadUnusedAsset));
        return Il2Cpp.Pin(asset);
    }
}

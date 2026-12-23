namespace Qcmp;

/// <summary>
/// The farm animals as Unity objects: meshes, textures and materials, each made the first time an avatar needs it and
/// shared by every avatar from then on. Main thread only.
/// </summary>
internal static unsafe class AvatarModel
{
    private const string Core = "UnityEngine.CoreModule";

    private static AvatarData? _data;
    private static nint[] _meshes = [], _textures = []; // gchandles by mesh and by model, 0 = not made yet
    private static readonly Dictionary<(int Model, int Color), nint> Materials = new(); // colour -1: the texture's own
    private static nint _meshClass, _meshFilterClass, _meshRendererClass, _vector2, _vector3,
        _ctor, _setVertices, _setNormals, _setUv, _setTriangles, _setSharedMesh;

    /// <summary>
    /// Builds a model's joints under root, filled in as they are made, with its meshes dressed in the player's colour.
    /// Throws if anything is missing.
    /// </summary>
    public static AvatarData.Look Build(byte model, nint root, byte id, Dictionary<string, nint> joints)
    {
        if (_data == null) Init();
        var look = _data!.Looks[model];
        if (Dead(ref _textures[model]))
        {
            _textures[model] = Texture(look.Pixels);
            foreach (var m in Materials.Values) Il2Cpp.Free(m);
            Materials.Clear();
        }
        nint own = Material(model, -1, new Unity.Color(1f, 1f, 1f)), mine = Material(model, PlayerColors.Index(id), PlayerColors.For(id));
        foreach (var (_, mesh) in look.Parts)
            if (Dead(ref _meshes[mesh])) _meshes[mesh] = Mesh(_data.Meshes[mesh]);

        foreach (var (name, parent, at) in look.Joints)
        {
            var t = joints[name] = Unity.GameObjectTransform(Unity.NewGameObject(name));
            Unity.SetParent(t, parent == "" ? root : joints[parent], false);
            Unity.SetLocalPosition(t, at);
        }
        foreach (var (joint, mesh) in look.Parts)
        {
            bool player = _data.Meshes[mesh].PlayerColor;
            var go = Unity.NewGameObject(player ? "Clothes" : "Animal");
            Unity.SetParent(Unity.GameObjectTransform(go), joints[look.Joints[joint].Name], false);
            Il2Cpp.Invoke(_setSharedMesh, Unity.AddComponent(go, _meshFilterClass), Il2Cpp.Target(_meshes[mesh]));
            Unity.AddComponent(go, _meshRendererClass);
            Unity.SetMaterial(go, Il2Cpp.Target(player ? mine : own));
        }
        return look;
    }

    private static void Init()
    {
        _meshClass = Il2Cpp.Class(Core, "UnityEngine", "Mesh");
        _meshFilterClass = Il2Cpp.Class(Core, "UnityEngine", "MeshFilter");
        _meshRendererClass = Il2Cpp.Class(Core, "UnityEngine", "MeshRenderer");
        _vector2 = Il2Cpp.Class(Core, "UnityEngine", "Vector2");
        _vector3 = Il2Cpp.Class(Core, "UnityEngine", "Vector3");
        _setSharedMesh = Il2Cpp.Method(_meshFilterClass, "set_sharedMesh", "UnityEngine.Mesh");
        _ctor = Il2Cpp.Method(_meshClass, ".ctor", 0);
        _setVertices = Il2Cpp.Method(_meshClass, "set_vertices", "UnityEngine.Vector3[]");
        _setNormals = Il2Cpp.Method(_meshClass, "set_normals", "UnityEngine.Vector3[]");
        _setUv = Il2Cpp.Method(_meshClass, "set_uv", "UnityEngine.Vector2[]");
        _setTriangles = Il2Cpp.Method(_meshClass, "set_triangles", "System.Int32[]"); // also sets the bounds
        var data = new AvatarData();
        _meshes = new nint[data.Meshes.Length];
        _textures = new nint[data.Looks.Length];
        _data = data;
    }

    private static nint Mesh(AvatarData.Mesh m)
    {
        var mesh = Il2Cpp.New(_meshClass);
        Il2Cpp.Invoke(_ctor, mesh);
        var handle = Keep(mesh);
        Il2Cpp.Invoke(_setVertices, mesh, Unity.NewArray(_vector3, m.Vertices.Length / 3, m.Vertices));
        Il2Cpp.Invoke(_setNormals, mesh, Unity.NewArray(_vector3, m.Normals.Length / 3, m.Normals));
        Il2Cpp.Invoke(_setUv, mesh, Unity.NewArray(_vector2, m.Uvs.Length / 2, m.Uvs));
        Il2Cpp.Invoke(_setTriangles, mesh, Il2Cpp.NewIntArray(m.Triangles));
        return handle;
    }

    private static nint Texture(byte[] pixels)
    {
        var klass = Il2Cpp.Class(Core, "UnityEngine", "Texture2D");
        var texture = Il2Cpp.New(klass);
        int width = _data!.TextureWidth, height = _data.TextureHeight, rgba32 = 4;
        byte no = 0;
        Il2Cpp.Invoke(Il2Cpp.Method(klass, ".ctor", "System.Int32", "System.Int32", "UnityEngine.TextureFormat", "System.Boolean"),
            texture, (nint)(&width), (nint)(&height), (nint)(&rgba32), (nint)(&no)); // no mipmaps: they would mix the colour rows
        var handle = Keep(texture);
        Il2Cpp.Invoke(Il2Cpp.Method(klass, "LoadRawTextureData", "System.Byte[]"), texture,
            Unity.NewArray(Il2Cpp.Class("mscorlib", "System", "Byte"), pixels.Length, pixels));
        Il2Cpp.Invoke(Il2Cpp.Method(klass, "Apply", "System.Boolean", "System.Boolean"), texture, (nint)(&no), (nint)(&no));
        return handle;
    }

    private static nint Material(byte model, int colorIndex, Unity.Color color)
    {
        var handle = Materials.GetValueOrDefault((model, colorIndex));
        if (!Dead(ref handle)) return handle;
        var klass = Il2Cpp.Class(Core, "UnityEngine", "Material");
        var material = Unity.MakeMaterial(color);
        Materials[(model, colorIndex)] = handle = Keep(material);
        Il2Cpp.Invoke(Il2Cpp.Method(klass, "SetTexture", "System.String", "UnityEngine.Texture"), material,
            Il2Cpp.NewString("_BaseMap"), Il2Cpp.Target(_textures[model]));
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

    /// <summary>Not made yet, or destroyed by the game: to be made again.</summary>
    private static bool Dead(ref nint handle)
    {
        if (handle != 0 && Unity.Alive(Il2Cpp.Target(handle))) return false;
        Il2Cpp.Free(handle);
        handle = 0;
        return true;
    }
}

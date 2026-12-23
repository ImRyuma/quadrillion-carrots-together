namespace Qcmp;

/// <summary>
/// One farm animal as Unity objects. The meshes are made the first time an avatar needs them and shared by all from then
/// on; each avatar has a small texture and a material of its own, which a change of colours only repaints. Main thread only.
/// </summary>
internal sealed unsafe class AvatarModel(int layer)
{
    private const string Core = "UnityEngine.CoreModule";

    private static AvatarData? _data;
    private static nint[] _meshes = []; // gchandles, 0 = not made yet
    private static nint _meshClass, _meshFilterClass, _meshRendererClass, _vector2, _vector3,
        _ctor, _setVertices, _setNormals, _setUv, _setTriangles, _setSharedMesh, _setLayer, _loadPixels, _apply;

    private nint _texture, _material; // gchandles
    private readonly HashSet<string> _made = new(); // the wearables that have their mesh
    private AvatarData.Animal _animal = null!;

    public readonly Dictionary<string, nint> Joints = new();
    public float Height => _animal.Height;
    /// <summary>How high above the neck a hand on the head lies.</summary>
    public float Crown { get; private set; }

    /// <summary>Makes the joints under root, with their meshes. Throws if anything is missing: then call Destroy.</summary>
    public void Build(Look look, Unity.Color player, nint root)
    {
        if (_data == null) Init();
        _animal = _data!.Animals[look.Model];
        Joints.Clear();
        _made.Clear();
        foreach (var (name, parent, at, _) in _animal.Joints)
        {
            var t = Joints[name] = Unity.GameObjectTransform(Unity.NewGameObject(name));
            Unity.SetParent(t, parent == "" ? root : Joints[parent], false);
            Unity.SetLocalPosition(t, at);
        }
        Paint(look, player);
        foreach (var (name, _, _, _) in _animal.Joints)
            if (!Look.Wearable.Contains(name)) AddMeshes(name);
        Dress(look);
    }

    public void Paint(Look look, Unity.Color player)
    {
        var pixels = look.Paint(_data!, player);
        if (_material == 0) MakeMaterial();
        byte no = 0;
        var texture = Il2Cpp.Target(_texture);
        Il2Cpp.Invoke(_loadPixels, texture, Unity.NewArray(Il2Cpp.Class("mscorlib", "System", "Byte"), pixels.Length, pixels));
        Il2Cpp.Invoke(_apply, texture, (nint)(&no), (nint)(&no));
    }

    /// <summary>Shows what the look wears on its head.</summary>
    public void Dress(Look look)
    {
        var worn = look.Worn(_animal.OwnHat);
        Crown = 0;
        foreach (var (name, _, _, crown) in _animal.Joints)
        {
            bool wearable = Look.Wearable.Contains(name), on = !wearable || worn.Contains(name);
            if (on) Crown = Math.Max(Crown, crown);
            if (!wearable) continue;
            if (on && _made.Add(name)) AddMeshes(name);
            Unity.SetActive(Unity.ComponentGameObject(Joints[name]), on);
        }
    }

    public void Destroy()
    {
        if (Joints.TryGetValue("Body", out var body) && Unity.Alive(body)) Unity.Destroy(Unity.ComponentGameObject(body));
        foreach (var handle in new[] { _material, _texture })
        {
            if (handle == 0) continue;
            if (Unity.Alive(Il2Cpp.Target(handle))) Unity.Destroy(Il2Cpp.Target(handle));
            Il2Cpp.Free(handle);
        }
        _material = _texture = 0;
    }

    private void AddMeshes(string name)
    {
        foreach (var (joint, mesh, mirrored) in _animal.Parts)
        {
            if (_animal.Joints[joint].Name != name) continue;
            if (Dead(ref _meshes[mesh])) _meshes[mesh] = Mesh(_data!.Meshes[mesh]);
            var go = Unity.NewGameObject("Mesh");
            int l = layer;
            if (l != 0) Il2Cpp.Invoke(_setLayer, go, (nint)(&l));
            Unity.SetParent(Unity.GameObjectTransform(go), Joints[name], false);
            if (mirrored) Unity.SetLocalScale(Unity.GameObjectTransform(go), new Vec3(-1, 1, 1));
            Il2Cpp.Invoke(_setSharedMesh, Unity.AddComponent(go, _meshFilterClass), Il2Cpp.Target(_meshes[mesh]));
            Unity.AddComponent(go, _meshRendererClass);
            Unity.SetMaterial(go, Il2Cpp.Target(_material));
        }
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
        _setLayer = Il2Cpp.Method(Il2Cpp.Class(Core, "UnityEngine", "GameObject"), "set_layer", 1);
        var texture = Il2Cpp.Class(Core, "UnityEngine", "Texture2D");
        _loadPixels = Il2Cpp.Method(texture, "LoadRawTextureData", "System.Byte[]");
        _apply = Il2Cpp.Method(texture, "Apply", "System.Boolean", "System.Boolean");
        var data = new AvatarData();
        _meshes = new nint[data.Meshes.Length];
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

    private void MakeMaterial()
    {
        var klass = Il2Cpp.Class(Core, "UnityEngine", "Texture2D");
        var texture = Il2Cpp.New(klass);
        int width = _data!.TextureWidth, height = _data.TextureHeight, rgba32 = 4;
        byte no = 0;
        Il2Cpp.Invoke(Il2Cpp.Method(klass, ".ctor", "System.Int32", "System.Int32", "UnityEngine.TextureFormat", "System.Boolean"),
            texture, (nint)(&width), (nint)(&height), (nint)(&rgba32), (nint)(&no)); // no mipmaps: they would mix the colour rows
        _texture = Keep(texture);
        klass = Il2Cpp.Class(Core, "UnityEngine", "Material");
        var material = Unity.MakeMaterial(new Unity.Color(1f, 1f, 1f));
        _material = Keep(material);
        Il2Cpp.Invoke(Il2Cpp.Method(klass, "SetTexture", "System.String", "UnityEngine.Texture"), material,
            Il2Cpp.NewString("_BaseMap"), Il2Cpp.Target(_texture));
        float smoothness = 0.15f; // matt, like the game's own props
        Il2Cpp.Invoke(Il2Cpp.Method(klass, "SetFloat", "System.String", "System.Single"), material,
            Il2Cpp.NewString("_Smoothness"), (nint)(&smoothness));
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

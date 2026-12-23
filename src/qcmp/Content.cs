using System.Diagnostics;
using System.Text.Json;

namespace Qcmp;

/// <summary>
/// Puts what mods bring (ContentFiles) in the place of the game's own pictures, models and sounds of the same name, each
/// time the game has loaded a scene. Pictures, and models the game left writable (its carrots), are changed themselves;
/// for the others whatever uses the game's gets the mod's. Nothing here reaches the saves. Main thread only.
/// </summary>
internal static unsafe class Content
{
    private const string Core = "UnityEngine.CoreModule";

    /// <summary>Where a game object keeps a sound: a reference at Offset, an array of them, or objects that do (Inner).</summary>
    private sealed record Slot(int Offset, bool Array, List<Slot>? Inner);

    private static readonly HashSet<nint> _known = new();                  // assets already changed, or our own; all pinned
    private static readonly Dictionary<nint, nint> _instead = new();       // the game's model or sound -> ours; all pinned
    private static readonly Dictionary<string, nint> _models = new(), _sounds = new();
    private static readonly List<nint> _held = new();                       // what All returned, kept alive until the pass is over
    private static readonly HashSet<string> _done = new(), _failed = new(); // "textures/NAME"...
    private static List<(nint klass, List<Slot> slots)>? _holders;
    private static nint _findAll, _getName, _sceneCount, _texture, _mesh, _clip, _filter, _skinned, _source, _loadImage, _isReadable,
        _filterGet, _filterSet, _skinnedGet, _sourceGet, _sourceSet, _playing, _play, _trial;
    private static string _scene = "";
    private static int _scenes, _uses;
    private static float _again = float.MaxValue;
    private static bool _broken;

    /// <summary>Every frame.</summary>
    public static void Tick()
    {
        if (_broken || ContentFiles.Textures.Count + ContentFiles.Models.Count + ContentFiles.Sounds.Count == 0) return;
        try
        {
            if (_findAll == 0) Init();
            int scenes = Il2Cpp.UnboxValue<int>(Il2Cpp.Invoke(_sceneCount, 0));
            bool changed = scenes != _scenes || Mod.Scene != _scene;
            if (!changed && Unity.RealTime < _again) return;
            (_scenes, _scene) = (scenes, Mod.Scene);
            _again = changed ? Unity.RealTime + 3 : float.MaxValue; // once more for what comes just after a scene
            try { Replace(); }
            finally { LetGo(); }
        }
        catch (Exception e)
        {
            _broken = true;
            Log.Error("content mods (stopped)", e);
        }
    }

    private static void Init()
    {
        var obj = Il2Cpp.Class(Core, "UnityEngine", "Object");
        _getName = Il2Cpp.Method(obj, "get_name", 0);
        _sceneCount = Il2Cpp.Method(Il2Cpp.Class(Core, "UnityEngine.SceneManagement", "SceneManager"), "get_sceneCount", 0);
        _texture = Il2Cpp.Class(Core, "UnityEngine", "Texture2D");
        _mesh = Il2Cpp.Class(Core, "UnityEngine", "Mesh");
        _isReadable = Il2Cpp.Method(_mesh, "get_isReadable", 0);
        _filter = Il2Cpp.Class(Core, "UnityEngine", "MeshFilter");
        _filterGet = Il2Cpp.Method(_filter, "get_sharedMesh", 0);
        _filterSet = Il2Cpp.Method(_filter, "set_sharedMesh", 1);
        _skinned = Il2Cpp.Class(Core, "UnityEngine", "SkinnedMeshRenderer");
        _skinnedGet = Il2Cpp.Method(_skinned, "get_sharedMesh", 0);
        _loadImage = Il2Cpp.Method(Il2Cpp.Class("UnityEngine.ImageConversionModule", "UnityEngine", "ImageConversion"), "LoadImage", "UnityEngine.Texture2D", "System.Byte[]");
        _clip = Il2Cpp.Class("UnityEngine.AudioModule", "UnityEngine", "AudioClip");
        _source = Il2Cpp.Class("UnityEngine.AudioModule", "UnityEngine", "AudioSource");
        _sourceGet = Il2Cpp.Method(_source, "get_clip", 0);
        _sourceSet = Il2Cpp.Method(_source, "set_clip", 1);
        _playing = Il2Cpp.Method(_source, "get_isPlaying", 0);
        _play = Il2Cpp.Method(_source, "Play", 0);
        _findAll = Il2Cpp.Method(Il2Cpp.Class(Core, "UnityEngine", "Resources"), "FindObjectsOfTypeAll", "System.Type");
    }

    /// <summary>Every loaded object of a type, in scenes or not (prefabs, assets).</summary>
    private static List<nint> All(nint klass)
    {
        var array = Il2Cpp.Invoke(_findAll, 0, Il2Cpp.TypeObject(klass));
        _held.Add(Il2Cpp.Pin(array)); // the collector doesn't see our list
        return Il2Cpp.ArrayItems(array);
    }

    private static void LetGo()
    {
        foreach (var h in _held) Il2Cpp.Free(h);
        _held.Clear();
    }

    private static string Name(nint o) => Il2Cpp.ReadString(Il2Cpp.Invoke(_getName, o)) ?? "";

    private static void Replace()
    {
        long began = Stopwatch.GetTimestamp();
        int uses = 0;

        if (ContentFiles.Textures.Count > 0)
            Each(_texture, "textures", ContentFiles.Textures, (texture, _, file) =>
            {
                bool Load(nint into) => Il2Cpp.UnboxValue<byte>(Il2Cpp.Invoke(_loadImage, 0, into, Unity.NewArray(Il2Cpp.Class("mscorlib", "System", "Byte"), file.Length, file))) != 0;
                if (_trial == 0)
                {
                    int side = 2;
                    Il2Cpp.Pin(_trial = Il2Cpp.New(_texture));
                    Il2Cpp.Invoke(Il2Cpp.Method(_texture, ".ctor", 2), _trial, (nint)(&side), (nint)(&side));
                    _known.Add(_trial);
                }
                if (!Load(_trial) || !Load(texture)) throw new InvalidOperationException("Unity can't read that picture"); // a bad one would wipe the game's
                uses++;
            });

        if (ContentFiles.Models.Count > 0)
        {
            All(_mesh); // held, so that the ones found below stay the same objects
            var moving = All(_skinned).Select(r => Il2Cpp.Invoke(_skinnedGet, r)).ToHashSet();
            Each(_mesh, "models", ContentFiles.Models, (mesh, name, model) =>
            {
                if (moving.Contains(mesh)) throw new InvalidOperationException("the game bends that model with bones, which an OBJ hasn't got");
                if (Il2Cpp.UnboxValue<byte>(Il2Cpp.Invoke(_isReadable, mesh)) != 0) { Fill(mesh, model); uses++; return; }
                if (!_models.TryGetValue(name, out var ours))
                {
                    ours = Il2Cpp.New(_mesh);
                    Il2Cpp.Invoke(Il2Cpp.Method(_mesh, ".ctor", 0), ours);
                    Keep(_models, name, ours);
                    Fill(ours, model);
                }
                _instead[mesh] = ours;
            });
            foreach (var f in All(_filter))
                if (_instead.TryGetValue(Il2Cpp.Invoke(_filterGet, f), out var ours)) { Il2Cpp.Invoke(_filterSet, f, ours); uses++; }
        }

        if (ContentFiles.Sounds.Count > 0)
        {
            Each(_clip, "sounds", ContentFiles.Sounds, (clip, name, sound) =>
            {
                if (!_sounds.TryGetValue(name, out var ours))
                {
                    Keep(_sounds, name, ours = MakeClip(name, sound));
                    ContentFiles.Sounds[name] = sound with { Samples = [] }; // Unity has its own copy
                }
                _instead[clip] = ours;
            });
            foreach (var s in All(_source))
            {
                if (!_instead.TryGetValue(Il2Cpp.Invoke(_sourceGet, s), out var ours)) continue;
                bool playing = Il2Cpp.UnboxValue<byte>(Il2Cpp.Invoke(_playing, s)) != 0;
                Il2Cpp.Invoke(_sourceSet, s, ours); // stops it
                if (playing) Il2Cpp.Invoke(_play, s);
                uses++;
            }
            _holders ??= FindHolders();
            foreach (var (klass, slots) in _holders)
                foreach (var o in All(klass)) uses += Swap(o, slots);
        }
        _uses += uses;
        Log.Info($"content: {_scene}: {uses} places changed, {_done.Count} files in use, in {Stopwatch.GetElapsedTime(began).TotalMilliseconds:F0} ms");
        if (_scene != "World") return;
        var unused = Files().Where(f => !_done.Contains(f) && !_failed.Contains(f)).ToList();
        if (unused.Count > 0) Log.Warn($"content: nothing here has the name of {string.Join(", ", unused.Take(20))}");
    }

    private static IEnumerable<string> Files() => ContentFiles.Textures.Keys.Select(n => "textures/" + n)
        .Concat(ContentFiles.Models.Keys.Select(n => "models/" + n)).Concat(ContentFiles.Sounds.Keys.Select(n => "sounds/" + n));

    /// <summary>Calls change for each of the game's assets that a mod's file is for and that wasn't seen before.</summary>
    private static void Each<T>(nint klass, string folder, Dictionary<string, T> files, Action<nint, string, T> change)
    {
        foreach (var o in All(klass))
        {
            if (_known.Contains(o)) continue;
            var name = Name(o);
            var file = $"{folder}/{name}";
            if (!files.TryGetValue(name, out var item) || _failed.Contains(file)) continue;
            Il2Cpp.Pin(o);
            _known.Add(o);
            try { change(o, name, item); _done.Add(file); }
            catch (Exception e)
            {
                _failed.Add(file);
                Log.Error($"content: {file} isn't replaced", e);
            }
        }
    }

    /// <summary>Ours: named like the game's, never collected or unloaded.</summary>
    private static void Keep(Dictionary<string, nint> made, string name, nint asset)
    {
        int dontUnloadUnusedAsset = 32;
        var obj = Il2Cpp.Class(Core, "UnityEngine", "Object");
        Il2Cpp.Pin(asset);
        _known.Add(asset);
        made[name] = asset;
        Il2Cpp.Invoke(Il2Cpp.Method(obj, "set_name", 1), asset, Il2Cpp.NewString(name));
        Il2Cpp.Invoke(Il2Cpp.Method(obj, "set_hideFlags", 1), asset, (nint)(&dontUnloadUnusedAsset));
    }

    private static void Fill(nint mesh, ContentFiles.Model m)
    {
        nint Of(string name) => Il2Cpp.Class(Core, "UnityEngine", name);
        int points = m.Vertices.Length / 3, wide = points > 65535 ? 1 : 0, parts = m.Parts.Length;
        Il2Cpp.Invoke(Il2Cpp.Method(_mesh, "Clear", 0), mesh);
        Il2Cpp.Invoke(Il2Cpp.Method(_mesh, "set_indexFormat", 1), mesh, (nint)(&wide));
        Il2Cpp.Invoke(Il2Cpp.Method(_mesh, "set_vertices", 1), mesh, Unity.NewArray(Of("Vector3"), points, m.Vertices));
        Il2Cpp.Invoke(Il2Cpp.Method(_mesh, "set_normals", 1), mesh, Unity.NewArray(Of("Vector3"), points, m.Normals));
        Il2Cpp.Invoke(Il2Cpp.Method(_mesh, "set_uv", 1), mesh, Unity.NewArray(Of("Vector2"), points, m.Uvs));
        if (m.Colours != null) Il2Cpp.Invoke(Il2Cpp.Method(_mesh, "set_colors", 1), mesh, Unity.NewArray(Of("Color"), points, m.Colours));
        Il2Cpp.Invoke(Il2Cpp.Method(_mesh, "set_subMeshCount", 1), mesh, (nint)(&parts));
        for (int i = 0; i < parts; i++)
            Il2Cpp.Invoke(Il2Cpp.Method(_mesh, "SetTriangles", "System.Int32[]", "System.Int32"), mesh, Il2Cpp.NewIntArray(m.Parts[i]), (nint)(&i));
        Il2Cpp.Invoke(Il2Cpp.Method(_mesh, "RecalculateTangents", 0), mesh); // for normal maps
        Il2Cpp.Invoke(Il2Cpp.Method(_mesh, "RecalculateBounds", 0), mesh);
    }

    // ---------------------------------------------------------------- sounds

    private struct Span { public void* Begin; public int Length; } // UnityEngine.Bindings.ManagedSpanWrapper

    /// <summary>The game was built without AudioClip.Create and SetData, but the engine still has what they call.</summary>
    private static nint MakeClip(string name, ContentFiles.Sound s)
    {
        static nint Call(string method) => Il2Cpp.ResolveICall("UnityEngine.AudioClip::" + method) is var p and not 0 ? p
            : throw new InvalidOperationException($"the engine has no AudioClip.{method}");
        var construct = (delegate* unmanaged<nint>)Call("Construct_Internal_Injected");
        var create = (delegate* unmanaged<nint, Span*, int, int, int, byte, void>)Call("CreateUserSound_Injected");
        var set = (delegate* unmanaged<nint, Span*, int, byte>)Call("SetData_Injected");
        nint handle = construct();
        var clip = Il2Cpp.Target(handle);
        if (clip == 0) throw new InvalidOperationException("Unity made no sound");
        nint native = *(nint*)(clip + Il2Cpp.FieldOffset(Il2Cpp.Class(Core, "UnityEngine", "Object"), "m_CachedPtr"));
        fixed (char* n = name)
        {
            var text = new Span { Begin = n, Length = name.Length };
            create(native, &text, s.Samples.Length / s.Channels, s.Channels, s.Rate, 0);
        }
        fixed (float* d = s.Samples)
        {
            var data = new Span { Begin = d, Length = s.Samples.Length };
            if (set(native, &data, 0) == 0) throw new InvalidOperationException("Unity refused the sound's data");
        }
        return clip;
    }

    /// <summary>The game's classes that keep sounds in their fields (sound effects, zones' music...).</summary>
    private static List<(nint, List<Slot>)> FindHolders()
    {
        var result = new List<(nint, List<Slot>)>();
        var count = (delegate* unmanaged<nint, nuint>)Il2Cpp.Export("il2cpp_image_get_class_count");
        var get = (delegate* unmanaged<nint, nuint, nint>)Il2Cpp.Export("il2cpp_image_get_class");
        var generic = (delegate* unmanaged<nint, byte>)Il2Cpp.Export("il2cpp_class_is_generic");
        var obj = Il2Cpp.Class(Core, "UnityEngine", "Object");
        foreach (var known in new[] { Il2Cpp.Class("Assembly-CSharp", "QuadrillionCarrots", "SoundEffect"), Il2Cpp.Class("TryMyGames.UIManager", "TryMyGames.UI", "UIManagerSettings") })
        {
            nint image = ((delegate* unmanaged<nint, nint>)Il2Cpp.Export("il2cpp_class_get_image"))(known);
            for (nuint i = 0; i < count(image); i++)
            {
                var k = get(image, i);
                if (generic(k) == 0 && Il2Cpp.IsSubclass(k, obj) && Slots(k, 0) is { Count: > 0 } slots) result.Add((k, slots));
            }
        }
        Log.Info($"content: {result.Count} of the game's classes keep sounds");
        return result;
    }

    private static List<Slot> Slots(nint klass, int depth)
    {
        var fields = (delegate* unmanaged<nint, nint*, nint>)Il2Cpp.Export("il2cpp_class_get_fields");
        var flags = (delegate* unmanaged<nint, int>)Il2Cpp.Export("il2cpp_field_get_flags");
        var type = (delegate* unmanaged<nint, nint>)Il2Cpp.Export("il2cpp_field_get_type");
        var offset = (delegate* unmanaged<nint, nuint>)Il2Cpp.Export("il2cpp_field_get_offset");
        var classOf = (delegate* unmanaged<nint, nint>)Il2Cpp.Export("il2cpp_class_from_type");
        var rank = (delegate* unmanaged<nint, int>)Il2Cpp.Export("il2cpp_class_get_rank");
        var element = (delegate* unmanaged<nint, nint>)Il2Cpp.Export("il2cpp_class_get_element_class");
        var isValue = (delegate* unmanaged<nint, byte>)Il2Cpp.Export("il2cpp_class_is_valuetype");
        var imageOf = (delegate* unmanaged<nint, nint>)Il2Cpp.Export("il2cpp_class_get_image");
        var obj = Il2Cpp.Class(Core, "UnityEngine", "Object");
        var slots = new List<Slot>();
        nint it = 0, f;
        while ((f = fields(klass, &it)) != 0)
        {
            if ((flags(f) & 0x10) != 0) continue; // static
            var k = classOf(type(f));
            if (k == 0 || isValue(k) != 0) continue;
            bool array = rank(k) == 1;
            if (array) k = element(k);
            if (k == _clip || Il2Cpp.ClassName(k) == "AudioResource") slots.Add(new Slot((int)offset(f), array, null));
            else if (depth < 2 && isValue(k) == 0 && imageOf(k) == imageOf(klass) && !Il2Cpp.IsSubclass(k, obj) && Slots(k, depth + 1) is { Count: > 0 } inner)
                slots.Add(new Slot((int)offset(f), array, inner));
        }
        return slots;
    }

    private static int Swap(nint o, List<Slot> slots)
    {
        int n = 0;
        foreach (var slot in slots)
        {
            nint value = *(nint*)(o + slot.Offset);
            if (value == 0) continue;
            int length = slot.Array ? *(int*)(value + 0x18) : 1;
            for (int i = 0; i < length; i++)
            {
                var (holder, at) = slot.Array ? (value, 0x20 + i * 8) : (o, slot.Offset);
                nint item = *(nint*)(holder + at);
                if (item == 0) continue;
                if (slot.Inner != null) n += Swap(item, slot.Inner);
                else if (_instead.TryGetValue(item, out var ours)) { Il2Cpp.SetRef(holder, at, ours); n++; }
            }
        }
        return n;
    }

    // ---------------------------------------------------------------- control port

    public static void WriteState(Utf8JsonWriter w)
    {
        w.WriteStartObject("content");
        w.WriteNumber("places", _uses);
        foreach (var (key, list) in new[] { ("done", _done), ("failed", _failed) })
        {
            w.WriteStartArray(key);
            foreach (var f in list) w.WriteStringValue(f);
            w.WriteEndArray();
        }
        w.WriteEndObject();
    }

    /// <summary>{"cmd":"content_sound","name":"..."}: one of ours as the engine has it, and whether it is playing.</summary>
    public static bool WriteSound(string name, Utf8JsonWriter w)
    {
        if (!_sounds.TryGetValue(name, out var clip)) { w.WriteString("error", "no mod replaces that sound"); return false; }
        w.WriteNumber("seconds", Il2Cpp.UnboxValue<float>(Il2Cpp.Invoke(Il2Cpp.Method(_clip, "get_length", 0), clip)));
        var samples = new float[256];
        nint native = *(nint*)(clip + Il2Cpp.FieldOffset(Il2Cpp.Class(Core, "UnityEngine", "Object"), "m_CachedPtr"));
        fixed (float* d = samples)
        {
            var data = new Span { Begin = d, Length = samples.Length };
            ((delegate* unmanaged<nint, Span*, int, byte>)Il2Cpp.ResolveICall("UnityEngine.AudioClip::GetData_Injected"))(native, &data, 0);
        }
        w.WriteStartArray("samples");
        foreach (var v in samples) w.WriteNumberValue(v);
        w.WriteEndArray();
        w.WriteNumber("playing", All(_source).Count(s => Il2Cpp.Invoke(_sourceGet, s) == clip && Il2Cpp.UnboxValue<byte>(Il2Cpp.Invoke(_playing, s)) != 0));
        return true;
    }

    /// <summary>{"cmd":"content_names"}: what a mod can replace among what is loaded now (docs/CONTENT_NAMES.txt).</summary>
    public static void WriteNames(Utf8JsonWriter w)
    {
        if (_findAll == 0) Init();
        void List(string key, IEnumerable<string> names)
        {
            w.WriteStartArray(key);
            foreach (var g in names.Where(n => n.Length > 0).GroupBy(n => n).OrderBy(g => g.Key, StringComparer.OrdinalIgnoreCase))
                w.WriteStringValue(g.Count() > 1 ? $"{g.Key}\t({g.Count()} of them)" : g.Key);
            w.WriteEndArray();
        }
        int Side(nint t, string side) => Il2Cpp.UnboxValue<int>(Il2Cpp.Invoke(Il2Cpp.Method(_texture, side, 0), t));
        List("textures", All(_texture).Select(t => (name: Name(t), t)).Where(x => x.name.Length > 0).Select(x => $"{x.name}\t{Side(x.t, "get_width")}x{Side(x.t, "get_height")}"));
        var meshes = All(_mesh);
        var moving = All(_skinned).Select(r => Il2Cpp.Invoke(_skinnedGet, r)).ToHashSet();
        var used = All(_filter).Select(f => Il2Cpp.Invoke(_filterGet, f)).ToHashSet();
        List("models", meshes.Where(m => !moving.Contains(m) && (used.Contains(m) || Il2Cpp.UnboxValue<byte>(Il2Cpp.Invoke(_isReadable, m)) != 0)).Select(Name));
        List("sounds", All(_clip).Select(Name));
        LetGo();
    }
}

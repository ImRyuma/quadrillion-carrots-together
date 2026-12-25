namespace Qcmp;

/// <summary>
/// The figure beside the Character tab: an AvatarPreview far above the world, where nothing shades it, filmed by a camera
/// of its own into a picture on the tab. It only films while the tab is open.
/// </summary>
internal static unsafe partial class Menu
{
    private const int PictureWidth = 512, PictureHeight = 1024;
    private static readonly Vec3 Stage = new(0, 3000, 0);

    private static nint _camera, _picture; // gchandles: the camera's object, and what it films into
    private static AvatarPreview? _preview;
    private static Look _previewLook;
    private static byte _previewId;
    private static float _previewTime;
    private static bool _previewBroken;
    private static byte _trying;     // the emote that the figure plays, again and again
    private static float _tryAgain;

    /// <summary>Every frame.</summary>
    public static void PreviewTick()
    {
        if (_previewBroken) return;
        try
        {
            bool show = !_broken && _visible && _tab == Tab.Character && ScreenShown;
            var camera = Il2Cpp.Target(_camera);
            if (!show)
            {
                if (_preview == null) return;
                TryEmote(Emote.None);
                _preview.Destroy();
                _preview = null;
                if (Unity.Alive(camera)) Unity.SetActive(camera, false);
                return;
            }
            if (!Unity.Alive(camera)) return; // comes with the screen
            byte id = Session.Net?.MyId ?? 0;
            if (_preview is { Alive: false } || _previewId != id) { _preview?.Destroy(); _preview = null; }
            float now = Unity.RealTime; // the game's own time stands still in the pause menu
            if (_preview == null)
            {
                (_preview, _previewLook, _previewId, _previewTime) = (new AvatarPreview(Stage, 180, Wardrobe.Own, id), Wardrobe.Own, id, now);
                Unity.SetActive(camera, true);
            }
            if (_previewLook != Wardrobe.Own)
            {
                _preview.SetLook(_previewLook = Wardrobe.Own);
                _preview.Yaw = 180; // what changed is mostly in front
            }
            float dt = Math.Min(now - _previewTime, 0.1f);
            _previewTime = now;
            _preview.Yaw = (_preview.Yaw + 25 * dt) % 360;
            _preview.Update(dt);
            if (_preview.Emote != 0) _tryAgain = now + 0.8f;
            else if (_trying != 0 && now > _tryAgain) PlayTried();
        }
        catch (Exception e)
        {
            _previewBroken = true;
            Log.Error("character preview (left out)", e);
        }
    }

    /// <summary>Has the figure play an emote until another is chosen, or none.</summary>
    private static void TryEmote(byte emote)
    {
        if (emote == _trying) return;
        _trying = emote;
        PlayTried();
    }

    private static void PlayTried()
    {
        _preview?.PlayEmote(_trying);
        ModSounds.Emote(ModSounds.Preview, _trying);
        if (_trying != 0 && _preview != null) _preview.Yaw = 180;
    }

    /// <summary>Makes room for the picture on the tab and puts the camera up.</summary>
    private static void BuildPreview(nint panel)
    {
        // The list and the picture in the middle, together.
        var list = Child(panel, "Scroll View");
        var pos = new Vec2(-265, 48.95f); // the list's own height
        Il2Cpp.Invoke(_rtPos, list, (nint)(&pos));

        var card = NewGo("QCMP_Preview");
        var image = Add(card, _imageType);
        Call(image, "set_sprite", Call(Component(Unity.ComponentGameObject(list), "Image"), "get_sprite"));
        int sliced = 1;
        Call(image, "set_type", (nint)(&sliced));
        SetColor(image, new Unity.Color(1, 1, 1));
        var cardT = Unity.GameObjectTransform(card);
        Unity.SetParent(cardT, panel, false);
        Vec2 top = new(0.5f, 1), corner = new(0, 1), at = new(626, -27), zero = new(0, 0), one = new(1, 1), inset = new(-40, -40);
        Il2Cpp.Invoke(_rtAnchorMin, cardT, (nint)(&top));
        Il2Cpp.Invoke(_rtAnchorMax, cardT, (nint)(&top));
        Il2Cpp.Invoke(_rtPivot, cardT, (nint)(&corner));
        Il2Cpp.Invoke(_rtPos, cardT, (nint)(&at));
        Size(cardT, new Vec2(500, 960));

        var textureClass = Il2Cpp.Class(Core, "UnityEngine", "RenderTexture");
        var texture = Il2Cpp.New(textureClass);
        int width = PictureWidth, height = PictureHeight, depth = 24;
        Il2Cpp.Invoke(Il2Cpp.Method(textureClass, ".ctor", 3), texture, (nint)(&width), (nint)(&height), (nint)(&depth));
        Replace(ref _picture, texture);

        var film = NewGo("Picture");
        var raw = Add(film, Il2Cpp.TypeObject(Il2Cpp.Class(UI, "UnityEngine.UI", "RawImage")));
        Call(raw, "set_texture", texture);
        SetRaycast(raw, false);
        var filmT = Unity.GameObjectTransform(film);
        Unity.SetParent(filmT, cardT, false);
        Il2Cpp.Invoke(_rtAnchorMin, filmT, (nint)(&zero));
        Il2Cpp.Invoke(_rtAnchorMax, filmT, (nint)(&one));
        Size(filmT, inset);

        var go = Unity.NewGameObject("QCMP_PreviewCamera");
        Il2Cpp.Invoke(_dontDestroy, 0, go);
        Unity.SetActive(go, false);
        var camera = Unity.AddComponent(go, Il2Cpp.Class(Core, "UnityEngine", "Camera"));
        int mask = 1 << AvatarPreview.Layer, solid = 2;
        float fov = 27, near = 0.5f, far = 20;
        var clear = new Unity.Color(0, 0, 0, 0);
        Call(camera, "set_cullingMask", (nint)(&mask));
        Call(camera, "set_clearFlags", (nint)(&solid));
        Call(camera, "set_backgroundColor", (nint)(&clear));
        Call(camera, "set_fieldOfView", (nint)(&fov));
        Call(camera, "set_nearClipPlane", (nint)(&near));
        Call(camera, "set_farClipPlane", (nint)(&far));
        Call(camera, "set_targetTexture", texture);
        var t = Unity.GameObjectTransform(go);
        Unity.SetPosition(t, new Vec3(Stage.X, Stage.Y + 0.85f, Stage.Z - 4.6f));
        Replace(ref _camera, go);
    }
}

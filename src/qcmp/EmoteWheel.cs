namespace Qcmp;

/// <summary>
/// The emote wheel on screen (Emotes.cs has what it does), and the line for its key in the game's own Settings, on the
/// Controls tab. That tab only shows the game's keys; ours can be changed there.
/// </summary>
internal static unsafe partial class Menu
{
    private const float WheelSize = 760;                       // on a 1920 x 1080 screen
    private const int WheelPixels = 1024;
    private const float WheelInner = 0.40f, WheelOuter = 0.98f; // of its radius
    private static readonly (int R, int G, int B) Cream = (255, 248, 230), Leaf = (221, 232, 196), Orange = (255, 140, 0), Rim = (57, 93, 63);

    private static nint _wheel, _wheelPointer, _wheelText; // gchandles: its object, the lit slice's image, the text in the middle
    private static readonly nint[] _wheelNames = new nint[Emotes.Wheel.Length];
    private static bool _wheelShown;
    private static int _wheelLit = -2;
    private static byte? _wheelOther;
    private static string _wheelSaid = "";

    /// <summary>Every frame, once the chat's canvas is there.</summary>
    private static void WheelTick()
    {
        bool show = Emotes.WheelOpen;
        if (show && !Unity.Alive(Il2Cpp.Target(_wheel))) BuildWheel(Unity.GameObjectTransform(Il2Cpp.Target(_chatRoot)));
        if (!Unity.Alive(Il2Cpp.Target(_wheel))) return;
        if (show != _wheelShown) Unity.SetActive(Il2Cpp.Target(_wheel), _wheelShown = show);
        if (!show) return;
        SetText(_wheelText, ref _wheelSaid, Emotes.WheelText());
        int lit = Emotes.Pointed;
        var other = Emotes.InFront();
        if (lit == _wheelLit && other == _wheelOther) return;
        (_wheelLit, _wheelOther) = (lit, other);
        var pointer = Il2Cpp.Target(_wheelPointer);
        Unity.SetActive(Unity.ComponentGameObject(pointer), lit >= 0);
        if (lit >= 0) Unity.SetLocalRotation(ComponentRt(pointer), Unity.Euler(0, 0, -360f * lit / Emotes.Wheel.Length));
        for (int i = 0; i < _wheelNames.Length; i++)
        {
            bool can = other != null || Emote.Alone(Emotes.Wheel[i].Emote);
            SetColor(Il2Cpp.Target(_wheelNames[i]), i == lit ? new Unity.Color(1, 1, 1) : new Unity.Color(Dark.R, Dark.G, Dark.B, can ? 1 : 0.55f));
        }
    }

    private static void BuildWheel(nint canvas)
    {
        var go = NewGo("QCMP_Wheel");
        var ring = Picture(go, WheelPicture(lit: false));
        var t = ComponentRt(ring);
        Unity.SetParent(t, canvas, false);
        Middle(t, 0, 0, WheelSize, WheelSize);

        var pointerGo = NewGo("Pointer");
        var pointer = Picture(pointerGo, WheelPicture(lit: true));
        Unity.SetParent(ComponentRt(pointer), t, false);
        Middle(ComponentRt(pointer), 0, 0, WheelSize, WheelSize);
        Replace(ref _wheelPointer, pointer);

        for (int i = 0; i < _wheelNames.Length; i++)
        {
            var name = Text("Name", t, 27, true, 514 /* Center */);
            var (sin, cos) = MathF.SinCos(MathF.Tau * i / _wheelNames.Length);
            const float at = (WheelInner + WheelOuter) / 2 * WheelSize / 2;
            Middle(ComponentRt(name), sin * at, cos * at, 130, 80);
            float least = 15, most = 27;
            byte fit = 1; // a smaller word rather than one cut in two
            Call(name, "set_fontSizeMin", (nint)(&least));
            Call(name, "set_fontSizeMax", (nint)(&most));
            Call(name, "set_enableAutoSizing", (nint)(&fit));
            SayTr(name, Emotes.Wheel[i].Name);
            Replace(ref _wheelNames[i], name);
        }
        var middle = Text("Middle", t, 27, false, 514);
        SetColor(middle, Dark);
        Middle(ComponentRt(middle), 0, 0, WheelInner * WheelSize - 60, WheelInner * WheelSize - 60);
        Replace(ref _wheelText, middle);
        Replace(ref _wheel, go);
        (_wheelShown, _wheelLit, _wheelSaid) = (true, -2, "");
    }

    private static void Middle(nint rt, float x, float y, float w, float h)
    {
        Vec2 middle = new(0.5f, 0.5f), at = new(x, y);
        Il2Cpp.Invoke(_rtAnchorMin, rt, (nint)(&middle));
        Il2Cpp.Invoke(_rtAnchorMax, rt, (nint)(&middle));
        Il2Cpp.Invoke(_rtPivot, rt, (nint)(&middle));
        Il2Cpp.Invoke(_rtPos, rt, (nint)(&at));
        Size(rt, new Vec2(w, h));
    }

    private static nint Picture(nint go, byte[] pixels)
    {
        var klass = Il2Cpp.Class(Core, "UnityEngine", "Texture2D");
        var texture = Il2Cpp.New(klass);
        int size = WheelPixels, rgba32 = 4;
        byte mipmaps = 1, yes = 1, no = 0;
        Il2Cpp.Invoke(Il2Cpp.Method(klass, ".ctor", "System.Int32", "System.Int32", "UnityEngine.TextureFormat", "System.Boolean"),
            texture, (nint)(&size), (nint)(&size), (nint)(&rgba32), (nint)(&mipmaps));
        // Room for the smaller sizes too, which Apply then works out.
        var all = new byte[(size * size * 4 * 4 - 4) / 3];
        pixels.CopyTo(all, 0);
        Il2Cpp.Invoke(Il2Cpp.Method(klass, "LoadRawTextureData", "System.Byte[]"), texture, Unity.NewArray(Il2Cpp.Class("mscorlib", "System", "Byte"), all.Length, all));
        Il2Cpp.Invoke(Il2Cpp.Method(klass, "Apply", "System.Boolean", "System.Boolean"), texture, (nint)(&yes), (nint)(&no));
        var raw = Add(go, Il2Cpp.TypeObject(Il2Cpp.Class(UI, "UnityEngine.UI", "RawImage")));
        Call(raw, "set_texture", texture);
        SetRaycast(raw, false);
        return raw;
    }

    /// <summary>The wheel, or (lit) the slice at the top as it is when pointed at.</summary>
    private static byte[] WheelPicture(bool lit)
    {
        var pixels = new byte[WheelPixels * WheelPixels * 4];
        const float half = WheelPixels / 2f;
        int count = Emotes.Wheel.Length;
        Parallel.For(0, WheelPixels, y =>
        {
            for (int x = 0; x < WheelPixels; x++)
            {
                float dx = (x + 0.5f - half) / half, dy = (y + 0.5f - half) / half, r = MathF.Sqrt(dx * dx + dy * dy); // up is up
                float turn = MathF.Atan2(dx, dy) / MathF.Tau * count; // in slices, from the top, clockwise
                int slice = ((int)MathF.Round(turn) % count + count) % count;
                float side = (0.5f - MathF.Abs(turn - MathF.Round(turn))) / count * MathF.Tau * r; // to the slice's edge
                float edge = MathF.Min(side - 0.008f, MathF.Min(r - WheelInner, WheelOuter - r)), disc = WheelInner - 0.025f - r;
                var (red, green, blue) = lit ? Orange : Emote.Alone(Emotes.Wheel[slice].Emote) ? Cream : Leaf;
                if (!lit && disc > 0) (edge, red, green, blue) = (disc, Cream.R, Cream.G, Cream.B);
                if (lit && slice != 0) edge = -1;
                float alpha = Math.Clamp(edge * half + 0.5f, 0, 1), rim = lit ? 0 : Math.Clamp((0.008f - edge) * half + 0.5f, 0, 1);
                int at = (y * WheelPixels + x) * 4;
                pixels[at] = (byte)(red + (Rim.R - red) * rim);
                pixels[at + 1] = (byte)(green + (Rim.G - green) * rim);
                pixels[at + 2] = (byte)(blue + (Rim.B - blue) * rim);
                pixels[at + 3] = (byte)(alpha * 247);
            }
        });
        return pixels;
    }

    // ---------------------------------------------------------------- its key, in the game's Settings

    private static nint _keyLine, _keyButton, _keyLabel; // gchandles
    private static string _keyShown = "";
    private static bool _keyBroken;

    /// <summary>While the main or the pause menu is there.</summary>
    private static void KeyLineTick()
    {
        if (_keyBroken) return;
        try
        {
            if (!Unity.Alive(Il2Cpp.Target(_keyLine))) BuildKeyLine();
            var line = Il2Cpp.Target(_keyLine);
            if (!Unity.Alive(line)) return;
            if (Emotes.Listening && Il2Cpp.UnboxValue<byte>(Call(line, "get_activeInHierarchy")) == 0) Emotes.StopListening();
            Emotes.TakeKey();
            SetText(_keyLabel, ref _keyShown, Emotes.KeyText());
        }
        catch (Exception e)
        {
            _keyBroken = true;
            Emotes.StopListening();
            Log.Error("the emote key in Settings (left out; emote_key in qcmp.ini still works)", e);
        }
    }

    /// <summary>For the tests: shows the game's Controls tab, with our line at the bottom of it, and presses its button.</summary>
    public static void PressKeyButton()
    {
        var button = Il2Cpp.Target(_keyButton);
        if (!Unity.Alive(button)) throw new InvalidOperationException("the emote key isn't in Settings");
        var settings = Probe.AllLoaded(_tabScreenClass).First(s => s != 0 && Probe.Name(s) == "Settings");
        int controls = 4;
        Call(settings, "SetIndex", (nint)(&controls));
        Il2Cpp.Invoke(Il2Cpp.Method(_manager, "SetSelection", "UnityEngine.GameObject"), 0, Unity.ComponentGameObject(button));
        Pressed(button);
    }

    private static void BuildKeyLine()
    {
        if (!Unity.Alive(Il2Cpp.Target(_screen))) return; // the samples come with it
        var settings = Probe.AllLoaded(_tabScreenClass).FirstOrDefault(s => s != 0 && Probe.Name(s) == "Settings");
        if (settings == 0) return;
        var list = Child(Unity.ComponentTransform(settings), "Content/TabPanels/Controls/Scroll View/Viewport/Content");
        var line = Copy(Unity.ComponentGameObject(Child(list, "Map")), "QCMP_EmoteKey");
        var t = Unity.GameObjectTransform(line);
        SayTr(OwnText(Child(t, "Label")), "Emotes");
        // Its button is what gets selected, not the line; and it shows our key, not the map's.
        foreach (var c in Components(line, false).ToList())
            if (Il2Cpp.ClassName(Il2Cpp.ObjectClass(c)) is "SelectableAnimator" or "SelectableAudio" or "AutoScrollChild") Il2Cpp.Invoke(_destroyNow, 0, c);
        Il2Cpp.Invoke(_destroyNow, 0, Component(line, "Selectable"));
        var place = Child(t, "Content");
        Il2Cpp.Invoke(_destroyNow, 0, Unity.ComponentGameObject(Child(place, "PromptIcon")));
        var button = Copy(Il2Cpp.Target(_buttonSample), "Key");
        var buttonT = Unity.GameObjectTransform(button);
        var control = NoClicks(Component(button, "Button"));
        var label = OwnText(Child(buttonT, "Label"));
        Unity.SetParent(buttonT, place, false);
        Middle(buttonT, 0, 0, 420, 72);
        Unity.SetActive(button, true);
        Unity.SetActive(line, true);
        Unity.SetParent(t, list, false);
        Replace(ref _keyButton, control);
        Replace(ref _keyLabel, label);
        Replace(ref _keyLine, line);
        _keyShown = "";
    }
}

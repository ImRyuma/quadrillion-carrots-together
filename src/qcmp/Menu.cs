using System.Runtime.InteropServices;
using System.Text.Json;

namespace Qcmp;

/// <summary>
/// The in-game Multiplayer panel: a "Multiplayer" button among those of the game's main menu and pause menu opens a card
/// on the right. Host, invite, join a friend, leave, options, mods. The card is a canvas of our own with the game's popup
/// background and copies of its menu buttons, so it looks, moves and sounds the same. Clicks come in through hooks on
/// Button, because we can't hand IL2CPP a managed click listener.
/// </summary>
internal static unsafe partial class Menu
{
    [StructLayout(LayoutKind.Sequential)] private struct Vec2(float x, float y) { public float X = x, Y = y; }

    private const string Core = "UnityEngine.CoreModule", UI = "UnityEngine.UI";
    private const int MaxButtons = 10; // the Difficulty page needs them all
    // The game's own menu units: the screen is 1600 high.
    private const float CardEdge = 60, Width = 1040, Pad = CardEdge + 60, TitleH = 76;
    // CardEdge: the popup picture has that much empty room around the card, for its shadow.
    private static readonly Unity.Color Dark = new(0.224f, 0.365f, 0.247f); // the game's text on light backgrounds

    private static nint _goClass, _goCtor, _addComponent, _dontDestroy, _rtClass;
    private static nint _canvasType, _scalerType, _raycasterType, _imageType, _buttonType, _tmpType, _tmpClass;
    private static nint _rtAnchorMin, _rtAnchorMax, _rtPivot, _rtPos, _rtSize;
    private static nint _graphicSetColor, _graphicSetRaycast, _tmpSetText, _tmpSetSize, _tmpSetAlign, _tmpSetFont,
        _tmpGetFont, _tmpSetWrap, _tmpSetStyle, _selSetTarget;
    private static nint _menuScreenClass, _pauseScreenClass, _pauseOnMenu;
    private static nint _clickOrig, _submitOrig;
    private static nint _componentType, _setName, _instantiate, _destroyNow, _setSibling, _getSibling, _setOnClick, _clickedEvent, _clickedEventCtor,
        _spriteClass, _imageSetSprite, _imageSetType, _tmpPreferredHeight, _tmpAutoSize, _tmpSizeMin, _tmpSizeMax;

    private static nint _root;      // gchandle: canvas GameObject
    private static nint _panelRt, _title, _status;
    private static readonly nint[] _buttons = new nint[MaxButtons];  // gchandles of Button components
    private static readonly nint[] _buttonGo = new nint[MaxButtons];
    private static readonly nint[] _labels = new nint[MaxButtons];
    private static readonly string[] _labelText = new string[MaxButtons];
    private static readonly bool[] _buttonOn = new bool[MaxButtons];
    private static readonly Action?[] _actions = new Action?[MaxButtons];
    private static string _statusText = "";
    private static float _panelH = -1;
    private static bool _visible, _shown; // _visible: the game shows a menu that has our button
    private static bool _open;            // the card is open
    private static string _alert = "";
    private static nint _workshop;        // gchandle: an inactive object to change copies in before they wake up
    private static readonly nint[] _entries = new nint[2]; // gchandles: our button in the main menu and in the pause menu
    private static bool _noEntry;         // the game's menu isn't as we know it: leave the card open instead
    private static int _lastCheckFrame;
    private static bool _broken;

    public static void Init()
    {
        var go = Il2Cpp.Class(Core, "UnityEngine", "GameObject");
        _goClass = go;
        _goCtor = Il2Cpp.Method(go, ".ctor", "System.String");
        _addComponent = Il2Cpp.Method(go, "AddComponent", "System.Type");
        _dontDestroy = Il2Cpp.Method(Il2Cpp.Class(Core, "UnityEngine", "Object"), "DontDestroyOnLoad", 1);
        _rtClass = Il2Cpp.Class(Core, "UnityEngine", "RectTransform");
        _rtAnchorMin = Il2Cpp.Method(_rtClass, "set_anchorMin", 1);
        _rtAnchorMax = Il2Cpp.Method(_rtClass, "set_anchorMax", 1);
        _rtPivot = Il2Cpp.Method(_rtClass, "set_pivot", 1);
        _rtPos = Il2Cpp.Method(_rtClass, "set_anchoredPosition", 1);
        _rtSize = Il2Cpp.Method(_rtClass, "set_sizeDelta", 1);

        _canvasType = Il2Cpp.TypeObject(Il2Cpp.Class("UnityEngine.UIModule", "UnityEngine", "Canvas"));
        _scalerType = Il2Cpp.TypeObject(Il2Cpp.Class(UI, "UnityEngine.UI", "CanvasScaler"));
        _raycasterType = Il2Cpp.TypeObject(Il2Cpp.Class(UI, "UnityEngine.UI", "GraphicRaycaster"));
        _imageType = Il2Cpp.TypeObject(Il2Cpp.Class(UI, "UnityEngine.UI", "Image"));
        var button = Il2Cpp.Class(UI, "UnityEngine.UI", "Button");
        _buttonType = Il2Cpp.TypeObject(button);
        _tmpClass = Il2Cpp.Class("Unity.TextMeshPro", "TMPro", "TextMeshProUGUI");
        _tmpType = Il2Cpp.TypeObject(_tmpClass);
        var graphic = Il2Cpp.Class(UI, "UnityEngine.UI", "Graphic");
        _graphicSetColor = Il2Cpp.Method(graphic, "set_color", 1);
        _graphicSetRaycast = Il2Cpp.Method(graphic, "set_raycastTarget", 1);
        var tmpText = Il2Cpp.Class("Unity.TextMeshPro", "TMPro", "TMP_Text");
        _tmpSetText = Il2Cpp.Method(tmpText, "set_text", 1);
        _tmpSetSize = Il2Cpp.Method(tmpText, "set_fontSize", 1);
        _tmpSetAlign = Il2Cpp.Method(tmpText, "set_alignment", 1);
        _tmpSetFont = Il2Cpp.Method(tmpText, "set_font", 1);
        _tmpGetFont = Il2Cpp.Method(tmpText, "get_font", 0);
        _tmpSetWrap = Il2Cpp.Method(tmpText, "set_textWrappingMode", 1);
        _tmpSetStyle = Il2Cpp.Method(tmpText, "set_fontStyle", 1);
        _selSetTarget = Il2Cpp.Method(Il2Cpp.Class(UI, "UnityEngine.UI", "Selectable"), "set_targetGraphic", 1);

        var obj = Il2Cpp.Class(Core, "UnityEngine", "Object");
        _instantiate = Il2Cpp.Method(obj, "Instantiate", "UnityEngine.Object", "UnityEngine.Transform", "System.Boolean");
        _destroyNow = Il2Cpp.Method(obj, "DestroyImmediate", "UnityEngine.Object");
        _setName = Il2Cpp.Method(obj, "set_name", 1);
        _componentType = Il2Cpp.TypeObject(Il2Cpp.Class(Core, "UnityEngine", "Component"));
        var transform = Il2Cpp.Class(Core, "UnityEngine", "Transform");
        _setSibling = Il2Cpp.Method(transform, "SetSiblingIndex", 1);
        _getSibling = Il2Cpp.Method(transform, "GetSiblingIndex", 0);
        _setOnClick = Il2Cpp.Method(button, "set_onClick", 1);
        _clickedEvent = Il2Cpp.Nested(button, "ButtonClickedEvent");
        _clickedEventCtor = Il2Cpp.Method(_clickedEvent, ".ctor", 0);
        _spriteClass = Il2Cpp.Class(Core, "UnityEngine", "Sprite");
        var image = Il2Cpp.Class(UI, "UnityEngine.UI", "Image");
        _imageSetSprite = Il2Cpp.Method(image, "set_sprite", 1);
        _imageSetType = Il2Cpp.Method(image, "set_type", 1);
        _tmpPreferredHeight = Il2Cpp.Method(tmpText, "get_preferredHeight", 0);
        _tmpAutoSize = Il2Cpp.Method(tmpText, "set_enableAutoSizing", 1);
        _tmpSizeMin = Il2Cpp.Method(tmpText, "set_fontSizeMin", 1);
        _tmpSizeMax = Il2Cpp.Method(tmpText, "set_fontSizeMax", 1);

        _menuScreenClass = Il2Cpp.Class("Assembly-CSharp", "QuadrillionCarrots.UI", "MenuScreen");
        _pauseScreenClass = Il2Cpp.Class("Assembly-CSharp", "QuadrillionCarrots.UI", "PauseScreen");
        _pauseOnMenu = Il2Cpp.Method(_pauseScreenClass, "OnMenuButton", 0);

        _clickOrig = Hooks.Install(Il2Cpp.Method(button, "OnPointerClick", 1),
            (nint)(delegate* unmanaged<nint, nint, nint, void>)&OnPointerClickHook, "Button.OnPointerClick");
        _submitOrig = Hooks.Install(Il2Cpp.Method(button, "OnSubmit", 1), // keyboard and controller
            (nint)(delegate* unmanaged<nint, nint, nint, void>)&OnSubmitHook, "Button.OnSubmit");
    }

    [UnmanagedCallersOnly]
    private static void OnPointerClickHook(nint self, nint eventData, nint method)
    {
        if (!Ours(self)) ((delegate* unmanaged<nint, nint, nint, void>)_clickOrig)(self, eventData, method);
    }

    [UnmanagedCallersOnly]
    private static void OnSubmitHook(nint self, nint eventData, nint method)
    {
        if (!Ours(self)) ((delegate* unmanaged<nint, nint, nint, void>)_submitOrig)(self, eventData, method);
    }

    /// <summary>If it's one of our buttons: does what it's for.</summary>
    private static bool Ours(nint button)
    {
        try
        {
            foreach (var entry in _entries)
                if (entry != 0 && Il2Cpp.Target(entry) == button)
                {
                    if (_open) Close(); else Open();
                    return true;
                }
            for (int i = 0; i < MaxButtons; i++)
                if (_buttons[i] != 0 && Il2Cpp.Target(_buttons[i]) == button) { Click(i); return true; }
            return false;
        }
        catch (Exception e) { Log.Error("menu click", e); return true; }
    }

    public static void Open() { _open = true; _lastCheckFrame = 0; }

    private static void Close()
    {
        Back();
        _open = false;
        _lastCheckFrame = 0;
    }

    private static void Click(int i)
    {
        Log.Info($"menu: clicked '{_labelText[i]}'");
        try { _actions[i]?.Invoke(); }
        catch (Exception e) { Log.Error($"menu action '{_labelText[i]}'", e); }
        _lastCheckFrame = 0; // refresh right away
    }

    // ---------------------------------------------------------------- per frame

    public static void Tick(string scene, int frame)
    {
        if (_broken) return;
        try
        {
            if (frame - _lastCheckFrame < 10) return;
            _lastCheckFrame = frame;
            var screen = scene == "Menu" ? Unity.FindAny(_menuScreenClass) : 0;
            bool inMenu = screen != 0;
            if (!inMenu) screen = Unity.FindAny(_pauseScreenClass);
            _visible = screen != 0;
            if (!_visible) { _open = false; Show(false); return; }
            if (!Unity.Alive(Il2Cpp.Target(_root))) Build(Unity.ComponentTransform(screen));
            AddEntry(inMenu ? 0 : 1, Unity.ComponentTransform(screen));
            Refresh(inMenu);
        }
        catch (Exception e)
        {
            _broken = true; // never take the game down over a panel
            Log.Error("menu tick (panel disabled)", e);
        }
    }

    private static void Show(bool on)
    {
        if (on == _shown || !Unity.Alive(Il2Cpp.Target(_root))) return;
        Unity.SetActive(Il2Cpp.Target(_root), on);
        _shown = on;
    }

    private static void Refresh(bool inMenu)
    {
        var items = new List<(string label, Action action)>();
        string status;
        var net = Session.Net;
        if (_view == View.Mods && Session.PendingLobby == 0)
        {
            status = Mods.Page(items, MaxButtons - 1);
            items.Add(("Back", Back));
        }
        else if (_view is View.Difficulty or View.Multiplayer && Session.PendingLobby == 0)
        {
            status = OptionsPanel(items, net);
        }
        else if (!Session.SteamMode)
        {
            status = net == null ? (Session.LastError.Length > 0 ? Session.LastError : "Multiplayer is off (role = off in QCMP\\qcmp.ini).")
                : net.IsHost ? $"Hosting over UDP. {Players(net)}"
                : !net.Connected ? (net.RejectedBy.Length > 0 ? Mismatch(net, "The host")
                    : net.Lost ? "Lost the host. Reconnecting over UDP..." : "Looking for the host over UDP...")
                : Sync.JoinStatus == "rejoining" ? "Reconnected: reloading the host's world..."
                : $"Connected over UDP. {Players(net)}";
        }
        else if (Session.IpSession || _view != View.Main || !Steam.Ready)
        {
            status = IpPanel(inMenu, items, net);
        }
        else switch (Session.State)
        {
            case Session.Phase.Idle when Session.PendingLobby != 0:
                status = $"Joining {Session.PendingName}: go back to the main menu first (the game saves your world).";
                if (!inMenu) items.Add(("Back to main menu", ReturnToMenu));
                items.Add(("Cancel", Session.CancelPending));
                break;
            case Session.Phase.Idle:
                status = Session.LastError.Length > 0 ? Session.LastError
                    : inMenu ? "Host a game and invite your Steam friends, or join a friend who's hosting."
                    : "Host this world and invite your Steam friends.";
                items.Add(("Host a game", () => _view = View.HostChoice));
                if (inMenu) items.Add(("Join by IP address", () => _view = View.Join));
                foreach (var (_, name, lobby) in Session.Friends.Take(MaxButtons - 3 - items.Count)) // three for Options, Mods and Close
                    items.Add(($"Join {name}", () => Session.Join(lobby, name)));
                break;
            case Session.Phase.CreatingLobby:
                status = "Creating a Steam lobby...";
                break;
            case Session.Phase.Hosting:
                status = $"Hosting. {Players(net!)}" + (inMenu ? "\nStart or continue a game: friends join your world." : "");
                items.Add(("Invite friends", Session.Invite));
                items.Add(("Stop hosting", Session.Leave));
                break;
            case Session.Phase.JoiningLobby:
                status = $"Joining {Session.HostName}...";
                items.Add(("Cancel", Session.Leave));
                break;
            case Session.Phase.Client:
                status = !net!.Connected ? (net.RejectedBy.Length > 0 ? Mismatch(net, Session.HostName)
                    : Session.LastError.Length > 0 ? Session.LastError : $"Connecting to {Session.HostName}...")
                    : Sync.JoinStatus switch
                    {
                        "joined" or "idle" when !inMenu => $"Playing in {Session.HostName}'s world. {Players(net)}",
                        "requested" => $"Connected. Waiting for {Session.HostName} to be in the game...",
                        "receiving" => $"Downloading {Session.HostName}'s world ({Sync.WorldBytesReceived / 1024} KB)...",
                        "loading" => "Loading the world...",
                        "rejoining" => $"Reconnected to {Session.HostName}: reloading their world...",
                        _ => $"Connected to {Session.HostName}.",
                    };
                items.Add(("Leave", Session.Leave));
                break;
            default:
                status = "";
                break;
        }

        if (_view == View.Main && Session.PendingLobby == 0 && Session.State is Session.Phase.Idle or Session.Phase.Hosting or Session.Phase.Client)
        {
            items.Add(("Options", () => _view = View.Difficulty));
            items.Add(("Mods", () => _view = View.Mods));
        }
        if (_view == View.Main && items.Count < MaxButtons && !_noEntry) items.Add(("Close", Close));
        if (net != null && !net.IsHost && net.Connected && net.HostVersion != Mod.Version)
            status += $"\nThe host has mod version {(net.HostVersion.Length > 0 ? net.HostVersion : "older than 1.0")}, you have {Mod.Version}.";
        // Something the player must see (an accepted invite, a refusal, an error) opens the card by itself, once.
        var alert = $"{Session.State is Session.Phase.JoiningLobby or Session.Phase.Client}|{Session.PendingLobby}|" +
                    $"{net?.RejectedBy}|{net?.ModMismatch}|{Session.LastError}";
        if (alert != _alert && alert != "False|0|||") _open = true;
        _alert = alert;
        Show(_open || _noEntry);

        SetText(_status, ref _statusText, status);
        const float inner = Width - 2 * Pad;
        SetRect(ComponentRt(Il2Cpp.Target(_status)), new Vec2(Pad, -Pad - TitleH), new Vec2(inner, 10));
        var text = Il2Cpp.Target(_status);
        float statusH = Il2Cpp.UnboxValue<float>(Il2Cpp.Invoke(Il2Cpp.Virtual(text, _tmpPreferredHeight), text));
        bool many = items.Count > 6;
        float buttonH = many ? 80 : 100, gap = many ? 12 : 18;
        float y = -Pad;
        SetRect(ComponentRt(Il2Cpp.Target(_title)), new Vec2(Pad, y), new Vec2(inner, TitleH));
        y -= TitleH;
        SetRect(ComponentRt(Il2Cpp.Target(_status)), new Vec2(Pad, y), new Vec2(inner, statusH));
        y -= statusH + 30;
        for (int i = 0; i < MaxButtons; i++)
        {
            bool on = i < items.Count;
            _actions[i] = on ? items[i].action : null;
            if (on != _buttonOn[i]) { Unity.SetActive(Il2Cpp.Target(_buttonGo[i]), on); _buttonOn[i] = on; }
            if (!on) continue;
            SetText(_labels[i], ref _labelText[i], items[i].label);
            // Around its centre: the game's buttons grow a little under the mouse.
            SetRect(ComponentRt(Il2Cpp.Target(_buttons[i])), new Vec2(Width / 2, y - buttonH / 2), new Vec2(inner, buttonH), 0.5f, 0.5f);
            y -= buttonH + gap;
        }
        float h = -y + Pad - gap;
        if (h != _panelH) { _panelH = h; Size(_panelRt, new Vec2(Width, h)); }
    }

    // ---------------------------------------------------------------- hosting and joining by IP address

    private enum View { Main, HostChoice, Join, Difficulty, Multiplayer, Mods }
    private static View _view = View.Main;

    /// <summary>Test hook and the address box's click: start typing the host's address.</summary>
    public static void OpenAddressBox()
    {
        _view = View.Join;
        if (!Chat.FieldOpen) Chat.OpenField(Session.LastAddress);
        _lastCheckFrame = 0;
    }

    private static void Back()
    {
        if (Chat.FieldOpen) Chat.Close();
        _view = View.Main;
    }

    /// <summary>The panel while choosing how to host, typing an address, or playing over an IP address (also when
    /// Steam isn't there: playing by IP doesn't need it).</summary>
    private static string IpPanel(bool inMenu, List<(string label, Action action)> items, Net? net)
    {
        if (Session.IpSession && net != null)
        {
            _view = View.Main;
            if (net.IsHost)
            {
                var mine = Session.LocalAddresses();
                items.Add(("Stop hosting", Session.Leave));
                return $"Hosting by IP address on UDP port {Session.Port}. {Players(net)}\n" +
                       (mine.Count > 0 ? $"Friends on your network (or VPN) type: {string.Join("  or  ", mine)}\n" : "") +
                       $"Over the internet they type your public IP, and your router must forward UDP port {Session.Port} to this PC." +
                       (inMenu ? "\nStart or continue a game: friends join your world." : "");
            }
            items.Add(("Leave", Session.Leave));
            if (!net.Connected && net.ModMismatch.Length > 0) return net.ModMismatch;
            if (Session.LastError.Length > 0 && !net.Connected) return Session.LastError;
            return !net.Connected ? (net.RejectedBy.Length > 0 ? Mismatch(net, Session.HostName) : $"Connecting to {Session.HostName}...")
                : Sync.JoinStatus switch
                {
                    "joined" or "idle" when !inMenu => $"Playing in {Session.HostName}'s world. {Players(net)}",
                    "requested" => $"Connected. Waiting for {Session.HostName} to be in the game...",
                    "receiving" => $"Downloading the host's world ({Sync.WorldBytesReceived / 1024} KB)...",
                    "loading" => "Loading the world...",
                    "rejoining" => "Reconnected: reloading the host's world...",
                    _ => $"Connected to {Session.HostName}.",
                };
        }
        if (Session.State != Session.Phase.Idle) { _view = View.Main; return ""; }
        string steamNote = Steam.Ready ? "" : $"Steam isn't available ({Steam.Error}), but you can play over an IP address.\n";
        switch (_view)
        {
            case View.HostChoice:
                if (Steam.Ready) items.Add(("Host on Steam (invite friends)", () => { _view = View.Main; Session.Host(); }));
                items.Add(("Host by IP address", () => { _view = View.Main; Session.HostByIp(); }));
                items.Add(("Back", Back));
                return steamNote + (Session.LastError.Length > 0 ? Session.LastError + "\n" : "") +
                       "Steam: your Steam friends join from their panel.\n" +
                       $"IP address: friends type your IP address (UDP port {Session.Port}).";
            case View.Join when inMenu:
            {
                var typed = Chat.FieldOpen ? Chat.Draft : Session.LastAddress;
                items.Add((Chat.FieldOpen ? $"IP: {typed}_" : typed.Length > 0 ? $"IP: {typed}  (click to change)" : "IP: click to type the address", OpenAddressBox));
                if (!Chat.FieldOpen && typed.Length > 0) items.Add(($"Connect to {typed}", () => Session.JoinByIp(typed)));
                items.Add(("Back", Back));
                return steamNote + (Session.LastError.Length > 0 ? Session.LastError + "\n" : "") +
                       (Chat.FieldOpen ? "Type the host's IP address, then press Enter to connect (Esc cancels)."
                                       : $"The host's IP address, like 192.168.1.20 (add :port if it isn't {Session.Port}).");
            }
            default:
                _view = View.Main;
                items.Add(("Host a game", () => _view = View.HostChoice));
                if (inMenu) items.Add(("Join by IP address", () => _view = View.Join));
                return steamNote + (Session.LastError.Length > 0 ? Session.LastError : "Host a game, or join a friend's by their IP address.");
        }
    }

    /// <summary>The two pages of settings: a button each, a click moves to the next value.</summary>
    private static string OptionsPanel(List<(string label, Action action)> items, Net? net)
    {
        bool difficulty = _view == View.Difficulty;
        string status;
        if (difficulty && net is { IsHost: false })
        {
            status = Tweaks.FromHost is not { } host ? "The host decides these; their values haven't arrived yet."
                : "The host decides these:" + string.Concat(Enumerable.Range(Option.FirstGameplay, Option.LastGameplay)
                    .Select(i => $"\n{Option.All[i].Label}: {(Tweaks.Problem[i].Length > 0 ? "not available" : Option.All[i].Show(host[i]))}"));
        }
        else
        {
            var (first, last) = difficulty ? (Option.Tweaks, Option.LastGameplay) : (Option.MaxPlayers, Option.Emotes);
            for (int i = first; i <= last; i++)
            {
                int option = i;
                var o = Option.All[i];
                if (Tweaks.Problem[i].Length > 0) items.Add(($"{o.Label}: not available", () => { }));
                else items.Add(($"{o.Label}: {o.Show(Tweaks.Own(i))}", () => Tweaks.Step(option)));
            }
            items.Add(("Reset to default", () => Tweaks.Reset(first, last)));
            status = !difficulty ? "The number of players counts for games you host."
                : Tweaks.Own(Option.Tweaks) == 0 ? "Off: the game plays as usual, whatever is set below."
                : "They count for everyone in your game. Coins won or saved this way stay in your saved world.";
            if (Tweaks.SaveError.Length > 0) status += "\n" + Tweaks.SaveError;
        }
        items.Add(difficulty ? ("Multiplayer options", () => _view = View.Multiplayer) : ("Difficulty options", () => _view = View.Difficulty));
        items.Add(("Back", Back));
        return status;
    }

    private static string Mismatch(Net net, string host) => net.ModMismatch.Length > 0 ? net.ModMismatch :
        $"{host} has multiplayer mod version {net.RejectedBy} and you have {Mod.Version}: everyone needs the same version. " +
        "Update with the newest QCMP-Setup.exe.";

    private static string Players(Net net)
    {
        var names = net.Peers.Values.Select(p => p.Name).ToList();
        return names.Count == 0 ? "Nobody else here yet." : $"With: {string.Join(", ", names)}.";
    }

    private static void ReturnToMenu()
    {
        var pause = Unity.FindAny(_pauseScreenClass);
        if (pause != 0) Il2Cpp.Invoke(_pauseOnMenu, pause); // the game's own "back to main menu?" popup
    }

    // ---------------------------------------------------------------- building

    /// <summary>A new GameObject. UI children get their RectTransform from the Graphic added next, then a parent.</summary>
    private static nint NewGo(string name)
    {
        var go = Il2Cpp.New(_goClass);
        Il2Cpp.Invoke(_goCtor, go, Il2Cpp.NewString(name));
        return go;
    }

    private static nint Add(nint go, nint type) => Il2Cpp.Invoke(_addComponent, go, type);

    private static nint ComponentRt(nint component) => component == 0 ? 0 : Unity.ComponentTransform(component);

    private static void Size(nint rt, Vec2 size) => Il2Cpp.Invoke(_rtSize, rt, (nint)(&size));

    /// <summary>Top-left anchored rectangle inside the panel (y grows downwards as negative values).</summary>
    private static void SetRect(nint rt, Vec2 at, Vec2 size, float pivotX = 0, float pivotY = 1)
    {
        if (rt == 0) return;
        var a = new Vec2(0, 1);
        var pivot = new Vec2(pivotX, pivotY);
        Il2Cpp.Invoke(_rtAnchorMin, rt, (nint)(&a));
        Il2Cpp.Invoke(_rtAnchorMax, rt, (nint)(&a));
        Il2Cpp.Invoke(_rtPivot, rt, (nint)(&pivot));
        Il2Cpp.Invoke(_rtPos, rt, (nint)(&at));
        Size(rt, size);
    }

    private static void SetColor(nint graphic, Unity.Color c) => Il2Cpp.Invoke(Il2Cpp.Virtual(graphic, _graphicSetColor), graphic, (nint)(&c));

    private static void SetRaycast(nint graphic, bool on)
    {
        byte b = on ? (byte)1 : (byte)0;
        Il2Cpp.Invoke(Il2Cpp.Virtual(graphic, _graphicSetRaycast), graphic, (nint)(&b));
    }

    private static void SetText(nint handle, ref string current, string text)
    {
        if (current == text) return;
        current = text;
        var tmp = Il2Cpp.Target(handle);
        Il2Cpp.Invoke(Il2Cpp.Virtual(tmp, _tmpSetText), tmp, Il2Cpp.NewString(text));
    }

    private static nint _font;

    private static nint Text(string name, nint parent, float size, bool bold, int align)
    {
        var go = NewGo(name);
        var tmp = Add(go, _tmpType);
        Unity.SetParent(Unity.GameObjectTransform(go), parent, false);
        if (_font != 0) Il2Cpp.Invoke(_tmpSetFont, tmp, Il2Cpp.Target(_font));
        Il2Cpp.Invoke(_tmpSetSize, tmp, (nint)(&size));
        Il2Cpp.Invoke(_tmpSetAlign, tmp, (nint)(&align));
        int wrap = 1; // Normal
        Il2Cpp.Invoke(_tmpSetWrap, tmp, (nint)(&wrap));
        int style = bold ? 1 : 0;
        Il2Cpp.Invoke(_tmpSetStyle, tmp, (nint)(&style));
        SetColor(tmp, new Unity.Color(1f, 0.97f, 0.9f));
        SetRaycast(tmp, false);
        return tmp;
    }

    private static nint GameSprite(string name) => Probe.AllLoaded(_spriteClass).FirstOrDefault(s => s != 0 && Probe.Name(s) == name);

    /// <summary>Gives an image the look of the game's popups, for Dark text.</summary>
    private static void MakeCard(nint image)
    {
        var card = GameSprite("Popup");
        if (card != 0)
        {
            Il2Cpp.Invoke(_imageSetSprite, image, card);
            int sliced = 1;
            Il2Cpp.Invoke(_imageSetType, image, (nint)(&sliced));
        }
        SetColor(image, card != 0 ? new Unity.Color(1, 1, 1) : new Unity.Color(0.98f, 0.96f, 0.9f));
    }

    // What makes the game's menu buttons look, move and sound as they do. Everything else on them (translation, opening a
    // screen, scrolling) goes from a copy.
    private static readonly HashSet<string> ButtonParts = ["RectTransform", "CanvasRenderer", "Image", "Button", "LayoutElement",
        "HorizontalLayoutGroup", "SelectableAudio", "SelectableAnimator", "SpriteSelectableAnimation",
        "InstantColorSelectableAnimation", "ScaleSelectableAnimation", "TextMeshProUGUI", "TMP_SubMeshUI"];

    /// <summary>A copy of the game's Settings button that does nothing by itself, still inactive. Throws if the menu
    /// isn't as we know it.</summary>
    private static (nint go, nint button, nint label) CopyButton(nint screen, string name)
    {
        var template = Unity.Find(screen, "Buttons/Settings");
        if (template == 0) throw new InvalidOperationException("no Buttons/Settings in the game's menu");
        byte stay = 0;
        var go = Il2Cpp.Invoke(_instantiate, 0, Unity.ComponentGameObject(template),
            Unity.GameObjectTransform(Il2Cpp.Target(_workshop)), (nint)(&stay));
        nint button = 0, label = 0;
        foreach (var c in Il2Cpp.ArrayItems(Probe.GetComponents(go, _componentType, recursive: true)))
        {
            if (c == 0) continue;
            var kind = Il2Cpp.ClassName(Il2Cpp.ObjectClass(c));
            if (kind == "Button") button = c;
            else if (kind == "TextMeshProUGUI") label = c;
            else if (!ButtonParts.Contains(kind)) Il2Cpp.Invoke(_destroyNow, 0, c);
        }
        if (button == 0 || label == 0) throw new InvalidOperationException("the game's menu button has no button or text");
        var nothing = Il2Cpp.New(_clickedEvent);
        Il2Cpp.Invoke(_clickedEventCtor, nothing);
        Il2Cpp.Invoke(_setOnClick, button, nothing);
        Il2Cpp.Invoke(_setName, go, Il2Cpp.NewString(name));
        return (go, button, label);
    }

    /// <summary>Puts our button above Settings in the main menu (0) or the pause menu (1), unless it's there.</summary>
    private static void AddEntry(int which, nint screen)
    {
        if (_noEntry || Unity.Alive(Il2Cpp.Target(_entries[which]))) return;
        try
        {
            var (go, button, label) = CopyButton(screen, "QCMP_Multiplayer");
            Il2Cpp.Invoke(Il2Cpp.Virtual(label, _tmpSetText), label, Il2Cpp.NewString("Multiplayer"));
            var settings = Unity.Find(screen, "Buttons/Settings");
            int index = Il2Cpp.UnboxValue<int>(Il2Cpp.Invoke(_getSibling, settings));
            var t = Unity.GameObjectTransform(go);
            Unity.SetParent(t, Unity.Find(screen, "Buttons"), false);
            Il2Cpp.Invoke(_setSibling, t, (nint)(&index));
            Il2Cpp.Free(_entries[which]);
            _entries[which] = Il2Cpp.Pin(button);
        }
        catch (Exception e)
        {
            Log.Error("menu: can't add our button to the game's menu, so the card stays open", e);
            _noEntry = true;
        }
    }

    private static void Build(nint screen)
    {
        Log.Info("menu: building the multiplayer panel");
        // The font of the game's own menu buttons.
        var sample = Unity.Find(screen, "Buttons/Settings/Label");
        var sampleText = sample != 0 ? Unity.GetComponent(Unity.ComponentGameObject(sample), _tmpClass) : Unity.FindAny(_tmpClass);
        var font = sampleText != 0 ? Il2Cpp.Invoke(_tmpGetFont, sampleText) : 0;
        if (font != 0) { Il2Cpp.Free(_font); _font = Il2Cpp.Pin(font); }

        var root = NewGo("QCMP_Menu");
        Il2Cpp.Invoke(_dontDestroy, 0, root);
        var canvas = Add(root, _canvasType);
        var canvasClass = Il2Cpp.ObjectClass(canvas);
        int mode = 0; // ScreenSpaceOverlay
        Il2Cpp.Invoke(Il2Cpp.Method(canvasClass, "set_renderMode", 1), canvas, (nint)(&mode));
        int order = 30000; // above the game's screens and popups
        Il2Cpp.Invoke(Il2Cpp.Method(canvasClass, "set_sortingOrder", 1), canvas, (nint)(&order));
        var scaler = Add(root, _scalerType);
        var scalerClass = Il2Cpp.ObjectClass(scaler);
        int scaleMode = 1; // ScaleWithScreenSize
        Il2Cpp.Invoke(Il2Cpp.Method(scalerClass, "set_uiScaleMode", 1), scaler, (nint)(&scaleMode));
        var refRes = new Vec2(2560, 1600);
        Il2Cpp.Invoke(Il2Cpp.Method(scalerClass, "set_referenceResolution", 1), scaler, (nint)(&refRes));
        float match = 1; // the height, like the game
        Il2Cpp.Invoke(Il2Cpp.Method(scalerClass, "set_matchWidthOrHeight", 1), scaler, (nint)(&match));
        Add(root, _raycasterType);
        var rootT = Unity.GameObjectTransform(root);

        // Panel, top-right corner.
        var panel = NewGo("Panel");
        var bg = Add(panel, _imageType);
        var panelT = Unity.GameObjectTransform(panel);
        Unity.SetParent(panelT, rootT, false);
        MakeCard(bg);
        var tr = new Vec2(1, 1);
        Il2Cpp.Invoke(_rtAnchorMin, panelT, (nint)(&tr));
        Il2Cpp.Invoke(_rtAnchorMax, panelT, (nint)(&tr));
        Il2Cpp.Invoke(_rtPivot, panelT, (nint)(&tr));
        var pos = new Vec2(0, 0); // CardEdge keeps it off the screen's edges
        Il2Cpp.Invoke(_rtPos, panelT, (nint)(&pos));
        _panelRt = panelT;
        _panelH = -1;

        var title = Text("Title", panelT, 52, true, 513 /* Left */);
        Il2Cpp.Invoke(Il2Cpp.Virtual(title, _tmpSetText), title, Il2Cpp.NewString($"Multiplayer <size=60%><alpha=#99>v{Mod.Version}"));
        SetColor(title, Dark);
        Il2Cpp.Free(_title);
        _title = Il2Cpp.Pin(title);
        Il2Cpp.Free(_status);
        var statusText = Text("Status", panelT, 36, false, 257 /* TopLeft */);
        SetColor(statusText, Dark);
        _status = Il2Cpp.Pin(statusText);
        _statusText = "";

        var workshop = NewGo("QCMP_Parts");
        Il2Cpp.Invoke(_dontDestroy, 0, workshop);
        Unity.SetActive(workshop, false);
        Il2Cpp.Free(_workshop);
        _workshop = Il2Cpp.Pin(workshop);

        bool copies = true;
        for (int i = 0; i < MaxButtons; i++)
        {
            if (copies)
                try
                {
                    var (go, button, text) = CopyButton(screen, $"Button{i}");
                    float max = 40, min = 24;
                    int noWrap = 0;
                    byte yes = 1;
                    Il2Cpp.Invoke(_tmpSetWrap, text, (nint)(&noWrap));
                    Il2Cpp.Invoke(_tmpSizeMax, text, (nint)(&max));
                    Il2Cpp.Invoke(_tmpSizeMin, text, (nint)(&min));
                    Il2Cpp.Invoke(_tmpAutoSize, text, (nint)(&yes));
                    Unity.SetParent(Unity.GameObjectTransform(go), panelT, false);
                    Keep(i, button, go, text);
                    continue;
                }
                catch (Exception e) { Log.Error("menu: can't copy the game's buttons, drawing plain ones", e); copies = false; }
            var bgo = NewGo($"Button{i}");
            var img = Add(bgo, _imageType);
            var btn = Add(bgo, _buttonType);
            Il2Cpp.Invoke(_selSetTarget, btn, img);
            SetColor(img, new Unity.Color(0.95f, 0.5f, 0.12f, 1f));
            var bt = Unity.GameObjectTransform(bgo);
            Unity.SetParent(bt, panelT, false);
            var label = Text("Label", bt, 40, true, 514 /* Center */);
            SetColor(label, Dark);
            var lt = Unity.ComponentTransform(label);
            var zero = new Vec2(0, 0);
            var one = new Vec2(1, 1);
            Il2Cpp.Invoke(_rtAnchorMin, lt, (nint)(&zero));
            Il2Cpp.Invoke(_rtAnchorMax, lt, (nint)(&one));
            Il2Cpp.Invoke(_rtSize, lt, (nint)(&zero));
            Il2Cpp.Invoke(_rtPos, lt, (nint)(&zero));
            Keep(i, btn, bgo, label);
        }
        Il2Cpp.Free(_root);
        _root = Il2Cpp.Pin(root);
        _shown = true;
    }

    private static void Keep(int i, nint button, nint go, nint label)
    {
        Il2Cpp.Free(_buttons[i]); Il2Cpp.Free(_buttonGo[i]); Il2Cpp.Free(_labels[i]);
        _buttons[i] = Il2Cpp.Pin(button);
        _buttonGo[i] = Il2Cpp.Pin(go);
        _labels[i] = Il2Cpp.Pin(label);
        _labelText[i] = "";
        _buttonOn[i] = true;
    }

    // ---------------------------------------------------------------- control port

    public static void WriteState(Utf8JsonWriter w)
    {
        w.WriteBoolean("panel_visible", _visible && !_broken);
        w.WriteBoolean("panel_open", _shown);
        w.WriteBoolean("panel_in_menu", _visible && !_noEntry);
        w.WriteBoolean("panel_broken", _broken);
        w.WriteString("panel_status", _statusText);
        w.WriteStartArray("panel_buttons");
        for (int i = 0; i < MaxButtons; i++) if (_buttonOn[i] && _actions[i] != null) w.WriteStringValue(_labelText[i]);
        w.WriteEndArray();
    }

    /// <summary>Test hook: press a panel button by its label (goes through the same action as a mouse click).</summary>
    public static bool Press(string label)
    {
        for (int i = 0; i < MaxButtons; i++)
            if (_buttonOn[i] && _actions[i] != null && _labelText[i] == label) { Click(i); return true; }
        return false;
    }

    /// <summary>Screen-space centre of a panel button (for a real mouse click), or null.</summary>
    public static (float x, float y)? ButtonCenter(string label)
    {
        for (int i = 0; i < MaxButtons; i++)
        {
            if (!(_buttonOn[i] && _actions[i] != null && _labelText[i] == label)) continue;
            var rt = ComponentRt(Il2Cpp.Target(_buttons[i]));
            var world = Unity.GetPosition(rt); // overlay canvas: world position = screen pixels (pivot in the centre)
            return (world.X, world.Y);
        }
        return null;
    }

}

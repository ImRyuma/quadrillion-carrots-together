using System.Runtime.InteropServices;
using System.Text.Json;

namespace Qcmp;

/// <summary>
/// The in-game Multiplayer screen, opened with a "Multiplayer" button in the game's main menu and pause menu: play with
/// friends, how you look, options, mods. This file says what's on it; MenuView.cs makes it out of the game's own Settings screen.
/// </summary>
internal static unsafe partial class Menu
{
    [StructLayout(LayoutKind.Sequential)] private struct Vec2(float x, float y) { public float X = x, Y = y; }

    private const string Core = "UnityEngine.CoreModule", UI = "UnityEngine.UI";
    private const float CardEdge = 60; // the game's popup picture has that much empty room around the card, for its shadow
    private static readonly Unity.Color Dark = new(0.224f, 0.365f, 0.247f); // the game's text on light backgrounds

    private enum Tab { Play, Character, Difficulty, Options, Mods }
    private enum View { Main, HostChoice, Join } // steps of the Play tab
    private enum Kind { Button, Switch, Choice }

    /// <summary>A line of a tab. A Switch has two choices (off, on).</summary>
    private sealed record Row(Kind Kind, string Label, string[] Choices, int Value, Action<int> Do)
    {
        public string Shown => Kind == Kind.Button ? Label : $"{Label}: {Choices[Value]}";
    }

    private static readonly string[] OffOn = ["off", "on"];
    private static Tab _tab;
    private static View _view;
    private static List<Row> _rows = [];
    private static string _status = "", _alert = "";
    private static bool _visible, _broken; // _visible: the main menu or the pause menu is there
    private static int _lastCheckFrame;
    private static long _typedMs;
    private static nint _menuScreenClass, _pauseScreenClass, _pauseOnMenu;

    // ---------------------------------------------------------------- per frame

    public static void Tick(string scene, int frame)
    {
        if (_broken) return;
        try
        {
            if (Chat.FieldOpen) _typedMs = Environment.TickCount64;
            if (frame - _lastCheckFrame < 10) return;
            _lastCheckFrame = frame;
            var menu = scene == "Menu" ? Unity.FindAny(_menuScreenClass) : 0;
            bool inMenu = menu != 0;
            if (!inMenu) menu = Unity.FindAny(_pauseScreenClass);
            _visible = menu != 0;
            if (!_visible) { Emotes.StopListening(); CloseScreen(); return; }
            PrepareScreen(inMenu ? 0 : 1, Unity.ComponentTransform(menu));
            KeyLineTick();
            ReadScreen();
            _rows = [];
            var net = Session.Net;
            _status = _tab switch
            {
                Tab.Character => CharacterTab(),
                Tab.Difficulty => DifficultyTab(net),
                Tab.Options => OptionsTab(),
                Tab.Mods => ModsTab(),
                _ => PlayTab(inMenu, net),
            };
            // Something the player must see (an accepted invite, a refusal, an error) opens the screen by itself, once.
            var alert = $"{Session.State is Session.Phase.JoiningLobby or Session.Phase.Client}|{Session.PendingLobby}|" +
                        $"{net?.RejectedBy}|{net?.ModMismatch.Length > 0}|{Session.LastError}";
            // Not while they're turning on the host's mods one by one: that tab says what is left.
            if (alert != _alert && alert != "False|0||False|" && !(ScreenShown && _tab == Tab.Mods)) Open(Tab.Play);
            _alert = alert;
            ShowRows();
        }
        catch (Exception e)
        {
            _broken = true; // never take the game down over a menu
            Log.Error("menu tick (screen disabled)", e);
        }
    }

    private static void Do(Row row, int value)
    {
        Log.Info($"menu: '{row.Shown}'{(row.Kind == Kind.Button ? "" : $" -> {row.Choices[value]}")}");
        try { row.Do(value); }
        catch (Exception e) { Log.Error($"menu action '{row.Label}'", e); }
        _lastCheckFrame = 0; // refresh right away
    }

    // ---------------------------------------------------------------- options and mods

    private static void AddButton(string label, Action action) => _rows.Add(new(Kind.Button, label, [], 0, _ => action()));

    private static void AddOption(int option)
    {
        var o = Option.All[option];
        float own = Tweaks.Own(option);
        if (Tweaks.Problem[option].Length > 0) { _rows.Add(new(Kind.Choice, o.Label, ["not available"], 0, _ => { })); return; }
        // A value typed in qcmp.ini doesn't have to be one of ours.
        var steps = o.Steps.Append(own).Distinct().Order().ToArray();
        bool onOff = o is { Multiplier: false, Max: 1 };
        _rows.Add(new(onOff ? Kind.Switch : Kind.Choice, o.Label, steps.Select(o.Show).ToArray(), Array.IndexOf(steps, own),
            i => Tweaks.Choose(option, steps[i])));
    }

    private static string CharacterTab()
    {
        var own = Wardrobe.Own;
        foreach (var part in Wardrobe.Parts)
            _rows.Add(new(Kind.Choice, part.Label, part.Choices(own), part.Get(own), i => Wardrobe.Wear(part.With(Wardrobe.Own, (byte)i))));
        AddButton("Surprise me", Wardrobe.WearRandom);
        return Saved("This is how the others see you. They see a change right away.");
    }

    private static string DifficultyTab(Net? net)
    {
        if (net is { IsHost: false })
            return Tweaks.FromHost is not { } host ? "The host decides these; their values haven't arrived yet."
                : "The host decides these:" + string.Concat(Enumerable.Range(Option.FirstGameplay, Option.LastGameplay)
                    .Select(i => $"\n{Option.All[i].Label}: {(Tweaks.Problem[i].Length > 0 ? "not available" : Option.All[i].Show(host[i]))}"));
        int preset = Array.FindIndex(Option.Presets, p => p.Values.Select((v, i) => v == Tweaks.Own(i)).All(same => same));
        var names = Option.Presets.Select(p => p.Name);
        _rows.Add(new(Kind.Choice, "Difficulty", (preset < 0 ? names.Append("Custom") : names).ToArray(),
            preset < 0 ? Option.Presets.Length : preset, i => { if (i < Option.Presets.Length) Tweaks.Use(Option.Presets[i].Values); }));
        for (int i = Option.Tweaks; i <= Option.LastGameplay; i++) AddOption(i);
        return Saved(Tweaks.Own(Option.Tweaks) == 0 ? "Off: the game plays as usual, whatever is set below."
            : "They count for everyone in your game. Coins won or saved this way stay in your saved world.");
    }

    private static string OptionsTab()
    {
        for (int i = Option.MaxPlayers; i < Option.All.Length; i++) AddOption(i);
        AddButton("Reset to default", () => Tweaks.Reset(Option.MaxPlayers, Option.All.Length - 1));
        return Saved("The number of players counts for games you host.");
    }

    private static string Saved(string status) => Tweaks.SaveError.Length > 0 ? status + "\n" + Tweaks.SaveError : status;

    private static string ModsTab()
    {
        var items = new List<(string label, Action action)>();
        var status = Mods.Page(items, int.MaxValue); // the screen scrolls: no pages
        foreach (var (label, action) in items)
            if (label.StartsWith("[ON] ")) _rows.Add(new(Kind.Switch, label[5..], OffOn, 1, _ => action()));
            else if (label.StartsWith("[OFF] ")) _rows.Add(new(Kind.Switch, label[6..], OffOn, 0, _ => action()));
            else AddButton(label, action);
        return Session.Net is { Connected: false, ModMismatch: { Length: > 0 } mismatch } ? $"{mismatch}\n\n{status}" : status;
    }

    // ---------------------------------------------------------------- hosting and joining

    private static string PlayTab(bool inMenu, Net? net)
    {
        var items = new List<(string label, Action action)>();
        string status;
        if (!Session.SteamMode)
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
                foreach (var (_, name, lobby) in Session.Friends)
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

        if (net != null && !net.IsHost && net.Connected && net.HostVersion != Mod.Version)
            status += $"\nThe host has mod version {(net.HostVersion.Length > 0 ? net.HostVersion : "older than 1.0")}, you have {Mod.Version}.";
        foreach (var (label, action) in items) AddButton(label, action);
        return $"{status}\n<size=75%><alpha=#99>Quadrillion Carrots Together {Mod.Version}";
    }

    /// <summary>Test hook and the address box's click: start typing the host's address.</summary>
    public static void OpenAddressBox()
    {
        _tab = Tab.Play;
        _view = View.Join;
        if (!Chat.FieldOpen) Chat.OpenField(Session.LastAddress);
        _lastCheckFrame = 0;
    }

    private static void Back()
    {
        if (Chat.FieldOpen) Chat.Close();
        _view = View.Main;
    }

    /// <summary>The Play tab while choosing how to host, typing an address, or playing over an IP address (also when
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

    // ---------------------------------------------------------------- control port

    public static void WriteState(Utf8JsonWriter w)
    {
        w.WriteBoolean("panel_visible", _visible && !_broken);
        w.WriteBoolean("panel_open", ScreenShown);
        w.WriteBoolean("panel_broken", _broken);
        w.WriteString("panel_tab", _tab.ToString());
        w.WriteString("panel_status", _status);
        w.WriteStartArray("panel_buttons");
        foreach (var row in _rows) w.WriteStringValue(row.Shown);
        w.WriteEndArray();
    }

    /// <summary>Test hook: choose a tab by name, or press a line by its text (a choice goes to the next one).</summary>
    public static bool Press(string label)
    {
        if (Enum.TryParse<Tab>(label, out var tab)) { GoTo(tab); return true; }
        if (_rows.Find(r => r.Shown == label) is not { } row) return false;
        Do(row, row.Kind == Kind.Button ? 0 : (row.Value + 1) % row.Choices.Length);
        return true;
    }
}

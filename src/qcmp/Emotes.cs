using System.Runtime.InteropServices;
using System.Text.Json;

namespace Qcmp;

/// <summary>
/// Emotes and interactions in the game (EmoteNode.cs has the rules): the wheel, opened with emote_key and used with the
/// mouse (EmoteWheel.cs draws it), who the player is looking at, and the lines on screen. The window's messages come from
/// Chat.cs, which also keeps the game's input off while the wheel is open. Main thread, except Key and Mouse.
/// </summary>
internal static unsafe class Emotes
{
    private const float Reach = 2.5f, HostReach = 4f; // the host sees the others a little late
    private const int NoteMs = 2500;

    private sealed class Game : IEmoteGame
    {
        public long NowMs => Environment.TickCount64;
        public bool IsHost => _net is { IsHost: true };
        public byte MyId => _net?.MyId ?? 0;
        public IEnumerable<byte> Others => _net == null ? [] : _net.Peers.Keys;

        public object? Link(byte player)
        {
            if (_net is not { Connected: true } net) return null;
            if (!net.IsHost) return (net, net.Reconnects);
            return player == 0 ? net : net.Peers.TryGetValue(player, out var p) ? p.Link : null;
        }

        public void Send(byte player, byte[] payload)
        {
            if (_net is not { } net) return;
            if (net.IsHost) net.SendEventTo(player, payload); else net.SendEvent(payload);
        }

        public bool InWorld(byte player) => Position(player) != null;
        public bool Near(byte a, byte b) => Position(a) is { } p && Position(b) is { } q && p.DistanceTo(q) <= HostReach;

        public bool Enabled => Tweaks.EmotesOn;
        public bool Ready => Sync.InventoryReady();
        public string PlayerKey => Sync.PlayerKey;
        public int[] Take(int n) => Sync.TakeCarrots(n);
        public int Put(int[] fields) => Sync.PutCarrots(fields);
        public int[] Undo(int[] fields) => Sync.UndoCarrots(fields);
        public void Commit() => Sync.CommitInventory();
        public void SaveDeals() => Sync.SaveDeals();

        public void Show(byte player, byte emote) => Emotes.Show(player, emote);

        public string Name(byte player)
        {
            var name = _net != null && _net.Peers.TryGetValue(player, out var p) ? Chat.Clean(p.Name) : "";
            return name.Length == 0 ? Trf($"Player {player}") : name.Length <= 32 ? name : name[..32];
        }

        public void Say(string text) { Chat.Notice(text); Flash(text); }
        public void Flash(string text) { _note = text; _noteUntilMs = NowMs + NoteMs; }
    }

    public static readonly EmoteNode Node = new(new Game());

    private static Net? _net;
    private static long _nextTickMs;
    private static Vec3? _loopAt;
    private static string _note = "";
    private static long _noteUntilMs;
    private static readonly Dictionary<int, int> _shown = new(); // for the tests: the last emote of each player

    public static void Start(Net net) => _net = net;

    public static void Stop()
    {
        Node.Stop();
        _net = null;
    }

    /// <summary>Every frame of a session.</summary>
    public static void Tick()
    {
        var net = _net;
        if (net == null) return;
        if (Node.Looping.ContainsKey(net.MyId) && Mod.LocalLook() is var (pos, _))
        {
            if (_loopAt is { } at && at.DistanceTo(pos) > 0.25f) { Node.Do(Emote.None); _loopAt = pos; }
            _loopAt ??= pos;
        }
        else _loopAt = null;
        int picked = _picked;
        _picked = 0;
        if (picked == Accept) Node.Accept();
        else if (picked != 0) Choose((byte)picked);
        if (Environment.TickCount64 < _nextTickMs) return;
        _nextTickMs = Environment.TickCount64 + 100;
        Node.Tick();
    }

    /// <summary>A player starts (or, with 0, ends) an emote. Id 12 is the one being patted.</summary>
    public static void Show(int playerId, byte id)
    {
        _shown[playerId] = id;
        Mod.PlayEmote((byte)playerId, id);
        Log.Info($"emotes: player {playerId} plays {id}");
    }

    private static Vec3? Position(byte player)
    {
        if (_net == null) return null;
        if (player == _net.MyId) return Mod.LocalLook()?.pos;
        return _net.Peers.TryGetValue(player, out var p) && p.HasState && (p.Last.Flags & 1) != 0 ? p.Last.Pos : null;
    }

    /// <summary>The player in front of this one, close enough to touch.</summary>
    public static byte? InFront()
    {
        if (_net == null || Mod.LocalLook() is not var (pos, yaw)) return null;
        var (sin, cos) = MathF.SinCos(yaw * MathF.PI / 180f);
        byte? best = null;
        float bestCos = 0.8f; // about 37 degrees to either side
        foreach (var id in _net.Peers.Keys)
        {
            if (Position(id) is not { } p || p.DistanceTo(pos) > Reach) continue;
            float dx = p.X - pos.X, dz = p.Z - pos.Z, d = MathF.Sqrt(dx * dx + dz * dz);
            float c = d < 0.01f ? 1 : (dx * sin + dz * cos) / d;
            if (c > bestCos) { bestCos = c; best = id; }
        }
        return best;
    }

    // ---------------------------------------------------------------- the wheel

    /// <summary>Clockwise from the top; the last four need another player.</summary>
    public static readonly (byte Emote, string Name)[] Wheel =
    [
        (Emote.Wave, "Wave"), (Emote.ThumbsUp, "Thumbs up"), (Emote.Clap, "Clap"), (Emote.Laugh, "Laugh"), (Emote.Dance, "Dance"), (Emote.Sit, "Sit"), (Emote.Sad, "Sad"),
        (Emote.Give, "Give carrots"), (Emote.Hug, "Hug"), (Emote.Pat, "Pat"), (Emote.HighFive, "High five"),
    ];

    private const int VK_ESCAPE = 0x1B, Accept = -1, HoldMs = 300;
    private const uint WM_KEYDOWN = 0x100, WM_KEYUP = 0x101, WM_CHAR = 0x102, WM_SYSKEYDOWN = 0x104, WM_SYSKEYUP = 0x105,
        WM_LBUTTONDOWN = 0x201, WM_LBUTTONUP = 0x202, WM_RBUTTONUP = 0x205, WM_MBUTTONDBLCLK = 0x209;

    /// <summary>emote_key in qcmp.ini, as a virtual-key code (Config.KeyOf).</summary>
    public static int OpenKey = 'B';
    public static bool WheelOpen => _open;
    /// <summary>The slice the mouse is on, or -1 in the middle.</summary>
    public static int Pointed => _point;
    private static volatile bool _open, _free, _held, _cursorFree;
    private static volatile int _picked, _point = -1;
    private static long _openedMs;
    private static int _testPoint = -1;

    /// <summary>Every frame, from Chat.Tick: whether the player is walking around in a game with others, with no menu,
    /// chat line or other screen open. If not, the wheel closes.</summary>
    public static void SetFree(bool free)
    {
        _free = free && Tweaks.EmotesOn;
        if (!_free) _open = false;
    }

    /// <summary>A key message of the game window. True when it's ours (the game doesn't see it).</summary>
    public static bool Key(uint msg, int key)
    {
        if (Listening)
        {
            if (msg == WM_KEYDOWN)
            {
                if (key == VK_ESCAPE) _listening = false; else _taken = key;
                Chat.SwallowUntilUp(key);
            }
            return msg is WM_KEYDOWN or WM_KEYUP or WM_CHAR;
        }
        if (msg == WM_KEYUP && key == OpenKey)
        {
            // Held down, it chooses when it's let go; after a short press the wheel stays open for a click.
            if (_open && _held && Environment.TickCount64 - _openedMs > HoldMs) Pick();
            _held = false;
        }
        if (!_open)
        {
            if (msg != WM_KEYDOWN || key != OpenKey || !_free || _held) return false;
            _held = true; // the key repeats while it's down
            if (Node.Question != null) { _picked = Accept; return true; }
            (_point, _openedMs) = (-1, Environment.TickCount64);
            _open = true;
            return true;
        }
        if (msg == WM_KEYDOWN && (key == OpenKey && !_held || key == VK_ESCAPE))
        {
            _open = false;
            Chat.SwallowUntilUp(key);
        }
        return msg is WM_KEYDOWN or WM_KEYUP or WM_CHAR || (msg is WM_SYSKEYDOWN or WM_SYSKEYUP && key != 0x73); // let Alt+F4 through
    }

    /// <summary>A mouse message of the game window. True when it's ours. Letting go is what counts: the game's input comes
    /// back when the wheel closes, and a button still down would be a click in the game.</summary>
    public static bool Mouse(uint msg)
    {
        if (!_open || msg is < WM_LBUTTONDOWN or > WM_MBUTTONDBLCLK) return false;
        if (msg == WM_LBUTTONUP && _point >= 0) Pick();
        else if (msg == WM_RBUTTONUP) _open = false;
        return true;
    }

    private static void Pick()
    {
        int point = _point;
        if (point >= 0) _picked = Wheel[point].Emote;
        _open = false;
    }

    private static void Choose(byte emote)
    {
        if (Emote.Alone(emote)) Node.Do(emote);
        else if (InFront() is byte other) Node.Do(emote, other);
        else { _note = Tr("Nobody is in front of you."); _noteUntilMs = Environment.TickCount64 + NoteMs; }
    }

    [StructLayout(LayoutKind.Sequential)] private struct Point { public int X, Y; }
    [DllImport("user32.dll")] private static extern bool GetCursorPos(out Point p);
    [DllImport("user32.dll")] private static extern bool SetCursorPos(int x, int y);
    [StructLayout(LayoutKind.Sequential)] private struct Rect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] private static extern bool ClientToScreen(nint hwnd, ref Point p);
    [DllImport("user32.dll")] private static extern bool GetClientRect(nint hwnd, out Rect r);
    [DllImport("user32.dll")] private static extern nint GetForegroundWindow();

    /// <summary>Every frame: the mouse pointer is free while the wheel is open, and says which slice is meant.
    /// playing: no menu is up, which would want the pointer for itself.</summary>
    public static void PointTick(nint window, bool playing)
    {
        if (_open != _cursorFree)
        {
            _cursorFree = _open;
            _testPoint = -1;
            int locked = _open ? 0 : 1;
            byte visible = _open ? (byte)1 : (byte)0;
            var cursor = Il2Cpp.Class("UnityEngine.CoreModule", "UnityEngine", "Cursor");
            if (playing) { Il2Cpp.Invoke(Il2Cpp.Method(cursor, "set_lockState", 1), 0, (nint)(&locked)); Il2Cpp.Invoke(Il2Cpp.Method(cursor, "set_visible", 1), 0, (nint)(&visible)); }
            if (_open && GetForegroundWindow() == window && Centre(window) is var (x, y, _)) SetCursorPos(x, y);
        }
        if (!_open) return;
        if (_testPoint >= 0) _point = _testPoint;
        else if (GetForegroundWindow() == window && GetCursorPos(out var p) && Centre(window) is var (x, y, height))
        {
            float dx = p.X - x, dy = y - p.Y;
            _point = MathF.Sqrt(dx * dx + dy * dy) < 0.07f * height ? -1
                : ((int)MathF.Round(MathF.Atan2(dx, dy) / MathF.Tau * Wheel.Length) + Wheel.Length) % Wheel.Length;
        }
        else _point = -1;
    }

    /// <summary>In Windows' pixels: the game can draw at another resolution than its window's.</summary>
    private static (int X, int Y, int Height) Centre(nint window)
    {
        GetClientRect(window, out var r);
        var p = new Point { X = r.Right / 2, Y = r.Bottom / 2 };
        ClientToScreen(window, ref p);
        return (p.X, p.Y, r.Bottom);
    }

    /// <summary>What it says in the middle of the wheel.</summary>
    public static string WheelText()
    {
        if (_point < 0) return $"<b>{Tr("Emotes")}</b>\n<size=75%>{Tr("Point at one\nand click")}</size>";
        var (emote, name) = (Wheel[_point].Emote, Tr(Wheel[_point].Name));
        return Emote.Alone(emote) ? $"<b>{name}</b>"
            : InFront() is not byte id ? $"<b>{name}</b>\n<size=75%>{Tr("Stand in front of another player")}</size>"
            : $"<b>{name}</b>\n<size=75%>{(emote == Emote.Give ? Trf($"up to {EmoteNode.GiftSize} to {Menu.Plain(Node.NameOf(id))}") : Trf($"with {Menu.Plain(Node.NameOf(id))}"))}</size>";
    }

    /// <summary>What the box above the middle of the screen says ("" = no box). Player names in it can't hold tags.</summary>
    public static string BoxText()
    {
        if (_open) return "";
        if (_free && Node.Question is var (from, emote, _))
        {
            string name = Menu.Plain(Node.NameOf(from)), key = $"<b>{Config.KeyName(OpenKey)}</b>";
            return emote == Emote.Hug ? Trf($"{name} wants to hug: press {key}") : Trf($"{name} wants to high five: press {key}");
        }
        return Environment.TickCount64 < _noteUntilMs ? Menu.Plain(_note) : "";
    }

    // ---------------------------------------------------------------- changing its key, in Settings

    private static volatile bool _listening;
    private static volatile int _taken;
    private static long _listenUntilMs, _refusedUntilMs;

    /// <summary>The next key pressed becomes the wheel's; not for long, as the game gets no input meanwhile.</summary>
    public static bool Listening => _listening && Environment.TickCount64 < _listenUntilMs;

    public static void Listen()
    {
        (_taken, _refusedUntilMs, _listenUntilMs) = (0, 0, Environment.TickCount64 + 10000);
        _listening = true;
    }

    public static void StopListening() => _listening = false;

    /// <summary>Takes the key that was pressed, if it can be one: one that Config.KeyOf knows and the game doesn't use.</summary>
    public static void TakeKey()
    {
        int key = _taken;
        if (key == 0) return;
        _taken = 0;
        _listening = false;
        if (Config.KeyOf(Config.KeyName(key)) != key || GameKeys().Contains(PlaceOf(key))) { _refusedUntilMs = Environment.TickCount64 + NoteMs; return; }
        OpenKey = key;
        Tweaks.Save([("emote_key", Config.KeyName(key))]);
        Log.Info($"emotes: the wheel's key is now {Config.KeyName(key)}");
    }

    public static string KeyText() => Listening ? Tr("Press a key") : Environment.TickCount64 < _refusedUntilMs ? Tr("Not that one") : Config.KeyName(OpenKey);

    [DllImport("user32.dll")] private static extern uint MapVirtualKeyW(uint code, uint type);

    /// <summary>The game goes by where a key is, and calls it what it is on an American keyboard.</summary>
    private static string PlaceOf(int key)
    {
        int at = (int)MapVirtualKeyW((uint)key, 0);
        foreach (var (first, row) in new[] { (0x02, "1234567890"), (0x10, "qwertyuiop"), (0x1E, "asdfghjkl"), (0x2C, "zxcvbnm") })
            if (at >= first && at < first + row.Length) return row[at - first].ToString();
        return Config.KeyName(key).ToLowerInvariant();
    }

    // ---------------------------------------------------------------- control port

    public static bool HandleCommand(string cmd, JsonElement req, Utf8JsonWriter w)
    {
        switch (cmd)
        {
            case "emote":
                // {"cmd":"emote","id":9,"target":1}: as if chosen on the wheel; without a target, who is in front.
                Node.Do(req.GetProperty("id").GetByte(), req.TryGetProperty("target", out var t) ? t.GetByte() : InFront() ?? Emote.Nobody);
                break;
            case "emote_accept":
                w.WriteBoolean("accepted", Node.Accept());
                break;
            case "emote_key":
                // {"cmd":"emote_key","vk":66}: a key pressed and let go, as the window would send it.
                Chat.KeyForTest(req.GetProperty("vk").GetInt32());
                break;
            case "emote_point":
                // {"cmd":"emote_point","slot":3,"click":true}: the mouse on that slice of the open wheel, and a click.
                _testPoint = _point = req.GetProperty("slot").GetInt32();
                if (req.TryGetProperty("click", out var click) && click.GetBoolean()) Mouse(WM_LBUTTONUP);
                break;
            case "emote_listen":
                // Opens Settings' Controls tab and presses the button there; emote_key is then the key.
                Menu.PressKeyButton();
                break;
            case "emote_bindings":
                // The keys the game itself uses, from its input actions: emote_key must not be one of them.
                w.WriteStartArray("keys");
                foreach (var k in GameKeys()) w.WriteStringValue(k);
                w.WriteEndArray();
                return true;
            case "emote_state":
                break;
            default:
                return false;
        }
        w.WriteString("key", Config.KeyName(OpenKey));
        w.WriteNumber("vk", OpenKey);
        w.WriteString("key_text", KeyText());
        w.WriteString("wheel_text", _open ? WheelText() : "");
        w.WriteBoolean("free", _free);
        w.WriteBoolean("open", _open);
        w.WriteBoolean("ready", Node.Known);
        w.WriteString("text", BoxText());
        w.WriteNumber("in_front", InFront() ?? -1);
        w.WriteNumber("asked_by", Node.Question?.from ?? -1);
        w.WriteNumber("open_gifts", Node.Gifts.Count);
        w.WriteNumber("deals", Node.Deals.Count);
        w.WriteBoolean("room", Sync.InventoryReady() && Sync.HasRoom());
        w.WriteStartObject("looping");
        foreach (var (id, e) in Node.Looping) w.WriteNumber(id.ToString(), e);
        w.WriteEndObject();
        w.WriteStartObject("shown");
        foreach (var (id, e) in _shown) w.WriteNumber(id.ToString(), e);
        w.WriteEndObject();
        return true;
    }

    private static List<string> GameKeys()
    {
        var asset = Il2Cpp.Class("Unity.InputSystem", "UnityEngine.InputSystem", "InputActionAsset");
        var all = Il2Cpp.Method(Il2Cpp.Class("UnityEngine.CoreModule", "UnityEngine", "Resources"), "FindObjectsOfTypeAll", "System.Type");
        var toJson = Il2Cpp.Method(asset, "ToJson", 0);
        const string path = "<Keyboard>/";
        var keys = new SortedSet<string>();
        foreach (var a in Il2Cpp.ArrayItems(Il2Cpp.Invoke(all, 0, Il2Cpp.TypeObject(asset))))
        {
            var json = Il2Cpp.ReadString(Il2Cpp.Invoke(toJson, a)) ?? "";
            for (int i = 0; (i = json.IndexOf(path, i, StringComparison.Ordinal)) >= 0;)
            {
                i += path.Length;
                keys.Add(json[i..json.IndexOf('"', i)].ToLowerInvariant());
            }
        }
        return keys.ToList();
    }
}

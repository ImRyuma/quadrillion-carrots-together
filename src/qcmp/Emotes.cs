using System.Text;
using System.Text.Json;

namespace Qcmp;

/// <summary>
/// Emotes and interactions in the game (EmoteNode.cs has the rules): the picker, opened with emote_key and used with
/// the number keys, who the player is looking at, and the lines on screen. The key messages come from Chat.cs, which
/// also keeps the game's input off while the picker is open. Main thread, except Key.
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
            return name.Length == 0 ? $"Player {player}" : name.Length <= 32 ? name : name[..32];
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
        if (picked == VK_ACCEPT) Node.Accept();
        else if (picked != 0) Choose(picked);
        if (Environment.TickCount64 < _nextTickMs) return;
        _nextTickMs = Environment.TickCount64 + 100;
        Node.Tick();
    }

    /// <summary>A player starts (or, with 0, ends) an emote. Id 12 is the one being patted.</summary>
    public static void Show(int playerId, byte id)
    {
        // To be connected to the avatar's PlayEmote / StopEmote.
        _shown[playerId] = id;
        Log.Info($"emotes: player {playerId} plays {id}");
    }

    private static Vec3? Position(byte player)
    {
        if (_net == null) return null;
        if (player == _net.MyId) return Mod.LocalLook()?.pos;
        return _net.Peers.TryGetValue(player, out var p) && p.HasState && (p.Last.Flags & 1) != 0 ? p.Last.Pos : null;
    }

    /// <summary>The player in front of this one, close enough to touch.</summary>
    private static byte? InFront()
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

    // ---------------------------------------------------------------- the picker

    private const int VK_ESCAPE = 0x1B, VK_SPACE = 0x20, VK_ACCEPT = -1;
    private const uint WM_KEYDOWN = 0x100, WM_KEYUP = 0x101, WM_CHAR = 0x102, WM_SYSKEYDOWN = 0x104, WM_SYSKEYUP = 0x105;

    /// <summary>emote_key in qcmp.ini: a letter, which is also its virtual-key code.</summary>
    public static char OpenKey = 'B';
    public static bool PickerOpen => _open;
    private static volatile bool _open, _free, _held;
    private static volatile int _picked;

    /// <summary>Every frame, from Chat.Tick: whether the player is walking around in a game with others, with no menu,
    /// chat line or other screen open. If not, the picker closes.</summary>
    public static void SetFree(bool free)
    {
        _free = free && Tweaks.EmotesOn;
        if (!_free) _open = false;
    }

    /// <summary>A key message of the game window. True when it's ours (the game doesn't see it).</summary>
    public static bool Key(uint msg, int key)
    {
        if (msg == WM_KEYUP && key == OpenKey) _held = false;
        if (!_open)
        {
            if (msg != WM_KEYDOWN || key != OpenKey || !_free || _held) return false;
            _held = true; // the key repeats while it's down
            if (Node.Question != null) _picked = VK_ACCEPT; else _open = true;
            return true;
        }
        if (msg == WM_KEYDOWN && !(key == OpenKey && _held))
        {
            if (Choice(key) != Emote.None) _picked = key;
            else if (key != OpenKey && key != VK_ESCAPE) return true;
            _open = false;
            Chat.SwallowUntilUp(key);
        }
        return msg is WM_KEYDOWN or WM_KEYUP or WM_CHAR || (msg is WM_SYSKEYDOWN or WM_SYSKEYUP && key != 0x73); // let Alt+F4 through
    }

    private static byte Choice(int key)
    {
        if (key == VK_SPACE) return Emote.Give;
        if (key is >= 0x60 and <= 0x69) key -= 0x30; // the number pad
        return key is >= '1' and <= '9' ? (byte)(key - '0') : key == '0' ? Emote.Hug : Emote.None;
    }

    private static void Choose(int key)
    {
        byte emote = Choice(key);
        if (Emote.Alone(emote)) Node.Do(emote);
        else if (InFront() is byte other) Node.Do(emote, other);
        else { _note = "Nobody is in front of you."; _noteUntilMs = Environment.TickCount64 + NoteMs; }
    }

    /// <summary>What the box at the bottom of the screen says ("" = no box). Player names in it can't hold tags.</summary>
    public static string BoxText()
    {
        if (_open)
        {
            var sb = new StringBuilder("<b>1</b> Wave   <b>2</b> Dance   <b>3</b> Clap   <b>4</b> Laugh   <b>5</b> Sit   <b>6</b> Sad   <b>7</b> Thumbs up\n");
            if (InFront() is byte id)
                sb.Append($"With {Menu.Plain(Node.NameOf(id))}:   <b>8</b> High five   <b>9</b> Pat   <b>0</b> Hug   <b>Space</b> Give up to {EmoteNode.GiftSize} carrots\n");
            return sb.Append($"<alpha=#AA>{OpenKey} or Esc closes this").ToString();
        }
        if (_free && Node.Question is var (from, emote, _))
            return $"{Menu.Plain(Node.NameOf(from))} wants to {(emote == Emote.Hug ? "hug" : "high five")}: press <b>{OpenKey}</b>";
        return Environment.TickCount64 < _noteUntilMs ? Menu.Plain(_note) : "";
    }

    // ---------------------------------------------------------------- control port

    public static bool HandleCommand(string cmd, JsonElement req, Utf8JsonWriter w)
    {
        switch (cmd)
        {
            case "emote":
                // {"cmd":"emote","id":9,"target":1}: as if chosen in the picker; without a target, who is in front.
                Node.Do(req.GetProperty("id").GetByte(), req.TryGetProperty("target", out var t) ? t.GetByte() : InFront() ?? Emote.Nobody);
                break;
            case "emote_accept":
                w.WriteBoolean("accepted", Node.Accept());
                break;
            case "emote_key":
                // {"cmd":"emote_key","vk":66}: a key pressed and let go, as the window would send it.
                Chat.KeyForTest(req.GetProperty("vk").GetInt32());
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
        w.WriteString("key", OpenKey.ToString());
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

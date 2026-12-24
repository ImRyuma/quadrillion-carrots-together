using System.Runtime.InteropServices;
using System.Text.Json;

namespace Qcmp;

/// <summary>
/// The December 2026 expansion's things that change once and for good: falling rafts, balloon bridges, shatterable
/// targets (the challenges) and the exploding carrots living in the fields. Whoever sets one off tells the others, and
/// the game does the rest the same way everywhere: a raft's fall is the same for everyone, the last target gives
/// everyone the golden grenade launcher. The boss is in Boss.cs.
/// The game's names here are the scrambled ones of build 27552034: these classes are newer than the readable build.
/// </summary>
internal static unsafe partial class Sync
{
    private const Ev EvRaftReleased = (Ev)50, EvBridgePopped = (Ev)51, EvTargetShattered = (Ev)52, EvWildCarrotGone = (Ev)53;

    private static nint _raftClass, _raftRelease, _raftReleaseOrig, _bridgeClass, _bridgePop, _bridgePopOrig, _targetClass, _targetShatter,
        _targetShatterOrig, _wildClass, _wildDie, _wildDieOrig, _wildExplode, _wildExplodeOrig;
    private static int _raftReleasedOff, _bridgeLeftOff, _bridgeRightOff, _bridgePoppedOff, _targetShatteredOff, _wildExplodedOff,
        _wildHealthOff, _wildByBossOff, _wsWildSpawnsOff, _wildSaveRemovedOff;

    private static void InitExpansion()
    {
        const string asm = "Assembly-CSharp", ns = "QuadrillionCarrots";
        _raftClass = Il2Cpp.Class(asm, ns, "FallingRaft");
        _raftReleasedOff = Il2Cpp.FieldOffset(_raftClass, "_released");
        _raftRelease = Il2Cpp.Method(_raftClass, "wa", 1);
        _raftReleaseOrig = Hooks.Install(_raftRelease,
            (nint)(delegate* unmanaged<nint, float, nint, float>)&RaftReleaseHook, "FallingRaft hit");
        _bridgeClass = Il2Cpp.Class(asm, ns, "BalloonBridge");
        _bridgeLeftOff = Il2Cpp.FieldOffset(_bridgeClass, "_leftBalloon");
        _bridgeRightOff = Il2Cpp.FieldOffset(_bridgeClass, "_rightBalloon");
        _bridgePoppedOff = Il2Cpp.FieldOffset(_bridgeClass, "<PoppedEnds>k__BackingField");
        _bridgePop = Il2Cpp.Method(_bridgeClass, "bbj", 1);
        _bridgePopOrig = Hooks.Install(_bridgePop,
            (nint)(delegate* unmanaged<nint, nint, nint, byte>)&BridgePopHook, "BalloonBridge balloon popped");
        _targetClass = Il2Cpp.Class(asm, ns, "ShatterableTarget");
        _targetShatteredOff = Il2Cpp.FieldOffset(_targetClass, "<IsShattered>k__BackingField");
        _targetShatter = Il2Cpp.Method(_targetClass, "bkc", 1); // true: shattered now, false: restored from a save
        _targetShatterOrig = Hooks.Install(_targetShatter,
            (nint)(delegate* unmanaged<nint, byte, nint, void>)&TargetShatterHook, "ShatterableTarget shattered");
        _wildClass = Il2Cpp.Class(asm, ns, "ExplosiveCarrot");
        _wildExplodedOff = Il2Cpp.FieldOffset(_wildClass, "_hasExploded");
        _wildHealthOff = Il2Cpp.FieldOffset(_wildClass, "_health");
        _wildByBossOff = Il2Cpp.FieldOffset(_wildClass, "_spawnedByBoss");
        _wildSaveRemovedOff = Il2Cpp.FieldOffset(Il2Cpp.Class(asm, ns, "ExplosiveCarrotSave"), "Removed");
        _wsWildSpawnsOff = Il2Cpp.FieldOffset(_worldServiceClass, "_explosiveCarrotSpawns");
        _wildDie = Il2Cpp.Method(_wildClass, "wl", 0);
        _wildDieOrig = Hooks.Install(_wildDie, (nint)(delegate* unmanaged<nint, nint, void>)&WildDieHook, "ExplosiveCarrot killed");
        _wildExplode = Il2Cpp.Method(_wildClass, "wm", 0);
        _wildExplodeOrig = Hooks.Install(_wildExplode, (nint)(delegate* unmanaged<nint, nint, void>)&WildExplodeHook, "ExplosiveCarrot explodes");
    }

    [UnmanagedCallersOnly]
    private static float RaftReleaseHook(nint self, float damage, nint method)
    {
        bool before = *(byte*)(self + _raftReleasedOff) != 0;
        float res = ((delegate* unmanaged<nint, float, nint, float>)_raftReleaseOrig)(self, damage, method);
        try { if (!before && *(byte*)(self + _raftReleasedOff) != 0) SendWorld(EvRaftReleased, w => w.Write(SaveId(self))); }
        catch (Exception e) { Log.Error("FallingRaft hook", e); }
        return res;
    }

    [UnmanagedCallersOnly]
    private static byte BridgePopHook(nint self, nint balloon, nint method)
    {
        byte popped = ((delegate* unmanaged<nint, nint, nint, byte>)_bridgePopOrig)(self, balloon, method);
        try
        {
            bool left = balloon == *(nint*)(self + _bridgeLeftOff);
            if (popped != 0) SendWorld(EvBridgePopped, w => { w.Write(SaveId(self)); w.Write(left); });
        }
        catch (Exception e) { Log.Error("BalloonBridge hook", e); }
        return popped;
    }

    [UnmanagedCallersOnly]
    private static void TargetShatterHook(nint self, byte now, nint method)
    {
        bool before = *(byte*)(self + _targetShatteredOff) != 0;
        ((delegate* unmanaged<nint, byte, nint, void>)_targetShatterOrig)(self, now, method);
        try { if (now != 0 && !before) SendWorld(EvTargetShattered, w => w.Write(SaveId(self))); }
        catch (Exception e) { Log.Error("ShatterableTarget hook", e); }
    }

    [UnmanagedCallersOnly]
    private static void WildDieHook(nint self, nint method) => WildEnds(self, false, method);

    [UnmanagedCallersOnly]
    private static void WildExplodeHook(nint self, nint method) => WildEnds(self, true, method);

    /// <summary>An exploding carrot dies or goes off here. The boss's are everywhere at once and each game plays their
    /// blast itself; of the others, each player's game runs its own, and only the end is shared.</summary>
    private static void WildEnds(nint self, bool explodes, nint method)
    {
        bool was = _applyingRemote, byBoss = *(byte*)(self + _wildByBossOff) != 0, 
            first = *(byte*)(self + _wildExplodedOff) == 0 && (!explodes || *(int*)(self + _wildHealthOff) > 0);
        try
        {
            if (first && _net != null && !was)
            {
                if (byBoss) BossCarrotEnds(self, explodes);
                else if (WildId(self) is { } id) SendWorld(EvWildCarrotGone, w => { w.Write(id); w.Write(explodes); });
            }
        }
        catch (Exception e) { Log.Error("ExplosiveCarrot hook", e); }
        if (byBoss && _net != null) _applyingRemote = true; // its blast is played by every game: not sent as an explosion
        try { ((delegate* unmanaged<nint, nint, void>)(explodes ? _wildExplodeOrig : _wildDieOrig))(self, method); }
        finally { _applyingRemote = was; }
    }

    private static string? WildId(nint carrot)
    {
        var world = Il2Cpp.Invoke(_gameGetWorld, 0);
        if (world == 0) return null;
        foreach (var (key, spawn) in DictEntries(*(nint*)(world + _wsWildSpawnsOff)))
            if (*(nint*)(spawn + SpawnActorOff(spawn)) == carrot) return Il2Cpp.ReadString(key);
        return null;
    }

    private static bool ApplyExpansionEvent(Ev kind, BinaryReader r)
    {
        switch (kind)
        {
            case EvRaftReleased:
            {
                var raft = Find(_raftClass, r.ReadString(), "raft");
                if (raft == 0 || *(byte*)(raft + _raftReleasedOff) != 0) return true;
                float damage = 1f;
                Il2Cpp.Invoke(_raftRelease, raft, (nint)(&damage));
                return true;
            }
            case EvBridgePopped:
            {
                var bridge = Find(_bridgeClass, r.ReadString(), "balloon bridge");
                bool left = r.ReadBoolean();
                var balloon = bridge == 0 ? 0 : *(nint*)(bridge + (left ? _bridgeLeftOff : _bridgeRightOff));
                if (balloon != 0) Il2Cpp.Invoke(_bridgePop, bridge, balloon); // the game ignores one already popped
                return true;
            }
            case EvTargetShattered:
            {
                var target = Find(_targetClass, r.ReadString(), "target");
                byte now = 1;
                if (target != 0 && *(byte*)(target + _targetShatteredOff) == 0) Il2Cpp.Invoke(_targetShatter, target, (nint)(&now));
                return true;
            }
            case EvWildCarrotGone:
            {
                var id = r.ReadString();
                bool explodes = r.ReadBoolean();
                var world = Il2Cpp.Invoke(_gameGetWorld, 0);
                if (world == 0) return true;
                foreach (var (key, spawn) in DictEntries(*(nint*)(world + _wsWildSpawnsOff)))
                {
                    if (Il2Cpp.ReadString(key) != id) continue;
                    int actor = SpawnActorOff(spawn);
                    var save = *(nint*)(spawn + _spawnStateOff);
                    if (save != 0) *(byte*)(save + _wildSaveRemovedOff) = 1;
                    var carrot = *(nint*)(spawn + actor);
                    if (carrot == 0 || !Unity.Alive(carrot)) return true;
                    // The blast itself (what it digs up, its flash) comes with the other player's explosion.
                    if (explodes) Unity.Destroy(Il2Cpp.Invoke(_componentGameObject, carrot));
                    else if (*(int*)(carrot + _wildHealthOff) > 0) { *(int*)(carrot + _wildHealthOff) = 0; Il2Cpp.Invoke(_wildDie, carrot); }
                    return true;
                }
                return true;
            }
        }
        return false;
    }

    private static readonly (string Kind, Func<nint> Klass)[] ExpansionKinds =
        [("raft", () => _raftClass), ("bridge", () => _bridgeClass), ("target", () => _targetClass)];

    private static bool? HandleExpansionCommand(string cmd, JsonElement req, Utf8JsonWriter w)
    {
        switch (cmd)
        {
            case "expansion": // every raft, bridge and target, and the exploding carrots of the fields
                foreach (var (kind, klass) in ExpansionKinds)
                {
                    w.WriteStartObject(kind);
                    foreach (var o in FindAll(klass()))
                    {
                        w.WriteStartObject(SaveId(o));
                        w.WriteNumber("state", kind == "raft" ? *(byte*)(o + _raftReleasedOff) : kind == "bridge" ? *(int*)(o + _bridgePoppedOff)
                            : *(byte*)(o + _targetShatteredOff));
                        w.WriteVec("pos", Pos(o));
                        w.WriteEndObject();
                    }
                    w.WriteEndObject();
                }
                w.WriteStartObject("wild");
                foreach (var (key, spawn) in DictEntries(*(nint*)(Il2Cpp.Invoke(_gameGetWorld, 0) + _wsWildSpawnsOff)))
                {
                    var actor = *(nint*)(spawn + SpawnActorOff(spawn));
                    var save = *(nint*)(spawn + _spawnStateOff);
                    w.WriteStartObject(Il2Cpp.ReadString(key) ?? "");
                    w.WriteBoolean("live", actor != 0 && Unity.Alive(actor));
                    w.WriteBoolean("removed", save != 0 && *(byte*)(save + _wildSaveRemovedOff) != 0);
                    if (*(nint*)(spawn + _spawnFieldOff) is not 0 and var field) w.WriteVec("field", Pos(field));
                    w.WriteEndObject();
                }
                w.WriteEndObject();
                return true;
            case "expansion_hit": // {"kind":"raft|bridge|target|wild","id":"..."}: what a player's shot does to it
            {
                var kind = req.GetProperty("kind").GetString();
                var id = req.GetProperty("id").GetString() ?? "";
                var o = kind == "wild"
                    ? DictEntries(*(nint*)(Il2Cpp.Invoke(_gameGetWorld, 0) + _wsWildSpawnsOff)).Where(e => Il2Cpp.ReadString(e.Item1) == id)
                        .Select(e => *(nint*)(e.Item2 + SpawnActorOff(e.Item2))).FirstOrDefault()
                    : FindBySaveId(ExpansionKinds.First(k => k.Kind == kind).Klass(), id);
                if (o == 0) { w.WriteString("error", $"no {kind} '{id}'"); return false; }
                float damage = 1f;
                if (kind == "raft") Il2Cpp.Invoke(_raftRelease, o, (nint)(&damage));
                else if (kind == "bridge") Il2Cpp.Invoke(_bridgePop, o, *(nint*)(o + (*(int*)(o + _bridgePoppedOff) == 0 ? _bridgeLeftOff : _bridgeRightOff)));
                else if (kind == "target") Il2Cpp.Invoke(Il2Cpp.Method(_targetClass, "bka", 0), o);
                else Il2Cpp.Invoke(_wildExplode, o);
                return true;
            }
        }
        return null;
    }
}

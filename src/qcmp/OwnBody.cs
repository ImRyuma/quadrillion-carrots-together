using System.Text.Json;

namespace Qcmp;

/// <summary>
/// The player's own animal, seen in first person: the game shows only the held tool. It is placed right after the game
/// has placed the camera and moved the tools (CinemachineBrain.LateUpdate), so it never lags behind them. The head only
/// casts its shadow, since the camera is inside it, except in cutscenes that film from elsewhere. In the intro and on a
/// chair the body goes where the game's camera does: there the camera is all there is of the player.
/// </summary>
internal static unsafe class OwnBody
{
    private const float StandingEye = 1.7f, IntroEye = 1.83f; // metres above the ground, measured in the game

    /// <summary>
    /// Where the right paw holds each tool: the part, seen from the tool's object, a point in metres along that part's
    /// axes, and how far out to the right the arm comes from, so it doesn't pass through a bulky one.
    /// </summary>
    private static readonly (string Part, Vec3 Grip, float Out)[] Grips =
    [
        ("Fork/Pivot/SM_Fork", new(0, -0.42f, 0), 0),
        ("Rake/Pivot/SM_Rake", new(0, -0.42f, 0), 0),
        ("Vacuum/Pivot/SM_CarrotVac", new(0, 0.185f, -0.05f), 0.35f),
        ("GrenadeLauncher/Pivot/Recoil", new(-0.185f, 0.61f, -0.02f), 0.4f),
        ("Root/WalkieTalkie/SM_WalkieTalkie", new(0.05f, 0.19f, -0.06f), 0.2f),
        ("Held Boomerang", new(0, 0, 0), 0),
    ];

    private static nint _lateUpdateOrig, _cameraMain, _cameraFov, _find, _getLayer, _activeInHierarchy, _currentChair;
    private static int _chairCameraOff, _chairRestOff, _toolsHiddenOff;
    private static RemoteAvatar? _body;
    private static byte _id, _gesture;
    private static float _sit, _hands, _reach, _last;
    private static Vec3 _seat;   // the direction the chair faces
    private static int _frame, _layer;
    private static bool _broken, _headHidden;
    private static float _eyeGap, _pawGap = -1; // for the tests

    public static void Init()
    {
        const string core = "UnityEngine.CoreModule", game = "Assembly-CSharp";
        _cameraMain = Il2Cpp.Method(Il2Cpp.Class(core, "UnityEngine", "Camera"), "get_main", 0);
        _cameraFov = Il2Cpp.Method(Il2Cpp.Class(core, "UnityEngine", "Camera"), "get_fieldOfView", 0);
        var go = Il2Cpp.Class(core, "UnityEngine", "GameObject");
        _find = Il2Cpp.Method(go, "Find", 1);
        _getLayer = Il2Cpp.Method(go, "get_layer", 0);
        _activeInHierarchy = Il2Cpp.Method(go, "get_activeInHierarchy", 0);
        var chair = Il2Cpp.Class(game, "QuadrillionCarrots", "Chair");
        _chairCameraOff = Il2Cpp.FieldOffset(chair, "_camera");
        _chairRestOff = Il2Cpp.FieldOffset(chair, "_cameraRestRotation");
        _currentChair = Il2Cpp.Method(Il2Cpp.Class(game, "QuadrillionCarrots", "PlayerCharacter"), "get_CurrentChair", 0);
        _toolsHiddenOff = Il2Cpp.FieldOffset(Il2Cpp.Class(game, "QuadrillionCarrots", "ToolSelector"), "_toolsHidden");
        _lateUpdateOrig = Hooks.Install(Il2Cpp.Method(Il2Cpp.Class("Unity.Cinemachine", "Unity.Cinemachine", "CinemachineBrain"), "LateUpdate", 0),
            (nint)(delegate* unmanaged<nint, nint, void>)&LateUpdateHook, "CinemachineBrain.LateUpdate");
    }

    [System.Runtime.InteropServices.UnmanagedCallersOnly]
    private static void LateUpdateHook(nint self, nint method)
    {
        ((delegate* unmanaged<nint, nint, void>)_lateUpdateOrig)(self, method);
        if (_broken) return;
        try { Tick(); }
        catch (Exception e)
        {
            _broken = true;
            Log.Error("own body (left out)", e);
            try { Remove(); } catch (Exception again) { Log.Error("own body", again); }
        }
    }

    public static void PlayEmote(byte emote) => _body?.PlayEmote(emote);

    private static void Remove()
    {
        _body?.Destroy();
        _body = null;
        _pawGap = -1;
    }

    private static void Tick()
    {
        int frame = Unity.FrameCount;
        if (frame == _frame) return;
        _frame = frame;
        float now = Unity.RealTime, dt = Math.Clamp(now - _last, 0f, 0.1f);
        _last = now;

        nint player = Mod.LivePlayer(), main;
        if (player == 0 || !Tweaks.OwnBody || Mod.Scene is not ("World" or "Intro") || (main = Il2Cpp.Invoke(_cameraMain, 0)) == 0)
        {
            Remove();
            return;
        }
        var view = Unity.ComponentTransform(main);
        Vec3 camera = Unity.GetPosition(view), eye = camera, ahead = Level(Unity.GetRotation(view));
        var (flags, tool) = Mod.LocalFlags(player);
        bool intro = Mod.Scene == "Intro", sitting, filmed = false;
        float floor;
        int layer = 0;
        if (intro)
        {
            var chair = Il2Cpp.Invoke(_find, 0, Il2Cpp.NewString("Home/Cutscene_Start/Chair"));
            if (chair == 0) { Remove(); return; }
            var t = Unity.GameObjectTransform(chair);
            var at = Unity.GetPosition(t);
            floor = at.Y;
            layer = Il2Cpp.UnboxValue<int>(Il2Cpp.Invoke(_getLayer, chair)); // the intro's camera only films its own
            _seat = AvatarPose.Turn(Unity.GetRotation(t), new Vec3(1, 0, 0));
            sitting = Flat(at, camera) < 0.45f;
            (flags, tool) = ((byte)Mod.StateFlags.InGame, 255);
        }
        else
        {
            floor = Unity.GetPosition(Unity.ComponentTransform(player)).Y;
            var chair = Il2Cpp.Invoke(_currentChair, player);
            sitting = chair != 0;
            nint head = Unity.Find(Unity.ComponentTransform(player), "Body/PlayerCamera");
            if (sitting)
            {
                _seat = Level(*(Quat*)(chair + _chairRestOff));
                head = Unity.ComponentTransform(*(nint*)(chair + _chairCameraOff));
            }
            var own = Unity.GetPosition(head);
            filmed = own.DistanceTo(camera) > 1.5f;
            if (filmed || (!sitting && _sit < 0.01f)) eye = own; // not the camera itself: explosions shake it
            float yaw = Mod.Yaw(player) * (MathF.PI / 180f);
            ahead = new Vec3(MathF.Sin(yaw), 0, MathF.Cos(yaw));
        }

        byte id = Session.Net?.MyId ?? 0;
        if (_body is { Alive: false } || _id != id || _layer != layer) Remove();
        if (_body == null)
        {
            _body = RemoteAvatar.Make(_id = id, Wardrobe.Own, _layer = layer);
            Log.Info($"own body in {Mod.Scene}, layer {layer}");
            (_sit, _hands, _reach, _headHidden) = (sitting ? 1 : 0, 0, 0, false);
        }
        var was = _body.Look;
        _body.SetLook(Wardrobe.Own);
        if (_headHidden == filmed || was != _body.Look) _body.ShadowOnlyHead(_headHidden = !filmed);

        _sit = Math.Clamp(_sit + (sitting ? dt : -dt) * 2.5f, 0, 1);
        float sit = _sit * _sit * (3 - 2 * _sit);
        var facing = Vec3.Lerp(ahead, _seat, sit);
        float turn = MathF.Atan2(facing.X, facing.Z) * (180f / MathF.PI);
        _body.UpdateOwn(eye, floor, turn, intro ? IntroEye : StandingEye, sit, flags, dt);
        _eyeGap = filmed ? -1 : _body.EyeAt().DistanceTo(eye);

        // The paws: around the tool, or out in front to pull carrots by hand and to carry a propeller.
        _pawGap = -1;
        var look = Unity.GetRotation(view);
        Vec3 InView(float right, float up, float forward) => Add(camera, AvatarPose.Turn(look, new Vec3(right, up, forward)));
        // The game's two scenes on a chair look over the player: the animal reaches for the television that draws it in
        // (the view widens then), and stretches when it wakes up under the sky.
        bool drawnIn = intro && Il2Cpp.UnboxValue<float>(Il2Cpp.Invoke(_cameraFov, main)) > 53 && ahead.X > 0.9f;
        bool waking = !intro && sitting && AvatarPose.Turn(look, new Vec3(0, 0, 1)).Y > 0.8f;
        _reach = Math.Clamp(_reach + (drawnIn || waking ? dt : -dt), 0, 1);
        if (_reach > 0)
        {
            float slow = MathF.Sin(now * (intro ? 3f : 1.3f)), k = _reach * _reach * (3 - 2 * _reach);
            foreach (int side in (int[])[-1, 1])
            {
                if (intro) _body.HoldAt(side < 0, InView(0.2f * side, -0.2f + 0.02f * slow * side, 0.62f), _body.ShoulderAt(side < 0), k);
                else _body.HoldAt(side < 0, InView((0.3f + 0.05f * slow) * side, -0.1f + 0.06f * slow, 0.42f), InView(0.55f * side, -0.5f, -0.1f), k);
            }
            return;
        }
        bool busy = sit > 0.5f || filmed || _body.Emote is not (0 or AvatarPose.Wave or AvatarPose.ThumbsUp);
        bool pulling = tool == 0 && (flags & (byte)Mod.StateFlags.UsingTool) != 0, carrying = tool == Sync.ToolPropeller;
        if (_body.Emote != 0) _gesture = _body.Emote; // these two are beside or below what the player sees: shown in front
        else if (pulling || carrying) _gesture = 0;
        _hands = Math.Clamp(_hands + (!busy && (pulling || carrying || _body.Emote != 0) ? dt : -dt) * 6, 0, 1);
        if (busy) return;
        if (_hands > 0 && _gesture != 0)
        {
            var at = _gesture == AvatarPose.Wave ? InView(0.34f + 0.1f * MathF.Sin(now * 14), -0.08f, 0.62f) : InView(0.2f, -0.17f, 0.6f);
            _body.HoldAt(false, at, _gesture == AvatarPose.Wave ? InView(0.4f, -0.7f, 0.35f) : _body.ShoulderAt(false), _hands);
        }
        else if (_hands > 0)
        {
            float tug = carrying ? 0 : MathF.Sin(now * 9f);
            foreach (int side in (int[])[-1, 1])
                _body.HoldAt(side < 0, InView(0.17f * side, -0.27f + 0.04f * tug, 0.62f - 0.06f * tug), _body.ShoulderAt(side < 0), _hands);
        }
        else if (tool != 255 && Held() is var (grip, outwards))
        {
            _body.HoldAt(false, grip, Add(_body.ShoulderAt(false), AvatarPose.Turn(look, new Vec3(outwards, 0, 0))), 1);
            _pawGap = _body.RightPaw().DistanceTo(grip);
        }
    }

    /// <summary>Where the selected tool is held now, if it is in view.</summary>
    private static (Vec3, float)? Held()
    {
        var (selector, tool) = Mod.SelectedTool();
        if (tool == 0 || *(byte*)(selector + _toolsHiddenOff) != 0) return null;
        var t = Unity.ComponentTransform(tool);
        foreach (var (path, at, outwards) in Grips)
        {
            var part = Unity.Find(t, path);
            if (part == 0) continue;
            if (Il2Cpp.UnboxValue<byte>(Il2Cpp.Invoke(_activeInHierarchy, Unity.ComponentGameObject(part))) == 0) return null; // thrown
            return (Add(Unity.GetPosition(part), AvatarPose.Turn(Unity.GetRotation(part), at)), outwards);
        }
        return null;
    }

    private static Vec3 Add(Vec3 a, Vec3 b) => new(a.X + b.X, a.Y + b.Y, a.Z + b.Z);

    private static float Flat(Vec3 a, Vec3 b) => new Vec3(a.X, 0, a.Z).DistanceTo(new Vec3(b.X, 0, b.Z));

    /// <summary>The way someone faces who looks along q, even straight up or down.</summary>
    private static Vec3 Level(Quat q)
    {
        Vec3 f = AvatarPose.Turn(q, new Vec3(0, 0, 1)), u = AvatarPose.Turn(q, new Vec3(0, 1, 0));
        return new Vec3(f.X - f.Y * u.X, 0, f.Z - f.Y * u.Z);
    }

    public static void WriteState(Utf8JsonWriter w)
    {
        if (_body is not { Alive: true } body) { w.WriteNull("own_body"); return; }
        w.WriteStartObject("own_body");
        w.WriteVec("pos", body.Pos);
        w.WriteNumber("sit", _sit);
        w.WriteBoolean("head_hidden", _headHidden);
        w.WriteNumber("eye_gap", _eyeGap);
        w.WriteNumber("paw_gap", _pawGap);
        w.WriteNumber("reach", _reach);
        w.WriteNumber("emote", body.Emote);
        w.WriteString("look", Wardrobe.Text(body.Look));
        w.WriteEndObject();
    }
}

internal sealed unsafe partial class RemoteAvatar
{
    private const float EyeHeight = 1.22f, SitDrop = 0.315f; // build_avatars.py's View; AvatarPose's Sit
    private const float SitScale = 0.72f; // brings its lap onto the cushion, with the eyes at the chair's camera
    private const float Back = 0.27f, SitBack = -0.08f; // how far the neck is behind the eyes, to see the belly rather than the neck; on a chair, the lap
    private float _scale = 1, _back;

    /// <summary>
    /// Every frame, for the player's own body: puts its eyes at eye and its feet on the floor. standing: how high the eyes
    /// are when it stands, which it is scaled to; the game's chairs are made for someone smaller. sit: 0 to 1.
    /// </summary>
    public void UpdateOwn(Vec3 eye, float floor, float yaw, float standing, float sit, byte flags, float dt)
    {
        _time += dt;
        _scale = standing / EyeHeight + (SitScale - standing / EyeHeight) * sit;
        var (sin, cos) = MathF.SinCos(yaw * (MathF.PI / 180f));
        _back = Back + (SitBack - Back) * sit;
        float feet = floor + (eye.Y - (EyeHeight - SitDrop) * _scale - floor) * sit;
        var at = new Vec3(eye.X - sin * _back, feet, eye.Z - cos * _back);
        if (!Placed) _lastPos = at;
        Placed = true;
        if (dt > 0) Speed = Approach(Speed, Math.Min(new Vec3(at.X, 0, at.Z).DistanceTo(new Vec3(_lastPos.X, 0, _lastPos.Z)) / dt, 15f), 10f, dt);
        _lastPos = Pos = at;
        Unity.SetPosition(_root, at);
        Unity.SetRotation(_root, Unity.Euler(0, yaw, 0));
        Unity.SetLocalScale(_root, new Vec3(_scale, _scale, _scale));

        var f = (Mod.StateFlags)flags;
        _air = Approach(_air, (f & Mod.StateFlags.Airborne) != 0 ? 1 : 0, 10f, dt);
        _phase += dt * (3.5f + Speed * 1.1f);
        var pose = AvatarPose.Moving(new AvatarMotion { Time = _time, Phase = _phase, Speed = Speed * (1 - sit), Air = _air, Tool = 255, Figure = _figure });
        // The eyes stay where the camera is, so what lowers it (a crouch, a landing) slides the legs up instead.
        float drop = EyeHeight - (eye.Y - feet) / _scale;
        pose.At = new Vec3(0, -drop, 0);
        pose.LegRise = Math.Clamp(drop, 0, 0.4f);
        pose.Body = default;
        if (sit > 0) pose = AvatarPose.Blend(pose, pose.With(AvatarPose.Sit, _time, _model?.Crown ?? 0.55f, _figure), sit);
        bool emoting = Emoting(ref pose, f, dt);
        _pose = pose;
        Apply(pose, emoting);
        if (_figure) return;
        foreach (int side in (int[])[-1, 1]) // where HoldAt may have moved them from
            Unity.SetLocalPosition(side < 0 ? _armL : _armR, new Vec3(AvatarPose.Shoulder.X * side, AvatarPose.Shoulder.Y, AvatarPose.Shoulder.Z));
    }

    /// <summary>Where its eyes are when it doesn't lean.</summary>
    public Vec3 EyeAt()
    {
        var p = Unity.GetPosition(_view);
        var ahead = AvatarPose.Turn(Unity.GetRotation(_root), new Vec3(0, 0, _back));
        return new Vec3(p.X + ahead.X, p.Y, p.Z + ahead.Z);
    }

    public Vec3 ShoulderAt(bool left) => Unity.GetPosition(left ? _armL : _armR);

    public Vec3 RightPaw() => Unity.GetPosition(_grip);

    /// <summary>
    /// After UpdateOwn: brings a paw to a point of the world. The arm is stiff and short, so it is moved along with the paw;
    /// its other end is out of view. from: where the arm comes from. k: 0 leaves it as it hangs, 1 all the way.
    /// </summary>
    public void HoldAt(bool left, Vec3 to, Vec3 from, float k)
    {
        if (_figure) return;
        var arm = left ? _armL : _armR;
        var body = Unity.GetRotation(_body);
        var paw = new Vec3(left ? -AvatarPose.Paw.X : AvatarPose.Paw.X, AvatarPose.Paw.Y, AvatarPose.Paw.Z);
        Vec3 shoulder = ShoulderAt(left), hanging = AvatarPose.Turn(Unity.GetRotation(arm), paw);
        var rest = new Vec3(shoulder.X + hanging.X * _scale, shoulder.Y + hanging.Y * _scale, shoulder.Z + hanging.Z * _scale);
        to = Vec3.Lerp(rest, to, k);
        from = Vec3.Lerp(shoulder, from, k);
        var turn = Between(AvatarPose.Turn(body, paw), new Vec3(to.X - from.X, to.Y - from.Y, to.Z - from.Z));
        var q = Times(turn, body);
        var reach = AvatarPose.Turn(q, paw);
        Unity.SetRotation(arm, q);
        Unity.SetPosition(arm, new Vec3(to.X - reach.X * _scale, to.Y - reach.Y * _scale, to.Z - reach.Z * _scale));
    }

    /// <summary>The shortest turn that brings a's direction to b's.</summary>
    private static Quat Between(Vec3 a, Vec3 b)
    {
        float x = a.Y * b.Z - a.Z * b.Y, y = a.Z * b.X - a.X * b.Z, z = a.X * b.Y - a.Y * b.X;
        float w = a.X * b.X + a.Y * b.Y + a.Z * b.Z + a.DistanceTo(default) * b.DistanceTo(default);
        float n = MathF.Sqrt(x * x + y * y + z * z + w * w);
        return n < 1e-6f ? new Quat(0, 0, 0, 1) : new Quat(x / n, y / n, z / n, w / n);
    }

    private static Quat Times(Quat a, Quat b) => new(
        a.W * b.X + a.X * b.W + a.Y * b.Z - a.Z * b.Y, a.W * b.Y - a.X * b.Z + a.Y * b.W + a.Z * b.X,
        a.W * b.Z + a.X * b.Y - a.Y * b.X + a.Z * b.W, a.W * b.W - a.X * b.X - a.Y * b.Y - a.Z * b.Z);

    /// <summary>Shows only the shadow of the head and what it wears, or all of it again.</summary>
    public void ShadowOnlyHead(bool only)
    {
        InitTools();
        int mode = only ? 3 : 1; // ShadowCastingMode.ShadowsOnly, On
        var set = Il2Cpp.Method(_rendererClass, "set_shadowCastingMode", 1);
        foreach (var r in ComponentsInChildren(Unity.ComponentGameObject(_head), _meshRendererClass)) Il2Cpp.Invoke(set, r, (nint)(&mode));
    }
}

namespace Qcmp;

/// <summary>
/// The give of the ears and the tail: the tip of each is a weight on a spring, which pulls it to where the pose has it. So it
/// lags behind when the animal sets off, turns or jumps, swings past when it stops, and then settles where it always was.
/// No game calls here: harness/avatarcheck compiles this file.
/// </summary>
internal sealed class AvatarSway
{
    public const float TailMost = 22f, EarMost = 10f; // degrees; less where AvatarShape says there is no room for a tail
    private const float Damping = 0.3f; // of the critical one
    private const float Wind = 0.2f;    // how much of the speed the air holds back: at a run they stream behind

    private readonly Vec3[] _tip = new Vec3[3], _speed = new Vec3[3], _aim = new Vec3[3]; // in the world; tail, left ear, right ear
    private bool _placed;

    /// <summary>Adds it to a pose, before KeepClear. at, yaw and scale: of the whole animal.</summary>
    public void Step(ref AvatarPose p, AvatarShape shape, Vec3 at, float yaw, float scale, float dt)
    {
        if (dt <= 0) return;
        Quat root = Unity.Euler(0, yaw, 0), body = Unity.Euler(p.Body.X, p.Body.Y, p.Body.Z), head = Unity.Euler(p.Head.X, p.Head.Y, p.Head.Z);
        for (int i = 0; i < 3; i++)
        {
            ref var turn = ref (i == 0 ? ref p.Tail : ref i == 1 ? ref p.EarL : ref p.EarR);
            var (joint, tip) = shape.Swings[i];
            var arm = AvatarPose.Turn(Unity.Euler(turn.X, turn.Y, turn.Z), tip); // from the joint, as its parent sees it
            var from = Add(joint, arm);
            if (i > 0) from = Add(shape.Neck, AvatarPose.Turn(head, from));
            var aim = Add(at, Times(AvatarPose.Turn(root, Add(p.At, AvatarPose.Turn(body, from))), scale));
            var was = _aim[i];
            _aim[i] = aim;
            if (!_placed || aim.DistanceTo(was) > 1.5f) // new here, or moved by the game: that is no wind
            {
                (_tip[i], _speed[i]) = (aim, default);
                continue;
            }
            float length2 = arm.X * arm.X + arm.Y * arm.Y + arm.Z * arm.Z;
            float stiff = MathF.Tau * 1.3f / MathF.Sqrt(MathF.Sqrt(length2)); // radians a second: the longer, the slower
            // Small steps of about the same size, so that it moves the same at any frame rate.
            float time = MathF.Min(dt, 0.1f);
            int steps = (int)MathF.Ceiling(time * 125);
            float h = time / steps;
            var pace = Times(Less(aim, was), (1 - Wind) / time);
            for (int k = 1; k <= steps; k++)
            {
                var pull = Less(Vec3.Lerp(was, aim, k / (float)steps), _tip[i]);
                _speed[i] = Add(_speed[i], Times(Add(Times(pull, stiff * stiff), Times(Less(pace, _speed[i]), 2 * Damping * stiff)), h));
                _tip[i] = Add(_tip[i], Times(_speed[i], h));
            }
            // The shortest turn that brings the tip there, softly held to the most there may be.
            var off = AvatarPose.Turn(Back(root), Less(_tip[i], aim));
            off = Times(AvatarPose.Turn(Back(body), off), 1 / scale);
            if (i > 0) off = AvatarPose.Turn(Back(head), off);
            var by = Times(new Vec3(arm.Y * off.Z - arm.Z * off.Y, arm.Z * off.X - arm.X * off.Z, arm.X * off.Y - arm.Y * off.X), 180f / MathF.PI / length2);
            float angle = by.DistanceTo(default), most = i == 0 ? TailMost : EarMost;
            if (angle > 0.01f) turn = Add(turn, Times(by, most * MathF.Tanh(angle / most) / angle));
        }
        _placed = true;
    }

    private static Quat Back(Quat q) => new(-q.X, -q.Y, -q.Z, q.W);
    private static Vec3 Add(Vec3 a, Vec3 b) => new(a.X + b.X, a.Y + b.Y, a.Z + b.Z);
    private static Vec3 Less(Vec3 a, Vec3 b) => new(a.X - b.X, a.Y - b.Y, a.Z - b.Z);
    private static Vec3 Times(Vec3 a, float k) => new(a.X * k, a.Y * k, a.Z * k);
}

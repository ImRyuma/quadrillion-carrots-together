namespace Qcmp;

/// <summary>
/// The player's own arms in first person. The body's are too short and too low for the camera, so each is put where it
/// looks right: the paw on the tool or where the emote has it, the forearm coming from the edge of the picture, the upper
/// arm out of it. Metres, seen from the camera: right, up, forward. No game calls here: harness/avatarcheck compiles this
/// file to draw it.
/// </summary>
internal static class AvatarView
{
    /// <summary>One arm. Elbow: where the forearm comes from. Back: where the back of the paw faces.</summary>
    public record struct Arm(Vec3 Paw, Vec3 Elbow, Vec3 Back, float Shown = 1);

    /// <summary>Level: seen from the eyes of someone who looks straight ahead, for what is done with another player.</summary>
    public record struct Arms(Arm L, Arm R, bool Level = false);

    private const float Palm = 0.045f; // from the middle of the paw to what it holds
    private const float Bend = 55; // degrees: the upper arm goes down and back from the elbow

    /// <summary>
    /// Where a paw holds a tool. Part: the tool's model, seen from the tool's object. At: metres along the model's axes. Along:
    /// which of them the fist is closed around. Elbow: from the camera.
    /// </summary>
    public readonly record struct Grip(string Part, Vec3 At, Vec3 Along, Vec3 Elbow);

    public static readonly (Grip Right, Grip? Left)[] Grips =
    [
        (new("Fork/Pivot/SM_Fork", new(0, -0.22f, 0), new(0, -1, 0), new(0.80f, -0.62f, 0.25f)), new("Fork/Pivot/SM_Fork", new(0, -0.55f, 0), new(0, 1, 0), new(-0.05f, -0.52f, 0.42f))),
        (new("Rake/Pivot/SM_Rake", new(0, -0.22f, 0), new(0, -1, 0), new(0.80f, -0.62f, 0.25f)), new("Rake/Pivot/SM_Rake", new(0, -0.55f, 0), new(0, 1, 0), new(-0.05f, -0.52f, 0.42f))),
        (new("Vacuum/Pivot/SM_CarrotVac", new(0, 0.185f, -0.03f), new(0, 0, -1), new(0.72f, -0.12f, 0.20f)), new("Vacuum/Pivot/SM_CarrotVac", new(0, -0.03f, -0.36f), new(0, 0, -1), new(-0.02f, -0.50f, 0.50f))),
        (new("GrenadeLauncher/Pivot/Recoil", new(-0.157f, 0.655f, -0.11f), new(0, 0, -1), new(0.78f, -0.12f, 0.30f)), null),
        (new("Root/WalkieTalkie/SM_WalkieTalkie", new(0.03f, -0.02f, -0.12f), new(0, -1, 0), new(0.80f, -0.75f, 0.45f)), null),
        (new("Held Boomerang", new(0, 0, 0), new(-1, 0, 0), new(0.70f, -0.65f, 0.25f)), null),
    ];

    /// <summary>The arm that holds a tool: paw is where At is now, along where Along points.</summary>
    public static Arm Hold(in Grip grip, Vec3 paw, Vec3 along)
    {
        // Square to the forearm and to what is held: the palm is on it, from above, or from below where Along says so.
        Vec3 f = new(paw.X - grip.Elbow.X, paw.Y - grip.Elbow.Y, paw.Z - grip.Elbow.Z), back = new(f.Y * along.Z - f.Z * along.Y, f.Z * along.X - f.X * along.Z, f.X * along.Y - f.Y * along.X);
        float k = Palm / MathF.Max(1e-4f, back.DistanceTo(default));
        return new(new(paw.X + back.X * k, paw.Y + back.Y * k, paw.Z + back.Z * k), grip.Elbow, back);
    }

    private static float Sin(float turns) => MathF.Sin(turns * MathF.Tau);
    private static float Ease(float t, float a, float b) { t = Math.Clamp((t - a) / (b - a), 0f, 1f); return t * t * (3 - 2 * t); }
    private static float During(float t, float a, float b, float c, float d) => Ease(t, a, b) * (1 - Ease(t, c, d));

    /// <summary>The same for the left and the right: side is -1 and 1.</summary>
    private static Arms Both(Func<int, Arm> arm, bool level = false) => new(arm(-1), arm(1), level);

    /// <summary>Pulling carrots by hand, one paw after the other, each on its own side: they never touch.</summary>
    public static Arms Pulling(float t) => Both(s =>
    {
        var (up, round) = AvatarPose.Pull(s < 0 ? t : t + AvatarPose.NextPaw);
        return new(new((0.17f + 0.10f * up + 0.05f * round) * s, -0.33f + 0.13f * up + 0.02f * round, 0.72f - 0.20f * up), new((0.40f + 0.06f * up) * s, -0.62f, 0.24f - 0.04f * up), new(0.35f * s, 1, -0.2f));
    });

    /// <summary>A propeller, held out in front with both paws.</summary>
    public static readonly Arms Carrying = Both(s => new(new(0.17f * s, -0.27f, 0.62f), new(0.40f * s, -0.60f, 0.35f), new(0.8f * s, 0.4f, -0.3f)));

    /// <summary>An emote, t seconds in: made for the player's own eyes, at the pace the others see. Null: nothing to show, or a
    /// mod's, whose paws are where it says.</summary>
    public static Arms? Emote(byte emote, float t)
    {
        float k;
        switch (emote)
        {
            case AvatarPose.Wave:
                k = During(t, 0, 0.3f, 1.6f, 1.95f);
                float wag = Sin(t * 2.1f) * During(t, 0.2f, 0.45f, 1.5f, 1.8f);
                return new(default(Arm), new(new(0.33f + 0.11f * wag, 0.03f - 0.03f * wag * wag, 0.62f), new(0.40f, -0.45f, 0.50f), new(0, 0.2f, -1), k));

            case AvatarPose.Dance:
                float twist = Ease(0.5f - 0.5f * MathF.Cos(t * MathF.PI / 4), 0.42f, 0.58f), roll = t * MathF.Tau * 2; // as AvatarPose.With
                return Both(s =>
                {
                    float up = 0.5f + 0.5f * Sin(t - 0.04f) * s, turned = roll + (s > 0 ? 0 : MathF.PI);
                    Vec3 pump = new((0.30f + 0.06f * up) * s, -0.30f + 0.28f * up, 0.58f), rolling = new(0.07f * s, -0.17f + 0.075f * MathF.Sin(turned), 0.55f + 0.06f * MathF.Cos(turned));
                    return new(Vec3.Lerp(pump, rolling, twist), Vec3.Lerp(new(0.46f * s, -0.62f, 0.42f), new(0.48f * s, -0.34f, 0.40f), twist), Vec3.Lerp(new(0.4f * s, 0.2f, -1), new(0, 0.7f, -0.7f), twist), Ease(t, 0, 0.3f));
                });

            case AvatarPose.Clap:
                k = During(t, 0, 0.22f, 1.65f, 1.9f);
                float open = MathF.Pow(0.5f + 0.5f * MathF.Cos(t * 3.2f * MathF.Tau), 0.75f);
                return Both(s => new(new((0.062f + 0.16f * open) * s, -0.15f + 0.03f * open, 0.56f), new(0.40f * s, -0.45f, 0.36f), new(s, 0.2f, -0.2f), k));

            case AvatarPose.Laugh: // holding its belly
                k = During(t, 0, 0.25f, 1.85f, 2.2f);
                float shake = 0.014f * Sin(t * 5f);
                return Both(s => new(new(0.10f * s, -0.27f - 0.02f * s + shake, 0.50f), new(0.46f * s, -0.45f, 0.40f), new(0, 0.8f, -0.4f), k));

            case AvatarPose.Sad: // hanging limp, sobbing
                float sob = MathF.Max(0, Sin(t * 0.45f)) * Sin(t * 2.6f);
                return Both(s => new(new(0.24f * s, -0.34f + 0.015f * sob, 0.58f), new(0.42f * s, -0.42f, 0.30f), new(0, 1, -0.2f), Ease(t, 0, 0.4f)));

            case AvatarPose.ThumbsUp:
                k = During(t, 0, 0.2f, 1.5f, 1.8f);
                float push = Ease(t, 0.2f, 0.42f) + 0.12f * MathF.Sin(MathF.PI * Ease(t, 0.36f, 0.7f)) - Ease(t, 1.5f, 1.8f);
                return new(default(Arm), new(Vec3.Lerp(new(0.30f, -0.34f, 0.42f), new(0.17f, -0.13f, 0.62f), push), new(0.52f, -0.36f, 0.32f), new(1, 0, 0.3f), k));

            case AvatarPose.HighFive: // the paws meet at 0.45 s, half way to the other player
                k = During(t, 0, 0.2f, 1f, 1.3f);
                var hand = Vec3.Lerp(Vec3.Lerp(new(0.40f, -0.04f, 0.46f), new(0, -0.07f, 0.80f), Ease(t, 0.17f, 0.45f)), new(0.28f, -0.32f, 0.50f), Ease(t, 0.8f, 1.15f));
                return new(default(Arm), new(hand, new(0.42f, -0.50f, 0.25f), new(0, 0.2f, -1), k), true);

            case AvatarPose.Pat: // down onto the other's bowed head, stroking it
                k = During(t, 0.05f, 0.40f, 2.05f, 2.35f);
                return new(default(Arm), new(new(0.10f + 0.07f * Sin(t * 1.7f), 0.07f - 0.13f * Ease(t, 0.35f, 0.65f), 0.72f), new(0.42f, -0.52f, 0.30f), new(0, 1, -0.2f), k), true);

            case AvatarPose.Hug: // open arms, then around the other
                k = During(t, 0, 0.35f, 1.95f, 2.35f);
                float close = During(t, 0.4f, 0.8f, 1.6f, 1.95f);
                return Both(s => new(Vec3.Lerp(new(0.48f * s, -0.10f, 0.62f), new(0.24f * s, -0.13f, 0.78f), close), new(0.62f * s, -0.42f, 0.32f), new(s, 0.5f, -0.3f), k), true);

            case AvatarPose.Give:
                k = During(t, 0, 0.2f, 1.5f, 1.8f);
                float offer = During(t, 0.05f, 0.45f, 1.35f, 1.75f);
                return Both(s => new(new(0.085f * s, -0.36f + 0.13f * offer, 0.46f + 0.20f * offer), new(0.36f * s, -0.55f, 0.25f), new(0.5f * s, -1, 0), k), true);

            case AvatarPose.Patted: // held together, shyly
                k = During(t, 0, 0.35f, 2.05f, 2.35f);
                return Both(s => new(new(0.07f * s, -0.27f, 0.50f), new(0.40f * s, -0.50f, 0.32f), new(0.5f * s, 0.8f, -0.3f), k));

            default:
                return null;
        }
    }

    /// <summary>How the arm is turned and bent, and where its shoulder is, all from the camera.</summary>
    public static (Vec3 Shoulder, Quat Turn, float Elbow) Place(in Arm arm, bool left, float size)
    {
        float elbow = AvatarArm.Step(Bend) * AvatarArm.Degrees;
        var turn = AvatarArm.Forearm(new Vec3(arm.Paw.X - arm.Elbow.X, arm.Paw.Y - arm.Elbow.Y, arm.Paw.Z - arm.Elbow.Z), arm.Back, elbow, left);
        var paw = AvatarPose.Turn(turn, AvatarArm.Paw(elbow, left));
        return (new Vec3(arm.Paw.X - paw.X * size, arm.Paw.Y - paw.Y * size, arm.Paw.Z - paw.Z * size), turn, elbow);
    }

    private static Arm Mix(in Arm a, in Arm b, float k) =>
        a.Shown <= 0 ? b with { Shown = b.Shown * k } : b.Shown <= 0 ? a with { Shown = a.Shown * (1 - k) }
        : new(Vec3.Lerp(a.Paw, b.Paw, k), Vec3.Lerp(a.Elbow, b.Elbow, k), Vec3.Lerp(a.Back, b.Back, k), a.Shown + (b.Shown - a.Shown) * k);

    /// <summary>What is shown, going smoothly from one thing to the next.</summary>
    public struct Shown
    {
        private Arms _from, _now;
        private int _what;
        private float _k;

        /// <summary>what: which tool or emote this is; another number starts the change.</summary>
        public Arms Step(int what, in Arms to, float dt)
        {
            if (what != _what) (_what, _from, _k) = (what, _now, 0);
            _k = Math.Min(1, _k + dt / 0.18f);
            float k = Ease(_k, 0, 1);
            return _now = _k >= 1 ? to : new(Mix(_from.L, to.L, k), Mix(_from.R, to.R, k), to.Level);
        }
    }
}

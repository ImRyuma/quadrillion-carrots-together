namespace Qcmp;

/// <summary>What an avatar's walk cycle is made from: the synced state, smoothed (RemoteAvatar.Update).</summary>
internal struct AvatarMotion
{
    public float Time, Phase, Speed, Crouch, Air, Land, Use, UseTime, Pitch; // Land: 1 = the deepest of the knees after a jump
    public byte Tool;
    public bool Holding;
    /// <summary>The plain figure of primitives rather than one of the animals: longer legs, no tail.</summary>
    public bool Figure;
}

/// <summary>
/// How an avatar holds itself: turns of its joints, in degrees, computed from the player's movement and the emote.
/// No game calls here: harness/avatarcheck compiles this file to check it and to draw it in Blender.
/// </summary>
internal struct AvatarPose
{
    public Vec3 At;       // the body, from where the player stands
    public Vec3 Body, LegL, LegR, ArmL, ArmR, Head, View, Grip, Tail, EarL, EarR;
    public float FootL, FootR; // how high each foot is meant to be above the ground
    public float Stand;        // 1 = the feet are held there, whatever the body does; 0 = the legs just go with it
    public float RiseL, RiseR; // how much shorter each leg is for that, by bending the knee (AvatarLeg): KeepClear works it out
    public float Skirt;   // its length, 1 = as made
    public readonly float SkirtWidth => 1 + 0.75f * (1 - Skirt); // squatting spreads it

    public const float CrouchDrop = 0.26f, FigureCrouchDrop = 0.38f;

    private static float Sin(float turns) => MathF.Sin(turns * (MathF.PI * 2f));

    // ---------------------------------------------------------------- moving about

    /// <summary>How fast Phase goes, in radians a second: a short leg's steps, so that the feet hardly slide.</summary>
    public static float Pace(float speed) => speed < 3.5f ? 2.7f * speed : 9.45f + 1.2f * (speed - 3.5f);

    public static AvatarPose Moving(in AvatarMotion m)
    {
        var p = new AvatarPose { Skirt = 1f - 0.3f * m.Crouch - 0.08f * m.Land, Stand = 1 - m.Air };
        float pitch = Math.Clamp(m.Pitch, -70f, 70f);

        // The stride: sin is the left leg going back, cos the weight, on the left foot while above 0.
        float walk = Ease(m.Speed, 0, 2f) * (1 - m.Air), run = Ease(m.Speed, 4f, 6.5f) * walk, still = 1 - Math.Max(Ease(m.Speed, 0, 1f), m.Air);
        var (sin, cos) = MathF.SinCos(m.Phase);
        float stride = sin * Mix(34f, 44f, run) * walk * (1 - 0.4f * m.Crouch);
        float step = Mix(0.05f, 0.10f, run) * walk * (1 - 0.4f * m.Crouch), leap = 0.05f * run * sin * sin; // running, both feet leave the ground
        float right = MathF.Max(0, cos), left = MathF.Max(0, -cos);
        (p.FootL, p.FootR) = (step * left * left + 2 * leap, step * right * right + 2 * leap);

        // Standing still: breathing and the weight going slowly from one foot to the other. The feet stay where they are.
        float breath = MathF.Sin(m.Time * 1.9f), shift = MathF.Sin(m.Time * 0.55f) * still;
        float cycle = MathF.Sin(m.UseTime * 9f) * m.Use, bow = m.Use * (m.Tool == 0 ? 20f : 6f);

        p.Body.X = 0.5f * breath * still + 4f * walk + 8f * run + 10f * m.Crouch + bow + 4f * m.Air + 5f * m.Land + 3f * cycle;
        p.Body.Y = 6f * sin * walk;
        p.Body.Z = 1.5f * shift + 3f * cos * (walk - 0.6f * run);
        float drop = (m.Figure ? FigureCrouchDrop : CrouchDrop) * m.Crouch + 0.07f * m.Land;
        p.At.Y = 0.005f * (breath - 1) + (0.022f * cos * cos - 0.012f) * (walk - run) + leap - drop;
        // It leans from the hips, not from the ground.
        float hip = m.Figure ? 0.86f : Hip.Y;
        var at = Turn(Unity.Euler(p.Body.X, p.Body.Y, p.Body.Z), new Vec3(0, hip, 0));
        p.At = new Vec3(p.At.X - at.X, p.At.Y + hip - at.Y, p.At.Z - at.Z - (m.Figure ? 0 : 0.05f * m.Crouch));

        // The legs undo that, so that the feet stay flat and straight.
        float bend = m.Figure ? -55f * m.Crouch : 0, apart = m.Figure ? 0 : 38f * m.Crouch; // a squat: knees and toes outwards
        p.LegL = new Vec3(stride + bend - 24f * m.Air - p.Body.X, -p.Body.Y - apart, -p.Body.Z);
        p.LegR = new Vec3(-stride + bend + 20f * m.Air - p.Body.X, -p.Body.Y + apart, -p.Body.Z);
        p.Tail.X = MathF.Sin(m.Time * 2.1f) * 4f - 14f * (walk - run) + 13f * m.Air; // up when it sprints, out of the way of the legs
        p.Tail.Y = MathF.Sin(m.Time * 1.7f) * 12f - 10f * sin * walk;

        // The head stays level, looks where the player does (positive pitch: down), and about a little when nothing else happens.
        float idle = still * (1 - m.Use) * (1 - m.Crouch) * (m.Holding ? 0 : 1);
        p.Head.X = Math.Clamp(pitch * 0.6f - p.Body.X * 0.7f + 6f * m.Land, -HeadBack, 70f);
        p.Head.Y = -p.Body.Y + 7f * MathF.Sin(m.Time * 0.37f) * MathF.Sin(m.Time * 0.23f) * idle;
        p.Head.Z = -0.7f * p.Body.Z;
        p.View.X = pitch - p.Body.X - p.Head.X;

        // The arms hang, and swing against the legs.
        float swing = stride * 0.7f, wide = 1.5f + 0.8f * breath * still + 5f * run + 26f * m.Air + 8f * m.Land ;
        float lift = -3f - 5f * m.Crouch - 22f * m.Air - 10f * m.Land;
        p.ArmL = new Vec3(lift - swing, 0, -wide);
        p.ArmR = new Vec3(lift + swing, 0, wide);
        if (m.Crouch > 0 && !m.Figure) // paws hang in front, between the knees
        {
            var (armL, armR) = (p.ArmL, p.ArmR);
            p.Reach(true, new Vec3(-0.12f, 0.47f, 0.30f));
            p.Reach(false, new Vec3(0.12f, 0.47f, 0.30f));
            float on = m.Crouch * (1 - 0.25f * walk) * (1 - m.Air);
            (p.ArmL, p.ArmR) = (Vec3.Lerp(armL, p.ArmL, on), Vec3.Lerp(armR, p.ArmR, on));
        }
        if (m.Holding) p.ArmR = new Vec3(-66f + pitch * 0.5f - p.Body.X * 0.5f + 0.12f * swing + 20f * cycle, 0, m.Figure ? -10f : 4f);
        if (m.Use > 0.01f)
        {
            var (armL, armR) = (p.ArmL, p.ArmR);
            if (m.Holding) p.ArmL = new Vec3(-50f + 8f * cycle, 0, -4f); // for balance
            else // both paws grab low in front and tug back
            {
                p.Reach(true, new Vec3(-0.085f, 0.60f + 0.07f * cycle, 0.40f));
                p.Reach(false, new Vec3(0.085f, 0.60f + 0.07f * cycle, 0.40f));
            }
            (p.ArmL, p.ArmR) = (Vec3.Lerp(armL, p.ArmL, m.Use), Vec3.Lerp(armR, p.ArmR, m.Use));
        }
        // The grip undoes the arm's turns so the tool keeps facing the view direction, plus a swing while in use.
        p.Grip = new Vec3(-p.ArmR.X - p.Body.X + pitch * 0.6f + cycle * 15f, 0, -p.ArmR.Z);
        return p;
    }

    // ---------------------------------------------------------------- emotes

    public const byte Wave = 1, Dance = 2, Clap = 3, Laugh = 4, Sit = 5, Sad = 6, ThumbsUp = 7, HighFive = 8, Pat = 9, Hug = 10, Give = 11, Patted = 12;

    public static bool Known(byte emote) => emote <= Patted || ModEmotes.Play(emote) != null;

    public static bool Loops(byte emote) => emote is Dance or Sit or Sad || ModEmotes.Play(emote) is { Emote.Loop: true };

    /// <summary>How long an emote that plays once lasts, in seconds.</summary>
    public static float Seconds(byte emote) => emote switch
    {
        Wave => 2f, Clap => 1.9f, Laugh => 2.2f, ThumbsUp => 1.8f, HighFive => 1.3f, Give => 1.8f, _ => ModEmotes.Play(emote)?.Emote.Seconds ?? 2.4f,
    };

    /// <summary>Which eyes to show: 0 open, 1 shut with joy, 2 shut with sorrow.</summary>
    public static int Eyes(byte emote) => emote switch { 0 or Wave or Sit or Give or Pat => 0, Sad => 2, _ => ModEmotes.Play(emote)?.Moves.Eyes ?? 1 };

    /// <summary>0 before a, 1 after b, smooth between.</summary>
    private static float Ease(float t, float a, float b)
    {
        t = Math.Clamp((t - a) / (b - a), 0f, 1f);
        return t * t * (3 - 2 * t);
    }

    private static float Mix(float a, float b, float k) => a + (b - a) * k;

    /// <summary>The same pose in the middle of an emote, t seconds in. crown: AvatarData.Look.Crown.</summary>
    /// <remarks>High five, pat and hug are made for two avatars 1.2 m apart, facing each other.</remarks>
    public AvatarPose With(byte emote, float t, float crown, bool figure)
    {
        var p = this;
        float side;
        switch (emote)
        {
            case Wave:
                p.Body.Z -= 3f;
                p.Head.Y += 15f; // out of the arm's way
                p.Head.Z += 7f;
                p.Tail.Y += Sin(t * 1.5f) * 14f;
                p.EarL.Z = p.EarR.Z = Sin(t * 2.2f) * 5f;
                p.Reach(false, new Vec3(0.44f + 0.10f * Sin(t * 2.2f), 1.14f, 0.10f));
                break;

            case Dance: // two beats a second: step from side to side, one paw up, then the other
                side = Sin(t);
                p.At = new Vec3(0.07f * side, 0.045f * MathF.Abs(side), 0);
                p.Body = new Vec3(2f, 16f * side, -7f * side);
                (p.FootL, p.FootR) = (0.11f * MathF.Max(0, side), 0.11f * MathF.Max(0, -side));
                p.LegL = new Vec3(-26f * MathF.Max(0, side), -16f * side, -9f * side); // the foot it stands on stays where it is
                p.LegR = new Vec3(-26f * MathF.Max(0, -side), -16f * side, -9f * side);
                p.Head = new Vec3(4f * Sin(t * 2f), -6f * side, 6f * side);
                p.Tail = new Vec3(8f, -28f * side, 0);
                p.EarL.X = p.EarR.X = 9f * Sin(t * 2f - 0.15f);
                p.Reach(false, Vec3.Lerp(new Vec3(0.34f, 0.70f, 0.33f), new Vec3(0.42f, 1.17f, 0.12f), 0.5f + 0.5f * side));
                p.Reach(true, Vec3.Lerp(new Vec3(-0.34f, 0.70f, 0.33f), new Vec3(-0.42f, 1.17f, 0.12f), 0.5f - 0.5f * side));
                break;

            case Clap:
                float open = 0.5f + 0.5f * MathF.Cos(t * 3.2f * MathF.PI * 2f);
                p.At.Y += 0.012f * open;
                p.Head.X += 3f - 5f * open;
                p.Tail.Y += Sin(t * 1.6f) * 14f;
                p.Reach(false, new Vec3(0.060f + 0.15f * open, 0.86f, 0.40f));
                p.Reach(true, new Vec3(-0.060f - 0.15f * open, 0.86f, 0.40f));
                break;

            case Laugh:
                float shake = Sin(t * 5f);
                p.At.Y += 0.012f * MathF.Abs(shake);
                p.Body.X += -6f + 2.5f * shake;
                p.Head.X += -10f + 3f * shake;
                p.Tail.Y += Sin(t * 2.5f) * 12f;
                p.EarL.X = p.EarR.X = -8f + 4f * shake;
                p.Reach(false, new Vec3(0.13f, 0.63f, 0.36f));
                p.Reach(true, new Vec3(-0.13f, 0.60f, 0.36f));
                break;

            case Sit:
                p.At = new Vec3(0, -0.315f, 0);
                p.Stand = 0;
                p.Skirt = 0.80f;
                p.Body = new Vec3(-3f + 0.8f * Sin(t * 0.3f), 0, 0);
                p.LegL = new Vec3(-84f, -11f, 0);
                p.LegR = new Vec3(-84f, 11f, 0);
                p.Head = new Vec3(p.Head.X + 2f * Sin(t * 0.3f), 0, 5f * Sin(t * 0.17f));
                p.Tail = new Vec3(6f, 16f * Sin(t * 0.35f), 0);
                p.EarL.Z = p.EarR.Z = 3f * Sin(t * 0.35f);
                p.Reach(false, new Vec3(0.22f, 0.53f, 0.28f));
                p.Reach(true, new Vec3(-0.22f, 0.53f, 0.28f));
                break;

            case Sad:
                float sob = MathF.Max(0, Sin(t * 0.45f)) * Sin(t * 2.6f);
                p.At = new Vec3(0, -0.02f + 0.010f * sob, 0);
                p.Body = new Vec3(7f + 1.5f * sob, 0, 0);
                p.Head = new Vec3(22f + 2.5f * sob, 5f * Sin(t * 0.25f), 0);
                p.Tail = new Vec3(-32f, 4f * Sin(t * 0.25f), 0);
                p.EarL = new Vec3(-14f, 0, 48f + 3f * sob);
                p.EarR = new Vec3(-14f, 0, -48f - 3f * sob);
                p.Reach(false, new Vec3(0.085f, 0.56f, 0.36f));
                p.Reach(true, new Vec3(-0.085f, 0.56f, 0.36f));
                break;

            case ThumbsUp:
                float push = Ease(t, 0.15f, 0.35f) + 0.4f * Ease(t, 0.3f, 0.4f) * (1 - Ease(t, 0.4f, 0.55f));
                p.Body.Y -= 8f * push;
                p.Head = new Vec3(p.Head.X + 5f * Ease(t, 0.4f, 0.55f) * (1 - Ease(t, 0.6f, 0.8f)), 12f, 5f);
                p.Tail.Y += Sin(t * 1.5f) * 14f;
                p.Reach(false, new Vec3(0.17f, Mix(0.70f, 0.90f, push), 0.42f));
                break;

            case HighFive: // the paws meet at 0.45 s
                float swing = Ease(t, 0.25f, 0.45f), back = Ease(t, 0.8f, 1.15f);
                float near = swing * (1 - back);
                p.At = new Vec3(p.At.X, p.At.Y + 0.05f * near, 0.085f * near);
                p.Body.Y += Mix(16f, -28f, swing) * (1 - back);
                float aside = Ease(t, 0, 0.25f) * (1 - back); // before the arm comes past
                p.Head.X -= 5f * near;
                p.Head.Y += 24f * aside;
                p.Head.Z += 12f * aside;
                p.Tail.Y += Sin(t * 2f) * 14f;
                var hand = Vec3.Lerp(new Vec3(0.42f, 1.12f, -0.05f), new Vec3(0, 1.13f, 0.487f), swing);
                hand = Vec3.Lerp(hand, new Vec3(0.34f, 0.85f, 0.42f), back); // down and out, not past the chin
                float round = 0.13f * MathF.Sin(MathF.PI * swing); // around the cheek
                p.ReachFrom(false, new Vec3(hand.X + round, hand.Y, hand.Z + round));
                break;

            case Pat: // on tiptoe, the right paw strokes the other's bowed head
                float up = Ease(t, 0.05f, 0.40f) * (1 - Ease(t, 2.05f, 2.35f));
                p.At = new Vec3(-0.08f * up, p.At.Y + 0.12f * up, 0.205f * up * Ease(t, 0.10f, 0.55f));
                p.Body = new Vec3(p.Body.X + 2f * up, -36f * up, 0);
                p.Head = new Vec3(0, 34f * up, 15f * up);
                p.Tail.Y += Sin(t * 1.4f) * 12f;
                p.ReachFrom(false, new Vec3(0.13f + 0.05f * Sin(t * 1.7f), 1.46f - 0.165f * Ease(t, 0.35f, 0.65f), 0.62f)); // from above, once the other has bowed
                break;

            case Patted: // bows into it; the taller the hat, the deeper, so the paw always finds the top
                float bow = Ease(t, 0f, 0.35f) * (1 - Ease(t, 2.05f, 2.35f));
                float sink = (0.195f + 0.85f * (crown - 0.54f)) * bow;
                p.At = new Vec3(p.At.X, p.At.Y - sink, 0);
                p.Skirt = MathF.Min(p.Skirt, 1 - 0.2f * bow);
                p.Body = new Vec3(10f * bow, 0, 0);
                p.Head = new Vec3(13f * bow, 0, 5f * Sin(t * 1.7f - 0.1f) * bow);
                p.LegL.X = p.LegR.X = -10f * bow;
                p.Tail = new Vec3(14f, 26f * Sin(t * 2.6f), 0);
                p.EarL = new Vec3(-12f * bow, 0, 24f * bow);
                p.EarR = new Vec3(-12f * bow, 0, -24f * bow);
                p.Reach(false, new Vec3(0.44f, 0.50f, 0.17f)); // beside the legs, which go up into the clothes
                p.Reach(true, new Vec3(-0.44f, 0.50f, 0.17f));
                break;

            case Hug: // a step to the left and in: chests a hand apart, heads side by side, the right arm over, the left arm under
                float close = Ease(t, 0.05f, 0.50f) * (1 - Ease(t, 1.95f, 2.35f));
                float squeeze = Ease(t, 0.55f, 0.8f) * (1 - Ease(t, 1.6f, 1.9f));
                p.At = new Vec3(-0.135f * close, p.At.Y, 0.290f * close);
                p.Body = new Vec3(-4f * close, 0, 2.5f * Sin(t * 0.8f) * squeeze);
                p.Head = new Vec3(4f * close, -30f * close, 8f * close);
                p.Tail.Y += Sin(t * 1.8f) * 18f;
                p.EarL.X = p.EarR.X = -10f * close;
                p.Reach(false, new Vec3(Mix(0.48f, 0.41f, squeeze), 0.98f, 0.40f));
                p.Reach(true, new Vec3(Mix(-0.36f, -0.17f, squeeze), 0.61f, 0.40f));
                break;

            case Give:
                float offer = Ease(t, 0.05f, 0.40f) * (1 - Ease(t, 1.35f, 1.75f));
                p.At.Z += 0.06f * offer;
                p.Body.X += 9f * offer;
                p.Head = new Vec3(-5f * offer, 0, -5f * offer);
                p.Tail.Y += Sin(t * 1.5f) * 12f;
                p.Reach(false, new Vec3(0.085f, Mix(0.62f, 0.80f, offer), 0.40f));
                p.Reach(true, new Vec3(-0.085f, Mix(0.62f, 0.80f, offer), 0.40f));
                break;

            default:
                if (ModEmotes.Play(emote) is var (mod, moves)) p.Put(moves, mod.Repeat > 1 ? MathF.Min(t, mod.Seconds - 0.001f) % mod.Length : mod.Loop ? t % mod.Length : t, mod.Loop || mod.Repeat > 1 ? mod.Length : 0);
                break;
        }
        if (figure)
        {
            // Its long legs don't fit these: it gestures standing.
            (p.At, p.LegL, p.LegR) = (At, LegL, LegR);
        }
        return p;
    }

    /// <summary>A mod's emote: the parts it has keys for go where they say, the others stay as they are. The body leans
    /// from the hips; the legs undo that, so that the feet stay, or go with it (feet: free).</summary>
    private void Put(ModEmote.Moves m, float t, float loop)
    {
        var (was, wasL, wasR) = (Body, LegL, LegR);
        void Part(ModEmote.Part part, ref Vec3 joint) { if (m.Get(part, t, loop) is var (x, y, z)) joint = new Vec3(x, y, z); }
        Part(ModEmote.Part.Move, ref At);
        Part(ModEmote.Part.Body, ref Body);
        Part(ModEmote.Part.Head, ref Head);
        Part(ModEmote.Part.Tail, ref Tail);
        Part(ModEmote.Part.LeftLeg, ref LegL);
        Part(ModEmote.Part.RightLeg, ref LegR);
        Part(ModEmote.Part.LeftArm, ref ArmL);
        Part(ModEmote.Part.RightArm, ref ArmR);
        Part(ModEmote.Part.LeftEar, ref EarL);
        Part(ModEmote.Part.RightEar, ref EarR);
        if (m.Get(ModEmote.Part.LeftFoot, t, loop) is var (left, _, _)) FootL = left;
        if (m.Get(ModEmote.Part.RightFoot, t, loop) is var (right, _, _)) FootR = right;
        if (m.Get(ModEmote.Part.LeftPaw, t, loop) is var (lx, ly, lz)) Reach(true, new Vec3(lx, ly, lz));
        if (m.Get(ModEmote.Part.RightPaw, t, loop) is var (rx, ry, rz)) Reach(false, new Vec3(rx, ry, rz));
        if (m.Tracks[(int)ModEmote.Part.Body] != null)
        {
            var body = Body;
            var hip = Turn(Unity.Euler(Body.X, Body.Y, Body.Z), new Vec3(0, Hip.Y, 0));
            At = m.Tracks[(int)ModEmote.Part.Move] == null ? new Vec3(0, 0, 0) : At;
            At = new Vec3(At.X - hip.X, At.Y + Hip.Y - hip.Y, At.Z - hip.Z);
            Vec3 Leg(ModEmote.Part part, Vec3 leg, Vec3 before)
            {
                if (m.Tracks[(int)part] == null) leg = new Vec3(before.X + was.X, before.Y + was.Y, before.Z + was.Z); // as they hang
                return m.FeetFree ? leg : new Vec3(leg.X - body.X, leg.Y - body.Y, leg.Z - body.Z);
            }
            LegL = Leg(ModEmote.Part.LeftLeg, LegL, wasL);
            LegR = Leg(ModEmote.Part.RightLeg, LegR, wasR);
        }
        if (m.FeetFree) Stand = 0;
        Skirt = MathF.Min(Skirt, m.Skirt);
    }

    public static AvatarPose Blend(in AvatarPose a, in AvatarPose b, float k) => new()
    {
        At = Vec3.Lerp(a.At, b.At, k), Body = Vec3.Lerp(a.Body, b.Body, k), LegL = Vec3.Lerp(a.LegL, b.LegL, k), LegR = Vec3.Lerp(a.LegR, b.LegR, k),
        ArmL = Vec3.Lerp(a.ArmL, b.ArmL, k), ArmR = Vec3.Lerp(a.ArmR, b.ArmR, k), Head = Vec3.Lerp(a.Head, b.Head, k), View = Vec3.Lerp(a.View, b.View, k),
        Grip = Vec3.Lerp(a.Grip, b.Grip, k), Tail = Vec3.Lerp(a.Tail, b.Tail, k), EarL = Vec3.Lerp(a.EarL, b.EarL, k), EarR = Vec3.Lerp(a.EarR, b.EarR, k),
        FootL = Mix(a.FootL, b.FootL, k), FootR = Mix(a.FootR, b.FootR, k), Stand = Mix(a.Stand, b.Stand, k), Skirt = Mix(a.Skirt, b.Skirt, k),
    };

    // ---------------------------------------------------------------- arms

    // The right side, from build_avatars.py: hip, shoulder, and the paw from there with the arm hanging. The left mirrors it.
    public static readonly Vec3 Hip = new(0.115f, 0.44f, 0), Shoulder = new(0.185f, 0.835f, 0), Paw = new(0.14f, -0.395f, 0.03f);

    /// <summary>Points a stiff arm so its paw goes towards a point, given in the body's space.</summary>
    private void Reach(bool left, Vec3 to)
    {
        float x = (left ? -to.X : to.X) - Shoulder.X, y = to.Y - Shoulder.Y, z = to.Z - Shoulder.Z;
        float scale = MathF.Sqrt((Paw.X * Paw.X + Paw.Y * Paw.Y + Paw.Z * Paw.Z) / (x * x + y * y + z * z));
        (x, y, z) = (x * scale, y * scale, z * scale);
        // Euler turns around z first (out to the side), then around x (forwards and up), which keeps x.
        float across = MathF.Sqrt(Paw.X * Paw.X + Paw.Y * Paw.Y);
        float a = MathF.Asin(Math.Clamp(x / across, -1f, 1f));
        float outwards = a - MathF.Atan2(Paw.X, -Paw.Y);
        float forwards = MathF.Atan2(z, y) - MathF.Atan2(Paw.Z, -across * MathF.Cos(a));
        if (forwards > MathF.PI / 2) forwards -= 2 * MathF.PI; // always raise the arm past the front
        const float deg = 180f / MathF.PI;
        if (left) ArmL = new Vec3(forwards * deg, 0, -outwards * deg);
        else ArmR = new Vec3(forwards * deg, 0, outwards * deg);
    }

    /// <summary>Reach for a point given from where the player stands, however the body leans and turns (set those first).</summary>
    private void ReachFrom(bool left, Vec3 to)
    {
        var q = Unity.Euler(Body.X, Body.Y, Body.Z);
        Reach(left, Turn(new Quat(-q.X, -q.Y, -q.Z, q.W), new Vec3(to.X - At.X, to.Y - At.Y, to.Z - At.Z)));
    }

    // How far the head goes back, degrees: any further, and long hair sinks into a hood.
    private const float HeadBack = 7f;

    // Along the arm (1 = the middle of the paw): how thick it is there, and how much further in the fingers are.
    internal static readonly (float At, float Radius, float Inwards)[] Limb = [(0.5f, 0.095f, 0), (0.68f, 0.080f, 0), (0.85f, 0.062f, 0), (1f, 0.072f, 0.012f), (1.14f, 0.045f, 0.030f)];

    /// <summary>
    /// The last step of every pose: stands it on its feet, then moves the arms out of the body, the head and the legs, as
    /// they are now, by the shortest way. The poses above needn't know what the animal wears. `turned`: how far they are moved, kept from one frame to the
    /// next, because the shortest way may change sides from one moment to another; dt since the last one, in seconds.
    /// </summary>
    public void KeepClear(AvatarShape shape, ref (Vec3 L, Vec3 R) turned, float dt)
    {
        (RiseL, RiseR) = (Plant(shape, true), Plant(shape, false));
        float nod = Head.X;
        Head.X = Math.Clamp(Head.X, -HeadBack, shape.HeadDown);
        View.X += nod - Head.X; // what is in hand still goes where the player looks
        Tail.X = Math.Clamp(Tail.X, -shape.TailDown, shape.TailUp);
        Tail.Y = Math.Clamp(Tail.Y, -shape.TailAside, shape.TailAside);
        Tail.Z = Math.Clamp(Tail.Z, -shape.TailRoll, shape.TailRoll);
        var (wasL, was) = (ArmL, ArmR);
        Span<(float Depth, Vec3 Away)> hits = stackalloc (float, Vec3)[4];
        for (int side = 0; side < 2; side++)
        {
            bool left = side == 0;
            float s = left ? -1 : 1;
            for (int round = 0; round < 12; round++)
            {
                var arm = left ? ArmL : ArmR;
                var q = Unity.Euler(arm.X, arm.Y, arm.Z);
                float most = 0.002f;
                Vec3 push = default;
                // Hanging, the arms may touch the clothes as much as they were made to; less and less the higher they are.
                var points = Turn(q, new Vec3(Paw.X * s, Paw.Y, Paw.Z));
                float high = MathF.Acos(Math.Clamp((points.X * Paw.X * s + points.Y * Paw.Y + points.Z * Paw.Z) / (Paw.X * Paw.X + Paw.Y * Paw.Y + Paw.Z * Paw.Z), -1f, 1f)) * (180f / MathF.PI);
                float touch = 1 - Ease(high, 12f, 40f);
                for (int k = 0; k < Limb.Length; k++)
                {
                    var (at, radius, inwards) = Limb[k];
                    var (body, head, leg) = shape.Touch[k];
                    var p = Turn(q, new Vec3((Paw.X * at - inwards) * s, Paw.Y * at, Paw.Z * at));
                    p = new Vec3(p.X + Shoulder.X * s, p.Y + Shoulder.Y, p.Z + Shoulder.Z);
                    (hits[0], hits[1], hits[2], hits[3]) = (InBody(shape, p, radius - body * touch), InHead(shape, p, radius - head * touch), InLeg(shape, p, radius - leg * touch, true), InLeg(shape, p, radius - leg * touch, false));
                    foreach (var (depth, away) in hits)
                        if (depth / at > most) (most, push) = (depth / at, away);
                }
                if (most <= 0.002f) break;
                var paw = Turn(q, new Vec3(Paw.X * s, Paw.Y, Paw.Z));
                Reach(left, new Vec3(paw.X + Shoulder.X * s + push.X * most, paw.Y + Shoulder.Y + push.Y * most, paw.Z + Shoulder.Z + push.Z * most));
            }
        }
        float follow = 1 - MathF.Exp(-13f * dt);
        static float Back(float a) => a > 180 ? a - 360 : a < -180 ? a + 360 : a;
        turned.L = Vec3.Lerp(turned.L, new Vec3(Back(ArmL.X - wasL.X), 0, ArmL.Z - wasL.Z), follow);
        turned.R = Vec3.Lerp(turned.R, new Vec3(Back(ArmR.X - was.X), 0, ArmR.Z - was.Z), follow);
        ArmL = new Vec3(wasL.X + turned.L.X, 0, wasL.Z + turned.L.Z);
        ArmR = new Vec3(was.X + turned.R.X, 0, was.Z + turned.R.Z);
        // A tool keeps facing the way it did.
        Grip = new Vec3(Grip.X + was.X - ArmR.X, Grip.Y, Grip.Z + was.Z - ArmR.Z);
    }

    /// <summary>How far a leg has to slide for the lowest edge of its sole to be as high as it is meant to.</summary>
    private readonly float Plant(AvatarShape shape, bool left)
    {
        var body = Unity.Euler(Body.X, Body.Y, Body.Z);
        var turn = left ? LegL : LegR;
        var leg = Unity.Euler(turn.X, turn.Y, turn.Z);
        float low = float.MaxValue;
        foreach (float x in (ReadOnlySpan<float>)[-shape.SoleSide, shape.SoleSide])
            foreach (float z in (ReadOnlySpan<float>)[-shape.SoleBack, shape.SoleFront])
            {
                var p = Turn(leg, new Vec3(x, -Hip.Y, z));
                low = MathF.Min(low, Turn(body, new Vec3(p.X + (left ? -Hip.X : Hip.X), p.Y + Hip.Y, p.Z)).Y);
            }
        return Stand * Math.Clamp(((left ? FootL : FootR) - low - At.Y) / Turn(body, new Vec3(0, 1, 0)).Y, -0.13f, 0.4f);
    }

    /// <summary>How deep a ball at p is in an upright oval, and the way out.</summary>
    internal readonly (float Depth, Vec3 Away) InBody(AvatarShape shape, Vec3 p, float radius)
    {
        // The skirt shortens towards the waist, which is where the slices are then to be looked for.
        float y = p.Y < 0.62f && Skirt < 1 ? 0.62f - (0.62f - p.Y) / Skirt : p.Y;
        float k = (y - AvatarShape.Lowest) / AvatarShape.Slice - 0.5f;
        if (k < 0 || k >= AvatarShape.Slices - 1) return default;
        int i = (int)k;
        float Between(float[] of) => Mix(of[i], of[i + 1], k - i);
        float a = Between(shape.Side), b = Between(p.Z > 0 ? shape.Front : shape.Back);
        if (a < 0.05f || b < 0.05f) return default;
        return Oval(p.X, 0, p.Z, a + radius, 1, b + radius);
    }

    /// <summary>The skull is an oval; hair and hats are points on them.</summary>
    internal readonly (float Depth, Vec3 Away) InHead(AvatarShape shape, Vec3 p, float radius)
    {
        var q = Unity.Euler(Head.X, Head.Y, Head.Z);
        var back = new Quat(-q.X, -q.Y, -q.Z, q.W);
        var v = Turn(back, new Vec3(p.X, p.Y - 0.93f, p.Z));
        var (depth, away) = Oval(v.X, v.Y - 0.26f, v.Z - 0.01f, 0.345f + radius, 0.265f + radius, 0.315f + radius);
        if (v.DistanceTo(default) < shape.HeadSize + radius)
        {
            float near = radius;
            // Every frame, for every avatar: only the points at this height, which are few next to an arm that hangs.
            for (int i = shape.HeadFrom(v.Y - radius); i < shape.Head.Length && shape.Head[i].Y <= v.Y + radius; i++) near = MathF.Min(near, v.DistanceTo(shape.Head[i]));
            // Always away from the middle of the head: the shortest way out of a lock would change sides.
            if (radius - near > depth)
            {
                float far = v.DistanceTo(new Vec3(0, 0.26f, 0));
                (depth, away) = (radius - near, new Vec3(v.X / far, (v.Y - 0.26f) / far, v.Z / far));
            }
        }
        return (depth, Turn(q, away));
    }

    internal readonly (float Depth, Vec3 Away) InLeg(AvatarShape shape, Vec3 p, float radius, bool left)
    {
        var leg = left ? LegL : LegR;
        var q = Unity.Euler(leg.X, leg.Y, leg.Z);
        var v = Turn(new Quat(-q.X, -q.Y, -q.Z, q.W), new Vec3(p.X - (left ? -Hip.X : Hip.X), p.Y - Hip.Y - (left ? RiseL : RiseR), p.Z));
        if (v.Y is > 0 or < -0.44f) return default;
        var (depth, away) = Oval(v.X, 0, v.Z, shape.Leg + radius, 1, shape.Leg + radius);
        return (depth, Turn(q, away));
    }

    /// <summary>How deep a point is in an ellipsoid around 0 with these radii, about, and the way out.</summary>
    private static (float, Vec3) Oval(float x, float y, float z, float a, float b, float c)
    {
        float k = MathF.Sqrt(x * x / (a * a) + y * y / (b * b) + z * z / (c * c));
        if (k is >= 1 or < 0.05f) return default;
        var (u, v, w) = (x / (a * a), y / (b * b), z / (c * c));
        float n = MathF.Sqrt(u * u + v * v + w * w);
        return ((1 - k) * k / n, new Vec3(u / n, v / n, w / n));
    }

    /// <summary>The vector turned by a rotation.</summary>
    public static Vec3 Turn(Quat q, Vec3 v)
    {
        float tx = 2 * (q.Y * v.Z - q.Z * v.Y), ty = 2 * (q.Z * v.X - q.X * v.Z), tz = 2 * (q.X * v.Y - q.Y * v.X);
        return new(v.X + q.W * tx + q.Y * tz - q.Z * ty, v.Y + q.W * ty + q.Z * tx - q.X * tz, v.Z + q.W * tz + q.X * ty - q.Y * tx);
    }

    /// <summary>Where a paw is, from where the player stands.</summary>
    public readonly Vec3 PawAt(bool left)
    {
        float s = left ? -1 : 1;
        var arm = left ? ArmL : ArmR;
        var p = Turn(Unity.Euler(arm.X, arm.Y, arm.Z), new Vec3(Paw.X * s, Paw.Y, Paw.Z));
        p = Turn(Unity.Euler(Body.X, Body.Y, Body.Z), new Vec3(p.X + Shoulder.X * s, p.Y + Shoulder.Y, p.Z + Shoulder.Z));
        return new Vec3(p.X + At.X, p.Y + At.Y, p.Z + At.Z);
    }
}

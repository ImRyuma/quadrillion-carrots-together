namespace Qcmp;

/// <summary>
/// The knee. A leg is one mesh from hip to sole, so a bent one is another mesh: the thigh turns forwards, the shin as far
/// back, and the foot stays level under the hip, which makes the leg shorter. There are a few dozen of these per mesh, made
/// when first needed and shared by all avatars (AvatarModel.Bend). No game calls here: harness/avatarcheck compiles this file.
/// </summary>
internal static class AvatarLeg
{
    public const int Steps = 48;                      // the last one: the deepest squat
    private const float Degrees = 2f;                 // of the thigh, a step
    private const float Knee = -0.155f, Ankle = -0.31f; // heights in the leg, from the hip
    private const float KneeSoft = 0.06f, Soft = 0.04f; // the bends are spread that far above and below
    private const float Loose = 0.015f;               // so much shorter, and it still looks straight: the leg just slides

    internal static readonly float[] Shorter = [.. Enumerable.Range(0, Steps).Select(s => At(Ankle - Soft, s).Y - (Ankle - Soft))];

    /// <summary>Which mesh to show for a leg that has to be this much shorter, and how far to slide it for the rest.</summary>
    public static (int Step, float Slide) For(float shorter)
    {
        int step = 0;
        while (step < Steps - 1 && Shorter[step + 1] <= shorter - Loose) step++;
        return (step, shorter - Shorter[step]);
    }

    /// <summary>How far the leg is turned forwards at a height.</summary>
    private static float Turn(float y, int step)
    {
        static float Ease(float t) => (t = Math.Clamp(t, 0f, 1f)) * t * (3 - 2 * t);
        float thigh = step * Degrees * (MathF.PI / 180f);
        return thigh * (1 - 2 * Ease((Knee + KneeSoft - y) / (2 * KneeSoft)) + Ease((Ankle + Soft - y) / (2 * Soft)));
    }

    /// <summary>Where the middle of the leg is at a height, once bent.</summary>
    private static (float Y, float Z) At(float y, int step)
    {
        const float d = 0.005f;
        float down = 0, ahead = 0;
        if (y >= 0) return (y * MathF.Cos(Turn(y, step)), -y * MathF.Sin(Turn(y, step)));
        for (float at = 0; at > y; at -= d)
        {
            float part = Math.Min(d, at - y);
            var (sin, cos) = MathF.SinCos(Turn(at - part / 2, step));
            (down, ahead) = (down - part * cos, ahead + part * sin);
        }
        return (down, ahead);
    }

    /// <summary>The mesh's corners and normals with the leg bent.</summary>
    public static (float[] Vertices, float[] Normals) Bend(AvatarData.Mesh mesh, int step)
    {
        var (v, n) = ((float[])mesh.Vertices.Clone(), (float[])mesh.Normals.Clone());
        for (int i = 0; i < v.Length; i += 3)
        {
            // The toes are as high as the ankle, but go with the sole.
            float height = v[i + 1] - 1.5f * MathF.Max(0, v[i + 2] - 0.10f) * (v[i + 1] < Ankle + 0.09f ? 1 : 0);
            var (y, z) = At(height, step);
            var (sin, cos) = MathF.SinCos(Turn(height, step));
            float up = v[i + 1] - height, ahead = v[i + 2];
            // In the hollow of a bend, cloth is squeezed rather than turned inside out: no further in than the bend is round.
            float round = (Turn(height - 0.004f, step) - Turn(height + 0.004f, step)) / 0.008f;
            if (round < -1) ahead = MathF.Max(ahead, 0.9f / round);
            else if (round > 1) ahead = MathF.Min(ahead, 0.9f / round);
            (v[i + 1], v[i + 2]) = (y + up * cos + ahead * sin, z - up * sin + ahead * cos);
            (n[i + 1], n[i + 2]) = (n[i + 1] * cos + n[i + 2] * sin, n[i + 2] * cos - n[i + 1] * sin);
        }
        return (v, n);
    }
}

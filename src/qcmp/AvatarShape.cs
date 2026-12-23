namespace Qcmp;

/// <summary>
/// How much room a dressed animal takes, measured on its meshes: what its arms have to stay out of (AvatarPose.KeepClear).
/// No game calls here: harness/avatarcheck compiles this file.
/// </summary>
internal sealed class AvatarShape
{
    public const float Lowest = 0.2f, Slice = 0.025f;
    public const int Slices = 30;

    /// <summary>By height above the feet: how far body and clothes reach to the sides, to the front and to the back.</summary>
    public readonly float[] Side = new float[Slices], Front = new float[Slices], Back = new float[Slices];
    /// <summary>How thick a leg is with what it wears.</summary>
    public readonly float Leg;

    public AvatarShape(AvatarData data, Look look)
    {
        var animal = data.Animals[look.Model];
        float leg = 0;
        foreach (var p in animal.Pieces)
        {
            var (name, _, at) = animal.Joints[p.Joint];
            if (name is not ("Body" or "Skirt" or "LegL") || !look.Shows(p, animal.Covers)) continue;
            var (v, triangles) = (data.Meshes[p.Mesh].Vertices, data.Meshes[p.Mesh].Triangles);
            for (int i = 0; i < triangles.Length; i++)
            {
                // Along each edge, as corners alone may be further apart than the slices are thick.
                int a = triangles[i] * 3, b = triangles[i % 3 == 2 ? i - 2 : i + 1] * 3;
                int steps = 1 + (int)(MathF.Abs(v[a + 1] - v[b + 1]) / (Slice / 2));
                for (int n = 0; n < steps; n++) Take(name, at.Y, Mix(v[a], v[b], n / (float)steps), Mix(v[a + 1], v[b + 1], n / (float)steps), Mix(v[a + 2], v[b + 2], n / (float)steps));
            }
        }

        void Take(string name, float up, float x, float y, float z)
        {
            (x, y) = (MathF.Abs(x), y + up);
            if (name == "LegL")
            {
                if (y is > 0.22f and < 0.42f) leg = MathF.Max(leg, x); // the legs' joints are in their middle
                return;
            }
            int k = (int)((y - Lowest) / Slice);
            if (k is < 0 or >= Slices || y > 0.90f) return; // the collar is above where an arm gets
            // Only what is well to a side says how wide it is there, so that a bow on the back doesn't make it wider.
            // Wider than this above the belly is a cape: it hangs over the arms, which would else stick out sideways.
            if (x > MathF.Abs(z)) Side[k] = MathF.Max(Side[k], y > 0.64f ? MathF.Min(x, 0.30f) : x);
            else if (z > 0) Front[k] = MathF.Max(Front[k], z);
            else if (x < 0.12f) Back[k] = MathF.Max(Back[k], MathF.Min(-z, 0.30f));
        }
        Leg = leg;
    }

    private static float Mix(float a, float b, float k) => a + (b - a) * k;
}

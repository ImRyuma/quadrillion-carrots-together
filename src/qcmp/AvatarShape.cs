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
        foreach (var p in animal.Pieces)
        {
            var (name, _, at) = animal.Joints[p.Joint];
            if (name is not ("Body" or "Skirt" or "LegL") || !look.Shows(p, animal.Covers)) continue;
            var v = data.Meshes[p.Mesh].Vertices;
            for (int i = 0; i < v.Length; i += 3)
            {
                float x = MathF.Abs(v[i]), y = v[i + 1] + at.Y, z = v[i + 2];
                if (name == "LegL")
                {
                    if (y is > 0.22f and < 0.42f) Leg = MathF.Max(Leg, x); // the legs' joints are in their middle
                    continue;
                }
                int k = (int)((y - Lowest) / Slice);
                if (k is < 0 or >= Slices || y > 0.90f) continue; // the collar is above where an arm gets
                // Only what is well to a side says how wide it is there, so that a bow on the back doesn't make it wider.
                if (x > MathF.Abs(z)) Side[k] = MathF.Max(Side[k], x);
                else if (z > 0) Front[k] = MathF.Max(Front[k], z);
                else if (x < 0.12f) Back[k] = MathF.Max(Back[k], MathF.Min(-z, 0.30f));
            }
        }
    }
}

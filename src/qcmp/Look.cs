namespace Qcmp;

/// <summary>
/// How a player dresses their animal: each field is an index into the list of the same name, and all zeros after Model
/// is that animal as designed, in its player's colour. Size bytes, in this order. No game calls here:
/// harness/avatarcheck compiles this file.
/// </summary>
internal record struct Look
{
    public byte Model, Fur, Outfit, Accent, Eyes, Accessory;
    public const int Size = 6;

    /// <summary>species * 2 + version, the order of avatars.bin.</summary>
    public static readonly string[] Models = ["Cat (male)", "Cat (female)", "Rabbit (male)", "Rabbit (female)", "Wolf (male)", "Wolf (female)", "Lynx (male)", "Lynx (female)"];
    public static readonly string[] Outfits = ["Player colour", .. Palette.Select(p => p.Name)];
    public static readonly string[] Accents = ["Matching", .. Palette.Select(p => p.Name)];
    public static readonly string[] EyeColors = ["Natural", .. Irises.Select(p => p.Name)]; // "Eyes" is the field
    public static readonly string[] Accessories = ["Own hat", "Nothing", "Straw hat", "Flat cap", "Knitted hat", "Headscarf", "Daisy crown", "Round glasses"];

    /// <summary>The coats of a model's species; the model's own comes first.</summary>
    public static string[] Furs(byte model) => FurNames[model < Models.Length ? model : 0];

    /// <summary>A look that came from elsewhere, with anything unknown set back to its default.</summary>
    public readonly Look Clamp()
    {
        static byte In(byte v, string[] names) => v < names.Length ? v : (byte)0;
        byte model = In(Model, Models);
        return new Look
        {
            Model = model, Fur = In(Fur, Furs(model)), Outfit = In(Outfit, Outfits), Accent = In(Accent, Accents),
            Eyes = In(Eyes, EyeColors), Accessory = In(Accessory, Accessories),
        };
    }

    // ---------------------------------------------------------------- what the head wears

    /// <summary>Everything Worn can name: joints of the model with a mesh each, shown only when worn.</summary>
    public static readonly string[] Wearable = ["Straw", "Cap", "Knit", "Scarf", "Daisies", "Glasses", "Bare", "Fringe", "Nape"];

    /// <summary>
    /// The joints to show. The last three are hair that a hat replaces, which not every model has: Bare any hat, Fringe the
    /// cap, Nape the headscarf. Takes a clamped look.
    /// </summary>
    public readonly string[] Worn(string ownHat)
    {
        string hat = Accessory is 0 or 7 ? ownHat : Accessory == 1 ? "" : Wearable[Accessory - 2], glasses = Accessory == 7 ? "Glasses" : "";
        return [hat, glasses, hat is "" or "Daisies" ? "Bare" : "", hat == "Cap" ? "" : "Fringe", hat == "Scarf" ? "" : "Nape"];
    }

    // ---------------------------------------------------------------- colours

    /// <summary>
    /// The model's texture (RGBA) in this look's colours. Each colour of a model is a row of the texture, a painted ramp
    /// from shadow to light, so another colour is another row and never another mesh. Takes a clamped look.
    /// </summary>
    public readonly byte[] Paint(AvatarData data, Unity.Color player)
    {
        var pixels = (byte[])data.Animals[Model].Pixels.Clone();
        int stride = data.TextureWidth * 4, rowBytes = stride * (data.TextureHeight / data.Rows.Length);
        Span<byte> Row(string name) => pixels.AsSpan(Array.IndexOf(data.Rows, name) * rowBytes, rowBytes);

        if (Fur == 1) // the other version's own coat
            foreach (var row in new[] { "fur", "mark", "stripe", "white", "pink", "hair" })
                data.Animals[Model ^ 1].Pixels.AsSpan(Array.IndexOf(data.Rows, row) * rowBytes, rowBytes).CopyTo(Row(row));
        else if (Fur > 1)
        {
            var coat = Coats[Model / 2][Fur - 2];
            Ramp(Row("fur"), coat.Fur, stride);
            Ramp(Row("mark"), coat.Mark, stride);
            // Only cats are striped: the others' limbs are plain.
            Ramp(Row("stripe"), Model < 2 ? coat.Mark : coat.Fur, stride);
            Ramp(Row("white"), coat.Light, stride);
            Ramp(Row("hair"), coat.Hair, stride);
        }
        if (Eyes > 0) Ramp(Row("iris"), Irises[Eyes - 1].Color, stride, 0.45f);

        // Clothes are painted white and dyed. Without an accent, trimmings are a darker shade of the outfit.
        var main = Outfit == 0 ? player : Rgb(Palette[Outfit - 1].Color);
        if (Accent > 0)
        {
            var accent = Rgb(Palette[Accent - 1].Color);
            foreach (var row in new[] { "player2", "player3", "trim" }) Row("player").CopyTo(Row(row));
            Dye(Row("player2"), accent);
            Dye(Row("trim"), accent);
            Dye(Row("player3"), new((main.R + accent.R) / 2, (main.G + accent.G) / 2, (main.B + accent.B) / 2)); // where the checks cross
        }
        else
        {
            Dye(Row("player2"), main);
            Dye(Row("player3"), main);
        }
        Dye(Row("player"), main);
        return pixels;
    }

    private static Unity.Color Rgb(int hex) => new((hex >> 16) / 255f, (hex >> 8 & 255) / 255f, (hex & 255) / 255f);

    private static void Dye(Span<byte> row, Unity.Color c)
    {
        for (int i = 0; i < row.Length; i += 4)
            (row[i], row[i + 1], row[i + 2]) = ((byte)(row[i] * c.R), (byte)(row[i + 1] * c.G), (byte)(row[i + 2] * c.B));
    }

    /// <summary>From a shadow leaning to red-violet, through the colour, to a warm light: how the models' own rows are painted.</summary>
    private static void Ramp(Span<byte> row, int hex, int stride, float glow = 0.38f)
    {
        var c = Rgb(hex);
        for (int i = 0; i < row.Length; i += 4)
        {
            float u = i % stride / (float)(stride - 4) * 2;
            float At(float mid, float shade, float light) =>
                u < 1 ? mid * (shade + (1 - shade) * u) : mid + ((light - mid) * glow) * (u - 1);
            (row[i], row[i + 1], row[i + 2]) = ((byte)(At(c.R, 0.62f, 1f) * 255), (byte)(At(c.G, 0.52f, 0.97f) * 255), (byte)(At(c.B, 0.60f, 0.88f) * 255));
        }
    }

    // Properties, not fields: the lists of names above are filled from them, whatever the order of the file.
    private static (string Name, int Color)[] Palette =>
    [
        ("Tomato red", 0xE5432F), ("Carrot orange", 0xFF8A1F), ("Sunflower yellow", 0xFFD23A), ("Leaf green", 0x5DB53A), ("Pine green", 0x2F7D5B), ("Turquoise", 0x2FC7C0),
        ("Sky blue", 0x4C9BFF), ("Navy blue", 0x3A4E9C), ("Lavender", 0xA57BEB), ("Rose pink", 0xFF7FB0), ("Cream", 0xF7E8C8), ("Charcoal", 0x565A68),
    ];

    private static (string Name, int Color)[] Irises =>
        [("Green", 0x5C9E33), ("Blue", 0x3399D6), ("Brown", 0x7F4219), ("Amber", 0xEB9E1F), ("Violet", 0x7D63D1), ("Grey", 0x8296A3)];

    // By species, after the two models' own coats: fur, markings, belly and muzzle and tail tip, hair.
    private static readonly (string Name, int Fur, int Mark, int Light, int Hair)[][] Coats =
    [
        [("Black", 0x3B3A46, 0x26252F, 0xF2EDE6, 0x1F1E28), ("Grey", 0x8C93A3, 0x5F6577, 0xE8EAF0, 0x474C5E), ("Snow white", 0xF6F2EC, 0xDCCFC2, 0xFFFFFF, 0xC9A877),
         ("Chocolate", 0x7A4E36, 0x4F2F20, 0xE9CFB2, 0x3A2118), ("Siamese", 0xEBD9BD, 0x6B4A3A, 0xF8EEDC, 0x55382C), ("Smoky blue", 0x74859E, 0x4C5B75, 0xD5DEEA, 0x37435A)],
        [("Black", 0x42404A, 0x2A2932, 0xD9D4D0, 0x24222B), ("Grey", 0x959AA6, 0x6A6F7E, 0xECEDF1, 0x555A69), ("Sandy", 0xDDB37C, 0xB07F4B, 0xFBEFD9, 0x9A5F2E),
         ("Russet", 0xB5653A, 0x7E3F22, 0xF6DDC2, 0x5E2A17), ("Dark chocolate", 0x5E3D2E, 0x3E261C, 0xDCC0A6, 0x2B1912), ("Silver", 0xC3C8D2, 0x8F96A6, 0xFAFBFD, 0x7B8296)],
        [("Black", 0x3A3B48, 0x23242E, 0xB9BCC8, 0x1C1D26), ("Snow white", 0xF1F2F6, 0xC4C9D6, 0xFFFFFF, 0xAEB6C8), ("Timber brown", 0x80634C, 0x533C2D, 0xE8D6BE, 0x3A281E),
         ("Red", 0xBC6238, 0x5B2E22, 0xFAE8D2, 0x6E2E1B), ("Sandy", 0xCDA878, 0x8E6B46, 0xF9EEDA, 0x7D5A37), ("Night blue", 0x4B5C80, 0x2C3857, 0xCBD6EA, 0x222C48)],
        [("Snow", 0xECEAEC, 0x55525E, 0xFFFFFF, 0xB9B4C2), ("Grey", 0x9A9CA8, 0x33323C, 0xEDEDF2, 0x55555F), ("Red", 0xC9713F, 0x3B211C, 0xFBE9D3, 0x6B2F1C),
         ("Chestnut", 0x8A5A3C, 0x2E1D18, 0xEAD3B8, 0x432A1E), ("Golden", 0xE8B25C, 0x4A2E1B, 0xFFF1D6, 0x8A5628), ("Charcoal", 0x555563, 0x1D1C24, 0xC6C7D2, 0x2A2A34)],
    ];

    private static readonly string[] Own = ["Cream", "Ginger", "Brown", "White", "Grey", "Silver", "Tawny", "Pale"];
    private static readonly string[][] FurNames = [.. Own.Select((own, m) => (string[])[own, Own[m ^ 1], .. Coats[m / 2].Select(c => c.Name)])];
}

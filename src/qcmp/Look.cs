namespace Qcmp;

/// <summary>
/// How a player dresses their animal: each field is an index into the list of the same name (some depend on the model), and
/// all zeros after Model is that animal as designed, in its player's colour. Size bytes, in this order. No game calls
/// here: harness/avatarcheck compiles this file.
/// </summary>
internal record struct Look
{
    public byte Model, Hair, HairColour, Coat, CoatColour, Outfit, OutfitColour, Accent, Accessory, Eyes;
    public const int Size = 10;

    /// <summary>species * 2 + version, the order of avatars.bin.</summary>
    public static readonly string[] Models = ["Cat (male)", "Cat (female)", "Rabbit (male)", "Rabbit (female)", "Wolf (male)", "Wolf (female)", "Lynx (male)", "Lynx (female)"];
    public static readonly string[] HairColours = ["Natural", .. HairDyes.Select(p => p.Name)];
    public static readonly string[] OutfitColours = ["Player colour", .. Palette.Select(p => p.Name)];
    public static readonly string[] Accents = ["Matching", .. Palette.Select(p => p.Name)];
    public static readonly string[] EyeColours = ["Natural", .. Irises.Select(p => p.Name)]; // "Eyes" is the field

    // What there is for one model. The order is that of CAST in assets/avatar/build_avatars.py.
    public static string[] Hairs(byte model) => Wardrobe[Known(model)].Hairs;
    public static string[] Outfits(byte model) => Wardrobe[Known(model)].Outfits;
    public static string[] Accessories(byte model) => Wardrobe[Known(model)].Accessories;
    public static string[] Coats(byte model) => PatternNames[Known(model) / 2];
    public static string[] CoatColours(byte model) => FurNames[Known(model) / 2];

    private static int Known(byte model) => model < Models.Length ? model : 0;

    private static readonly (string[] Hairs, string[] Outfits, string[] Accessories)[] Wardrobe =
    [
        (["Tousled", "Mohawk", "Pompadour", "Shaggy mop", "None"], ["Dungarees", "Oilskin", "Fisher's jumper"],
            ["Straw hat", "None", "Flat cap", "Knitted hat", "Round glasses", "Bell collar", "Sleepy mouse"]),
        (["Curled bob", "Ponytail", "Plaits", "Pixie cut", "None"], ["Pinafore", "Oilskin", "Berry picker"],
            ["Headscarf", "None", "Straw hat", "Daisy crown", "Round glasses", "Bell collar", "Sleepy mouse"]),
        (["Bowl cut", "Curls", "Side sweep", "Top knot", "None"], ["Waistcoat", "Carrot hoodie", "Beekeeper"],
            ["Flat cap", "None", "Straw hat", "Round glasses", "Carrot for later", "Clover wreath"]),
        (["Bob", "Twin buns", "Long waves", "Ringlets", "None"], ["Summer dress", "Garden apron", "Cardigan"],
            ["Daisy crown", "None", "Headscarf", "Round glasses", "Carrot for later", "Clover wreath"]),
        (["Shaggy", "Wild mane", "Spikes", "Long braid", "None"], ["Checked shirt", "Sheepskin jacket", "Smith's apron"],
            ["Knitted hat", "None", "Flat cap", "Round glasses", "Sheep's clothing", "Moon pendant"]),
        (["Side plait", "Wolf cut", "High ponytail", "Crown braid", "None"], ["Hooded cape", "Sheepskin jacket", "Folk dress"],
            ["None", "Straw hat", "Knitted hat", "Daisy crown", "Sheep's clothing", "Moon pendant"]),
        (["Mane", "Velvet crop", "Dreadlocks", "Low bun", "None"], ["Padded waistcoat", "Parka", "Backpacker"],
            ["None", "Knitted hat", "Flat cap", "Round glasses", "Feather band", "Binoculars"]),
        (["Pigtails", "Long and straight", "Curly puffs", "Asymmetric", "None"], ["Poncho", "Parka", "Forest tunic"],
            ["None", "Knitted hat", "Headscarf", "Daisy crown", "Feather band", "Binoculars"]),
    ];

    /// <summary>A look that came from elsewhere, with anything its model doesn't have set back to the default.</summary>
    public readonly Look Clamp()
    {
        static byte In(byte v, string[] names) => v < names.Length ? v : (byte)0;
        byte model = In(Model, Models);
        return new Look
        {
            Model = model, Hair = In(Hair, Hairs(model)), HairColour = In(HairColour, HairColours), Coat = In(Coat, Coats(model)),
            CoatColour = In(CoatColour, CoatColours(model)), Outfit = In(Outfit, Outfits(model)), OutfitColour = In(OutfitColour, OutfitColours),
            Accent = In(Accent, Accents), Accessory = In(Accessory, Accessories(model)), Eyes = In(Eyes, EyeColours),
        };
    }

    public static Look Random()
    {
        static byte Any(string[] names) => (byte)System.Random.Shared.Next(names.Length);
        byte model = Any(Models);
        return new Look
        {
            Model = model, Hair = Any(Hairs(model)), HairColour = Any(HairColours), Coat = Any(Coats(model)), CoatColour = Any(CoatColours(model)),
            Outfit = Any(Outfits(model)), OutfitColour = Any(OutfitColours), Accent = Any(Accents), Accessory = Any(Accessories(model)), Eyes = Any(EyeColours),
        };
    }

    /// <summary>Whether a piece of the model is on show with this (clamped) look.</summary>
    public readonly bool Shows(in AvatarData.Piece piece, byte[] covers)
    {
        int option = piece.Slot switch { 1 => Hair, 2 => Coat, 3 => Outfit, 4 => Accessory, _ => 0 };
        int covered = covers[Accessory], only = piece.Under >> 4;
        return (piece.Options >> option & 1) != 0 && (piece.Under & 15 & covered) == 0 && (only == 0 || (only & covered) != 0);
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

        if (Coat > 0 || CoatColour > 0)
        {
            var (_, places, own) = Patterns[Model / 2][Coat];
            var fur = CoatColour > 0 ? Furs[Model / 2][CoatColour - 1] : own;
            for (int i = 0; i < Places.Length; i++)
                Ramp(Row(Places[i]), places[i] switch { 'F' => fur.Fur, 'M' => fur.Mark, 'L' => fur.Light, 'D' => fur.Dark, _ => Mix(fur.Fur, fur.Mark) }, stride);
            Ramp(Row("hair"), fur.Hair, stride);
        }
        if (HairColour > 0) Ramp(Row("hair"), HairDyes[HairColour - 1].Color, stride);
        if (Eyes > 0) Ramp(Row("iris"), Irises[Eyes - 1].Color, stride, 0.45f);

        // Clothes are painted white and dyed. Without an accent, trimmings are a darker shade of the outfit.
        var main = OutfitColour == 0 ? player : Rgb(Palette[OutfitColour - 1].Color);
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

    private static int Mix(int a, int b) => ((a & 0xFEFEFE) + (b & 0xFEFEFE)) / 2;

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

    private static (string Name, int Color)[] HairDyes =>
    [
        ("Black", 0x2B2A35), ("Dark brown", 0x4A2C1E), ("Chestnut", 0x7D4524), ("Copper", 0xC4622C), ("Blond", 0xEBBE66), ("Platinum", 0xF3E9D6), ("Silver", 0xA9B0C0),
        ("Rose pink", 0xF08CB4), ("Lavender", 0xA98BE0), ("Sky blue", 0x6FB4EE), ("Mint green", 0x7CCBA2),
    ];

    private static (string Name, int Color)[] Irises =>
        [("Green", 0x5C9E33), ("Blue", 0x3399D6), ("Brown", 0x7F4219), ("Amber", 0xEB9E1F), ("Violet", 0x7D63D1), ("Grey", 0x8296A3)];

    /// <summary>Dark: a third colour for coats that need one.</summary>
    private readonly record struct FurColour(string Name, int Fur, int Mark, int Light, int Hair, int Dark = 0x2E2A33);

    // The rows of a coat, and for each pattern which of its colours every place has: Fur, Mark, Light, Dark or Between fur and mark.
    private static readonly string[] Places = ["fur", "mark", "stripe", "white", "ear", "ear2", "band", "paw", "toe", "tip", "tail", "back", "back2", "mark2"];

    // By species. A pattern's own colours are what "Natural" means for it; the first one's are painted in the model.
    private static readonly (string Name, string Places, FurColour Own)[][] Patterns =
    [
        [("Tabby", "FMMLMMMFLLFFFD", default), ("Tuxedo", "FLFLFFFLLLFFFD", new("", 0x3B3A46, 0x26252F, 0xF6F1EA, 0x2A2932)),
         ("Calico", "FMMLMDFFLDFMDD", new("", 0xF8EEDF, 0xD9803A, 0xFFFFFF, 0xA9552A, 0x4A3A3C)), ("Siamese", "FMMMMMBMMMBFFB", new("", 0xF0E1C8, 0x6E4C3B, 0xF8EEDC, 0x55382C))],
        [("Plain", "FMFLFFFFLLFFFD", default), ("Dutch", "FMFLFFFLLLFFFD", new("", 0x4A4048, 0x2F2830, 0xFAF6F0, 0x33292E)),
         ("English spot", "LMLLFFLLLLLFLF", new("", 0x5A3D30, 0x3E2A22, 0xFBF6EE, 0x4A2F24)), ("Himalayan", "FMMMMMBMMMFFFB", new("", 0xF6EFE6, 0x7A5A4E, 0xFFFFFF, 0x6B4A40))],
        [("Grey wolf", "FMFLMMFFLLFFFD", default), ("Arctic wolf", "FFFLLLFLLLFFFD", new("", 0xF1F2F6, 0xC4C9D6, 0xFFFFFF, 0xB9C1D2)),
         ("Black wolf", "FDFLDDFDDDFFFD", new("", 0x4A4C5A, 0x6E707E, 0xB9BCC8, 0x24252F, 0x22222B)), ("Red wolf", "FMFLMMFMMMFFFM", new("", 0xC0663A, 0x4E2A20, 0xFAE8D2, 0x7E3520))],
        [("Spotted", "FMFLFFFFLMFFMD", default), ("Plain", "FMFLFFFFLMFFFD", new("", 0xD08F5C, 0x3B2620, 0xFBE9D3, 0x7A4526)),
         ("Snow lynx", "FMFLFFFLLMFFBD", new("", 0xECEAEC, 0x55525E, 0xFFFFFF, 0xB9B4C2)), ("Striped", "FMMLFFMFLMFFFD", new("", 0xDDA765, 0x4A2E1B, 0xFFF1D6, 0x6B4028))],
    ];

    // By species: fur, markings, belly and muzzle, the hair that goes with them.
    private static readonly FurColour[][] Furs =
    [
        [new("Cream", 0xF7D9A8, 0xAB5C2B, 0xFAE6C9, 0xB85E26), new("Ginger", 0xF29C45, 0xC25C1F, 0xFFF0DC, 0x80301A), new("Black", 0x3B3A46, 0x26252F, 0xF2EDE6, 0x1F1E28),
         new("Grey", 0x8C93A3, 0x5F6577, 0xE8EAF0, 0x474C5E), new("Snow white", 0xF6F2EC, 0xDCCFC2, 0xFFFFFF, 0xC9A877), new("Chocolate", 0x7A4E36, 0x4F2F20, 0xE9CFB2, 0x3A2118),
         new("Smoky blue", 0x74859E, 0x4C5B75, 0xD5DEEA, 0x37435A), new("Lilac", 0xC9B3BE, 0x8F7688, 0xF3E9EE, 0x6E5668)],
        [new("Brown", 0xB38561, 0x80573D, 0xFAE6C9, 0x5C3321), new("White", 0xF7EBDE, 0xDBB099, 0xFFFFFF, 0xEDA857), new("Black", 0x42404A, 0x2A2932, 0xD9D4D0, 0x24222B),
         new("Grey", 0x959AA6, 0x6A6F7E, 0xECEDF1, 0x555A69), new("Sandy", 0xDDB37C, 0xB07F4B, 0xFBEFD9, 0x9A5F2E), new("Russet", 0xB5653A, 0x7E3F22, 0xF6DDC2, 0x5E2A17),
         new("Dark chocolate", 0x5E3D2E, 0x3E261C, 0xDCC0A6, 0x2B1912), new("Silver", 0xC3C8D2, 0x8F96A6, 0xFAFBFD, 0x7B8296)],
        [new("Storm grey", 0x6E7D99, 0x424D69, 0xE0E3EB, 0x2B3047), new("Silver", 0xC4C2D4, 0x857D9E, 0xFFFFFF, 0x78639E), new("Black", 0x3A3B48, 0x23242E, 0xB9BCC8, 0x1C1D26),
         new("Snow white", 0xF1F2F6, 0xC4C9D6, 0xFFFFFF, 0xAEB6C8), new("Timber brown", 0x80634C, 0x533C2D, 0xE8D6BE, 0x3A281E), new("Red", 0xBC6238, 0x5B2E22, 0xFAE8D2, 0x6E2E1B),
         new("Sandy", 0xCDA878, 0x8E6B46, 0xF9EEDA, 0x7D5A37), new("Night blue", 0x4B5C80, 0x2C3857, 0xCBD6EA, 0x222C48)],
        [new("Tawny", 0xD49E69, 0x362421, 0xFAE6C9, 0x6B4029), new("Pale", 0xE3CFBF, 0x4A3840, 0xFFFFFF, 0xC26B38), new("Snow", 0xECEAEC, 0x55525E, 0xFFFFFF, 0xB9B4C2),
         new("Grey", 0x9A9CA8, 0x33323C, 0xEDEDF2, 0x55555F), new("Red", 0xC9713F, 0x3B211C, 0xFBE9D3, 0x6B2F1C), new("Chestnut", 0x8A5A3C, 0x2E1D18, 0xEAD3B8, 0x432A1E),
         new("Golden", 0xE8B25C, 0x4A2E1B, 0xFFF1D6, 0x8A5628), new("Charcoal", 0x555563, 0x1D1C24, 0xC6C7D2, 0x2A2A34)],
    ];

    private static readonly string[][] PatternNames = [.. Patterns.Select(all => all.Select(p => p.Name).ToArray())];
    private static readonly string[][] FurNames = [.. Furs.Select(all => (string[])["Natural", .. all.Select(f => f.Name)])];
}

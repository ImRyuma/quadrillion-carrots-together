using System.Runtime.InteropServices;

namespace Qcmp;

/// <summary>This player's own look: what the Character tab changes, qcmp.ini keeps and Net tells the others.</summary>
internal static class Wardrobe
{
    /// <summary>One thing to choose, with its choices for the look so far (most differ by animal).</summary>
    internal sealed record Part(string Label, Func<Look, string[]> Choices, Func<Look, byte> Get, Func<Look, byte, Look> With);

    public static readonly Part[] Parts =
    [
        new("Character", _ => Look.Models, l => l.Model, (l, v) => l with { Model = v }),
        new("Coat", l => Look.Coats(l.Model), l => l.Coat, (l, v) => l with { Coat = v }),
        new("Coat colour", l => Look.CoatColours(l.Model), l => l.CoatColour, (l, v) => l with { CoatColour = v }),
        new("Eyes", _ => Look.EyeColours, l => l.Eyes, (l, v) => l with { Eyes = v }),
        new("Hair", l => Look.Hairs(l.Model), l => l.Hair, (l, v) => l with { Hair = v }),
        new("Hair colour", _ => Look.HairColours, l => l.HairColour, (l, v) => l with { HairColour = v }),
        new("Clothes", l => Look.Outfits(l.Model), l => l.Outfit, (l, v) => l with { Outfit = v }),
        new("Clothes colour", _ => Look.OutfitColours, l => l.OutfitColour, (l, v) => l with { OutfitColour = v }),
        new("Trimmings", _ => Look.Accents, l => l.Accent, (l, v) => l with { Accent = v }),
        new("Accessory", l => Look.Accessories(l.Model), l => l.Accessory, (l, v) => l with { Accessory = v }),
    ];

    public static Look Own { get; private set; }

    public static void Init(Config cfg)
    {
        // Until they choose, friends are likely to be different animals, and each stays the same one.
        Own = Parse(cfg.Look) ?? new Look { Model = (byte)(cfg.Name.Sum(c => c) % Look.Models.Length) };
    }

    public static void Wear(Look look)
    {
        look = look.Clamp();
        if (look == Own) return;
        Own = look;
        Tweaks.Save([("look", Text(look))]);
    }

    /// <summary>Anything at all, from every list.</summary>
    public static void WearRandom()
    {
        var look = new Look();
        foreach (var part in Parts) look = part.With(look, (byte)Random.Shared.Next(part.Choices(look).Length));
        Wear(look);
    }

    // ---------------------------------------------------------------- as bytes (Net) and as text (qcmp.ini)

    public static byte[] Bytes(Look look) => MemoryMarshal.AsBytes(MemoryMarshal.CreateReadOnlySpan(ref look, 1)).ToArray();

    /// <summary>A look from another player or a file: null if it isn't one, and never anything we don't have.</summary>
    public static Look? From(ReadOnlySpan<byte> bytes) => bytes.Length == Look.Size ? MemoryMarshal.Read<Look>(bytes).Clamp() : null;

    public static string Text(Look look) => string.Join(' ', Bytes(look));

    public static Look? Parse(string text)
    {
        var words = text.Split(' ', StringSplitOptions.RemoveEmptyEntries);
        var bytes = new byte[words.Length];
        for (int i = 0; i < words.Length; i++) if (!byte.TryParse(words[i], out bytes[i])) return null;
        return From(bytes);
    }
}

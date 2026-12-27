using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text.Json;

namespace QcmpSetup;

/// <summary>A version of the mod: the zip that players can also install by hand.</summary>
internal sealed record Package(string Version, byte[] Zip);

/// <summary>The newest version of the mod on GitHub, so that the setup someone already has also installs later ones.</summary>
internal static class Release
{
    private const string Asset = "QCMP-mod.zip";
    private const int MaxSize = 200 << 20;

    /// <summary>Tests put their own server here.</summary>
    public static string Url = "https://api.github.com/repos/ImRyuma/quadrillion-carrots-together/releases/latest";

    internal sealed record Found(string Version, string Download, string Sha256);

    private static readonly HttpClient Http = Client();

    private static HttpClient Client()
    {
        var c = new HttpClient { Timeout = TimeSpan.FromSeconds(100), MaxResponseContentBufferSize = 4 << 20 };
        c.DefaultRequestHeaders.UserAgent.Add(new ProductInfoHeaderValue("QCMP-Setup", Program.Version));
        return c;
    }

    /// <summary>Null when GitHub can't be reached, or has no version there.</summary>
    public static async Task<Found?> Look()
    {
        try
        {
            using var patience = new CancellationTokenSource(TimeSpan.FromSeconds(10));
            using var json = JsonDocument.Parse(await Http.GetStringAsync(Url, patience.Token).ConfigureAwait(false));
            var version = json.RootElement.GetProperty("tag_name").GetString()!.TrimStart('v');
            if (!System.Version.TryParse(version, out _)) throw new InvalidDataException($"not a version: {version}");
            foreach (var a in json.RootElement.GetProperty("assets").EnumerateArray())
                if (a.GetProperty("name").GetString() == Asset)
                {
                    var sha = a.GetProperty("digest").GetString() ?? "";
                    if (!sha.StartsWith("sha256:")) throw new InvalidDataException("no checksum for " + Asset);
                    Program.Log($"newest version on GitHub: {version}");
                    return new(version, a.GetProperty("browser_download_url").GetString()!, sha["sha256:".Length..]);
                }
            throw new InvalidDataException($"version {version} has no {Asset}");
        }
        catch (Exception e) { Program.Log("no version from GitHub: " + e.Message); return null; }
    }

    public static async Task<Package> Download(Found found, Action<float> progress)
    {
        try
        {
            using var r = await Http.GetAsync(found.Download, HttpCompletionOption.ResponseHeadersRead).ConfigureAwait(false);
            r.EnsureSuccessStatusCode();
            long size = r.Content.Headers.ContentLength ?? 0;
            await using var from = await r.Content.ReadAsStreamAsync().ConfigureAwait(false);
            var data = new MemoryStream();
            var part = new byte[1 << 16];
            using var patience = new CancellationTokenSource();
            while (true)
            {
                patience.CancelAfter(TimeSpan.FromSeconds(30)); // for each part, however long the whole takes
                int n = await from.ReadAsync(part, patience.Token).ConfigureAwait(false);
                if (n == 0) break;
                data.Write(part, 0, n);
                if (data.Length > MaxSize) throw new InvalidDataException("too big");
                if (size > 0) progress(Math.Min(1f, (float)data.Length / size));
            }
            var zip = data.ToArray();
            if (!Convert.ToHexString(SHA256.HashData(zip)).Equals(found.Sha256, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("the file doesn't match its checksum");
            Program.Log($"downloaded version {found.Version} ({zip.Length} bytes)");
            return new(found.Version, zip);
        }
        catch (Exception e) { Program.Log("download failed: " + e); throw new DownloadFailed(); }
    }

    public static bool Newer(string a, string b) =>
        System.Version.TryParse(a, out var x) && (!System.Version.TryParse(b, out var y) || x > y);
}

internal sealed class DownloadFailed : Exception;

namespace Qcmp;

/// <summary>
/// An avatar to show in a menu: no name, no tool, no session or player needed, apart from the remote players' avatars.
/// Point a camera at it whose culling mask is 1 &lt;&lt; Layer. Main thread only; call Update every frame.
/// </summary>
internal sealed class AvatarPreview
{
    /// <summary>
    /// One of the game's unnamed layers (27 to 31), used by none of its objects. Its main and wind cameras don't draw it,
    /// while its lights and its URP renderer take every layer. Only the intro's camera would show it.
    /// </summary>
    public const int Layer = 30;

    private readonly RemoteAvatar _avatar;
    private readonly Vec3 _at;

    /// <summary>Degrees around the vertical; 0 looks along +Z.</summary>
    public float Yaw;

    /// <summary>at: where the feet stand. playerId: whose colour the outfit takes when none is chosen (0 = the host's).</summary>
    public AvatarPreview(Vec3 at, float yaw, Look look, byte playerId)
    {
        (_at, Yaw) = (at, yaw);
        _avatar = RemoteAvatar.Make(playerId, look, Layer);
        Update(0);
    }

    /// <summary>False once a scene change took it away: Destroy it and make another.</summary>
    public bool Alive => _avatar.Alive;
    public byte Emote => _avatar.Emote;

    public void SetLook(Look look) => _avatar.SetLook(look);
    public void PlayEmote(byte id) => _avatar.PlayEmote(id);

    public void Update(float dt)
    {
        if (Alive) _avatar.Update(new PlayerState { Pos = _at, Yaw = Yaw, Tool = 255 }, dt, 0);
    }

    public void Destroy() => _avatar.Destroy();
}

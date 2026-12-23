# Mods for QCMP

QCMP can load small mods next to itself. A mod is a `.zip` in the `QCMP\mods` folder of the game, managed on the
**Mods** page of the in-game panel.

**BepInEx and MelonLoader mods do not work here**, and neither does any other ordinary .NET DLL. QCMP is native code
without a .NET runtime to load them. A mod has to be written for this loader as a native 64-bit Windows DLL.

## Only turn on mods you trust

A mod is a program. It can do anything you can do on your PC: read and delete files, use the network, change your
saves. QCMP doesn't check what a mod does and can't limit it. So:

- a new mod is off until you turn it on in the game;
- if its zip changes in any way, it goes back to off;
- QCMP never downloads mods, and never sends them to other players or receives them.

## Using mods

1. Press **Open mods folder** on the Mods page and put the zip there. Don't unpack it.
2. Press **Refresh**, then the mod's button, so it says `[ON]`.
3. Restart the game. Turning a mod on or off always takes effect at the next start; the page says when a restart is
   needed.

If the game crashes while loading a mod, that mod is off at the next start and the page names it. A mod that crashes
the game later, while you play, isn't caught: turn it off, or delete its zip from `QCMP\mods` if you can't get that far.

A zip marked `[!]` can't be used; the page says why. If two zips are the same mod, delete the old one.

## Multiplayer

Everyone in a game needs the same mods as the host: the same name, version and zip file. The host turns away anyone
whose loaded mods differ, and that player sees what is missing, turned off, extra or different. Fix it on the Mods page
and restart the game; the mod files themselves have to come from wherever the host got them.

This is a compatibility check, not anti-cheat: a modified client can lie about its mods.

Mods don't get any network functions. What a mod changes in one player's game isn't sent to the others, unless it's
something QCMP shares already.

## Making a mod

`examples/hello` is a complete mod: `hello.c`, `manifest.json` and `build.cmd`, which makes
`build\examples\HelloCarrots.zip`. The API is in `examples/qcmod.h`. Any language that makes a native x64 DLL with C
exports will do: C, C++, Rust, or C# published with NativeAOT.

### The zip

    manifest.json
    YourMod.dll        (or anywhere under plugins/)

`manifest.json` has Thunderstore's fields:

    {
      "name": "YourMod",
      "version_number": "1.0.0",
      "website_url": "",
      "description": "What it does.",
      "dependencies": []
    }

- `name`: letters, digits and `_`, at most 128. `version_number`: three numbers, at most 16 characters.
- The other fields aren't used. Dependencies are not installed or checked.
- Exactly one DLL. Other files (README.md, icon.png) are allowed but not extracted, so put data inside the DLL.
- Limits: zip and DLL 64 MB each, 256 MB unpacked, 1000 files, 100 zips in the folder.

### The DLL

It exports one function:

    int qcmod_init(const QcModApi *api);

It is called once, on the game's main thread, at the end of QCMP's start and before the first scene. Return 0, or
another number if the mod can't work: QCMP then switches off its hooks and callbacks and the page shows the number.
The DLL is never unloaded.

- The DLL is extracted to `QCMP\mods\.cache\<SHA-256 of the zip>\mod.dll`, whatever its name in the zip. That folder is
  `mod_dir`. It goes away when the zip changes, so don't keep settings there.
- Imports are only looked up in Windows' System32 folder. Link the C runtime statically (`/MT`).
- No C++ exception, Rust panic or C# exception may leave your functions: it takes the game down.

### The API

| Function | |
|---|---|
| `log(msg)` | a line in `QCMP\logs`, UTF-8 |
| `mod_dir` | the folder above, UTF-16 |
| `find_class(image, namespace, name)` | a game class, or NULL |
| `find_method(class, name, argc)` | a method, or NULL |
| `field_offset(class, name)` | where a field is in an object, or -1 |
| `method_pointer(method)` | the method's native code, to call it |
| `create_hook(method, detour, &original)` | replace a method |
| `on_frame(callback)` | call `void callback(void)` once per frame |
| `is_host()`, `is_connected()` | hosting a game; in a game as host or client |

Use the game's real names: QCMP translates the ones the current game build scrambles, as far as its table
(`src/qcmp/names.txt`) goes. A failed lookup is written to the log.

Everything except `log` is for the main thread. Hook only methods that run on it.

Each method can have one hook. `create_hook` returns `QCMOD_HOOK_TAKEN` if QCMP or another mod already has that method.
IL2CPP also gives methods with identical code the same address: hooking one hooks them all, and the second counts as
taken.

Class and method pointers stay valid. Object pointers don't: the garbage collector and scene changes make them stale,
so get objects again rather than keeping them.

`size` is the size of the struct in the loader. New functions are only added at the end, so check `size` before using
one that is newer than version 1.

## Testing the loader

`harness\modcheck\check.cmd <dotnet.exe>` builds the example and a test mod, and checks the loader without the game.

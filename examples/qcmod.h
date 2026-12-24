// The QCMP mod API, version 1 (docs/MODS.md). A mod is a 64-bit Windows DLL that exports:
//
//     int qcmod_init(const QcModApi *api);     // return 0, or any other number if the mod can't work
//
// It is called once, on the game's main thread: when the game starts, or in the main menu when the player turns the mod
// on there. The api pointer stays valid.
// Except for log, call these functions on the main thread only: from qcmod_init, on_frame callbacks and hooks.
// Strings are UTF-8 (mod_dir is UTF-16, for the Windows file functions).
#ifndef QCMOD_H
#define QCMOD_H
#include <stdint.h>
#include <stddef.h>
#include <wchar.h>

#ifdef __cplusplus
#define QCMOD_EXPORT extern "C" __declspec(dllexport)
#else
#define QCMOD_EXPORT __declspec(dllexport)
#endif

enum {
    QCMOD_OK = 0,
    QCMOD_BAD_ARGUMENT = 1,
    QCMOD_HOOK_TAKEN = 2,   // the multiplayer mod or another mod has already hooked this method (one hook per method)
    QCMOD_HOOK_FAILED = 3,  // the reason is in the log
    QCMOD_WRONG_THREAD = 4,
};

typedef struct QcModApi {
    uint32_t size;          // sizeof(QcModApi) in the loader: check it before using anything added after version 1
    uint32_t version;       // 1
    const wchar_t *mod_dir; // the folder this mod's DLL was extracted to; may be deleted when the zip changes

    void (*log)(const char *msg); // a line in QCMP\logs

    // Game classes and methods by their real names, also where this build of the game scrambles them.
    // image is the assembly, like "Assembly-CSharp". NULL (or -1) if not found.
    void *(*find_class)(const char *image, const char *namespaze, const char *name);
    void *(*find_method)(void *klass, const char *name, int argc);
    int (*field_offset)(void *klass, const char *name);

    // The native code of a method from find_method. IL2CPP methods take the object first (unless static), then their
    // arguments, then the method pointer itself.
    void *(*method_pointer)(void *method);

    // Replaces a method from find_method by detour, and gives what to call for the original. Methods that run on the
    // main thread only. Returns a QCMOD_ code.
    int (*create_hook)(void *method, void *detour, void **original);

    // Calls callback once per frame. Returns a QCMOD_ code.
    int (*on_frame)(void (*callback)(void));

    int (*is_host)(void);      // 1 while hosting a multiplayer game
    int (*is_connected)(void); // 1 while in a multiplayer game, as host or client
} QcModApi;

typedef int (*qcmod_init_t)(const QcModApi *api);
#endif

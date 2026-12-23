// A mod that uses every API function against modcheck's fake game. QCMOD_TEST picks what it does.
#include <windows.h>
#include <stdio.h>
#include "../../examples/qcmod.h"

static const QcModApi *g_api;
static void *g_from_thread;
static int (*g_orig)(int);

static int detour(int x) { return g_orig(x) + 1; }
static void frame(void) { g_api->log("testmod frame"); }
static DWORD WINAPI other_thread(void *unused) {
    (void)unused;
    g_from_thread = g_api->find_class("Assembly-CSharp", "Game", "Known");
    return g_api->on_frame(frame);
}

QCMOD_EXPORT int qcmod_init(const QcModApi *api) {
    char mode[16] = "";
    g_api = api;
    GetEnvironmentVariableA("QCMOD_TEST", mode, sizeof mode);
    if (!strcmp(mode, "crash")) *(volatile int *)0 = 1;
    if (api->size != sizeof *api || api->version != 1) return 10;
    if (GetFileAttributesW(api->mod_dir) == INVALID_FILE_ATTRIBUTES) return 11;
    void *k = api->find_class("Assembly-CSharp", "Game", "Known");
    if (!k || api->find_class("Assembly-CSharp", "Game", "Nope")) return 12;
    void *m = api->find_method(k, "Update", 0);
    if (!m || api->find_method(k, "Nope", 0) || api->find_method(NULL, "Update", 0)) return 13;
    if (api->field_offset(k, "_speed") != 24 || api->field_offset(k, "_nope") != -1) return 14;
    if (!api->method_pointer(m) || api->method_pointer(NULL)) return 15;
    if (api->create_hook(m, detour, (void **)&g_orig) != QCMOD_OK || !g_orig) return 16;
    if (api->create_hook(m, detour, (void **)&g_orig) != QCMOD_HOOK_TAKEN) return 17;
    if (api->create_hook(m, NULL, (void **)&g_orig) != QCMOD_BAD_ARGUMENT) return 18;
    if (api->is_host() != 1 || api->is_connected() != 1) return 19;
    HANDLE t = CreateThread(NULL, 0, other_thread, NULL, 0, NULL);
    DWORD rc = 0;
    WaitForSingleObject(t, INFINITE);
    GetExitCodeThread(t, &rc);
    if (g_from_thread || rc != QCMOD_WRONG_THREAD) return 20;
    if (api->on_frame(frame) != QCMOD_OK) return 21;
    return strcmp(mode, "fail") ? 0 : 7;
}

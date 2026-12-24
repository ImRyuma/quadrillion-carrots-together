// Jumps three times as high: finds a class, a field and a method of the game, and hooks the method.
#include "qcmod.h"

// void PlayerCharacter.Jump(): the object comes first, IL2CPP's own argument last.
typedef void (*jump_t)(char *player, const void *method);

static jump_t g_original;
static int g_height; // where PlayerCharacter.JumpHeight is in the object
static float g_set;  // what we made of it

static void jump(char *player, const void *method) {
    float *height = (float *)(player + g_height);
    // Anything but our own value is the game's: a world that was just loaded, or an upgrade.
    if (*height != g_set) g_set = *height *= 3;
    g_original(player, method);
}

QCMOD_EXPORT int qcmod_init(const QcModApi *api) {
    if (api->version < 1) return 1;
    void *player = api->find_class("Assembly-CSharp", "QuadrillionCarrots", "PlayerCharacter");
    if (!player) return 2;
    g_height = api->field_offset(player, "JumpHeight");
    void *method = api->find_method(player, "Jump", 0);
    if (g_height < 0 || !method) return 3;
    if (api->create_hook(method, (void *)jump, (void **)&g_original) != QCMOD_OK) return 4;
    api->log("higher jumps");
    return 0;
}

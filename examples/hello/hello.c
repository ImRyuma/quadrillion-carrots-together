// The smallest useful mod: logs a line, then counts frames.
#include <stdio.h>
#include "../qcmod.h"

static const QcModApi *g_api;
static unsigned g_frames;

static void on_frame(void) {
    if (++g_frames % 600) return;
    char line[64];
    snprintf(line, sizeof line, "%u frames", g_frames);
    g_api->log(line);
}

QCMOD_EXPORT int qcmod_init(const QcModApi *api) {
    if (api->version < 1) return 1;
    g_api = api;
    api->log("hello from a mod");
    return api->on_frame(on_frame);
}

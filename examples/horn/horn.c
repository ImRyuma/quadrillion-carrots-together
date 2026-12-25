// A mod that talks to itself in the others' games: G honks, and everyone hears it where that player stands. Typing /honks
// in the chat says how often you did, also last week: the number is kept in the mod's data folder.
#define _CRT_SECURE_NO_WARNINGS
#include <stdio.h>
#include <string.h>
#include "qcmod.h"

static const QcModApi *g_api;
static int g_honks;

static FILE *open_count(const wchar_t *mode) {
    wchar_t path[400];
    return _snwprintf(path, 400, L"%ls\\honks.txt", g_api->data_dir) > 0 ? _wfopen(path, mode) : NULL;
}

static void honk(int player) {
    float at[3];
    if (g_api->player_position(player, at, NULL) == QCMOD_OK) g_api->play_sound(g_api, "files/horn.wav", 1, at);
}

static void on_key(int key, int down) {
    (void)key;
    if (!down) return;
    int me = g_api->my_id();
    honk(me < 0 ? 0 : me);            // alone, you are player 0 too
    g_api->send(g_api, -1, "honk", 4); // does nothing when nobody is connected
    g_honks++;
    FILE *f = open_count(L"w");
    if (f) { fprintf(f, "%d", g_honks); fclose(f); }
}

// From another PC: look at what it is before using it.
static void on_message(int from, const void *data, int size) {
    if (size != 4 || memcmp(data, "honk", 4)) return;
    char name[64], line[100];
    g_api->player_name(from, name, sizeof name);
    snprintf(line, sizeof line, "%s honks!", name);
    g_api->show_text(g_api, line);
    honk(from);
}

static int on_chat(int from, const char *text) {
    if (from != g_api->my_id() || strcmp(text, "/honks")) return 0;
    char line[64];
    snprintf(line, sizeof line, "You honked %d times.", g_honks);
    g_api->show_text(g_api, line);
    return 1; // not a message for the others
}

QCMOD_EXPORT int qcmod_init(const QcModApi *api) {
    if (api->version < 2) return 2;
    g_api = api;
    FILE *f = open_count(L"r");
    if (f) { if (fscanf(f, "%d", &g_honks) != 1) g_honks = 0; fclose(f); }
    int rc = api->on_key(api, 'G', on_key);
    if (!rc) rc = api->on_message(api, on_message);
    if (!rc) rc = api->on_chat(api, on_chat);
    return rc;
}

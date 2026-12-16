/* EternalOS forwarder: the tile of one DS/DSi/.3dsx game on 3DS HOME. Opened, it asks sysbridge to start that game and waits to be stopped by the switch.
 * One template, many tiles: games/forwarder.py patches the 32-byte marker below (game id, mode), the title id and the SMDH per game; docs/forwarders.md.
 * Request: {"cmd":"mode.switch","mode":"ds|dsi|3ds|retro","game":"<index id>","origin":"3ds"}. The origin makes the game's HOME/Close come back to 3DS HOME (docs D5). */
#include <3ds.h>
#include <stdio.h>
#include <string.h>

#include "sbproto.h"
#include "sbtransport.h"
#include "transport_eternalos.h"

/* Patched per game: "DSFWD001" + 16 hex digits of the game id + the mode, NUL padded to 8. Unpatched it is all '?': the app then says so and exits.
 * volatile + used: the compiler must keep exactly one copy in .code, where games/forwarder.py looks for it (tests/unit/test_games_forwarder.py keeps the two in step). */
__attribute__((used)) static volatile const char slot[] = "DSFWD001????????????????????????";

#define WAIT_OPEN_MS 8000
#define WAIT_SWITCH_MS 20000

static int hex16(const char *s)
{
    for (int i = 0; i < 16; i++)
        if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'a' && s[i] <= 'f'))) return 0;
    return 1;
}

static void hold(const char *what)
{
    printf("\n%s\n\nPress START to go back to HOME.\n", what);
    while (aptMainLoop()) {
        hidScanInput();
        if (hidKeysDown() & (KEY_START | KEY_B | KEY_A)) break;
        gfxFlushBuffers();
        gfxSwapBuffers();
        gspWaitForVBlank();
    }
}

int main(void)
{
    char id[17], mode[9], req[256], reply[SB_REPLY_MAX];
    sb_transport tr;
    sb_req r;
    int len, sent = 0;
    u64 t0;

    gfxInitDefault();
    consoleInit(GFX_TOP, NULL);
    for (int i = 0; i < 16; i++) id[i] = slot[8 + i];
    id[16] = 0;
    for (int i = 0; i < 8; i++) mode[i] = slot[24 + i];
    mode[8] = 0;
    if (!hex16(id) || (strcmp(mode, "ds") && strcmp(mode, "dsi") && strcmp(mode, "3ds") && strcmp(mode, "retro"))) {
        hold("This EternalOS tile is not set up.");
        gfxExit();
        return 0;
    }
    printf("EternalOS\n\nStarting your game...\n");
    eternalos_transport_start();
    t0 = osGetTime();
    tr = eternalos_transport();
    while (aptMainLoop()) {
        int st = eternalos_transport_state();
        u64 now = osGetTime();
        if (!sent && st == 1) {
            sb_req_begin(&r, req, sizeof req, 1, "mode.switch");
            sb_req_str(&r, "mode", mode);
            sb_req_str(&r, "game", id);
            sb_req_str(&r, "origin", "3ds");
            len = sb_req_end(&r);
            if (len < 0 || tr.roundtrip(tr.ctx, req, (size_t)len, reply, sizeof reply) || !sb_reply_ok(reply)) {
                char err[32] = "";
                if (len >= 0) sb_reply_error(reply, err, sizeof err);
                if (!strcmp(err, "bios_missing")) hold("This console needs its BIOS file.\nAdd it with EternalOS Connect.");
                else hold("Could not start this game.\nIt may have been removed from the card.");
                break;
            }
            sent = 1;
            t0 = now;                        /* the switch stops this app; reaching the timeout means it did not happen */
        } else if (!sent && (st == 2 || now - t0 > WAIT_OPEN_MS)) {
            hold("EternalOS is not ready. Try again in a moment.");
            break;
        } else if (sent && now - t0 > WAIT_SWITCH_MS) {
            hold("The game did not start.");
            break;
        }
        gfxFlushBuffers();
        gfxSwapBuffers();
        gspWaitForVBlank();
    }
    eternalos_transport_close();
    gfxExit();
    return 0;
}

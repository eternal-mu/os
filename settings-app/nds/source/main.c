/* DS / DSi settings applet, libnds side: two bitmap screens, the pad, the stylus and the clock. Everything else is ui.c.
 * Built twice (build.sh): DS look and DSi look, same code. -DSELFTEST runs ui_selftest() instead of waiting for input. */
#include <nds.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#include "transport_melonds.h"
#include "ui.h"

static UI ui;
static uint16_t topfb[GW * GH], botfb[GW * GH];

static void show(void)
{
    ui_draw_top(&ui, topfb);
    ui_draw_bottom(&ui, botfb);
    DC_FlushRange(topfb, sizeof topfb);
    DC_FlushRange(botfb, sizeof botfb);
    dmaCopy(topfb, VRAM_A, sizeof topfb);
    dmaCopy(botfb, BG_GFX_SUB, sizeof botfb);
    ui.dirty = 0;
}

static void tick_clock(void)
{
    static int last = -1;
    time_t now = time(NULL);
    struct tm *t = localtime(&now);
    if (t && t->tm_min != last) {
        last = t->tm_min;
        snprintf(ui.clock, sizeof ui.clock, "%02d/%02d %02d:%02d", t->tm_mon + 1, t->tm_mday, t->tm_hour, t->tm_min);
        ui.dirty = 1;
    }
}

int main(void)
{
    powerOn(POWER_ALL);
    videoSetMode(MODE_FB0);
    vramSetBankA(VRAM_A_LCD);
    videoSetModeSub(MODE_5_2D | DISPLAY_BG3_ACTIVE);
    vramSetBankC(VRAM_C_SUB_BG);
    REG_BG3CNT_SUB = BG_BMP16_256x256 | BG_BMP_BASE(0);
    REG_BG3PA_SUB = 1 << 8, REG_BG3PB_SUB = 0, REG_BG3PC_SUB = 0, REG_BG3PD_SUB = 1 << 8, REG_BG3X_SUB = 0, REG_BG3Y_SUB = 0;
    keysSetRepeat(15, 5);

#ifdef DSI_LOOK
    ui_init(&ui, melonds_transport(), 1);
#else
    ui_init(&ui, melonds_transport(), 0);
#endif
    tick_clock();
    show();
#ifdef SELFTEST
    {
        int bad = ui_selftest(&ui);
        ui_goto(&ui, 0, -1);
        snprintf(ui.clock, sizeof ui.clock, bad ? "SELFTEST FAIL %d" : "SELFTEST ok", bad);
        show();
    }
    for (;;) swiWaitForVBlank();
#else
    for (;;) {
        static unsigned frames;
        int down;
        touchPosition tp;
        swiWaitForVBlank();
        scanKeys();
        down = keysDownRepeat();
        if (!ui.quit) {
            if (down & KEY_UP) ui_key(&ui, K_UP, 0, 0);
            if (down & KEY_DOWN) ui_key(&ui, K_DOWN, 0, 0);
            if (down & KEY_LEFT) ui_key(&ui, K_LEFT, 0, 0);
            if (down & KEY_RIGHT) ui_key(&ui, K_RIGHT, 0, 0);
            if (down & KEY_L) ui_key(&ui, K_L, 0, 0);
            if (down & KEY_R) ui_key(&ui, K_R, 0, 0);
            if (keysDown() & KEY_A) ui_key(&ui, K_A, 0, 0);
            if (keysDown() & KEY_B) ui_key(&ui, K_B, 0, 0);
            if (keysDown() & KEY_TOUCH) {
                touchRead(&tp);
                ui_key(&ui, K_TOUCH, tp.px, tp.py);
            }
        }
        tick_clock();
        if (++frames % 15 == 0 && !ui.quit && (ui.model.conf_on || frames % 60 == 0)) ui_poll(&ui);   /* update progress or theme, about once a second; a request held for the chord on the device, four times a second */
        if (ui.dirty) show();
    }
#endif
    return 0;
}

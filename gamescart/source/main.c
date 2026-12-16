/* EternalOS Games cart, libnds side: two bitmap screens, the pad, the stylus and the clock. Everything else is cart.c / gmodel.c.
 * Built twice (build.sh): DS (lists DS games) and DSi (-DDSI_LOOK: lists DS and DSi games, the DSi Menu's "All games"). Same loop as settings-app/nds/source/main.c. */
#include <nds.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#include "cart.h"
#include "transport_melonds.h"

static Cart cart;
static uint16_t topfb[GW * GH], botfb[GW * GH];

static void show(void)
{
    cart_draw_top(&cart, topfb);
    cart_draw_bottom(&cart, botfb);
    DC_FlushRange(topfb, sizeof topfb);
    DC_FlushRange(botfb, sizeof botfb);
    dmaCopy(topfb, VRAM_A, sizeof topfb);
    dmaCopy(botfb, BG_GFX_SUB, sizeof botfb);
    cart.dirty = 0;
}

static void tick_clock(void)
{
    static int last = -1;
    time_t now = time(NULL);
    struct tm *t = localtime(&now);
    if (t && t->tm_min != last) {
        last = t->tm_min;
        snprintf(cart.clock, sizeof cart.clock, "%02d/%02d %02d:%02d", t->tm_mon + 1, t->tm_mday, t->tm_hour, t->tm_min);
        cart.dirty = 1;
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
    cart_init(&cart, melonds_transport(), 1);
#else
    cart_init(&cart, melonds_transport(), 0);
#endif
    tick_clock();
    show();
    for (;;) {
        int down;
        touchPosition tp;
        swiWaitForVBlank();
        scanKeys();
        down = keysDownRepeat();
        if (!cart.quit) {
            if (down & KEY_UP) cart_key(&cart, C_UP, 0, 0);
            if (down & KEY_DOWN) cart_key(&cart, C_DOWN, 0, 0);
            if (down & KEY_L) cart_key(&cart, C_L, 0, 0);
            if (down & KEY_R) cart_key(&cart, C_R, 0, 0);
            if (keysDown() & KEY_A) cart_key(&cart, C_A, 0, 0);
            if (keysDown() & KEY_B) cart_key(&cart, C_B, 0, 0);
            if (keysDown() & KEY_TOUCH) {
                touchRead(&tp);
                cart_key(&cart, C_TOUCH, tp.px, tp.py);
            }
        }
        tick_clock();
        if (cart.dirty) show();
    }
    return 0;
}

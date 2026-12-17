/* ds-os DS/DSi settings applets: the screens, navigation and input handling (portable C99; the DS main.c and the host tests both drive it).
 * Look and layout numbers follow mockups/ds-shared/dsx.js. All data comes from the shared page engine (model.c) over an sb_transport. */
#ifndef ETERNALOS_UI_H
#define ETERNALOS_UI_H
#include <stdint.h>

#include "gfx.h"
#include "model.h"

typedef enum { K_UP, K_DOWN, K_LEFT, K_RIGHT, K_A, K_B, K_L, K_R, K_TOUCH } UiKey;

/* one help line per row of every page, generated beside the pages (pages_ds_gen.c) */
extern const char *const *const sb_help[];

#define UI_STACK 4
#define UI_TEXT 1200

#define NHOMES 5            /* 3ds, ds, dsi, hb (3DS apps), twilight: the homes the Switch page can list */
typedef struct { int page, sel, pending, moved, row; } UiFrame;
typedef struct {
    sb_model model;
    int dsi, light, quit, dirty;
    char home_on[NHOMES];  /* 3ds, ds, dsi, hb, twilight (HOME_IDS): is that home on (homes.status); read when the switch page opens */
    UiFrame st[UI_STACK];
    int sp;
    char sys[8], cur[16], version[40], clock[24];
    struct { int on, top, cancel, what, arg; char text[UI_TEXT]; } modal;
} UI;

/* `dsi` picks the look (0 = DS, 1 = DSi). Connects to sysbridge; returns 0 when it answered. */
int ui_init(UI *u, sb_transport tr, int dsi);
/* Polls an active update, otherwise re-reads the system theme (ui.appearance), which another applet or the overlay may have changed under an open applet; call about once a second.
 * 1 = it changed (the applet is marked dirty). A failed theme read changes nothing. */
int ui_poll(UI *u);
/* One input. For K_TOUCH, (x,y) is the stylus position on the lower screen. */
void ui_key(UI *u, UiKey k, int x, int y);
void ui_draw_top(const UI *u, uint16_t *fb);
void ui_draw_bottom(const UI *u, uint16_t *fb);
/* Test hooks: how many pages the home has, and a jump straight to a page (for screenshots). */
void ui_goto(UI *u, int home_item, int sel);
int ui_item_for_page(int page);              /* the home tile that opens sb_pages[page] */
/* Self-test (the -DSELFTEST build, VM test): on every page, sets each store key to a different value through the UI the way a user would.
 * Returns the number of keys that did not take (0 = all did). */
int ui_selftest(UI *u);
#endif

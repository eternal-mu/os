/* EternalOS Games cart: screens and input (portable C99; the DS main.c and the host tests both drive it). Look and theme are the settings applet's
 * (settings-app/nds/source: gfx, theme.h, widgets); the list itself is gmodel.c. */
#ifndef ETERNALOS_CART_H
#define ETERNALOS_CART_H
#include <stdint.h>

#include "gfx.h"
#include "gmodel.h"

typedef enum { C_UP, C_DOWN, C_LEFT, C_RIGHT, C_A, C_B, C_L, C_R, C_TOUCH } CartKey;

#define CART_LIST_Y 4        /* the list's top on the lower screen */
#define CART_LIST_H 160      /* and its height (the tab strip starts at 168) */

typedef struct {
    GmModel gm;
    int dsi, light, quit, dirty, starting;
    char sys[8], clock[24];
    struct { int on; char text[120]; } modal;
} Cart;

/* `dsi` picks the look and what is listed (0 = DS games, 1 = DS and DSi). Connects to sysbridge and loads the list; returns 0 when it answered. */
int cart_init(Cart *c, sb_transport tr, int dsi);
/* One input. For C_TOUCH, (x,y) is the stylus position on the lower screen. */
void cart_key(Cart *c, CartKey k, int x, int y);
void cart_draw_top(const Cart *c, uint16_t *fb);
void cart_draw_bottom(const Cart *c, uint16_t *fb);
#endif

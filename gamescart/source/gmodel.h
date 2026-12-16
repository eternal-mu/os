/* EternalOS Games cart: the list model (portable C99; the DS main.c and the host tests both drive it). It asks sysbridge for the games the system can run
 * (games.list, games.icon), keeps them sorted in two sections (games, then homebrew) and answers the list questions: which rows, where the selection
 * is, what to scroll to. No drawing here: cart.c draws what this says. Protocol: docs/sysbridge-api.md, "games.list". */
#ifndef ETERNALOS_GMODEL_H
#define ETERNALOS_GMODEL_H
#include <stdint.h>

#include "sbtransport.h"

#define GM_MAX 400          /* games kept (sorted order); more are counted in `total` but not shown */
#define GM_TITLE 56
#define GM_ICONS 16         /* icons cached (a screen shows 5) */
#define GM_PAGE 30          /* games asked per games.list call (sysbridge stops short of the mailbox size) */
#define GM_HEADER_H 16      /* row heights in pixels: a section header, a game */
#define GM_GAME_H 38

typedef struct { char id[20]; char title[GM_TITLE]; int homebrew; long played; } GmGame;
typedef struct { uint16_t pal[16]; uint8_t px[512]; } GmIcon;
typedef struct { int game, have, stamp; GmIcon ic; } GmSlot;   /* have 0 = the game has no icon (asked once) */
typedef enum { GM_NOSERVICE, GM_EMPTY, GM_READY } GmState;
typedef struct { int is_game, game, section; } GmRow;           /* header: section 0 "Games" / 1 "Homebrew"; game: index into g[] */

typedef struct {
    sb_transport tr;
    int next_id, dsi, state, total, n, calls;
    int sel, top;                    /* sel = game index (-1 when none); top = first row drawn */
    char rep[8300], obj[700];
    GmGame g[GM_MAX];
    GmSlot slot[GM_ICONS];
    int tick;
} GmModel;

/* dsi 0 lists DS games, dsi 1 lists DS and DSi games. */
void gm_init(GmModel *m, sb_transport tr, int dsi);
/* Fetches every page and sorts. Returns 0 when sysbridge answered (state READY or EMPTY), else -1 (state NOSERVICE). */
int gm_load(GmModel *m);
/* settings.get ui.appearance: 1 = light. */
int gm_light(GmModel *m);

int gm_nrows(const GmModel *m);
GmRow gm_row(const GmModel *m, int r);
int gm_row_of_game(const GmModel *m, int game);
int gm_row_h(const GmModel *m, int r);
int gm_ngames(const GmModel *m, int homebrew);   /* games in a section */

/* Selection: moves by `d` games (clamped, headers skipped); gm_page moves by what a screen holds; both keep sel visible in a list `listh` px tall. */
void gm_move(GmModel *m, int d, int listh);
void gm_page(GmModel *m, int dir, int listh);
void gm_select(GmModel *m, int game, int listh);
/* Scrolls so the selected game (and its section header when it is the section's first) is fully inside listh pixels. */
void gm_fix_scroll(GmModel *m, int listh);
/* Row layout for drawing/hit-testing: the y of row r (relative to the list top) given m->top; -1 when it does not fit inside listh. */
int gm_row_y(const GmModel *m, int r, int listh);
int gm_row_at(const GmModel *m, int y, int listh);   /* the row under y, or -1 */
int gm_can_scroll_up(const GmModel *m);
int gm_can_scroll_down(const GmModel *m, int listh);

/* Icons: fetches (games.icon) any that the rows in view and the selection need and are not cached. gm_icon returns NULL when there is none. */
void gm_need_icons(GmModel *m, int listh);
const GmIcon *gm_icon(GmModel *m, int game);

/* mode.switch {mode ds|dsi, game id, origin dscart|dsicart}. 0 when sysbridge accepted (the session is about to replace this app), else -1. */
int gm_launch(GmModel *m, int game);
/* applet.open: the settings applet. 0 when accepted. */
int gm_open_settings(GmModel *m);
#endif

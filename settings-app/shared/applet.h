#ifndef ETERNALOS_APPLET_H
#define ETERNALOS_APPLET_H
#include "model.h"
#include <stdint.h>

typedef enum { MOVE, OK, BACK, ON, OFF, OPEN, ERROR_CUE, TICK } Cue;
typedef enum { UP, DOWN, LEFT, RIGHT, ACCEPT, CANCEL, TOUCH } Input;
enum { HOME = -1, UPDATES, OVERLAY, SCREEN, RESOLUTION, REPORT, DEVELOPER, ABOUT, CRASHES, SWITCH, CONNECT, CLASSIC };
enum { APP_FOCUS_PAD = 6, APP_CONTENT_BOTTOM = 214, APP_CARD_MARGIN = APP_FOCUS_PAD + 2 };
/* The list layout, set once for every page: rows are APP_ROW_H tall on an APP_ROW_PITCH grid, APP_LIST_ROWS visible between the top margin and
 * the tab strip; a page with more rows scrolls (never squeezes), a page with a hero button first (Updates, Report) shows
 * APP_HERO_LIST_ROWS rows under it. A row outside the window has an empty box. */
enum { APP_LIST_X = 32, APP_LIST_W = 256, APP_ROW_H = 30, APP_ROW_PITCH = 36, APP_LIST_TOP = 14, APP_LIST_ROWS = 5, APP_LIST_BOTTOM = APP_CONTENT_BOTTOM - APP_FOCUS_PAD,
       APP_HERO_Y = 14, APP_HERO_H = 58, APP_HERO_LIST_TOP = 82, APP_HERO_LIST_ROWS = 3 };
typedef struct { int x,y,w,h; } Box;
typedef struct { int x,y,w,h; } Sprite;
typedef struct {
    uint32_t bg,surface,secondary,ink,soft,dim,icon,violet,lilac,tab,tabInk,white;
} Palette;
typedef struct {
    sb_model model;
    void (*play)(Cue);
    int page, home, row, choice, pending, moved, light, quit, offline;
    unsigned theme_at;         /* app_tick: when the system theme was last read (ms) */
    unsigned conf_at;          /* app_tick: when a held confirmation (SR-06) was last asked about (ms) */
    int scroll, scroll_page;   /* first visible list row (after the hero row, if any); the window follows the focus */
    char version[64], path[256];
    const char *message, *long_message;
    int confirm, install;
} Applet;
typedef struct {
    const char *label, *description;  /* a menu entry can inherit its label from the page model */
    int model_row;
} Item;

void app_start(Applet *a, sb_transport tr, sb_ui ui, void (*play)(Cue));
/* The service is opened off the UI thread (stock Azahar suspends the caller of an absent service forever), so the app starts in
 * a "connecting" state and app_poll_service() moves it on: state 0 = still opening, 1 = open, 2 = refused. After
 * APP_SERVICE_WAIT_MS of 0 it shows the "Settings service not available" page, where Close / B / A exit. Returns 1 when connected. */
#define APP_SERVICE_WAIT_MS 2000
enum { APP_ONLINE, APP_CONNECTING, APP_UNAVAILABLE };
void app_connecting(Applet *a, void (*play)(Cue));
int app_poll_service(Applet *a, int state, unsigned elapsed_ms, sb_transport tr, sb_ui ui);
/* The system theme (ui.appearance) is read when the applet starts and again every APP_THEME_POLL_MS while it runs, so a change made elsewhere (the
 * quick overlay, another applet) restyles an open applet within about a second. Call it every frame with a millisecond clock. 1 = the theme changed. */
#define APP_THEME_POLL_MS 1000
/* A request the device holds for the chord (the SSH password, SSH or adb on; sbm_poll_confirm) is asked about every APP_CONFIRM_POLL_MS. */
#define APP_CONFIRM_POLL_MS 300
int app_tick(Applet *a, unsigned now_ms);
void app_slider(sb_model *m, int row, int dir, void (*play)(Cue));
void app_input(Applet *a, Input key, int x, int y);
int app_count(const Applet *a);
Item app_item(const Applet *a, int index);
int app_disabled(const Applet *a, int index);
const char *app_option(const Applet *a, int i);
Box app_box(const Applet *a, int i);
/* The visible slice of the list page: the item index of its first row, how many rows show, and how many rows the page has after the hero. 0 rows = not a list. */
int app_window(const Applet *a, int *first, int *total);
const char *app_next_text(const char *text);
/* Whether list row i's label and the value `v` both fit its row without the value being cut to an ellipsis. */
int app_row_fits(const Applet *a, int i, const char *v);
void app_draw(const Applet *a, const char *clock, int battery, int signal);
void begin_screen(int bottom, uint32_t bg);
void blit(Sprite sprite, Box dest, uint32_t tint);
void overflow(const char *label);
#endif

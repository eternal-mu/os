#ifndef ETERNALOS_APPLET_H
#define ETERNALOS_APPLET_H
#include "model.h"
#include <stdint.h>

typedef enum { MOVE, OK, BACK, ON, OFF, OPEN, ERROR_CUE, TICK } Cue;
typedef enum { UP, DOWN, LEFT, RIGHT, ACCEPT, CANCEL, TOUCH } Input;
enum { HOME = -1, UPDATES, OVERLAY, SCREEN, RESOLUTION, REPORT, DEVELOPER, ABOUT, CRASHES, SWITCH, CONNECT, CLASSIC };
typedef struct { int x,y,w,h; } Box;
typedef struct { int x,y,w,h; } Sprite;
typedef struct {
    uint32_t bg,surface,secondary,ink,soft,dim,icon,violet,lilac,tab,tabInk,white;
} Palette;
typedef struct {
    sb_model model;
    void (*play)(Cue);
    int page, home, row, choice, pending, moved, light, quit, offline;
    char version[64], path[256];
    const char *message, *long_message;
    int confirm, install;
} Applet;
typedef struct {
    const char *label, *description;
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
void app_slider(sb_model *m, int row, int dir, void (*play)(Cue));
void app_input(Applet *a, Input key, int x, int y);
int app_count(const Applet *a);
Item app_item(const Applet *a, int index);
int app_disabled(const Applet *a, int index);
const char *app_option(const Applet *a, int i);
Box app_box(const Applet *a, int i);
const char *app_next_text(const char *text);
void app_draw(const Applet *a, const char *clock, int battery, int signal);
void begin_screen(int bottom, uint32_t bg);
void blit(Sprite sprite, Box dest, uint32_t tint);
void overflow(const char *label);
#endif

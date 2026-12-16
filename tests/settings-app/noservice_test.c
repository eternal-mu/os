/* The app must never hang or stay black when eos:sb is absent (stock Azahar suspends the opener forever).
 * Covers the shared state machine the 3DS main loop drives: connecting -> unavailable page -> Close/B/A/touch exit. */
#include <stdio.h>
#include <string.h>

#include "applet.h"

static int fails;
#define CHECK(c) do { if (!(c)) { printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #c); fails++; } } while (0)

static Cue cues[32];
static int played, frames, bottom_tabs;
static void record(Cue c) { if (played < 32) cues[played++] = c; }
void overflow(const char *label) { printf("FAIL overflow: %s\n", label); fails++; }
void begin_screen(int bottom, uint32_t bg) { (void)bg; frames++; (void)bottom; }
void blit(Sprite s, Box d, uint32_t t) { (void)t; CHECK(s.x >= 0 && s.y >= 0 && s.x + s.w <= 1024 && s.y + s.h <= 512 && d.w > 0 && d.h > 0); bottom_tabs++; }

static int dead(void *ctx, const char *req, size_t n, char *reply, size_t cap) { (void)ctx; (void)req; (void)n; (void)reply; (void)cap; return 1; }
static int garbage(void *ctx, const char *req, size_t n, char *reply, size_t cap) { (void)ctx; (void)req; (void)n; snprintf(reply, cap, "nope"); return 0; }
static const sb_ui ui = { NULL, NULL, NULL };

static void draw(Applet *a) { int f = frames; app_draw(a, "01/01 (Thu)  12:00", 3, 4); CHECK(frames == f + 2); }

static void reset(void) { played = 0; }

static void unavailable_then_exit(Applet *a, Input key, int x, int y)
{
    CHECK(a->offline == APP_UNAVAILABLE && a->message && strstr(a->message, "not"));
    draw(a);
    app_input(a, UP, 0, 0);          /* navigation keys do nothing */
    app_input(a, TOUCH, 10, 100);    /* touch outside the Close tab does nothing */
    CHECK(!a->quit);
    app_input(a, key, x, y);
    CHECK(a->quit && cues[played - 1] == BACK);
}

int main(void)
{
    static Applet a;
    Input keys[] = { CANCEL, ACCEPT, TOUCH };

    for (int k = 0; k < 3; k++) {
        /* absent service: the opener never answers, so state stays 0 until the wait runs out */
        reset();
        app_connecting(&a, record);
        CHECK(a.offline == APP_CONNECTING && !a.quit);
        draw(&a);
        CHECK(app_poll_service(&a, 0, 0, (sb_transport){ dead, NULL }, ui) == 0 && a.offline == APP_CONNECTING);
        CHECK(app_poll_service(&a, 0, APP_SERVICE_WAIT_MS - 1, (sb_transport){ dead, NULL }, ui) == 0 && a.offline == APP_CONNECTING);
        app_input(&a, UP, 0, 0);
        CHECK(!a.quit);
        app_input(&a, CANCEL, 0, 0);  /* B closes even while still connecting */
        CHECK(a.quit);
        a.quit = 0;
        CHECK(app_poll_service(&a, 0, APP_SERVICE_WAIT_MS, (sb_transport){ dead, NULL }, ui) == 0);
        CHECK(cues[played - 1] == ERROR_CUE);
        unavailable_then_exit(&a, keys[k], 100, 230);
    }

    /* the opener reports a failure at once */
    reset();
    app_connecting(&a, record);
    CHECK(app_poll_service(&a, 2, 5, (sb_transport){ dead, NULL }, ui) == 0 && a.offline == APP_UNAVAILABLE);
    draw(&a);

    /* the service opened but answers nonsense or nothing: same page, never stuck on "connecting" */
    reset();
    app_connecting(&a, record);
    CHECK(app_poll_service(&a, 1, 5, (sb_transport){ dead, NULL }, ui) == 0 && a.offline == APP_UNAVAILABLE);
    reset();
    app_connecting(&a, record);
    CHECK(app_poll_service(&a, 1, 5, (sb_transport){ garbage, NULL }, ui) == 0 && a.offline == APP_UNAVAILABLE);
    draw(&a);
    app_input(&a, CANCEL, 0, 0);
    CHECK(a.quit);

    /* polling after the page is up never changes it */
    CHECK(app_poll_service(&a, 1, 99999, (sb_transport){ dead, NULL }, ui) == 0 && a.offline == APP_UNAVAILABLE);

    printf("noservice: %s\n", fails ? "FAILED" : "ok");
    return fails != 0;
}

/* The 3DS applet's list layout: every page's rows sit on one grid (height, pitch, margins), none touches the tab strip or another row, a page
 * with more rows than fit scrolls with the focus, and touch can scroll it. Needs no sysbridge: layout depends on the page and the focus only. */
#include <stdio.h>
#include <string.h>
#include "applet.h"

typedef struct { Sprite rect; float advance; } Glyph;
#include "atlas_gen.h"

static int fails, runs;
#define CHECK(c, ...) do { runs++; if (!(c)) { fails++; printf("FAIL %s:%d ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)
void overflow(const char *label) { printf("FAIL overflow: %s\n", label); fails++; }
static int lower, glyph_y = -1, glyph_count, card_slices;
static Box card_bounds, glow_bounds;
static char rendered_label[64];

static void include_box(Box *bounds, Box b)
{
    if (!bounds->w) { *bounds = b; return; }
    int right = bounds->x + bounds->w, bottom = bounds->y + bounds->h;
    if (b.x + b.w > right) right = b.x + b.w;
    if (b.y + b.h > bottom) bottom = b.y + b.h;
    if (b.x < bounds->x) bounds->x = b.x;
    if (b.y < bounds->y) bounds->y = b.y;
    bounds->w = right - bounds->x;
    bounds->h = bottom - bounds->y;
}

void begin_screen(int bottom, uint32_t bg) { (void)bg; lower = bottom; }
void blit(Sprite s, Box d, uint32_t t)
{
    if (!lower) return;
    if (t >> 24 == 0x12) include_box(&glow_bounds, d);
    if (card_slices < 9 && s.x >= card.x && s.y >= card.y &&
        s.x + s.w <= card.x + card.w && s.y + s.h <= card.y + card.h) {
        card_slices++;
        include_box(&card_bounds, d);
    }
    if (d.y + s.h / 2 != glyph_y) return;
    for (int i = 0; i < 96 && glyph_count < (int)sizeof rendered_label - 1; i++) {
        Sprite g = glyphs[UI][i].rect;
        if (g.x == s.x && g.y == s.y && g.w == s.w && g.h == s.h) {
            rendered_label[glyph_count++] = i + 32;
            rendered_label[glyph_count] = 0;
        }
    }
}
static void play(Cue c) { (void)c; }

static Applet a;
static void open_page(int page) { memset(&a, 0, sizeof a); a.page = page; a.play = play; }

/* The page's list pages, with the kind of hero each has. */
static const int LISTS[] = {UPDATES, OVERLAY, SCREEN, REPORT, DEVELOPER, ABOUT, CRASHES, CONNECT, CLASSIC};
static int inside(Box b, Box c)
{
    return b.w > 0 && b.x >= c.x && b.y >= c.y &&
           b.x + b.w <= c.x + c.w && b.y + b.h <= c.y + c.h;
}

static void draw_focus(void)
{
    card_bounds = glow_bounds = (Box){0};
    card_slices = 0;
    app_draw(&a, "10:42", 3, 4);
    if (a.message) {
        CHECK(!glow_bounds.w, "page %d: a message leaves a row focus ring visible", a.page);
        return;
    }
    int i = a.page == HOME ? a.home : a.choice ? a.pending : a.row;
    CHECK(inside(glow_bounds, (Box){0, 0, 320, 214}),
          "page %d choice %d focus %d: ring (%d,%d %dx%d) crosses the screen or Back strip",
          a.page, a.choice, i, glow_bounds.x, glow_bounds.y, glow_bounds.w, glow_bounds.h);
    if (a.page != HOME && (a.choice || !((a.page == UPDATES || a.page == REPORT) && i == 0)))
        CHECK(inside(glow_bounds, card_bounds), "page %d choice %d focus %d (scroll %d): ring crosses the list card",
              a.page, a.choice, i, a.scroll);
}

static void focus_states(void)
{
    for (int page = HOME; page <= CLASSIC; page++) {
        open_page(page);
        for (int i = 0; i < 7 && page == HOME; i++) { a.home = i; draw_focus(); }
        if (page == HOME) {
            app_input(&a, CANCEL, 0, 0);
            draw_focus();
            continue;
        }
        if (page == OVERLAY) strcpy(a.model.values[0], "On");
        for (int i = 0, n = app_count(&a); i < n; i++) {
            if (i) app_input(&a, DOWN, 0, 0);
            int row = app_item(&a, i).model_row;
            const sb_row *r = &sb_pages[page].rows[row];
            draw_focus();
            if (page == SWITCH || !(r->nchoices || r->dyn_choices || r->kind == SB_ROW_TOGGLE ||
                  (r->kind == SB_ROW_SETTING && r->vtype == SB_V_BOOL))) continue;
            Applet list = a;
            if (r->dyn_choices) {
                a.model.ndyn = 8;
                for (int j = 0; j < a.model.ndyn; j++) a.model.dyn_choices[j] = "L + R";
            }
            a.choice = 1;
            a.scroll = a.pending = 0;
            draw_focus();
            for (int option = 1; option < app_count(&a); option++) {
                app_input(&a, DOWN, 0, 0);
                draw_focus();
            }
            a = list;
        }
    }
    app_connecting(&a, play);
    draw_focus();
    app_poll_service(&a, 2, APP_SERVICE_WAIT_MS, (sb_transport){0}, (sb_ui){0});
    draw_focus();
    open_page(UPDATES);
    for (int i = 1; i < app_count(&a); i++) app_input(&a, DOWN, 0, 0);
    Box row = app_box(&a, a.row);
    glyph_y = row.y + row.h / 2;
    draw_focus();
    CHECK(!strcmp(rendered_label, "Update Homebrew Launcher"), "rendered launcher label '%s'", rendered_label);
}

static int hero(int page) { return page == UPDATES || page == REPORT; }

static void page_layout(int page)
{
    int n = app_count(&a), f0 = hero(page), vis = f0 ? APP_HERO_LIST_ROWS : APP_LIST_ROWS, shown = 0, prev_end = -1;
    for (int i = 0; i < n; i++) {
        Box b = app_box(&a, i);
        if (i < f0) {
            CHECK(b.y >= 0 && b.y + b.h <= APP_LIST_BOTTOM - 100 && b.h == APP_HERO_H, "page %d hero box %d,%d %dx%d", page, b.x, b.y, b.w, b.h);
            prev_end = b.y + b.h;
            continue;
        }
        if (!b.h) continue;
        shown++;
        CHECK(b.h == APP_ROW_H && b.w == APP_LIST_W && b.x == APP_LIST_X, "page %d row %d is %dx%d at x=%d, not the shared %dx%d at %d", page, i, b.w, b.h, b.x, APP_LIST_W, APP_ROW_H, APP_LIST_X);
        CHECK(b.y >= 0 && b.y + b.h <= APP_LIST_BOTTOM, "page %d row %d ends at %d, past the %d line above the tab strip", page, i, b.y + b.h, APP_LIST_BOTTOM);
        CHECK(prev_end < 0 || b.y - prev_end >= 4, "page %d row %d is %d px under the row above (needs >= 4)", page, i, b.y - prev_end);
        prev_end = b.y + b.h;
    }
    CHECK(shown <= vis, "page %d shows %d rows, window is %d", page, shown, vis);
    CHECK(shown == (n - f0 < vis ? n - f0 : vis), "page %d shows %d of %d rows", page, shown, n - f0);
}

static void focus_walk(int page)
{
    int n = app_count(&a);
    for (int dir = 0; dir < 2; dir++)
        for (int i = 0; i < n - 1; i++) {
            app_input(&a, dir ? UP : DOWN, 0, 0);
            Box b = app_box(&a, a.row);
            CHECK(b.h == (hero(page) && a.row == 0 ? APP_HERO_H : APP_ROW_H), "page %d: the focused row %d is not drawn (box %dx%d) going %s", page, a.row, b.w, b.h, dir ? "up" : "down");
        }
}

/* Every value a row can show from a fixed list (its choices, On/Off) and the fixed status words of the info rows (their sysbridge replies) fit beside the row's label. */
static void values_fit(int page)
{
    static const char *const status[][2] = {{"Backups", "No backups yet."}, {"Next Report", "Nothing waiting"}, {"Games Found", "No games yet"}, {"Account", "Not signed in"},
        {"Waiting for You", "None"}, {"Waiting to Send", "None"}, {"Needs BIOS", "None"}};
    open_page(page);
    for (int i = 0; i < app_count(&a); i++) {
        Item it = app_item(&a, i);
        if (it.model_row < 0) continue;
        const sb_row *r = &sb_pages[page].rows[it.model_row];
        for (int c = 0; c < r->nchoices; c++) CHECK(app_row_fits(&a, i, r->choice_labels[c]), "page %d '%s': value '%s' does not fit", page, it.label, r->choice_labels[c]);
        if (r->kind == SB_ROW_SETTING && r->vtype == SB_V_BOOL) CHECK(app_row_fits(&a, i, "OFF"), "page %d '%s': OFF does not fit", page, it.label);
        for (unsigned s = 0; s < sizeof status / sizeof *status; s++)
            if (!strcmp(it.label, status[s][0])) CHECK(app_row_fits(&a, i, status[s][1]), "page %d '%s': status '%s' does not fit", page, it.label, status[s][1]);
    }
}

int main(void)
{
    int first_y = -1;
    for (unsigned k = 0; k < sizeof LISTS / sizeof *LISTS; k++) {
        int page = LISTS[k];
        open_page(page);
        page_layout(page);
        if (!hero(page) && app_count(&a) >= APP_LIST_ROWS) {   /* every full list starts on the same line */
            if (first_y < 0) first_y = app_box(&a, 0).y;
            CHECK(app_box(&a, 0).y == first_y && first_y == APP_LIST_TOP, "page %d starts at y=%d, the shared top is %d", page, app_box(&a, 0).y, APP_LIST_TOP);
        }
        values_fit(page);
        open_page(page);
        focus_walk(page);
        /* scrolled to the end, the layout still holds and the last row is on screen */
        for (int i = a.row; i < app_count(&a) - 1; i++) app_input(&a, DOWN, 0, 0);
        page_layout(page);
        Box last = app_box(&a, app_count(&a) - 1);
        CHECK(last.h == APP_ROW_H, "page %d: last row not visible after walking to it", page);
    }
    /* a long choice list (the hotkey list: 8 keys) scrolls in the same 5-row window, never squeezes the rows */
    open_page(OVERLAY);
    a.row = 1; a.choice = 1; a.model.ndyn = 8;
    int shown = 0;
    for (int i = 0; i < 8; i++) { Box b = app_box(&a, i); if (b.h) { shown++; CHECK(b.h >= 27 && b.y + b.h <= APP_LIST_BOTTOM, "choice row %d is %d px tall, ends at %d", i, b.h, b.y + b.h); } }
    CHECK(shown == 5, "8 choices show %d rows, not 5", shown);
    for (int i = 0; i < 7; i++) {
        app_input(&a, DOWN, 0, 0);
        CHECK(app_box(&a, a.pending).h >= 27, "choice %d is not drawn after moving to it", a.pending);
    }
    for (int i = 0; i < 7; i++) {
        app_input(&a, UP, 0, 0);
        CHECK(app_box(&a, a.pending).h >= 27, "choice %d is not drawn after moving up to it", a.pending);
    }
    int cf, ct;
    CHECK(app_window(&a, &cf, &ct) == 5 && ct == 8, "choice window");
    a.model.ndyn = 3; a.pending = 0; a.scroll = 0;
    CHECK(app_window(&a, &cf, &ct) == 3, "3 choices show 3 rows");
    /* hidden rows cannot be hit by touch: a tap at a hidden row's old place picks the row now drawn there */
    open_page(ABOUT);
    int n = app_count(&a);
    CHECK(n > APP_LIST_ROWS, "About has %d rows, more than a window", n);
    Box far = app_box(&a, n - 1);
    CHECK(far.h == 0, "the last About row is not hidden while the window is at the top");
    /* gutter touch scrolls: a tap low in the right margin moves down, high moves up */
    int row0 = a.row;
    app_input(&a, TOUCH, 296, 180);
    CHECK(a.row == row0 + 1, "gutter tap below the middle moved the focus to %d", a.row);
    app_input(&a, TOUCH, 296, 20);
    CHECK(a.row == row0, "gutter tap above the middle moved the focus to %d", a.row);
    int w_first, w_total;
    CHECK(app_window(&a, &w_first, &w_total) == APP_LIST_ROWS && w_first == 0 && w_total == n, "app_window on About: first %d total %d", w_first, w_total);
    open_page(SCREEN);
    CHECK(app_window(&a, &w_first, &w_total) == 4, "app_window on the 4-row Screen page");
    focus_states();
    printf("layout: %d checks, %d failed\n", runs, fails);
    return fails != 0;
}

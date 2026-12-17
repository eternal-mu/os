/* Host test of the Games cart's list model (gamescart/source/gmodel.c) and screens (cart.c) against a scripted sysbridge (fakesb.h). */
#include <stdio.h>
#include <string.h>

#include "cart.h"
#include "fakesb.h"

static int checks, failed;
#define CHECK(c, ...) do { checks++; if (!(c)) { failed++; printf("FAIL %s:%d ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

#include "../settings-app/nds/focus_check.h"

/* deliberately not in sorted order; dsi = only listed when the system also runs DSi games */
static const FGame set[] = {
    {"0000000000000001", "zeta game", 0, 0, 1, 0},
    {"0000000000000002", "Alpha game", 0, 0, 2, 0},
    {"0000000000000003", "mid played", 0, 5000, 3, 0},
    {"0000000000000004", "hb two", 1, 0, 4, 0},
    {"0000000000000005", "newest played", 0, 9000, 0, 0},
    {"0000000000000006", "hb one played", 1, 7000, 5, 0},
    {"0000000000000007", "dsi only", 0, 0, 6, 1},
    {"0000000000000008", "beta game", 0, 0, 7, 0},
};
#define NSET (int)(sizeof set / sizeof set[0])

static int titles_are(const GmModel *m, const char *const *want, int n)
{
    int i;
    if (m->n != n) return 0;
    for (i = 0; i < n; i++) if (strcmp(m->g[i].title, want[i]) != 0) return 0;
    return 1;
}

static void test_empty_and_noservice(void)
{
    static GmModel m;
    FakeSb s;
    memset(&s, 0, sizeof s);
    s.page_cap = 99;
    gm_init(&m, fsb_transport(&s), 0);
    CHECK(gm_load(&m) == 0 && m.state == GM_EMPTY && m.n == 0 && m.sel == -1, "empty card: state %d", m.state);
    CHECK(gm_nrows(&m) == 0, "no rows");
    gm_move(&m, 1, CART_LIST_H); gm_page(&m, 1, CART_LIST_H);
    CHECK(m.sel == -1, "moving in an empty list does nothing");
    CHECK(gm_launch(&m, 0) != 0 && s.switches == 0, "nothing to launch");
    s.down = 1;
    CHECK(gm_load(&m) == -1 && m.state == GM_NOSERVICE, "no service");
}

static void test_sort_sections_and_dsi(void)
{
    static GmModel m;
    FakeSb s = {set, NSET, 99, 0, 0, 0, "", 0, 0, 0, 0, ""};
    const char *ds[] = {"newest played", "mid played", "Alpha game", "beta game", "zeta game", "hb one played", "hb two"};
    const char *dsi[] = {"newest played", "mid played", "Alpha game", "beta game", "dsi only", "zeta game", "hb one played", "hb two"};
    gm_init(&m, fsb_transport(&s), 0);
    CHECK(gm_load(&m) == 0 && m.state == GM_READY, "ready");
    CHECK(strcmp(s.systems, "ds") == 0, "DS cart asks for ds only, asked '%s'", s.systems);
    CHECK(titles_are(&m, ds, 7), "sorted: recent first, then by title (case-blind), homebrew last (got %s, %s, %s ...)", m.g[0].title, m.g[1].title, m.g[2].title);
    CHECK(gm_ngames(&m, 0) == 5 && gm_ngames(&m, 1) == 2 && gm_nrows(&m) == 5 + 1 + 2 + 1, "sections: 5 games, 2 homebrew, 2 headers");
    CHECK(!gm_row(&m, 0).is_game && gm_row(&m, 0).section == 0 && gm_row(&m, 1).game == 0 && gm_row(&m, 5).game == 4, "games section rows");
    CHECK(!gm_row(&m, 6).is_game && gm_row(&m, 6).section == 1 && gm_row(&m, 7).game == 5 && gm_row(&m, 8).game == 6, "homebrew section rows");
    CHECK(gm_row_of_game(&m, 0) == 1 && gm_row_of_game(&m, 4) == 5 && gm_row_of_game(&m, 5) == 7 && gm_row_of_game(&m, 6) == 8 && gm_row_of_game(&m, 7) == -1, "row of game");
    gm_init(&m, fsb_transport(&s), 1);
    gm_load(&m);
    CHECK(strcmp(s.systems, "ds,dsi") == 0 && titles_are(&m, dsi, 8), "DSi cart lists DS and DSi games");
}

static void test_only_homebrew_has_no_empty_games_section(void)
{
    static GmModel m;
    static const FGame hb[] = {{"00000000000000a1", "only hb", 1, 0, 1, 0}};
    FakeSb s = {hb, 1, 99, 0, 0, 0, "", 0, 0, 0, 0, ""};
    gm_init(&m, fsb_transport(&s), 0);
    gm_load(&m);
    CHECK(gm_nrows(&m) == 2 && gm_row(&m, 0).section == 1 && gm_row(&m, 1).is_game && gm_row_of_game(&m, 0) == 1, "one header then the game");
}

static void test_paging_stops_short_and_continues(void)
{
    static GmModel m;
    FakeSb s = {set, NSET, 3, 0, 0, 0, "", 0, 0, 0, 0, ""};      /* every reply holds at most 3 games */
    gm_init(&m, fsb_transport(&s), 1);
    CHECK(gm_load(&m) == 0 && m.n == NSET && s.lists == 3, "8 games in short pages of 3: n=%d lists=%d", m.n, s.lists);
    s.page_cap = 99; s.lists = 0;
    gm_load(&m);
    CHECK(m.n == NSET && s.lists == 1, "one call when it all fits");
}

static void test_scroll_selection_and_paging_keys(void)
{
    static GmModel m;
    FakeSb s = {set, NSET, 99, 0, 0, 0, "", 0, 0, 0, 0, ""};
    int i, last;
    gm_init(&m, fsb_transport(&s), 0);
    gm_load(&m);
    CHECK(m.sel == 0 && m.top == 0, "starts on the first game, header in view");
    CHECK(gm_row_y(&m, 0, CART_LIST_H) == 0 && gm_row_y(&m, 1, CART_LIST_H) == GM_HEADER_H, "row y");
    gm_move(&m, -1, CART_LIST_H);
    CHECK(m.sel == 0, "no wrap at the top");
    for (i = 0; i < 20; i++) gm_move(&m, 1, CART_LIST_H);
    CHECK(m.sel == m.n - 1, "clamped at the last game");
    last = gm_row_of_game(&m, m.sel);
    CHECK(gm_row_y(&m, last, CART_LIST_H) >= 0 && m.top > 0 && gm_can_scroll_up(&m) && !gm_can_scroll_down(&m, CART_LIST_H), "last row in view, scrolled");
    gm_select(&m, 0, CART_LIST_H);
    CHECK(m.top == 0 && !gm_can_scroll_up(&m) && gm_can_scroll_down(&m, CART_LIST_H), "back at the top: header in view again");
    gm_select(&m, 5, CART_LIST_H);       /* first homebrew: its header travels with it */
    CHECK(gm_row_y(&m, gm_row_of_game(&m, 5) - 1, CART_LIST_H) >= 0, "a section's header stays in view with its first game");
    gm_select(&m, 0, CART_LIST_H);
    gm_page(&m, 1, CART_LIST_H);
    CHECK(m.sel == CART_LIST_H / GM_GAME_H - 1, "a page moves by what the screen holds less one (sel %d)", m.sel);
    gm_page(&m, -1, CART_LIST_H);
    CHECK(m.sel == 0, "and back");
    CHECK(gm_row_at(&m, 2, CART_LIST_H) == 0 && gm_row_at(&m, GM_HEADER_H + 5, CART_LIST_H) == 1 && gm_row_at(&m, 400, CART_LIST_H) == -1, "hit test");
}

static void test_icons_fetched_for_what_is_on_screen_only(void)
{
    static GmModel m;
    FakeSb s = {set, NSET, 99, 0, 0, 0, "", 0, 0, 0, 0, ""};
    const GmIcon *ic;
    gm_init(&m, fsb_transport(&s), 0);
    gm_load(&m);
    CHECK(s.icons == 0 && gm_icon(&m, 0) == NULL, "none before they are needed");
    gm_need_icons(&m, CART_LIST_H);
    CHECK(s.icons >= 3 && s.icons <= 6, "only the rows in view (%d fetched)", s.icons);
    ic = gm_icon(&m, 1);
    CHECK(ic != NULL && ic->pal[0] == 0, "icon decoded, colour 0 transparent");
    CHECK(gm_icon(&m, 0) == NULL, "a game with no icon has none");     /* sorted index 0 = 'newest played', icon 0 */
    { int n = s.icons; gm_need_icons(&m, CART_LIST_H); CHECK(s.icons == n, "cached ones are not asked again (a game with no icon neither)"); }
    ic = gm_icon(&m, 1);
    CHECK(ic && (ic->px[0] & 15) == 0 && ((ic->px[(16 * 32 + 16) / 2]) & 15) != 0, "corner empty, middle filled");
}

static void test_launch_and_settings_requests(void)
{
    static GmModel m;
    FakeSb s = {set, NSET, 99, 0, 0, 0, "", 0, 0, 0, 0, ""};
    gm_init(&m, fsb_transport(&s), 0);
    gm_load(&m);
    CHECK(gm_launch(&m, 1) == 0 && s.switches == 1, "launch");
    CHECK(strstr(s.last_switch, "\"cmd\":\"mode.switch\"") && strstr(s.last_switch, "\"mode\":\"ds\"") && strstr(s.last_switch, "\"game\":\"0000000000000003\"") &&
          strstr(s.last_switch, "\"origin\":\"dscart\""), "DS request: %s", s.last_switch);
    gm_init(&m, fsb_transport(&s), 1);
    gm_load(&m);
    gm_launch(&m, 0);
    CHECK(strstr(s.last_switch, "\"mode\":\"dsi\"") && strstr(s.last_switch, "\"origin\":\"dsicart\""), "DSi request: %s", s.last_switch);
    s.refuse = 1;
    CHECK(gm_launch(&m, 0) != 0 && gm_open_settings(&m) != 0, "a refusal comes back as an error");
    s.refuse = 0;
    CHECK(gm_open_settings(&m) == 0 && s.applets == 2, "settings applet");
}

static void test_cart_ui_keys_touch_modal_and_empty_state(void)
{
    static Cart c;
    static uint16_t fb[GW * GH];
    FakeSb s = {set, NSET, 99, 0, 0, 0, "", 0, 0, 0, 0, ""};
    int i;
    CHECK(cart_init(&c, fsb_transport(&s), 0) == 0 && c.gm.state == GM_READY && !c.light, "init");
    cart_key(&c, C_DOWN, 0, 0);
    CHECK(c.gm.sel == 1, "down selects the next game");
    cart_key(&c, C_UP, 0, 0); cart_key(&c, C_UP, 0, 0);
    CHECK(c.gm.sel == 0, "up clamps");
    cart_key(&c, C_TOUCH, 100, CART_LIST_Y + GM_HEADER_H + GM_GAME_H + 5);       /* the second game */
    CHECK(c.gm.sel == 1 && s.switches == 0, "a first tap only focuses");
    cart_key(&c, C_TOUCH, 100, CART_LIST_Y + GM_HEADER_H + GM_GAME_H + 5);
    CHECK(s.switches == 1 && c.starting && strstr(s.last_switch, "0000000000000003"), "a second tap plays it");
    cart_key(&c, C_A, 0, 0);
    CHECK(s.switches == 1, "input is ignored while starting");
    /* a refused launch shows a message and goes on */
    cart_init(&c, fsb_transport(&s), 0);
    s.refuse = 1;
    cart_key(&c, C_A, 0, 0);
    CHECK(c.modal.on && !c.starting && s.switches == 2, "refused launch: message");
    cart_key(&c, C_DOWN, 0, 0);
    CHECK(c.modal.on && c.gm.sel == 0, "keys do nothing under the message");
    cart_key(&c, C_A, 0, 0);
    CHECK(!c.modal.on, "A closes the message");
    cart_key(&c, C_B, 0, 0);
    CHECK(s.applets == 1 && c.modal.on, "B asks for the settings applet; refused, so a message");
    /* tab strip and scroll arrows by touch */
    cart_init(&c, fsb_transport(&s), 0); s.refuse = 0;
    for (i = 0; i < 4; i++) cart_key(&c, C_DOWN, 0, 0);
    cart_key(&c, C_TOUCH, 240, 150);
    CHECK(c.gm.sel > 4 || gm_can_scroll_down(&c.gm, CART_LIST_H) == 0 || c.gm.top > 0, "the down arrow pages");
    cart_key(&c, C_TOUCH, 200, 180);
    CHECK(s.switches == 3, "the Play tab (right half) plays the selection");
    /* drawing never fetches or crashes: both looks, both themes */
    for (i = 0; i < 4; i++) {
        Cart d;
        memset(&d, 0, sizeof d);
        cart_init(&d, fsb_transport(&s), i & 1);
        d.light = i >> 1;
        cart_draw_top(&d, fb); cart_draw_bottom(&d, fb);
    }
}

static void test_empty_and_unreachable_screens_and_tabs(void)
{
    static Cart c;
    static uint16_t fb[GW * GH];
    FakeSb s;
    memset(&s, 0, sizeof s);
    s.page_cap = 99;
    CHECK(cart_init(&c, fsb_transport(&s), 0) == 0 && c.gm.state == GM_EMPTY, "empty card");
    cart_key(&c, C_A, 0, 0); cart_key(&c, C_DOWN, 0, 0); cart_key(&c, C_TOUCH, 100, 20);
    CHECK(s.switches == 0 && c.gm.sel == -1, "nothing to play");
    cart_key(&c, C_TOUCH, 200, 180);
    CHECK(s.applets == 1, "the only tab on an empty card is Settings, the whole strip");
    cart_draw_top(&c, fb); cart_draw_bottom(&c, fb);
    s.down = 1;
    CHECK(cart_init(&c, fsb_transport(&s), 1) == -1 && c.gm.state == GM_NOSERVICE, "no service");
    cart_draw_top(&c, fb); cart_draw_bottom(&c, fb);
}

static void test_focus_clearance(void)
{
    static Cart c;
    static uint16_t fb[GW * GH];
    FakeSb s = {set, NSET, 99, 0, 0, 0, "", 0, 0, 0, 0, ""};
    focus_top = CART_LIST_Y;
    focus_bottom = CART_LIST_Y + CART_LIST_H;
    focus_right = 234;
    for (int dsi = 0; dsi < 2; dsi++) {
        cart_init(&c, fsb_transport(&s), dsi);
        for (int light = 0; light < 2; light++) {
            c.light = light;
            for (int dir = 0; dir < 2; dir++)
                for (int i = 0; i < c.gm.n; i++) {
                    check_focus = 1;
                    focus_rings = 0;
                    cart_draw_bottom(&c, fb);
                    check_focus = 0;
                    CHECK(focus_rings == 1, "game %d has %d focus rings", c.gm.sel, focus_rings);
                    cart_key(&c, dir ? C_UP : C_DOWN, 0, 0);
                }
        }
    }
}

static void test_more_than_the_cap_is_counted_not_crashed(void)
{
    static GmModel m;
    static FGame many[GM_MAX + 40];
    static char ids[GM_MAX + 40][17], titles[GM_MAX + 40][16];
    FakeSb s;
    int i;
    for (i = 0; i < GM_MAX + 40; i++) {
        snprintf(ids[i], sizeof ids[i], "%016x", i + 1);
        snprintf(titles[i], sizeof titles[i], "game %03d", i);
        many[i].id = ids[i], many[i].title = titles[i], many[i].homebrew = 0, many[i].played = 0, many[i].icon = 0, many[i].dsi = 0;
    }
    memset(&s, 0, sizeof s);
    s.games = many, s.n = GM_MAX + 40, s.page_cap = 30;
    gm_init(&m, fsb_transport(&s), 0);
    CHECK(gm_load(&m) == 0 && m.n == GM_MAX && m.total == GM_MAX + 40, "keeps GM_MAX (%d), knows the total (%d)", m.n, m.total);
}

int main(void)
{
    test_empty_and_noservice();
    test_sort_sections_and_dsi();
    test_only_homebrew_has_no_empty_games_section();
    test_paging_stops_short_and_continues();
    test_scroll_selection_and_paging_keys();
    test_icons_fetched_for_what_is_on_screen_only();
    test_launch_and_settings_requests();
    test_cart_ui_keys_touch_modal_and_empty_state();
    test_empty_and_unreachable_screens_and_tabs();
    test_focus_clearance();
    test_more_than_the_cap_is_counted_not_crashed();
    printf("%d checks, %d failed\n", checks, failed);
    return failed != 0;
}

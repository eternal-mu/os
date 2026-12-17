#include "cart.h"

#include <stdio.h>
#include <string.h>
#include <time.h>

#include "theme.h"
#include "widgets.h"

#define TH(c) ((c)->light ? &theme_light : &theme_dark)

static void modal(Cart *c, const char *text) { snprintf(c->modal.text, sizeof c->modal.text, "%s", text); c->modal.on = 1; c->dirty = 1; }

int cart_init(Cart *c, sb_transport tr, int dsi)
{
    memset(c, 0, sizeof *c);
    c->dsi = dsi, c->dirty = 1;
    snprintf(c->sys, sizeof c->sys, "%s", dsi ? "DSi" : "DS");
    snprintf(c->clock, sizeof c->clock, "--/-- --:--");
    gm_init(&c->gm, tr, dsi);
    if (gm_load(&c->gm) != 0) return -1;
    c->light = gm_light(&c->gm);
    gm_fix_scroll(&c->gm, CART_LIST_H);
    gm_need_icons(&c->gm, CART_LIST_H);
    return 0;
}

static void launch(Cart *c)
{
    if (c->gm.sel < 0) return;
    if (gm_launch(&c->gm, c->gm.sel) == 0) c->starting = 1, c->dirty = 1;   /* the session replaces this app in a moment: just wait */
    else modal(c, "Could not start the game.\nCheck the game file in EternalOS Connect and try again.");
}

static void settings(Cart *c)
{
    if (gm_open_settings(&c->gm) == 0) c->starting = 1, c->dirty = 1;
    else modal(c, "Could not open Settings.\nRestart EternalOS and try again.");
}

static int can_play(const Cart *c) { return c->gm.state == GM_READY && c->gm.sel >= 0; }

void cart_key(Cart *c, CartKey k, int x, int y)
{
    GmModel *m = &c->gm;
    c->dirty = 1;
    if (c->quit || c->starting) return;
    if (c->modal.on) {
        if (k == C_A || k == C_B || (k == C_TOUCH && y >= W_CONTENT_H)) c->modal.on = 0;
        return;
    }
    if (k == C_TOUCH) {
        if (y >= W_CONTENT_H) { if (x >= 128 && can_play(c)) launch(c); else if (x < 128 || !can_play(c)) settings(c); return; }
        if (!can_play(c)) return;
        if (x >= W_SCROLL_X) {
            if (y < 22 && gm_can_scroll_up(m)) gm_page(m, -1, CART_LIST_H);
            else if (y >= 146 && gm_can_scroll_down(m, CART_LIST_H)) gm_page(m, 1, CART_LIST_H);
        } else {
            int r = gm_row_at(m, y - CART_LIST_Y, CART_LIST_H);
            GmRow w;
            if (r < 0) return;
            w = gm_row(m, r);
            if (!w.is_game) return;
            if (w.game == m->sel) { launch(c); return; }       /* a second tap on the focused row plays it */
            gm_select(m, w.game, CART_LIST_H);
        }
    } else {
        switch (k) {
        case C_A: if (can_play(c)) launch(c); break;
        case C_B: settings(c); break;
        case C_UP: gm_move(m, -1, CART_LIST_H); break;
        case C_DOWN: gm_move(m, 1, CART_LIST_H); break;
        case C_L: gm_page(m, -1, CART_LIST_H); break;
        case C_R: gm_page(m, 1, CART_LIST_H); break;
        default: break;
        }
    }
    gm_need_icons(m, CART_LIST_H);
}

/* ---- drawing ---- */
static void ellipsize(int font, const char *s, int maxw, char *out, size_t cap)
{
    size_t n = strlen(s);
    snprintf(out, cap, "%s", s);
    if (gfx_text_w(font, out) <= maxw) return;
    while (n > 1) {
        n--;
        snprintf(out, cap, "%.*s...", (int)n, s);
        if (gfx_text_w(font, out) <= maxw) return;
    }
}

static void message(const Cart *c, const char *head, const char *body)
{
    const Theme *t = TH(c);
    int hh = 44 + 4 + gfx_font_h(F18B) + 4 + gfx_font_h(F11), y = 15 + (177 - hh) / 2;
    gfx_mark(106, y, 0);
    y += 48;
    gfx_text(F18B, (GW - gfx_text_w(F18B, head)) / 2, y, head, t->ink, 255);
    gfx_text(F11, (GW - gfx_text_w(F11, body)) / 2, y + gfx_font_h(F18B) + 4, body, t->soft, 255);
}

static void played_line(const GmGame *g, char *out, size_t cap)
{
    static const char *const mon[] = {"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"};
    if (g->played > 0) {
        time_t t = (time_t)g->played;
        struct tm *tm = localtime(&t);
        if (tm && tm->tm_mon >= 0 && tm->tm_mon < 12) { snprintf(out, cap, "%sPlayed %s %d", g->homebrew ? "Homebrew . " : "", mon[tm->tm_mon], tm->tm_mday); return; }
    }
    snprintf(out, cap, "%s", g->homebrew ? "Homebrew . not played yet" : "Not played yet");
}

void cart_draw_top(const Cart *c, uint16_t *fb)
{
    const Theme *t = TH(c);
    const GmModel *m = &c->gm;
    gfx_target(fb);
    gfx_clear(t->bg);
    widget_status(t, c->sys, c->clock);
    if (c->starting) { message(c, "Starting", "One moment."); return; }
    if (m->state == GM_NOSERVICE) { message(c, "Cannot reach the system", "Close the cart and try again."); return; }
    if (m->state == GM_EMPTY) { message(c, "No games yet", "Add games with EternalOS Connect"); return; }
    {
        const GmGame *g = &m->g[m->sel];
        const GmIcon *ic = gm_icon((GmModel *)m, m->sel);
        char lines[4][96], info[64], cnt[40];
        int n, i;
        gfx_rrect(8, 24, 240, 100, 8, t->surface, 255);
        gfx_rring(8, 24, 240, 100, 8, 1, t->line, 255);
        gfx_rrect(18, 40, 72, 72, 8, t->surface2, 255);
        if (ic) gfx_icon32(22, 44, 2, ic->pal, ic->px);
        else gfx_icon("games", 30, 39, 61, t->icon, 255);
        n = widget_wrap(F14B, g->title, 140, lines, 3);
        for (i = 0; i < n; i++) gfx_text(F14B, 100, 40 + i * (gfx_font_h(F14B) + 2), lines[i], t->ink, 255);
        played_line(g, info, sizeof info);
        gfx_text(F10, 100, 40 + n * (gfx_font_h(F14B) + 2) + 4, info, t->soft, 255);
        snprintf(cnt, sizeof cnt, "%d of %d", m->sel + 1, m->n);
        gfx_text(F9, GW - 8 - gfx_text_w(F9, cnt), 130, cnt, t->dim, 255);
    }
}

void cart_draw_bottom(const Cart *c, uint16_t *fb)
{
    const Theme *t = TH(c);
    const GmModel *m = &c->gm;
    WTab tb[2];
    int ntab = 0;
    gfx_target(fb);
    gfx_clear(t->bg);
    gfx_clip(0, 0, GW, W_CONTENT_H);
    if (c->modal.on) {
        char lines[10][96];
        int n = widget_wrap(F11, c->modal.text, 208, lines, 10), i, y0 = 14 + (140 - n * 15) / 2;
        gfx_rrect(14, 14, 228, 140, 8, t->surface, 255);
        gfx_rring(14, 14, 228, 140, 8, 1, t->line, 255);
        for (i = 0; i < n; i++) gfx_text(F11, 14 + (228 - gfx_text_w(F11, lines[i])) / 2, y0 + i * 15, lines[i], t->ink, 255);
    } else if (m->state == GM_READY) {
        int r, nr = gm_nrows(m);
        for (r = m->top; r < nr; r++) {
            int y = gm_row_y(m, r, CART_LIST_H);
            GmRow w;
            if (y < 0) break;
            y += CART_LIST_Y;
            w = gm_row(m, r);
            if (!w.is_game) {
                gfx_text(F9, W_LIST_X + 4, y + (GM_HEADER_H - gfx_font_h(F9)) / 2 + 1, w.section ? "HOMEBREW" : "GAMES", t->soft, 255);
            } else {
                const GmGame *g = &m->g[w.game];
                const GmIcon *ic = gm_icon((GmModel *)m, w.game);
                int focus = w.game == m->sel, bh = GM_GAME_H - 2 * W_FOCUS_WIDTH;
                y += W_FOCUS_WIDTH;
                char title[GM_TITLE + 4];
                if (!c->dsi) {
                    gfx_rrect(W_LIST_X, y, W_LIST_W, bh, 7, t->surface2, 255);
                    gfx_rring(W_LIST_X, y, W_LIST_W, bh, 7, focus ? W_FOCUS_WIDTH : 1, focus ? t->violet : t->line, 255);
                } else if (focus) {
                    gfx_rrect(W_LIST_X, y, W_LIST_W, bh, 6, t->surface2, 255);
                    gfx_rring(W_LIST_X, y, W_LIST_W, bh, 6, W_FOCUS_WIDTH, t->violet, 255);
                } else
                    gfx_rect(W_LIST_X, y + bh, W_LIST_W, 1, t->line, 255);
                if (ic) gfx_icon32(W_LIST_X + 6, y + (bh - 32) / 2, 1, ic->pal, ic->px);
                else gfx_icon("games", 22, W_LIST_X + 11, y + (bh - 22) / 2, t->icon, 255);
                ellipsize(F11, g->title, W_LIST_W - 52 - 10, title, sizeof title);
                gfx_text(F11, W_LIST_X + 46, y + (bh - gfx_font_h(F11)) / 2, title, t->ink, 255);
            }
        }
        if (!c->dsi) widget_scroll_arrows(t, gm_can_scroll_up(m), gm_can_scroll_down(m, CART_LIST_H));
        else if (m->n && gm_nrows(m) > 4) {                    /* the DSi look: a thin scroll bar */
            int total = gm_nrows(m), bh = 150;
            gfx_rrect(247, 6, 6, bh, 3, t->surface3, 255);
            gfx_rrect(247, 6 + m->top * bh / total, 6, 4 * bh / total + 6, 3, t->violet, 255);
        }
    } else {
        char lines[6][96];
        const char *msg = "Cannot reach the system.\nClose the cart and try again.";
        if (m->state == GM_EMPTY)
            msg = c->dsi ? "Copy games to games/ds or games/dsi on the ETERNALOS drive.\nThen reopen Games."
                         : "Copy games to games/ds on the ETERNALOS drive.\nThen reopen Games.";
        int n = widget_wrap(F11, msg, 200, lines, 6), i, y0 = 14 + (140 - n * 15) / 2;
        gfx_rrect(14, 14, 228, 140, 8, t->surface, 255);
        gfx_rring(14, 14, 228, 140, 8, 1, t->line, 255);
        for (i = 0; i < n; i++) gfx_text(F11, 14 + (228 - gfx_text_w(F11, lines[i])) / 2, y0 + i * 15, lines[i], t->soft, 255);
    }
    gfx_clip(0, 0, GW, GH);
    if (c->modal.on) { WTab a = {'A', "OK", 0, 256}; tb[ntab++] = a; }
    else if (can_play(c)) { WTab b = {'B', "Settings", 0, 128}, a = {'A', "Play", 128, 256}; tb[ntab++] = b; tb[ntab++] = a; }
    else { WTab b = {'B', "Settings", 0, 256}; tb[ntab++] = b; }
    widget_tabs(t, tb, ntab);
}

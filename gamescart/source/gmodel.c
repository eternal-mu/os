#include "gmodel.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sbproto.h"

/* One request with at most one string argument. 1 when sysbridge answered ok (the reply is in m->rep). */
static int call(GmModel *m, const char *cmd, const char *k, const char *v)
{
    char buf[400];
    sb_req rq;
    int n;
    m->rep[0] = 0;
    m->calls++;
    sb_req_begin(&rq, buf, sizeof buf, m->next_id++, cmd);
    if (k) sb_req_str(&rq, k, v);
    n = sb_req_end(&rq);
    if (n < 0 || m->tr.roundtrip(m->tr.ctx, buf, (size_t)n, m->rep, sizeof m->rep) != 0) return 0;
    return sb_reply_ok(m->rep);
}

void gm_init(GmModel *m, sb_transport tr, int dsi)
{
    memset(m, 0, sizeof *m);
    m->tr = tr, m->dsi = dsi, m->sel = -1, m->state = GM_NOSERVICE;
}

int gm_light(GmModel *m)
{
    char v[16];
    return call(m, "settings.get", "key", "ui.appearance") && sb_field(m->rep, "value", v, sizeof v) && strcmp(v, "light") == 0;
}

static int ci_cmp(const char *a, const char *b)
{
    for (; *a && *b; a++, b++) {
        int x = (unsigned char)*a, y = (unsigned char)*b;
        if (x >= 'A' && x <= 'Z') x += 32;
        if (y >= 'A' && y <= 'Z') y += 32;
        if (x != y) return x - y;
    }
    return (unsigned char)*a - (unsigned char)*b;
}

/* games first, homebrew after; played (most recent first) before never played; then by title */
static int before(const GmGame *a, const GmGame *b)
{
    int c;
    if (a->homebrew != b->homebrew) return a->homebrew < b->homebrew;
    if ((a->played > 0) != (b->played > 0)) return a->played > 0;
    if (a->played != b->played) return a->played > b->played;
    c = ci_cmp(a->title, b->title);
    return c ? c < 0 : strcmp(a->id, b->id) < 0;
}

static void sort(GmModel *m)
{
    int i, j;
    for (i = 1; i < m->n; i++) {
        GmGame t = m->g[i];
        for (j = i - 1; j >= 0 && before(&t, &m->g[j]); j--) m->g[j + 1] = m->g[j];
        m->g[j + 1] = t;
    }
}

int gm_load(GmModel *m)
{
    int offset = 0;
    m->n = 0, m->total = 0, m->sel = -1, m->top = 0;
    memset(m->slot, 0, sizeof m->slot);
    for (;;) {
        char buf[400], v[24];
        sb_req rq;
        const char *cur;
        int rn, got = 0, count;
        sb_req_begin(&rq, buf, sizeof buf, m->next_id++, "games.list");
        sb_req_str(&rq, "systems", m->dsi ? "ds,dsi" : "ds");
        sb_req_int(&rq, "offset", offset);
        sb_req_int(&rq, "limit", GM_PAGE);
        rn = sb_req_end(&rq);
        m->calls++;
        m->rep[0] = 0;
        if (rn < 0 || m->tr.roundtrip(m->tr.ctx, buf, (size_t)rn, m->rep, sizeof m->rep) != 0 || !sb_reply_ok(m->rep)) { m->state = GM_NOSERVICE; return -1; }
        if (sb_field(m->rep, "total", v, sizeof v)) m->total = atoi(v);
        count = sb_field(m->rep, "count", v, sizeof v) ? atoi(v) : 0;
        cur = sb_obj_array(m->rep, "games");
        while (cur && m->n < GM_MAX && (cur = sb_obj_next(cur, m->obj, sizeof m->obj)) != NULL) {
            GmGame *g = &m->g[m->n];
            if (!sb_field(m->obj, "id", g->id, sizeof g->id) || !g->id[0]) continue;
            if (!sb_field(m->obj, "title", g->title, sizeof g->title)) g->title[0] = 0;
            if (!g->title[0]) { /* no title: show the id (memcpy, not snprintf: gcc cannot see that title and id are different arrays of m) */
                size_t k = strlen(g->id);
                if (k >= sizeof g->title) k = sizeof g->title - 1;
                memcpy(g->title, g->id, k), g->title[k] = 0;
            }
            g->homebrew = sb_field(m->obj, "homebrew", v, sizeof v) && strcmp(v, "true") == 0;
            g->played = sb_field(m->obj, "played", v, sizeof v) ? atol(v) : 0;
            m->n++, got++;
        }
        offset += count;
        if (count <= 0 || got <= 0 || offset >= m->total || m->n >= GM_MAX) break;
    }
    sort(m);
    m->state = m->n ? GM_READY : GM_EMPTY;
    if (m->n) { m->sel = 0; m->top = 0; }
    return 0;
}

/* ---- rows ---- */
int gm_ngames(const GmModel *m, int homebrew)
{
    int i, c = 0;
    for (i = 0; i < m->n; i++) c += (m->g[i].homebrew != 0) == (homebrew != 0);
    return c;
}

int gm_nrows(const GmModel *m)
{
    int a = gm_ngames(m, 0), b = m->n - a;
    return (a ? 1 + a : 0) + (b ? 1 + b : 0);
}

GmRow gm_row(const GmModel *m, int r)
{
    int a = gm_ngames(m, 0);
    GmRow o = {0, 0, 0};
    if (a) {
        if (r == 0) return o;
        if (r <= a) { o.is_game = 1, o.game = r - 1; return o; }
        r -= a + 1;
    }
    if (r == 0) { o.section = 1; return o; }
    o.is_game = 1, o.game = (a) + r - 1;     /* sorted: homebrew follow the games */
    return o;
}

int gm_row_of_game(const GmModel *m, int game)
{
    int a = gm_ngames(m, 0);
    if (game < 0 || game >= m->n) return -1;
    return game < a ? game + 1 : (a ? a + 1 : 0) + 1 + (game - a);
}

int gm_row_h(const GmModel *m, int r) { return gm_row(m, r).is_game ? GM_GAME_H : GM_HEADER_H; }

/* ---- scrolling ---- */
static int span(const GmModel *m, int from, int to)   /* pixels of rows [from, to) */
{
    int y = 0, r;
    for (r = from; r < to; r++) y += gm_row_h(m, r);
    return y;
}

void gm_fix_scroll(GmModel *m, int listh)
{
    int nr = gm_nrows(m), r, first;
    if (m->sel < 0 || !nr) { m->top = 0; return; }
    r = gm_row_of_game(m, m->sel);
    first = r > 0 && !gm_row(m, r - 1).is_game ? r - 1 : r;      /* the section header travels with its first game */
    if (m->top > first) m->top = first;
    while (m->top < r && span(m, m->top, r + 1) > listh) m->top++;
    if (m->top < 0) m->top = 0;
}

void gm_select(GmModel *m, int game, int listh)
{
    if (game < 0) game = 0;
    if (game >= m->n) game = m->n - 1;
    m->sel = m->n ? game : -1;
    gm_fix_scroll(m, listh);
}

void gm_move(GmModel *m, int d, int listh) { if (m->n) gm_select(m, m->sel + d, listh); }

void gm_page(GmModel *m, int dir, int listh)
{
    int per = listh / GM_GAME_H;
    gm_move(m, dir * (per > 1 ? per - 1 : 1), listh);
}

int gm_row_y(const GmModel *m, int r, int listh)
{
    int y;
    if (r < m->top || r >= gm_nrows(m)) return -1;
    y = span(m, m->top, r);
    return y + gm_row_h(m, r) <= listh ? y : -1;
}

int gm_row_at(const GmModel *m, int y, int listh)
{
    int r, nr = gm_nrows(m);
    for (r = m->top; r < nr; r++) {
        int ry = gm_row_y(m, r, listh);
        if (ry < 0) break;
        if (y >= ry && y < ry + gm_row_h(m, r)) return r;
    }
    return -1;
}

int gm_can_scroll_up(const GmModel *m) { return m->top > 0; }

int gm_can_scroll_down(const GmModel *m, int listh)
{
    int r = m->top, nr = gm_nrows(m);
    while (r < nr && gm_row_y(m, r, listh) >= 0) r++;
    return r < nr;
}

/* ---- icons ---- */
static int hexv(char c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1; }

static GmSlot *slot_for(GmModel *m, int game)
{
    int i, lru = 0;
    for (i = 0; i < GM_ICONS; i++) if (m->slot[i].stamp && m->slot[i].game == game) return &m->slot[i];
    for (i = 1; i < GM_ICONS; i++) if (m->slot[i].stamp < m->slot[lru].stamp) lru = i;
    return &m->slot[lru];
}

static void fetch_icon(GmModel *m, int game)
{
    GmSlot *s = slot_for(m, game);
    const char *p;
    int i, ok = 0;
    s->game = game, s->have = 0, s->stamp = ++m->tick;     /* the 1088 digits are read straight out of the reply: they do not fit obj */
    if (call(m, "games.icon", "game", m->g[game].id) && (p = strstr(m->rep, "\"icon\"")) != NULL) {
        p = strchr(p + 6, '"');                        /* the opening quote of the value */
        if (p) {
            p++;
            for (i = 0; i < 1088 && hexv(p[i]) >= 0; i++) ;
            if (i == 1088) {
                for (i = 0; i < 16; i++) s->ic.pal[i] = (uint16_t)(hexv(p[i * 4]) << 12 | hexv(p[i * 4 + 1]) << 8 | hexv(p[i * 4 + 2]) << 4 | hexv(p[i * 4 + 3]));
                for (i = 0; i < 512; i++) s->ic.px[i] = (uint8_t)(hexv(p[64 + i * 2]) | hexv(p[64 + i * 2 + 1]) << 4);
                ok = 1;
            }
        }
    }
    s->have = ok;
}

const GmIcon *gm_icon(GmModel *m, int game)
{
    int i;
    for (i = 0; i < GM_ICONS; i++) if (m->slot[i].stamp && m->slot[i].game == game) return m->slot[i].have ? &m->slot[i].ic : NULL;
    return NULL;
}

static int cached(const GmModel *m, int game)
{
    int i;
    for (i = 0; i < GM_ICONS; i++) if (m->slot[i].stamp && m->slot[i].game == game) return 1;
    return 0;
}

void gm_need_icons(GmModel *m, int listh)
{
    int r, nr = gm_nrows(m);
    for (r = m->top; r < nr; r++) {
        GmRow w;
        if (gm_row_y(m, r, listh) < 0) break;
        w = gm_row(m, r);
        if (w.is_game && !cached(m, w.game)) fetch_icon(m, w.game);
    }
    if (m->sel >= 0 && !cached(m, m->sel)) fetch_icon(m, m->sel);
}

int gm_launch(GmModel *m, int game)
{
    char buf[400];
    sb_req rq;
    int n;
    if (game < 0 || game >= m->n) return -1;
    m->calls++, m->rep[0] = 0;
    sb_req_begin(&rq, buf, sizeof buf, m->next_id++, "mode.switch");
    sb_req_str(&rq, "mode", m->dsi ? "dsi" : "ds");
    sb_req_str(&rq, "game", m->g[game].id);
    sb_req_str(&rq, "origin", m->dsi ? "dsicart" : "dscart");
    n = sb_req_end(&rq);
    return n >= 0 && m->tr.roundtrip(m->tr.ctx, buf, (size_t)n, m->rep, sizeof m->rep) == 0 && sb_reply_ok(m->rep) ? 0 : -1;
}

int gm_open_settings(GmModel *m) { return call(m, "applet.open", NULL, NULL) ? 0 : -1; }

#include "ui.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sbproto.h"

enum { PG_HOME = -1, PG_SWITCH = -2 };
enum { M_INFO, M_ACTION, M_CLOSE, M_SWITCH };
enum { FR_HOME, FR_MENU, FR_CHOICE };
#define NHOME 10
#define VIS 5

typedef struct { const char *label, *icon, *desc; int page; } Home;
static const Home home_items[NHOME] = {
    {"Display", "screen", "Screen fit, 3D resolution and the colour theme.", 0},
    {"Audio", "volume", "Sound quality and the microphone.", 1},
    {"Controls", "games", "The overlay and its hotkey, fast forward.", 2},
    {"Achievements", "games", "Sign in to RetroAchievements for DS and DSi games.", 3},
    {"Updates", "updates", "Update EternalOS, pick a channel, or go back a version.", 4},
    {"Saves", "updates", "Backups of your saves, made before every update. Restore, export or import them.", 5},
    {"Switch System", "swap", "Restart as another system.\nYour games and saves stay where they are.", PG_SWITCH},
    {"Report a Problem", "report", "Collect the logs into one file for a bug report.", 6},
    {"Developer", "developer", "SSH and adb over USB or Wi-Fi.", 7},
    {"About", "about", "Version, system files and licences.", 8},
};
static const char *const page_icon[] = {"screen", "volume", "games", "games", "updates", "updates", "report", "developer", "about"};  /* Achievements borrows Games, Saves the Updates icon */

typedef struct { uint32_t bg, surface, surface2, surface3, line, ink, soft, dim, icon, accent, violet, onviolet, tab, tabink; } Theme;
static const Theme dark = {0x0C0C12, 0x1A1B23, 0x23242F, 0x2C2D3A, 0x1E1E25, 0xF4F4F8, 0xA3A3B5, 0x5D5E70, 0xB9A4F5, 0xB9A4F5, 0x8B5CF6, 0xFFFFFF, 0x1A1B23, 0xF4F4F8};
static const Theme light = {0xF4F4F8, 0xFFFFFF, 0xEDEBF5, 0xE2DFEE, 0xDCDCE0, 0x0C0C12, 0x55566A, 0xA3A3B5, 0x6D44E8, 0x6D44E8, 0x8B5CF6, 0xFFFFFF, 0x1A1B23, 0xF4F4F8};
#define TH(u) ((u)->light ? &light : &dark)

/* ---- transport helpers ---- */
static int call(UI *u, const char *cmd, const char *k, const char *v, char *reply, size_t cap)
{
    char buf[160];
    sb_req rq;
    int n;
    reply[0] = 0;
    sb_req_begin(&rq, buf, sizeof buf, u->model.next_id++, cmd);
    if (k) sb_req_str(&rq, k, v);
    n = sb_req_end(&rq);
    if (n < 0 || u->model.tr.roundtrip(u->model.tr.ctx, buf, (size_t)n, reply, cap) != 0) return 0;
    return sb_reply_ok(reply);
}

static void refresh_basics(UI *u)
{
    char r[512], v[40];
    if (call(u, "settings.get", "key", "ui.appearance", r, sizeof r) && sb_field(r, "value", v, sizeof v)) u->light = strcmp(v, "light") == 0;
    if (call(u, "about.get", NULL, NULL, r, sizeof r)) sb_field(r, "version", u->version, sizeof u->version);
    if (call(u, "mode.current", NULL, NULL, r, sizeof r)) sb_field(r, "mode", u->cur, sizeof u->cur);
}

static void ui_modal(UI *u, const char *text, int top, int cancel, int what, int arg)
{
    snprintf(u->modal.text, sizeof u->modal.text, "%s", text);
    u->modal.on = 1, u->modal.top = top, u->modal.cancel = cancel, u->modal.what = what, u->modal.arg = arg;
    u->dirty = 1;
}

int ui_init(UI *u, sb_transport tr, int dsi)
{
    sb_ui ui = {NULL, NULL, NULL};
    memset(u, 0, sizeof *u);
    u->dsi = dsi;
    snprintf(u->sys, sizeof u->sys, "%s", dsi ? "DSi" : "DS");
    snprintf(u->version, sizeof u->version, "-");
    snprintf(u->clock, sizeof u->clock, "--/-- --:--");
    sbm_init(&u->model, tr, ui);
    u->st[0].page = PG_HOME;
    u->dirty = 1;
    if (sbm_connect(&u->model) != 0) { ui_modal(u, "Cannot reach the system.\nClose Settings and try again.", 0, 0, M_INFO, 0); return -1; }
    refresh_basics(u);
    return 0;
}

static UiFrame *cur(UI *u) { return &u->st[u->sp]; }
static const UiFrame *curc(const UI *u) { return &u->st[u->sp]; }
static int frame_kind(const UiFrame *f) { return f->page == PG_HOME ? FR_HOME : f->row >= 0 ? FR_CHOICE : FR_MENU; }

/* the systems this one can switch to, in the mockup's order */
static int others(const UI *u, const char **out)
{
    static const char *const all[] = {"3ds", "ds", "dsi"};
    int i, n = 0;
    for (i = 0; i < 3; i++) if (strcmp(all[i], u->dsi ? "dsi" : "ds") != 0) out[n++] = all[i];
    return n;
}
static const char *others_at(const UI *u, int i) { const char *o[3]; others(u, o); return o[i]; }
static int home_idx(const char *m) { return strcmp(m, "3ds") == 0 ? 0 : strcmp(m, "ds") == 0 ? 1 : 2; }
static int home_is_on(const UI *u, const char *m) { return u->home_on[home_idx(m)]; }
/* "Needs DS files. Add them from EternalOS Connect." */
static void home_needs(const char *m, char *out, size_t cap)
{
    snprintf(out, cap, "Needs %s files. Add them from EternalOS Connect.", strcmp(m, "3ds") == 0 ? "3DS" : strcmp(m, "ds") == 0 ? "DS" : "DSi");
}
static const char *mode_label(const char *m) { return strcmp(m, "3ds") == 0 ? "3DS" : strcmp(m, "ds") == 0 ? "DS" : "DSi"; }

/* homes.status: {"ready":..,"homes":[{"id":"3ds",..,"enabled":true,..},..]}. A reply that can't be read leaves every home on (the switch still refuses). */
static void refresh_homes(UI *u)
{
    static const char *const id[3] = {"3ds", "ds", "dsi"};
    char r[1024], key[16];
    int i;
    for (i = 0; i < 3; i++) u->home_on[i] = 1;
    if (!call(u, "homes.status", NULL, NULL, r, sizeof r)) return;
    for (i = 0; i < 3; i++) {
        const char *p, *e;
        snprintf(key, sizeof key, "\"id\":\"%s\"", id[i]);
        p = strstr(r, key);
        if (!p) continue;
        e = strstr(p, "\"enabled\":");
        if (e) u->home_on[i] = strncmp(e + 10, "true", 4) == 0;
    }
}

static int nrows(const UI *u, const UiFrame *f)
{
    const char *o[3];
    if (f->page == PG_HOME) return NHOME;
    if (f->page == PG_SWITCH) return others(u, o);
    if (f->row >= 0) return sbm_choice_count(&u->model, f->row);
    return sb_pages[f->page].nrows;
}

/* The Overlay Hotkey row means nothing while the overlay is off. */
static int row_dim(const UI *u, int page, int row)
{
    const sb_row *r = &sb_pages[page].rows[row];
    return r->key && strcmp(r->key, "overlay.hotkey") == 0 && strcmp(sbm_row_value(&u->model, 0), "Off") == 0 && page == 2;
}

static int row_primary(int page, int row) { return row == 0 && (page == 3 || page == 4); }

static void open_page(UI *u, int page)
{
    UiFrame *f;
    if (u->sp + 1 >= UI_STACK) return;
    f = &u->st[++u->sp];
    memset(f, 0, sizeof *f);
    f->page = page, f->row = -1;
    if (page >= 0) sbm_open_page(&u->model, page);
    if (page == PG_SWITCH) refresh_homes(u);
}

static void open_choice(UI *u, int row)
{
    UiFrame *f;
    int idx = sbm_choice_index(&u->model, row);
    if (u->sp + 1 >= UI_STACK) return;
    f = &u->st[u->sp + 1];
    memset(f, 0, sizeof *f);
    f->page = u->st[u->sp].page, f->row = row;
    f->sel = f->pending = idx < 0 ? 0 : idx;
    u->sp++;
}

static void pop(UI *u)
{
    if (u->sp > 0) u->sp--;
    if (u->st[u->sp].page >= 0) sbm_open_page(&u->model, u->st[u->sp].page); /* values may have changed under it */
}

/* After an action: what the user should be told. */
static void report_result(UI *u)
{
    sb_model *m = &u->model;
    if (m->failed) { ui_modal(u, m->status, 0, 0, M_INFO, 0); return; }
    if (m->detail[0]) { ui_modal(u, m->detail, 1, 0, M_INFO, 0); return; }
    if (m->status[0]) ui_modal(u, m->status, 0, 0, M_INFO, 0);
}

static void run_row(UI *u, int row)
{
    sbm_activate(&u->model, row);
    report_result(u);
}

static void activate_row(UI *u, int row)
{
    const sb_row *r = &sb_pages[cur(u)->page].rows[row];
    if (r->kind == SB_ROW_INFO) return; /* read-only: its value shows with its description on the upper screen */
    if (row_dim(u, cur(u)->page, row)) return;
    if (sbm_choice_count(&u->model, row) > 0) { open_choice(u, row); return; }
    if (r->kind == SB_ROW_ACTION && r->confirm) {
        char t[96];
        snprintf(t, sizeof t, "%s?\n%s", r->label, r->cmd && strcmp(r->cmd, "ota.rollback") == 0 ? "EternalOS will restart." : "Are you sure?");
        ui_modal(u, t, 0, 1, M_ACTION, row);
        return;
    }
    run_row(u, row);
}

static void do_close(UI *u)
{
    char r[256];
    call(u, "mode.switch", "mode", u->cur[0] ? u->cur : (u->dsi ? "dsi" : "ds"), r, sizeof r); /* same mode, no game: back to the system's own menu */
    u->quit = 1;
    ui_modal(u, "Closing Settings...", 0, 0, M_INFO, 0);
}

static void modal_ok(UI *u)
{
    int what = u->modal.what, arg = u->modal.arg;
    u->modal.on = 0;
    u->dirty = 1;
    if (what == M_ACTION) run_row(u, arg);
    else if (what == M_CLOSE) do_close(u);
    else if (what == M_SWITCH) {
        const char *o[3];
        char r[256], t[64];
        others(u, o);
        call(u, "mode.switch", "mode", o[arg], r, sizeof r);
        if (!sb_reply_ok(r)) { ui_modal(u, "Could not switch.\nCheck that this system's files are added.", 0, 0, M_INFO, 0); return; }
        u->quit = 1;
        snprintf(t, sizeof t, "Switching to %s...\nSettings closes now.", mode_label(o[arg]));
        ui_modal(u, t, 0, 0, M_INFO, 0);
    }
}

static void commit_choice(UI *u)
{
    UiFrame *f = cur(u);
    const sb_row *r = &sb_pages[f->page].rows[f->row];
    if (sbm_choose(&u->model, f->row, f->pending)) {
        if (r->key && strcmp(r->key, "ui.appearance") == 0) u->light = strcmp(sbm_choice_label(&u->model, f->row, f->pending), "Light") == 0;
        pop(u);
    } else if (r->key && (strcmp(r->key, "ff.key") == 0 || strcmp(r->key, "overlay.hotkey") == 0))
        ui_modal(u, "That combination is already in use.", 0, 0, M_INFO, 0);
    else
        ui_modal(u, u->model.status, 0, 0, M_INFO, 0);
}

static void press_a(UI *u, int i)
{
    UiFrame *f = cur(u);
    int kind = frame_kind(f);
    if (u->modal.on) { modal_ok(u); return; }
    if (kind == FR_HOME && u->dsi && i >= 0 && i != f->sel) { f->sel = i, f->moved = 1; return; } /* tap a side tile = scroll to it */
    if (kind == FR_CHOICE) {
        if (i >= 0) { f->sel = f->pending = i; return; }  /* tap picks, OK confirms */
        commit_choice(u);
        return;
    }
    if (i >= 0) f->sel = i;
    f->moved = 1;
    if (kind == FR_HOME) { open_page(u, home_items[f->sel].page); return; }
    if (f->page == PG_SWITCH) {
        const char *o[3];
        char t[80];
        others(u, o);
        if (!home_is_on(u, o[f->sel])) { char n[64]; home_needs(o[f->sel], n, sizeof n); ui_modal(u, n, 0, 0, M_INFO, 0); return; }
        snprintf(t, sizeof t, "Switch to %s?\nSave your game first.", mode_label(o[f->sel]));
        ui_modal(u, t, 0, 1, M_SWITCH, f->sel);
        return;
    }
    activate_row(u, f->sel);
}

static void press_b(UI *u)
{
    if (u->modal.on) {
        if (!u->modal.cancel && !u->modal.top) { modal_ok(u); return; }
        u->modal.on = 0;
        return;
    }
    if (u->sp == 0) { ui_modal(u, "Close Settings and return\nto the EternalOS launcher?", 0, 1, M_CLOSE, 0); return; }
    pop(u);
}

static void move(UI *u, int dx, int dy)
{
    UiFrame *f = cur(u);
    int n = nrows(u, f), kind = frame_kind(f), s;
    if (u->modal.on) return;
    f->moved = 1;
    if (kind == FR_HOME && !u->dsi) {
        s = f->sel + dx + dy * 2;
        if (dx && s / 2 != f->sel / 2) s = f->sel;
        if (s >= 0 && s < n) f->sel = s;
    } else if (kind == FR_HOME) {
        s = f->sel + (dx ? dx : dy);
        f->sel = s < 0 ? 0 : s > n - 1 ? n - 1 : s;
    } else if (dy) {
        s = f->sel + dy;
        f->sel = s < 0 ? 0 : s > n - 1 ? n - 1 : s;
    }
    if (kind == FR_CHOICE) f->pending = f->sel;
}

/* ---- layout (shared by drawing and touch) ---- */
typedef struct { int i, x, y, w, h; } Cell;
static int win(int n, int sel) { int w = sel - 2; if (w > n - VIS) w = n - VIS; return w < 0 ? 0 : w; }

static int layout(const UI *u, Cell *out)
{
    const UiFrame *f = curc(u);
    int kind = frame_kind(f), n = nrows(u, f), k, c = 0;
    if (kind == FR_HOME && !u->dsi) {
        for (k = 0; k < n; k++) { Cell e = {k, 6 + (k % 2) * 124, 5 + (k / 2) * 31, 120, 28}; out[c++] = e; }   /* 10 items = 5 rows, above the tab strip (y 168) */
    } else if (kind == FR_HOME) {
        for (k = 0; k < n; k++) {
            int d = k - f->sel, ctr = d == 0, w = ctr ? 64 : 48;
            Cell e;
            if (d < -2 || d > 2) continue;
            e.i = k, e.x = 128 + d * 60 - w / 2 + (d ? (d > 0 ? 8 : -8) : 0), e.y = ctr ? 34 : 42, e.w = e.h = w;
            out[c++] = e;
        }
    } else {
        int w0 = win(n, f->sel), top0 = kind == FR_CHOICE ? 18 : 6;
        for (k = w0; k < n && k < w0 + VIS; k++) { Cell e = {k, u->dsi ? 4 : 10, top0 + (k - w0) * 30, 236, 26}; out[c++] = e; }
    }
    return c;
}

static int hit(const Cell *c, int n, int x, int y)
{
    int k;
    for (k = 0; k < n; k++) if (x >= c[k].x && x < c[k].x + c[k].w && y >= c[k].y && y < c[k].y + c[k].h) return c[k].i;
    return -1;
}

/* the bar at the bottom: up to two tabs; returns the count, each {key (A/B), text, x0, x1} */
typedef struct { UiKey key; const char *text; int x0, x1; } Tab;
static int tabs(const UI *u, Tab *t)
{
    int kind = frame_kind(curc(u));
    if (u->modal.on) {
        if (u->modal.cancel) { Tab a = {K_B, "Cancel", 0, 128}, b = {K_A, "OK", 128, 256}; t[0] = a, t[1] = b; return 2; }
        { Tab a = {K_A, "OK", 0, 256}; t[0] = a; return 1; }
    }
    if (kind == FR_HOME && u->dsi) { Tab a = {K_B, "Close", 0, 128}, b = {K_A, "Open", 128, 256}; t[0] = a, t[1] = b; return 2; }
    if (kind == FR_HOME) { Tab a = {K_B, "Close", 0, 256}; t[0] = a; return 1; }
    if (kind == FR_CHOICE) { Tab a = {K_B, "Cancel", 0, 128}, b = {K_A, "OK", 128, 256}; t[0] = a, t[1] = b; return 2; }
    { Tab a = {K_B, "Back", 0, 256}; t[0] = a; return 1; }
}

void ui_key(UI *u, UiKey k, int x, int y)
{
    u->dirty = 1;
    if (u->quit) return;
    if (k == K_TOUCH) {
        Tab t[2];
        int n = tabs(u, t), i;
        if (y >= 168) {
            for (i = 0; i < n; i++) if (x >= t[i].x0 && x < t[i].x1) { ui_key(u, t[i].key, 0, 0); return; }
            return;
        }
        if (u->modal.on) return;
        {
            const UiFrame *f = curc(u);
            int kind = frame_kind(f), nn = nrows(u, f);
            if (kind != FR_HOME && !u->dsi && nn > VIS && x >= 234) { /* the scroll arrows */
                int w0 = win(nn, f->sel);
                if (y < 22 && w0 > 0) { move(u, 0, -VIS); return; }
                if (y >= 146 && y < 164 && w0 + VIS < nn) { move(u, 0, VIS); return; }
            }
            { Cell c[NHOME]; int i = hit(c, layout(u, c), x, y); if (i >= 0) press_a(u, i); }
        }
        return;
    }
    switch (k) {
    case K_A: press_a(u, -1); break;
    case K_B: press_b(u); break;
    case K_UP: move(u, 0, -1); break;
    case K_DOWN: move(u, 0, 1); break;
    case K_LEFT: move(u, -1, 0); break;
    case K_RIGHT: move(u, 1, 0); break;
    case K_L: if (frame_kind(curc(u)) == FR_HOME) move(u, -1, 0); else move(u, 0, -VIS); break;
    case K_R: if (frame_kind(curc(u)) == FR_HOME) move(u, 1, 0); else move(u, 0, VIS); break;
    default: break;
    }
}

int ui_item_for_page(int page)
{
    int i;
    for (i = 0; i < NHOME; i++) if (home_items[i].page == page) return i;
    return 0;
}

void ui_goto(UI *u, int item, int sel)
{
    u->sp = 0, u->modal.on = 0;
    memset(&u->st[0], 0, sizeof u->st[0]);
    u->st[0].page = PG_HOME, u->st[0].row = -1;
    u->st[0].sel = item, u->st[0].moved = sel >= 0;
    if (sel < 0) { u->st[0].moved = 0; return; }
    open_page(u, home_items[item].page);
    cur(u)->sel = sel, cur(u)->moved = 1;
    u->dirty = 1;
}

/* ---- drawing ---- */
static uint32_t fade(const UI *u, uint32_t c, int dim) { return dim ? gfx_mix(c, TH(u)->bg, 115) : c; }

static int wrap(int font, const char *s, int maxw, char lines[][96], int maxl)
{
    int n = 0;
    while (*s && n < maxl) {
        int len = 0, last = -1, w = 0;
        while (s[len] && s[len] != '\n') {
            char save[96];
            int tl = len + 1 < 95 ? len + 1 : 95;
            memcpy(save, s, (size_t)tl), save[tl] = 0;
            w = gfx_text_w(font, save);
            if (w > maxw && last >= 0) { len = last; break; }
            if (w > maxw) break;
            if (s[len] == ' ') last = len;
            len++;
            if (len >= 94) break;
        }
        memcpy(lines[n], s, (size_t)len), lines[n][len] = 0;
        n++;
        s += len;
        if (*s == ' ' || *s == '\n') s++;
    }
    return n;
}

static void draw_text_block(int font, int x, int y, int maxw, const char *s, uint32_t c, int lh, int center)
{
    char lines[10][96];
    int n = wrap(font, s, maxw, lines, 10), i;
    for (i = 0; i < n; i++) gfx_text(font, center ? x + (maxw - gfx_text_w(font, lines[i])) / 2 : x, y + i * lh, lines[i], c, 255);
}

static const char *title_of(const UiFrame *f, const char **icon)
{
    if (f->page == PG_HOME) { *icon = home_items[f->sel].icon; return home_items[f->sel].label; }
    if (f->page == PG_SWITCH) { *icon = "swap"; return "Switch System"; }
    *icon = page_icon[f->page];
    return f->row >= 0 ? sb_pages[f->page].rows[f->row].label : sb_pages[f->page].title;
}

void ui_draw_top(const UI *u, uint16_t *fb)
{
    const Theme *t = TH(u);
    const UiFrame *f = curc(u);
    int kind = frame_kind(f);
    char tmp[160];
    gfx_target(fb);
    gfx_clear(t->bg);
    gfx_rect(0, 14, GW, 1, t->line, 255);
    gfx_icon("signal", 10, 5, 2, t->soft, 255);
    gfx_text(F9, 19, 2, u->sys, t->soft, 255);
    gfx_text(F9, GW - 5 - gfx_text_w(F9, u->clock), 2, u->clock, t->soft, 255);
    if (kind == FR_HOME && !u->modal.on && !f->moved) {
        int hh = 44 + 4 + gfx_font_h(F18B) + 4 + gfx_font_h(F9), y = 15 + (177 - hh) / 2;
        gfx_mark(106, y);
        y += 48;
        gfx_text(F18B, (GW - gfx_text_w(F18B, "Settings")) / 2, y, "Settings", t->ink, 255);
        snprintf(tmp, sizeof tmp, "EternalOS %s . %s", u->version, u->sys);
        gfx_text(F9, (GW - gfx_text_w(F9, tmp)) / 2, y + gfx_font_h(F18B) + 4, tmp, t->soft, 255);
        return;
    }
    {
        const char *icon, *title = title_of(f, &icon), *body = "";
        gfx_icon(icon, 18, 8, 25, t->icon, 255);
        gfx_text(F14B, 32, 22 + (24 - gfx_font_h(F14B)) / 2, title, t->ink, 255);
        gfx_rrect(8, 52, 240, 132, 8, t->surface, 255);
        gfx_rring(8, 52, 240, 132, 8, 1, t->line, 255);
        if (u->modal.on && u->modal.top) body = u->modal.text;
        else if (u->modal.on) body = title;
        else if (kind == FR_HOME) body = home_items[f->sel].desc;
        else if (f->page == PG_SWITCH && !home_is_on(u, others_at(u, f->sel))) { static char need[64]; home_needs(others_at(u, f->sel), need, sizeof need); body = need; }
        else if (f->page == PG_SWITCH) body = "Restart as another system. Save your game first:\nan open game closes without saving.";
        else if (kind == FR_CHOICE) body = sb_help[f->page][f->row];
        else body = sb_help[f->page][f->sel];
        draw_text_block(F11, 17, 61, 222, body, t->soft, 15, 0);
        if (kind == FR_CHOICE && !u->modal.on) {
            char lines[10][96];
            int ln = wrap(F11, body, 222, lines, 10), y = 61 + ln * 15 + 6, x = 17;
            const sb_model *m = &u->model;
            int ci = sbm_choice_index((sb_model *)m, f->row);
            x += gfx_text(F11, x, y, "Current: ", t->ink, 255);
            gfx_text(F12B, x, y, ci >= 0 ? sbm_choice_label(m, f->row, ci) : "-", t->ink, 255);
        } else if (kind == FR_MENU && !u->modal.on && f->page >= 0) {
            const sb_row *r = &sb_pages[f->page].rows[f->sel];
            const char *v = sbm_row_value(&u->model, f->sel);
            if (r->kind == SB_ROW_INFO && v[0] && strcmp(v, "-") != 0) {
                char lines[10][96];
                int ln = wrap(F11, body, 222, lines, 10), y = 61 + (body[0] ? ln * 15 + 6 : 0);
                draw_text_block(F12B, 17, y, 222, v, t->ink, 15, 0);
            }
        }
    }
}

static void draw_tabs(const UI *u, uint16_t *fb)
{
    const Theme *t = TH(u);
    Tab tb[2];
    int n = tabs(u, tb), i;
    (void)fb;
    gfx_rect(0, 168, GW, 24, t->tab, 255);
    if (n == 2) gfx_rect(128, 168, 1, 24, 0xFFFFFF, 31);
    for (i = 0; i < n; i++) {
        int w = 13 + 4 + gfx_text_w(F11, tb[i].text), x = tb[i].x0 + (tb[i].x1 - tb[i].x0 - w) / 2;
        char ch[2] = {tb[i].key == K_A ? 'A' : 'B', 0};
        gfx_circle(x + 6, 180, 7, 0xFFFFFF, 41);
        gfx_text(F9, x + 6 - gfx_text_w(F9, ch) / 2, 180 - gfx_font_h(F9) / 2, ch, t->tabink, 255);
        gfx_text(F11, x + 17, 180 - gfx_font_h(F11) / 2 - 1, tb[i].text, t->tabink, 255);
    }
}

static void draw_item(const UI *u, const Cell *c, int kind, int focus)
{
    const Theme *t = TH(u);
    const UiFrame *f = curc(u);
    int dsi = u->dsi, dim = 0, primary = 0, chosen = 0, ty;
    const char *label = "", *icon = NULL, *value = "";
    if (kind == FR_HOME) {
        const Home *h = &home_items[c->i];
        label = h->label, icon = h->icon;
        if (!dsi) {
            gfx_rrect(c->x, c->y, c->w, c->h, 7, t->surface2, 255);
            gfx_rring(c->x, c->y, c->w, c->h, 7, focus ? 2 : 1, focus ? t->violet : t->line, 255);
            gfx_icon(icon, 16, c->x + 8, c->y + (c->h - 16) / 2, t->icon, 255);   /* icon left of the label: 5 rows of tiles */
            gfx_text(F10, c->x + 30, c->y + (c->h - gfx_font_h(F10)) / 2, label, t->ink, 255);
        } else {
            int px = focus ? 30 : 22;
            gfx_rrect(c->x, c->y, c->w, c->h, 12, t->surface2, 255);
            gfx_rring(c->x, c->y, c->w, c->h, 12, focus ? 2 : 1, focus ? t->violet : t->line, 255);
            gfx_icon(icon, px, c->x + (c->w - px) / 2, c->y + (c->h - px) / 2, t->icon, 255);
        }
        return;
    }
    if (f->page == PG_SWITCH) {
        const char *o[3];
        char tmp[40];
        others(u, o);
        snprintf(tmp, sizeof tmp, "Switch to %s", mode_label(o[c->i]));
        label = tmp;
        dim = !home_is_on(u, o[c->i]);
        icon = dsi ? NULL : "swap";
        goto row;
    }
    if (kind == FR_CHOICE) {
        label = sbm_choice_label(&u->model, f->row, c->i);
        chosen = c->i == f->pending;
    } else {
        const sb_row *r = &sb_pages[f->page].rows[c->i];
        label = r->label, value = r->kind == SB_ROW_ACTION ? "" : sbm_row_value(&u->model, c->i);
        if (r->kind == SB_ROW_INFO && (strlen(value) > 14)) value = "";
        dim = row_dim(u, f->page, c->i), primary = row_primary(f->page, c->i);
        if (!dsi) icon = page_icon[f->page];
    }
row:
    if (primary) {
        gfx_rrect(c->x, c->y, c->w, c->h, 7, t->violet, 255);
        if (focus) gfx_rring(c->x, c->y, c->w, c->h, 7, 2, t->tabink, 255);
        gfx_text(F12B, c->x + (c->w - gfx_text_w(F12B, label)) / 2, c->y + (c->h - gfx_font_h(F12B)) / 2, label, t->onviolet, 255);
        return;
    }
    ty = c->y + (c->h - gfx_font_h(F11)) / 2;
    if (!dsi) {
        gfx_rrect(c->x, c->y, c->w, c->h, 7, t->surface2, dim ? 115 : 255);
        gfx_rring(c->x, c->y, c->w, c->h, 7, focus ? 2 : 1, focus ? t->violet : t->line, 255);
    } else if (focus) {
        gfx_rrect(c->x, c->y, c->w, c->h, 6, t->surface2, 255);
        gfx_rring(c->x, c->y, c->w, c->h, 6, 2, t->violet, 255);
    } else
        gfx_rect(c->x, c->y + c->h - 1, c->w, 1, t->line, 255);
    {
        int x = c->x + 8;
        if (icon) { gfx_icon(icon, 15, x, c->y + (c->h - 15) / 2, fade(u, t->icon, dim), 255); x += 15 + 6; }
        gfx_text(F11, x, ty, label, fade(u, t->ink, dim), 255);
        if (value[0]) gfx_text(F10, c->x + c->w - 8 - gfx_text_w(F10, value), c->y + (c->h - gfx_font_h(F10)) / 2, value, fade(u, t->accent, dim), 255);
        if (chosen) {
            int cx = c->x + c->w - 8 - 4, cy = c->y + c->h / 2;
            gfx_circle(cx, cy, 7, t->violet, 255);
            gfx_circle(cx, cy, 6, t->surface2, 255);
            gfx_circle(cx, cy, 4, t->violet, 255);
        }
    }
}

void ui_draw_bottom(const UI *u, uint16_t *fb)
{
    const Theme *t = TH(u);
    const UiFrame *f = curc(u);
    int kind = frame_kind(f);
    gfx_target(fb);
    gfx_clear(t->bg);
    gfx_clip(0, 0, GW, 168);
    if (u->modal.on && !u->modal.top) {
        gfx_rrect(14, 14, 228, 140, 8, t->surface, 255);
        gfx_rring(14, 14, 228, 140, 8, 1, t->line, 255);
        {
            char lines[10][96];
            int n = wrap(F11, u->modal.text, 208, lines, 10), i, y0 = 14 + (140 - n * 15) / 2;
            for (i = 0; i < n; i++) gfx_text(F11, 14 + (228 - gfx_text_w(F11, lines[i])) / 2, y0 + i * 15, lines[i], t->ink, 255);
        }
    } else if (u->modal.on) {
        gfx_rrect(14, 14, 228, 140, 8, t->surface, 255);
        gfx_rring(14, 14, 228, 140, 8, 1, t->line, 255);
        gfx_text(F11, 14 + (228 - gfx_text_w(F11, "Shown on the upper screen.")) / 2, 14 + 70 - 15, "Shown on the upper screen.", t->ink, 255);
        gfx_text(F11, 14 + (228 - gfx_text_w(F11, "Press OK to go back.")) / 2, 14 + 70, "Press OK to go back.", t->ink, 255);
    } else {
        Cell c[NHOME];
        int n = layout(u, c), k, total = nrows(u, f), w0 = win(total, f->sel);
        if (kind == FR_HOME && u->dsi) {
            const char *nm = home_items[f->sel].label;
            int tw = 208 / NHOME;
            gfx_text(F12B, (GW - gfx_text_w(F12B, nm)) / 2, 118, nm, t->ink, 255);
            gfx_rrect(24, 146, 208, 8, 3, t->surface3, 255);
            gfx_rrect(24 + f->sel * 208 / NHOME, 146, tw, 8, 3, t->violet, 255);
        }
        if (kind == FR_CHOICE) gfx_text(F10, 12, 4, sb_pages[f->page].rows[f->row].label, t->soft, 255);
        for (k = 0; k < n; k++) draw_item(u, &c[k], kind, c[k].i == f->sel);
        if (kind != FR_HOME && total > VIS) {
            if (u->dsi) {
                int bh = VIS * 30 - 4, top0 = kind == FR_CHOICE ? 18 : 6;
                gfx_rrect(247, top0, 6, bh, 3, t->surface3, 255);
                gfx_rrect(247, top0 + w0 * bh / total, 6, VIS * bh / total, 3, t->violet, 255);
            } else {
                if (w0 > 0) { gfx_circle(243, 11, 9, t->surface3, 255); gfx_tri(239, 8, 8, 5, 1, t->ink); }
                if (w0 + VIS < total) { gfx_circle(243, 155, 9, t->surface3, 255); gfx_tri(239, 153, 8, 5, 0, t->ink); }
            }
        }
    }
    gfx_clip(0, 0, GW, GH);
    draw_tabs(u, fb);
}

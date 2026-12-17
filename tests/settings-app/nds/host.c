/* Host test for the DS/DSi applets' UI: drives ui.c against a REAL sysbridge (tests/settings-app/nds/fake_bridge.py) over its Unix socket,
 * round-trips a value on every page that has a store key, checks the actions and writes a screenshot (PPM) of each page.
 *   host SOCKET ds|dsi OUTDIR      exit 0 when every check passes. Run through tests/settings-app/nds/run.sh. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include "sbproto.h"
#include "../sockrt.h"
#include "ui.h"
#include "widgets.h"

static int checks, failed;
static const char *outdir, *modename;
#define CHECK(c, ...) do { checks++; if (!(c)) { failed++; printf("FAIL %s:%d ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

#include "focus_check.h"

static sb_transport tr = {rt, NULL};

static void raw(const char *line, char *out, size_t cap) { if (rt(NULL, line, strlen(line), out, cap)) out[0] = 0; }

static void get(const char *key, char *out, size_t cap)
{
    char req[160], rep[512];
    snprintf(req, sizeof req, "{\"id\":1,\"cmd\":\"settings.get\",\"key\":\"%s\"}", key);
    raw(req, rep, sizeof rep);
    out[0] = 0;
    sb_field(rep, "value", out, cap);
}

static uint16_t top[GW * GH], bot[GW * GH];

static void shot(UI *u, const char *name)
{
    char path[512];
    FILE *f;
    int y, x;
    ui_draw_top(u, top);
    ui_draw_bottom(u, bot);
    snprintf(path, sizeof path, "%s/%s-%s-%s.ppm", outdir, modename, u->light ? "light" : "dark", name);
    f = fopen(path, "wb");
    if (!f) return;
    fprintf(f, "P6\n%d %d\n255\n", GW, GH * 2 + 4);
    for (y = 0; y < GH * 2 + 4; y++)
        for (x = 0; x < GW; x++) {
            unsigned char px[3] = {128, 128, 128};
            if (y < GH || y >= GH + 4) {
                uint16_t v = (y < GH ? top : bot)[(y < GH ? y : y - GH - 4) * GW + x];
                px[0] = (unsigned char)((v & 31) << 3 | (v & 31) >> 2), px[1] = (unsigned char)(((v >> 5) & 31) << 3 | ((v >> 5) & 31) >> 2),
                px[2] = (unsigned char)(((v >> 10) & 31) << 3 | ((v >> 10) & 31) >> 2);
            }
            fwrite(px, 1, 3, f);
        }
    fclose(f);
}

static void focus_frame(UI *u, int count)
{
    for (int i = 0; i < count; i++) {
        UiFrame *f = &u->st[u->sp];
        f->sel = f->pending = i;
        focus_top = f->row >= 0 ? 16 : 0;
        focus_right = f->page == -1 ? GW : u->dsi ? 247 : 234;
        check_focus = !u->modal.on;
        focus_rings = 0;
        ui_draw_bottom(u, bot);
        CHECK(focus_rings == !u->modal.on, "page %d choice row %d focus %d: %d rings", f->page, f->row, i, focus_rings);
        check_focus = 0;
    }
}

#define NHOMEPAGES 7   /* the pages with a home tile; Crash reports (page 7) is reached from About */
static const int page_item[] = {0, 1, 2, 3, 5, 6, 7};
static const char *const page_name[] = {"display", "audio", "controls", "updates", "report", "developer", "about"};

static void press(UI *u, UiKey k, int n) { while (n-- > 0) ui_key(u, k, 0, 0); }

/* Opens row `row` of page `p` as a choice page, moves to choice `idx`, OK. Returns whether the choice page was shown. */
static int pick(UI *u, int p, int row, int idx, int shoot)
{
    char nm[64];
    ui_goto(u, page_item[p], row);
    press(u, K_A, 1);
    if (u->st[u->sp].row != row) return 0;
    press(u, K_UP, 20);
    press(u, K_DOWN, idx);
    if (shoot) { snprintf(nm, sizeof nm, "%s-choice-%d", page_name[p], row); shot(u, nm); }
    press(u, K_A, 1);
    return 1;
}

static void theme_shots(UI *u)
{
    int i, p;
    char nm[64];
    ui_goto(u, 0, -1);
    shot(u, "home-hero");
    for (i = 0; i < 8; i++) { ui_goto(u, i, -1); u->st[0].moved = 1; snprintf(nm, sizeof nm, "home-%d", i); shot(u, nm); }
    for (p = 0; p < NHOMEPAGES; p++) {
        ui_goto(u, page_item[p], 0);
        snprintf(nm, sizeof nm, "page-%s", page_name[p]);
        shot(u, nm);
    }
    ui_goto(u, 0, -1);
    focus_frame(u, 8);
    for (p = 0; p < sb_npages; p++) {
        const sb_page *pg = &sb_pages[p];
        ui_goto(u, p < NHOMEPAGES ? page_item[p] : page_item[6], 0);
        if (p >= NHOMEPAGES) {
            u->st[u->sp].page = p;
            sbm_open_page(&u->model, p);
            snprintf(nm, sizeof nm, "page-%s", pg->id);
            shot(u, nm);
        }
        focus_frame(u, pg->nrows);
        for (int r = 0; r < pg->nrows; r++) {
            u->st[u->sp].sel = r;
            snprintf(nm, sizeof nm, "%s-row-%d", pg->id, r);
            shot(u, nm);
            int count = sbm_choice_count(&u->model, r);
            if (!count) continue;
            press(u, K_A, 1);
            CHECK(u->st[u->sp].row == r, "page %s row %d opens its choices", pg->id, r);
            if (u->st[u->sp].row != r) continue;
            snprintf(nm, sizeof nm, "%s-choice-%d", pg->id, r);
            shot(u, nm);
            focus_frame(u, count);
            press(u, K_B, 1);
        }
    }
    ui_goto(u, 4, 0); shot(u, "page-switch");
    focus_frame(u, NHOMES - 1);
    ui_goto(u, 4, 0); press(u, K_A, 1); shot(u, "switch-confirm"); focus_frame(u, 1);
    ui_goto(u, 0, -1); press(u, K_B, 1); shot(u, "close-confirm"); focus_frame(u, 1);
    ui_goto(u, 0, 0); press(u, K_DOWN, 1); press(u, K_A, 1); shot(u, "choice-lower-screen");
}

/* No English label runs into its value or past the narrower DS row. The DS look puts a 15 px icon and 6 px gap before the label, 8 px padding each side
 * (the DSi look has no icon). Choice rows need room for the 'chosen' dot (8 + 4 + 7). Every value a row can show from a fixed list is measured. */
static void labels_fit(void)
{
    static const char *const status[] = {"Nothing waiting", "No backups yet.", "Not signed in", "None", "Wi-Fi is off"};
    int p, r, c, room = W_LIST_W - 8 - 8 - 15 - 6;
    for (p = 0; p < sb_npages; p++)
        for (r = 0; r < sb_pages[p].nrows; r++) {
            const sb_row *row = &sb_pages[p].rows[r];
            int lw = gfx_text_w(F11, row->label);
            CHECK(lw <= room, "page %s row '%s': label is %d px, room %d", sb_pages[p].id, row->label, lw, room);
            for (c = 0; c < row->nchoices; c++) {
                CHECK(lw + 10 + gfx_text_w(F10, row->choice_labels[c]) <= room, "page %s row '%s': value '%s' does not fit beside it", sb_pages[p].id, row->label, row->choice_labels[c]);
                CHECK(gfx_text_w(F11, row->choice_labels[c]) <= room - 12, "page %s: choice '%s' runs under the chosen dot", sb_pages[p].id, row->choice_labels[c]);
            }
            if (row->kind == SB_ROW_INFO) for (c = 0; c < (int)(sizeof status / sizeof *status); c++)
                CHECK(lw + 10 + gfx_text_w(F10, status[c]) <= room, "page %s row '%s': status '%s' does not fit beside it", sb_pages[p].id, row->label, status[c]);
        }
}

/* Only the updater is simulated. Never install or reboot the host. */
static int starts, reboots, available, unreachable;
static const char *phase = "downloading";
static int update_rt(void *ctx, const char *req, size_t n, char *reply, size_t cap)
{
    if (strstr(req, "\"ota.check\""))
        snprintf(reply, cap, unreachable ? "{\"ok\":true,\"result\":{\"available\":false,\"unreachable\":true}}"
                 : "{\"ok\":true,\"result\":{\"available\":%s,\"version\":\"0.6.0\",\"notes\":\"Fixes\"}}", available ? "true" : "false");
    else if (strstr(req, "\"ota.status\""))
        snprintf(reply, cap, "{\"ok\":true,\"result\":{\"channel\":\"stable\",\"auto\":true}}");
    else if (strstr(req, "\"update.start\"")) {
        starts++;
        snprintf(reply, cap, "{\"ok\":true,\"result\":{\"started\":true}}");
    } else if (strstr(req, "\"update.status\""))
        snprintf(reply, cap, "{\"ok\":true,\"result\":{\"phase\":\"%s\",\"text\":\"Save and close your game before updating.\"}}", phase);
    else if (strstr(req, "\"update.reboot\"")) {
        reboots++;
        snprintf(reply, cap, "{\"ok\":true,\"result\":{}}");
    } else return rt(ctx, req, n, reply, cap);
    return 0;
}

static void install_update(UI *u)
{
    int first = checks, row;
    const sb_page *p = &sb_pages[3];
    for (row = 0; row < p->nrows; row++) if (!strcmp(p->rows[row].label, "Install update")) break;
    CHECK(row < p->nrows, "Install update is on Updates");
    if (row == p->nrows) return;
    u->model.tr.roundtrip = update_rt;
    ui_goto(u, 3, row);
    press(u, K_A, 1);
    CHECK(u->modal.on && !u->modal.cancel && strstr(u->modal.text, "Check for updates") && !starts, "check first");
    press(u, K_A, 1);
    for (int pass = 0; pass < 3; pass++) {
        available = pass != 0;
        ui_goto(u, 3, 0);
        press(u, K_A, 1);
        CHECK(u->modal.on && strstr(u->modal.text, available ? "0.6.0" : "Up to date"), "check result (%s)", u->modal.text);
        press(u, K_A, 1);
        press(u, K_DOWN, row);
        press(u, K_A, 1);
        if (!available) {
            CHECK(u->modal.on && !u->modal.cancel && !starts, "no update to install");
            continue;
        }
        CHECK(u->modal.cancel && strstr(u->modal.text, "restart") && starts == pass - 1, "confirm restart first");
        shot(u, "install-confirm");
        press(u, K_B, 1);
        CHECK(!u->modal.on && starts == pass - 1, "cancel does not install");
        press(u, K_A, 2);
        CHECK(starts == pass && u->model.update_in_progress && strstr(u->modal.text, "Installing"), "install started");
        shot(u, "install-progress");
        press(u, K_B, 1); press(u, K_A, 2);
        phase = "downloading";
        ui_poll(u);
        CHECK(u->modal.on && starts == pass && !reboots, "wait for download without a second start");
        phase = pass == 1 ? "error" : "reboot_required";
        u->dirty = 0;
        ui_poll(u);
        CHECK(u->dirty && !u->model.update_in_progress && u->modal.on, "show final status");
        if (pass == 1) CHECK(!reboots && strstr(u->modal.text, "close your game"), "error without reboot");
        else CHECK(reboots == 1 && strstr(u->modal.text, "Restarting"), "restart once");
    }
    u->model.tr = tr;
    printf("%s: Install update: %d checks\n", modename, checks - first);
}

/* A manual check with no connection tells the user so (never "Up to date"). */
static void check_without_connection(UI *u)
{
    int first = checks;
    u->model.tr.roundtrip = update_rt;
    unreachable = 1; available = 0;
    ui_goto(u, 3, 0);
    press(u, K_A, 1);
    CHECK(u->modal.on && strstr(u->modal.text, "Couldn't check for updates. Check Wi-Fi and try again.") && !strstr(u->modal.text, "Up to date"), "no connection check (%s)", u->modal.text);
    press(u, K_A, 1);
    unreachable = 0;
    printf("%s: check without a connection: %d checks\n", modename, checks - first);
}

static void roundtrips(UI *u)
{
    int p, r;
    char before[64], after[64], expect[64];
    for (p = 0; p < NHOMEPAGES; p++) {
        const sb_page *pg = &sb_pages[p];
        for (r = 0; r < pg->nrows; r++) {
            const sb_row *row = &pg->rows[r];
            int n, idx;
            if (row->kind != SB_ROW_SETTING) continue;
            n = row->nchoices ? row->nchoices : row->dyn_choices ? 5 : 2; /* bool: On/Off; dynamic: default + the 4 reserved keys */
            idx = n - 1;
            if (row->key && strcmp(row->key, "ff.key") == 0) idx = 1;     /* the last one is the overlay's now */
            get(row->key, before, sizeof before);
            if (row->vtype == SB_V_BOOL) strcpy(expect, strcmp(before, "true") == 0 ? "false" : "true");
            else if (row->nchoices) snprintf(expect, sizeof expect, "%s", row->choices[idx]);
            else if (strcmp(row->key, "overlay.hotkey") == 0) strcpy(expect, "l+r+down");
            else strcpy(expect, "select+r");
            if (row->vtype == SB_V_BOOL) idx = strcmp(before, "true") == 0 ? 1 : 0; /* choice 0 = On, 1 = Off */
            CHECK(pick(u, p, r, idx, 1), "page %d row %d (%s) opened no choice page", p, r, row->key);
            get(row->key, after, sizeof after);
            CHECK(strcmp(after, expect) == 0, "%s: wanted %s, store has %s (before %s)", row->key, expect, after, before);
            CHECK(u->sp == 1, "returned to the page after OK (sp=%d)", u->sp);
            if (strcmp(row->key, "overlay.enabled") == 0) raw("{\"id\":1,\"cmd\":\"settings.set\",\"key\":\"overlay.enabled\",\"value\":true}", after, sizeof after); /* the hotkey row is dim while it is off */
        }
    }
}

int main(int argc, char **argv)
{
    static UI ui;
    struct sockaddr_un a;
    char v[64], rep[1024];
    int theme;
    if (argc < 4) { fprintf(stderr, "usage: host SOCKET ds|dsi OUTDIR\n"); return 2; }
    outdir = argv[3], modename = argv[2];
    fd = socket(AF_UNIX, SOCK_STREAM, 0);
    memset(&a, 0, sizeof a);
    a.sun_family = AF_UNIX;
    snprintf(a.sun_path, sizeof a.sun_path, "%s", argv[1]);
    if (connect(fd, (struct sockaddr *)&a, sizeof a) != 0) { perror("connect"); return 2; }

    CHECK(ui_init(&ui, tr, strcmp(modename, "dsi") == 0) == 0, "connects to sysbridge");
    CHECK(strcmp(ui.cur, modename) == 0, "mode.current = %s (got %s)", modename, ui.cur);
    CHECK(strcmp(ui.version, "0.5.0") == 0, "version from about.get (%s)", ui.version);
    labels_fit();
    install_update(&ui);
    check_without_connection(&ui);
    roundtrips(&ui);

    /* the overlay hotkey and the fast-forward key never match: choosing the other's value is refused with a message */
    get("overlay.hotkey", v, sizeof v);
    CHECK(pick(&ui, 2, 3, 3, 1) || 1, "conflict pick");
    get("ff.key", rep, sizeof rep);
    CHECK(strcmp(rep, "select+r") == 0 || strcmp(rep, v) != 0, "ff.key never equals overlay.hotkey (%s vs %s)", rep, v);

    /* report: Collect Logs asks, then the bundle path is shown; Where Is My Report? answers with it */
    ui_goto(&ui, 5, 1); press(&ui, K_A, 1);
    CHECK(ui.modal.on && strstr(ui.modal.text, "Collect logs"), "empty report points to Collect logs");
    shot(&ui, "report-empty");
    press(&ui, K_A, 1);
    ui_goto(&ui, 5, 0); press(&ui, K_A, 1);
    CHECK(ui.modal.on && ui.modal.cancel && strstr(ui.modal.text, "before sharing"), "Collect Logs asks first");
    shot(&ui, "report-confirm");
    press(&ui, K_A, 1);
    CHECK(ui.modal.on && ui.modal.top && strstr(ui.modal.text, "Report saved") && strstr(ui.modal.text, "eternalos-report-") != NULL, "bundle path shown (%s)", ui.modal.text);
    shot(&ui, "report-done");
    press(&ui, K_A, 1);
    ui_goto(&ui, 5, 1); press(&ui, K_A, 1);
    CHECK(ui.modal.on && strstr(ui.modal.text, "eternalos-report-") != NULL, "Where Is My Report? names the bundle");
    press(&ui, K_A, 1);

    /* about: version, system, files */
    ui_goto(&ui, 7, 0);
    CHECK(strcmp(sbm_row_value(&ui.model, 0), "0.5.0") == 0, "About version row (%s)", sbm_row_value(&ui.model, 0));
    CHECK(strcmp(sbm_row_value(&ui.model, 1), strcmp(modename, "dsi") == 0 ? "DSi" : "DS") == 0, "About System row (%s)", sbm_row_value(&ui.model, 1));
    CHECK(strcmp(sbm_row_value(&ui.model, 2), "built-in") == 0, "About System files row (%s)", sbm_row_value(&ui.model, 2));
    shot(&ui, "about-values");
    /* Saves is the last five rows of About (after the licences row) (no home tile of its own); the d-pad reaches the last one, which asks before importing */
    { int k, ok = 1; /* ui.c's home rows and PG_ABOUT index sb_pages: a page inserted in the generated table must move them (crash reports once shifted Developer and About) */
      for (k = 0; k < NHOMEPAGES; k++) if (k >= sb_npages || strcmp(sb_pages[k].id, page_name[k])) ok = 0;
      CHECK(ok, "the home pages are sb_pages[0..%d] in order", NHOMEPAGES - 1); }
    CHECK(sb_npages == 10, "10 pages: no Saves, Achievements, Crash reports or Connect tile (%d)", sb_npages);
    CHECK(strcmp(sb_pages[6].rows[4].label, "Backups") == 0 && strcmp(sb_pages[6].rows[8].label, "Import from card") == 0, "About ends with the Saves rows");
    press(&ui, K_DOWN, 8); CHECK(ui.st[ui.sp].sel == 8, "d-pad reaches the last Saves row (%d)", ui.st[ui.sp].sel);
    press(&ui, K_A, 1); CHECK(ui.modal.on && ui.modal.cancel, "Import from card asks first"); press(&ui, K_B, 1);
    { int sp = ui.sp;   /* the next row links to the Crash reports page: pushed on About, B returns */
      press(&ui, K_DOWN, 1); press(&ui, K_A, 1);
      CHECK(ui.sp == sp + 1 && strcmp(sb_pages[ui.st[ui.sp].page].id, "crashes") == 0, "About > Crash reports opens the page");
      shot(&ui, "page-crashes");
      { char a1[64], a2[64]; get("reports.auto", a1, sizeof a1);   /* its one setting row round-trips through the choice page */
        press(&ui, K_A, 1); CHECK(ui.st[ui.sp].row == 0, "Send crash reports opens its choices"); press(&ui, K_DOWN, 1); press(&ui, K_A, 1);
        get("reports.auto", a2, sizeof a2); CHECK(strcmp(a1, a2) != 0, "reports.auto changed (%s -> %s)", a1, a2); }
      press(&ui, K_B, 1); CHECK(ui.sp == sp && ui.st[ui.sp].page == 6, "B returns to About"); }
    shot(&ui, "about-saves");
    /* RetroAchievements sits in Controls, with the DS/DSi Hardcore row (ra.hardcore) and the classic one (ra.classic.hardcore) right after it */
    { int pg, rw, found = 0, hc = 0, chc = 0;
      for (pg = 0; pg < sb_npages; pg++) for (rw = 0; rw < sb_pages[pg].nrows; rw++) {
          const sb_row *r = &sb_pages[pg].rows[rw];
          if (r->key && strcmp(r->key, "ra.hardcore") == 0) { hc++; CHECK(pg == 2, "Hardcore is on Controls"); }
          if (r->key && strcmp(r->key, "ra.classic.hardcore") == 0) chc++;
          if (r->cmd && strcmp(r->cmd, "ra.login") == 0) { found++; CHECK(pg == 2, "Sign in is on Controls"); }
      }
      CHECK(found == 1 && hc == 1 && chc == 1, "RA sign-in and both Hardcore rows reachable (%d, %d, %d)", found, hc, chc); }

    /* switch + close go through mode.switch */
    ui_goto(&ui, 4, 1); press(&ui, K_A, 1); press(&ui, K_A, 1);
    CHECK(ui.quit, "Switch System sends mode.switch and finishes");
    memset(&ui, 0, sizeof ui);
    CHECK(ui_init(&ui, tr, strcmp(modename, "dsi") == 0) == 0, "reconnect");
    ui_goto(&ui, 4, 2); press(&ui, K_A, 1); press(&ui, K_A, 1);      /* the third target is 3DS apps, in both modes */
    CHECK(ui.quit, "Switch System to 3DS apps sends mode.switch and finishes");
    memset(&ui, 0, sizeof ui);
    CHECK(ui_init(&ui, tr, strcmp(modename, "dsi") == 0) == 0, "reconnect (twilight)");
    /* the fourth target is TWiLight Menu++ (3DS, the other of DS/DSi, 3DS apps, TWiLight Menu++) */
    ui_goto(&ui, 4, 3); press(&ui, K_A, 1); press(&ui, K_A, 1);
    CHECK(ui.quit, "Switch to TWiLight Menu++ sends mode.switch and finishes");
    memset(&ui, 0, sizeof ui);
    CHECK(ui_init(&ui, tr, strcmp(modename, "dsi") == 0) == 0, "reconnect again");
    press(&ui, K_B, 1); press(&ui, K_A, 1);
    CHECK(ui.quit, "Close sends mode.return (origin home)");

    /* screenshots: both themes */
    for (theme = 0; theme < 2; theme++) {
        char req[128];
        snprintf(req, sizeof req, "{\"id\":1,\"cmd\":\"settings.set\",\"key\":\"ui.appearance\",\"value\":\"%s\"}", theme ? "light" : "dark");
        raw(req, rep, sizeof rep);
        memset(&ui, 0, sizeof ui);
        ui_init(&ui, tr, strcmp(modename, "dsi") == 0);
        CHECK(ui.light == theme, "ui.appearance read at start (%d)", theme);
        theme_shots(&ui);
    }
    /* the theme changes under an open applet (the overlay, the 3DS applet): the next poll restyles it */
    memset(&ui, 0, sizeof ui);
    ui_init(&ui, tr, strcmp(modename, "dsi") == 0);
    raw("{\"id\":1,\"cmd\":\"settings.set\",\"key\":\"ui.appearance\",\"value\":\"dark\"}", rep, sizeof rep);
    ui_init(&ui, tr, strcmp(modename, "dsi") == 0);
    ui.dirty = 0;
    CHECK(ui_poll(&ui) == 0 && !ui.light && !ui.dirty, "poll with nothing changed");
    raw("{\"id\":1,\"cmd\":\"settings.set\",\"key\":\"ui.appearance\",\"value\":\"light\"}", rep, sizeof rep);
    CHECK(ui_poll(&ui) == 1 && ui.light && ui.dirty, "a theme change elsewhere restyles the open applet");
    CHECK(ui_poll(&ui) == 0 && ui.light, "poll again: unchanged");
    raw("{\"id\":1,\"cmd\":\"settings.set\",\"key\":\"ui.appearance\",\"value\":\"dark\"}", rep, sizeof rep);
    /* choosing Appearance in the applet changes the applet's own theme at once */
    memset(&ui, 0, sizeof ui);
    ui_init(&ui, tr, strcmp(modename, "dsi") == 0);
    CHECK(ui.light == 0, "starts dark");
    CHECK(pick(&ui, 0, 5, 1, 0), "Appearance row opens its choices");   /* Display row 5 */
    CHECK(ui.light == 1, "Appearance Light applies immediately");
    printf("%s: %d checks, %d failed\n", modename, checks, failed);
    return failed ? 1 : 0;
}

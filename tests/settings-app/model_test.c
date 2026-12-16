/* Host-built tests for the page model against a scripted fake sysbridge (a tiny in-memory settings store). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "model.h"
#include "sbproto.h"

static int fails, runs;
#define CHECK(c) do { runs++; if (!(c)) { fails++; printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)

static char top[16] = "original", res[8] = "auto", hot[16] = "default", channel[8] = "stable";
static int overlay = 0, auto_upd = 1, hardcore = 0, signed_in = 0;
static char last_password[64], last_req[600];
static int calls;
static int answer_confirm = 1;

static int fake(void *ctx, const char *req, size_t n, char *reply, size_t cap)
{
    char cmd[40], v[64], k[64];
    (void)ctx; (void)n;
    calls++;
    snprintf(last_req, sizeof last_req, "%s", req);
    /* crude: the request is our own codec's output */
    { const char *p = strstr(req, "\"cmd\":\""); size_t i = 0; p += 7; while (*p != '"' && i < sizeof cmd - 1) cmd[i++] = *p++; cmd[i] = 0; }
    if (!strcmp(cmd, "hello")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"api\": 1, \"device\": \"qemu-vm\"}}");
    else if (!strcmp(cmd, "settings.all"))
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"values\": {\"overlay.enabled\": %s, \"overlay.hotkey\": \"%s\", \"screen.top.mode\": \"%s\", "
                 "\"screen.bottom.mode\": \"original\", \"gfx.resolution\": \"%s\", \"ra.hardcore\": %s}}}", overlay ? "true" : "false", hot, top, res, hardcore ? "true" : "false");
    else if (!strcmp(cmd, "settings.set")) {
        sb_field(req, "key", k, sizeof k); sb_field(req, "value", v, sizeof v);
        if (!strcmp(k, "screen.top.mode")) { if (strcmp(v, "original") && strcmp(v, "fill") && strcmp(v, "integer")) goto bad; strcpy(top, v); }
        else if (!strcmp(k, "gfx.resolution")) strcpy(res, v);
        else if (!strcmp(k, "overlay.enabled")) overlay = !strcmp(v, "true");
        else if (!strcmp(k, "overlay.hotkey")) strcpy(hot, v);
        else if (!strcmp(k, "ra.hardcore")) hardcore = !strcmp(v, "true");
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {}}");
    }
    else if (!strcmp(cmd, "profile.reserved_keys")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"keys\": [\"default\", \"f12\"]}}");
    else if (!strcmp(cmd, "ota.status")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"version\": \"0.3.0\", \"state\": \"idle\", \"channel\": \"%s\", \"auto\": %s}}", channel, auto_upd ? "true" : "false");
    else if (!strcmp(cmd, "ota.channel")) { sb_field(req, "channel", v, sizeof v); strcpy(channel, v); snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"channel\": \"%s\"}}", channel); }
    else if (!strcmp(cmd, "ota.auto")) { sb_field(req, "enabled", v, sizeof v); auto_upd = !strcmp(v, "true"); snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"enabled\": %s}}", v); }
    else if (!strcmp(cmd, "ota.check")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"available\": true, \"version\": \"0.4.0\", \"notes\": \"Fixes\\nMore fixes\"}}");
    else if (!strcmp(cmd, "ota.rollback")) snprintf(reply, cap, "{\"v\": 1, \"ok\": false, \"error\": \"no_previous\"}");
    else if (!strcmp(cmd, "ra.status")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"signed_in\": %s, \"user\": \"%s\"}}", signed_in ? "true" : "false", signed_in ? "kyle" : "");
    else if (!strcmp(cmd, "ra.login")) { sb_field(req, "password", last_password, sizeof last_password); signed_in = 1; snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"signed_in\": true, \"user\": \"kyle\"}}"); }
    else if (!strcmp(cmd, "report.collect")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"path\": \"/var/lib/eternalos/reports/r.tar.gz\", \"bytes\": 10}}");
    else if (!strcmp(cmd, "about.get")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"version\": \"0.3.0\", \"device\": \"qemu-vm\"}}");
    else goto bad;
    return 0;
bad:
    snprintf(reply, cap, "{\"v\": 1, \"ok\": false, \"error\": \"bad_value\"}");
    return 0;
}

static int prompt(void *ui, const char *label, int secret, char *out, size_t cap)
{
    (void)ui; (void)secret;
    snprintf(out, cap, "%s", !strcmp(label, "user") ? "kyle" : "hunter2");
    return 1;
}
static int confirm(void *ui, const char *msg) { (void)ui; (void)msg; return answer_confirm; }

static int page_index(const char *id) { int i; for (i = 0; i < sb_npages; i++) if (!strcmp(sb_pages[i].id, id)) return i; return -1; }
static int row_index(int page, const char *label)
{
    int i;
    for (i = 0; i < sb_pages[page].nrows; i++) if (sb_pages[page].rows[i].label && !strcmp(sb_pages[page].rows[i].label, label)) return i;
    return -1;
}

int main(void)
{
    static sb_model m;
    sb_transport tr = { fake, NULL };
    sb_ui ui = { prompt, confirm, NULL };
    int p, r;
    sbm_init(&m, tr, ui);
    CHECK(sbm_connect(&m) == 0 && !strcmp(m.device, "qemu-vm"));

    CHECK(sb_npages == 7);
    p = page_index("screen"); CHECK(p >= 0);
    sbm_open_page(&m, p);
    CHECK(!strcmp(sbm_row_value(&m, 0), "Original"));
    sbm_activate(&m, 0); CHECK(!strcmp(top, "fill") && !strcmp(sbm_row_value(&m, 0), "Fill"));
    sbm_activate(&m, 0); CHECK(!strcmp(top, "integer"));
    sbm_activate(&m, 0); CHECK(!strcmp(top, "original"));
    sbm_adjust(&m, 0, -1); CHECK(!strcmp(top, "integer"));

    p = page_index("resolution"); sbm_open_page(&m, p);
    CHECK(!strcmp(sbm_row_value(&m, 0), "Auto"));
    sbm_adjust(&m, 0, 1); CHECK(!strcmp(res, "1x"));
    sbm_adjust(&m, 0, -1); CHECK(!strcmp(res, "auto"));

    p = page_index("overlay"); sbm_open_page(&m, p);
    CHECK(!strcmp(sbm_row_value(&m, 0), "Off"));
    sbm_activate(&m, 0); CHECK(overlay == 1 && !strcmp(sbm_row_value(&m, 0), "On"));
    CHECK(!strcmp(sbm_row_value(&m, 1), "default"));
    sbm_activate(&m, 1); CHECK(!strcmp(hot, "f12"));   /* dynamic choices from profile.reserved_keys */
    sbm_activate(&m, 1); CHECK(!strcmp(hot, "default"));

    p = page_index("updates"); sbm_open_page(&m, p);
    r = row_index(p, "ds-os version"); CHECK(!strcmp(sbm_row_value(&m, r), "0.3.0"));
    r = row_index(p, "Channel"); CHECK(!strcmp(sbm_row_value(&m, r), "Stable"));
    sbm_activate(&m, r); CHECK(!strcmp(channel, "beta") && !strcmp(sbm_row_value(&m, r), "Beta"));
    r = row_index(p, "Automatic updates"); CHECK(!strcmp(sbm_row_value(&m, r), "On"));
    sbm_activate(&m, r); CHECK(auto_upd == 0 && !strcmp(sbm_row_value(&m, r), "Off"));
    r = row_index(p, "Check for update"); sbm_activate(&m, r);
    CHECK(strstr(sbm_status(&m), "0.4.0") && !strncmp(sbm_detail(&m), "Fixes\nMore", 10));
    CHECK(!strcmp(sbm_row_value(&m, row_index(p, "Changelog")), "Fixes")); /* first line in the row */
    r = row_index(p, "Roll back"); answer_confirm = 0; calls = 0; sbm_activate(&m, r); CHECK(calls == 0 && !strcmp(sbm_status(&m), "Cancelled"));
    answer_confirm = 1; sbm_activate(&m, r); CHECK(!strcmp(sbm_status(&m), "Error: no_previous"));

    p = page_index("ra"); sbm_open_page(&m, p);
    CHECK(!strcmp(sbm_row_value(&m, 0), "-"));
    sbm_activate(&m, row_index(p, "Sign in"));
    CHECK(!strcmp(last_password, "hunter2") && !strcmp(sbm_row_value(&m, 0), "kyle"));
    CHECK(strstr(sbm_status(&m), "hunter2") == NULL && strstr(sbm_detail(&m), "hunter2") == NULL);
    sbm_activate(&m, row_index(p, "Hardcore mode")); CHECK(hardcore == 1);

    p = page_index("report"); sbm_open_page(&m, p);
    sbm_activate(&m, 0); CHECK(!strcmp(sbm_detail(&m), "/var/lib/eternalos/reports/r.tar.gz") && !strcmp(sbm_status(&m), "Report saved"));

    p = page_index("about"); sbm_open_page(&m, p);
    CHECK(!strcmp(sbm_row_value(&m, 1), "qemu-vm"));
    printf("%d checks, %d failed\n", runs, fails);
    return fails != 0;
}

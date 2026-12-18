/* Host-built tests for the page model against a scripted fake sysbridge (a tiny in-memory settings store). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "applet.h"
#include "sbproto.h"

static int fails, runs;
#define CHECK(c) do { runs++; if (!(c)) { fails++; printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)

static char appearance[16]="dark";
static char top[16] = "fit", bot[16] = "fit", integer_scale[8] = "false", res[8] = "auto", hot[16] = "default", channel[8] = "stable";
static int overlay = 0, auto_upd = 1;
static int calls, fail_get;
static int answer_confirm = 1;
static int ssh_usb = 1, ssh_wifi = 0, adb_usb = 0;
static char ssh_pw[16] = "k7m3q9xt4pwd";
static char rep_cat[16] = "bug", rep_note[64];
static char saves_number[32];
static int saves_backups, saves_cmds;
static char ra_user[40], ra_pass[40], ra_seen_user[40], ra_seen_pass[40];
static int ra_logins, ra_logouts, ra_fail;
static int rep_shots = 1, rep_begins, rep_queued, rep_offline;
static int hb_new = 1, hb_updates, hb_missing;
static int install_requests, reboot_requests, check_unreachable, rollback_ok;
static const char *install_phase = "downloading";
static char home_cur[8] = "3ds", switched[8];   /* mode.current / the last mode.switch */
static int home_dsi_on = 0, home_other = 0, switches, switch_fail;   /* home_other: homes.status lists the Other home (a device with the other-home capability) */
/* SR-06: the device holds ssh-on-Wi-Fi, the password and a new password until the chord (confirm_gate); kind 0 = nothing pending */
static int confirm_gate, conf_kind, conf_wait, conf_polls_left, conf_refuse, conf_lost, conf_requests, conf_status_calls;
static const char *const CONF_PROMPT[] = { "", "Turn on SSH over Wi-Fi? Hold L + R for 2 seconds to confirm, press B to cancel.",
    "Show the SSH password? Hold L + R for 2 seconds to confirm, press B to cancel.", "Make a new SSH password? Hold L + R for 2 seconds to confirm, press B to cancel." };
static int conf_hold(int kind, char *reply, size_t cap)
{
    if (conf_kind) { snprintf(reply, cap, "{\"v\": 1, \"ok\": false, \"error\": \"confirm_busy\", \"message\": \"Another confirmation is waiting. Finish or cancel it first.\"}"); return 1; }
    conf_kind = kind; conf_polls_left = conf_wait; conf_requests++;
    snprintf(reply, cap, "{\"v\": 1, \"ok\": false, \"error\": \"confirm_pending\", \"message\": \"%s\", \"token\": \"tok1\", \"expires_s\": 30}", CONF_PROMPT[kind]);
    return 1;
}

static int fake(void *ctx, const char *req, size_t n, char *reply, size_t cap)
{
    char cmd[40], v[64], k[64];
    (void)ctx; (void)n;
    calls++;
    /* crude: the request is our own codec's output */
    { const char *p = strstr(req, "\"cmd\":\""); size_t i = 0; p += 7; while (*p != '"' && i < sizeof cmd - 1) cmd[i++] = *p++; cmd[i] = 0; }
    if (!strcmp(cmd, "hello")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"api\": 1, \"device\": \"qemu-vm\"}}");
    else if (confirm_gate && !strcmp(cmd, "dev.password")) conf_hold(2, reply, cap);
    else if (confirm_gate && !strcmp(cmd, "dev.password.new")) conf_hold(3, reply, cap);
    else if (confirm_gate && !strcmp(cmd, "settings.set") && sb_field(req, "key", k, sizeof k) && !strcmp(k, "dev.ssh.wifi") && sb_field(req, "value", v, sizeof v) && !strcmp(v, "true")) conf_hold(1, reply, cap);
    else if (!strcmp(cmd, "confirm.status")) {
        conf_status_calls++;
        if (!conf_kind || conf_lost) { conf_kind = 0; snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"state\": \"idle\"}}"); }
        else if (conf_polls_left > 0) { conf_polls_left--; snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"state\": \"pending\", \"prompt\": \"%s\", \"left_s\": 20, \"hold\": 0.0, \"mine\": true}}", CONF_PROMPT[conf_kind]); }
        else if (conf_refuse) { conf_kind = 0; snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"state\": \"refused\", \"reason\": \"cancelled\"}}"); }
        else {
            int kind = conf_kind; conf_kind = 0;
            if (kind == 1) { ssh_wifi = 1; snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"state\": \"applied\"}}"); }
            else { if (kind == 3) strcpy(ssh_pw, "n3wp4ssw0rd2"); snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"state\": \"applied\", \"password\": \"%s\"}}", ssh_pw); }
        }
    }
    else if (!strcmp(cmd, "settings.all"))
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"values\": {\"overlay.enabled\": %s, \"overlay.hotkey\": \"%s\", \"screen.top.mode\": \"%s\", "
                 "\"screen.bottom.mode\": \"%s\", \"screen.integer\": %s, \"ui.appearance\": \"%s\", \"gfx.resolution\": \"%s\", "
                 "\"dev.ssh.usb\": %s, \"dev.ssh.wifi\": %s, \"dev.adb.usb\": %s, \"localplay.enabled\": false}}}", overlay ? "true" : "false", hot, top, bot, integer_scale, appearance, res,
                 ssh_usb ? "true" : "false", ssh_wifi ? "true" : "false", adb_usb ? "true" : "false");
    else if (!strcmp(cmd, "settings.get")) {
        sb_field(req, "key", k, sizeof k);
        if (fail_get || strcmp(k, "ui.appearance")) goto bad;
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"key\": \"ui.appearance\", \"value\": \"%s\"}}", appearance);
    }
    else if (!strcmp(cmd, "settings.set")) {
        sb_field(req, "key", k, sizeof k); sb_field(req, "value", v, sizeof v);
        if (!strcmp(k, "screen.top.mode")) { if (strcmp(v, "fit") && strcmp(v, "fill") && strcmp(v, "matched")) goto bad; strcpy(top, v); }
        else if (!strcmp(k, "screen.bottom.mode")) strcpy(bot, v);
        else if (!strcmp(k, "screen.integer")) strcpy(integer_scale, v);
        else if (!strcmp(k,"ui.appearance")) strcpy(appearance,v);
        else if (!strcmp(k, "gfx.resolution")) strcpy(res, v);
        else if (!strcmp(k, "overlay.enabled")) overlay = !strcmp(v, "true");
        else if (!strcmp(k, "overlay.hotkey")) strcpy(hot, v);
        else if (!strcmp(k, "dev.ssh.usb")) ssh_usb = !strcmp(v, "true");
        else if (!strcmp(k, "dev.ssh.wifi")) ssh_wifi = !strcmp(v, "true");
        else if (!strcmp(k, "dev.adb.usb")) adb_usb = !strcmp(v, "true");
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {}}");
    }
    else if (!strcmp(cmd, "profile.reserved_keys")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"keys\": [\"default\", \"f12\"]}}");
    else if (!strcmp(cmd, "ota.status")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"version\": \"0.3.0\", \"state\": \"idle\", \"channel\": \"%s\", \"auto\": %s}}", channel, auto_upd ? "true" : "false");
    else if (!strcmp(cmd, "ota.channel")) { sb_field(req, "channel", v, sizeof v); strcpy(channel, v); snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"channel\": \"%s\"}}", channel); }
    else if (!strcmp(cmd, "ota.auto")) { sb_field(req, "enabled", v, sizeof v); auto_upd = !strcmp(v, "true"); snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"enabled\": %s}}", v); }
    else if (!strcmp(cmd, "ota.check") && check_unreachable) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"available\": false, \"unreachable\": %s}}", check_unreachable == 1 ? "true" : "false");
    else if (!strcmp(cmd, "ota.check")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"available\": true, \"version\": \"0.4.0\", \"notes\": \"Fixes\\nMore fixes\"}}");
    else if (!strcmp(cmd, "update.start")) { install_requests++; snprintf(reply, cap, "{\"ok\":true,\"result\":{\"started\":true}}"); }
    else if (!strcmp(cmd, "update.status")) snprintf(reply, cap, "{\"ok\":true,\"result\":{\"phase\":\"%s\",\"error\":{\"text\":\"Save and close your game before updating.\"}}}", install_phase);
    else if (!strcmp(cmd, "update.reboot")) { reboot_requests++; snprintf(reply, cap, "{\"ok\":true,\"result\":{}}"); }
    else if (!strcmp(cmd, "hbmenu.status") && hb_missing) snprintf(reply, cap, "{\"ok\":false,\"error\":\"hbmenu_unavailable\"}");
    else if (!strcmp(cmd, "hbmenu.status"))
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"installed\": \"v2.4.4\", \"summary\": \"%s\"}}", hb_new ? "v2.4.4, v2.4.5 ready" : "v2.4.5");
    else if (!strcmp(cmd, "hbmenu.update")) { hb_updates++; hb_new = 0; snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"installed\": \"v2.4.5\", \"message\": \"Homebrew Launcher is now v2.4.5.\"}}"); }
    else if (!strcmp(cmd, "ota.rollback") && rollback_ok) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {}}");
    else if (!strcmp(cmd, "ota.rollback")) snprintf(reply, cap, "{\"v\": 1, \"ok\": false, \"error\": \"no_previous\"}");
    else if (!strcmp(cmd, "report.begin")) { rep_begins++; snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"shots\": 2}}"); }
    else if (!strcmp(cmd, "report.status"))
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"category\": \"%s\", \"screenshots\": %s, \"queued\": %d, \"queued_text\": \"%s\"}}",
                 rep_cat, rep_shots ? "true" : "false", rep_queued, rep_queued ? "1" : "None");
    else if (!strcmp(cmd, "report.category")) { sb_field(req, "category", v, sizeof v); strcpy(rep_cat, v); snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {}}"); }
    else if (!strcmp(cmd, "report.screenshots")) { sb_field(req, "enabled", v, sizeof v); rep_shots = !strcmp(v, "true"); snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {}}"); }
    else if (!strcmp(cmd, "report.send")) {
        sb_field(req, "note", rep_note, sizeof rep_note);
        if (rep_offline) { rep_queued = 1; snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"state\": \"queued\", \"message\": \"Saved. It will be sent when Wi-Fi is on.\"}}"); }
        else snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"state\": \"sent\", \"message\": \"Sent. Your report code is KR-AAAA-BBBB\"}}");
    }
    else if (!strcmp(cmd, "report.collect")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"path\": \"/var/lib/eternalos/reports/r.tar.gz\", \"bytes\": 10}}");
    else if (!strcmp(cmd, "crashes.status")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"waiting_text\": \"None\", \"next\": \"-\"}}");
    else if (!strcmp(cmd, "saves.list"))
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"count\": %d, \"summary\": \"%s\"}}", saves_backups,
                 saves_backups ? "1  2027-01-15 08:00  0.3.1  1.2 MB" : "No backups yet.");
    else if (!strcmp(cmd, "saves.backup")) { saves_backups++; saves_cmds++; snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"status\": \"created\", \"message\": \"Backed up 6 files (1.2 MB).\"}}"); }
    else if (!strcmp(cmd, "saves.restore")) {
        sb_field(req, "number", saves_number, sizeof saves_number); saves_cmds++;
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"message\": \"Restored 6 files. The saves from before are kept in a backup.\"}}");
    }
    else if (!strcmp(cmd, "saves.export")) { saves_cmds++; snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"message\": \"Saved 6 files to transfer/saves-export.zip on the card.\"}}"); }
    else if (!strcmp(cmd, "saves.import")) { saves_cmds++; snprintf(reply, cap, "{\"v\": 1, \"ok\": false, \"error\": \"not_found\"}"); }
    else if (!strcmp(cmd, "classic.status"))
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"found\": \"NES 2\", \"bios\": \"None\", \"consoles\": []}}");
    else if (!strcmp(cmd, "ra.status"))
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"state\": \"%s\", \"text\": \"%s\"}}", *ra_user ? "signed_in" : "signed_out", *ra_user ? ra_user : "Not signed in");
    else if (!strcmp(cmd, "ra.login") && ra_fail) { ra_logins++; snprintf(reply, cap, "{\"v\": 1, \"ok\": false, \"error\": \"bad_credentials\", \"message\": \"Wrong user name or password.\"}"); }
    else if (!strcmp(cmd, "ra.login")) {
        sb_field(req, "user", ra_seen_user, sizeof ra_seen_user); sb_field(req, "password", ra_seen_pass, sizeof ra_seen_pass); ra_logins++;
        strcpy(ra_user, ra_seen_user); strcpy(ra_pass, ra_seen_pass);
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"state\": \"signed_in\", \"user\": \"%s\"}}", ra_user);
    }
    else if (!strcmp(cmd, "ra.logout")) { ra_logouts++; ra_user[0] = 0; snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"state\": \"signed_out\"}}"); }
    else if (!strcmp(cmd, "about.licences")) snprintf(reply,cap,"{\"ok\":true,\"result\":{\"text\":\"Licences\"}}");
    else if (!strcmp(cmd, "dev.status"))
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"addresses\": \"169.254.170.2, 192.168.100.100\", "
                 "\"fingerprint\": \"SHA256:abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG\"}}");
    else if (!strcmp(cmd, "localplay.status"))
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"state\": \"off\", \"text\": \"Off\", \"nearby\": []}}");
    else if (!strcmp(cmd, "dev.adb"))
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"state\": \"%s\"}}", adb_usb ? "on, no sign-in" : "off");
    else if (!strcmp(cmd, "connect.status"))
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"address_name\": \"http://eternalos.local:8731\", \"address_ip\": \"http://192.168.1.23:8731\"}}");
    else if (!strcmp(cmd, "connect.password")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"password\": \"hk7m2xq9\"}}");
    else if (!strcmp(cmd, "connect.password.new")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"password\": \"zr4n8wc3\"}}");
    else if (!strcmp(cmd, "dev.password")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"password\": \"%s\"}}", ssh_pw);
    else if (!strcmp(cmd, "dev.password.new")) { strcpy(ssh_pw, "n3wp4ssw0rd2"); snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"password\": \"%s\"}}", ssh_pw); }
    else if (!strcmp(cmd, "homes.status"))
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"ready\": true, \"homes\": [{\"id\": \"3ds\", \"label\": \"3DS\", \"enabled\": true, \"missing\": []}, "
                 "{\"id\": \"ds\", \"label\": \"DS\", \"enabled\": true, \"missing\": []}, {\"id\": \"dsi\", \"label\": \"DSi\", \"enabled\": %s, \"missing\": []}, "
                 "{\"id\": \"hb\", \"label\": \"3DS apps\", \"enabled\": true, \"missing\": []}, "
                 "{\"id\": \"twilight\", \"label\": \"TWiLight Menu++\", \"enabled\": %s, \"missing\": []}%s]}}", home_dsi_on ? "true" : "false", home_dsi_on ? "true" : "false",
                 home_other ? ", {\"id\": \"other\", \"label\": \"Other\", \"enabled\": true, \"missing\": []}" : "");
    else if (!strcmp(cmd, "mode.current")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"mode\": \"%s\", \"modes\": [\"3ds\", \"ds\", \"dsi\", \"hb\", \"twilight\"]}}", home_cur);
    else if (!strcmp(cmd, "mode.switch")) {
        if (switch_fail) { snprintf(reply, cap, "{\"v\": 1, \"ok\": false, \"error\": \"home_off\"}"); return 0; }
        sb_field(req, "mode", switched, sizeof switched); switches++;
        snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {}}");
    }
    else if (!strcmp(cmd, "about.get")) snprintf(reply, cap, "{\"v\": 1, \"ok\": true, \"result\": {\"version\": \"0.3.0\", \"device\": \"qemu-vm\"}}");
    else goto bad;
    return 0;
bad:
    snprintf(reply, cap, "{\"v\": 1, \"ok\": false, \"error\": \"bad_value\"}");
    return 0;
}

static int prompt(void *ui, const char *label, int secret, char *out, size_t cap) { (void)ui; (void)secret; snprintf(out, cap, "it broke (%s)", label); return 1; }
static int confirm(void *ui, const char *msg) { (void)ui; (void)msg; return answer_confirm; }

static int page_index(const char *id) { int i; for (i = 0; i < sb_npages; i++) if (!strcmp(sb_pages[i].id, id)) return i; return -1; }
static int row_index(int page, const char *label)
{
    int i;
    for (i = 0; i < sb_pages[page].nrows; i++) if (sb_pages[page].rows[i].label && !strcmp(sb_pages[page].rows[i].label, label)) return i;
    return -1;
}


static Applet app;
static Cue cues[1024];
static int played, frames;
static void record(Cue cue) { cues[played++] = cue; }
void overflow(const char *label) { printf("FAIL overflow: %s\n",label); fails++; }
void begin_screen(int bottom, uint32_t bg) { (void)bottom; (void)bg; }
void blit(Sprite sprite, Box dest, uint32_t tint)
{
    (void)tint;
    if (sprite.x<0 || sprite.y<0 || sprite.x+sprite.w>1024 || sprite.y+sprite.h>512 ||
        dest.w<=0 || dest.h<=0) { printf("FAIL sprite bounds\n"); fails++; }
}
static void draw(void)
{
    int light = app.light;
    for (int theme=0; theme<2; theme++) {
        app.light = theme;
        app_draw(&app,"12/15 (Tue)  10:42",5,4);
        frames++;
    }
    app.light = light;
}
static void input(Input key, int x, int y, Cue expected)
{
    int before = played;
    app_input(&app,key,x,y);
    if (played!=before+1 || cues[before]!=expected)
        printf("page %d, row %d, key %d: expected %d, heard %d\n",app.page,app.row,key,expected,cues[before]);
    CHECK(played==before+1 && cues[before]==expected);
    draw();
}
static void press(Input key, Cue expected) { input(key,0,0,expected); }
static void tap(int index, Cue expected)
{
    while (!app.choice && !app.message && !app_box(&app,index).h) app_input(&app,app.row<index ? DOWN : UP,0,0);   /* a row outside the list window: scroll to it first */
    Box b = app_box(&app,index);
    input(TOUCH,b.x+b.w/2,b.y+b.h/2,expected);
}
static void choices(int index)
{
    tap(index,OPEN);
    CHECK(app.choice);
    for (int i=0; i<app_count(&app); i++) tap(i,MOVE);
    input(TOUCH,50,228,BACK);
}
/* The system theme reaches an open applet: read at start, then re-read every APP_THEME_POLL_MS (the quick overlay or another applet may change it). */
static void theme_follows(void)
{
    strcpy(appearance,"light");
    app_start(&app,(sb_transport){fake,NULL},(sb_ui){NULL,NULL,NULL},record);
    CHECK(app.light);                              /* light at start */
    strcpy(appearance,"dark");
    CHECK(app_tick(&app,5000)==1 && !app.light);   /* changed elsewhere while open: restyles on the next poll */
    strcpy(appearance,"light");
    int before = calls;
    CHECK(app_tick(&app,5400)==0 && !app.light && calls==before);   /* inside the interval: no request, no change */
    CHECK(app_tick(&app,6000)==1 && app.light);
    CHECK(app_tick(&app,7000)==0 && app.light);    /* unchanged: nothing to report */
    fail_get = 1;
    strcpy(appearance,"dark");
    CHECK(app_tick(&app,8000)==0 && app.light && !app.message && !*app.model.status);   /* a failed poll keeps the look and shows no error */
    fail_get = 0;
    app.page = SCREEN; app.choice = 1; app.pending = 1;
    CHECK(app_tick(&app,9000)==1 && !app.light && app.choice && app.pending==1);   /* an open choice is not disturbed */
    app.choice = 0;
    app.offline = APP_UNAVAILABLE;
    strcpy(appearance,"light");
    before = calls;
    CHECK(app_tick(&app,12000)==0 && calls==before);   /* not connected: no polling */
    strcpy(appearance,"dark");
}

static void walk(void)
{
    ra_logins=ra_logouts=0;
    overlay=0;
    auto_upd=1;
    app_start(&app,(sb_transport){fake,NULL},(sb_ui){NULL,NULL,NULL},record);
    CHECK(played==1 && cues[0]==OPEN && !app.light);
    draw();
    press(UP,ERROR_CUE);
    press(DOWN,MOVE); press(RIGHT,MOVE);
    CHECK(app.home==SCREEN);
    press(ACCEPT,OPEN);
    choices(0); choices(1); choices(2); choices(3);
    tap(3,OPEN); press(DOWN,MOVE); press(ACCEPT,OK);
    CHECK(app.light && !strcmp(appearance,"light"));
    press(CANCEL,BACK);
    tap(UPDATES,OPEN);
    tap(0,OPEN); press(CANCEL,BACK);
    choices(1); choices(2);
    tap(2,OPEN); tap(1,MOVE); input(TOUCH,250,228,OFF);
    tap(2,OPEN); press(UP,MOVE); press(ACCEPT,ON);
    tap(4,OPEN); press(ACCEPT,ERROR_CUE); press(ACCEPT,OK);
    tap(0,OPEN); press(ACCEPT,OK); press(ACCEPT,OK);
    CHECK(app.install);
    tap(3,OK); press(ACCEPT,OK);
    tap(0,OPEN); press(CANCEL,BACK); press(CANCEL,BACK);
    tap(OVERLAY,OPEN);
    tap(1,ERROR_CUE); press(CANCEL,BACK);
    tap(0,OPEN); press(UP,MOVE); press(ACCEPT,ON);
    choices(1);
    /* RetroAchievements rows end the Overlay page (the 3DS counterpart of the DS applets' Controls page): reachable by d-pad and by touch */
    CHECK(app.page==OVERLAY && app_count(&app)==10);
    app.row=0; for (int k=0;k<9;k++) press(DOWN,MOVE);
    CHECK(app.row==9);
    press(DOWN,ERROR_CUE);
    tap(3,OK); press(ACCEPT,OK);                          /* Account: the status line */
    tap(6,OPEN); CHECK(app.choice); press(CANCEL,BACK);   /* Achievements on/off: a choice list */
    CHECK(!ra_logins && !ra_logouts);                     /* no keyboard in the walk: Sign in cancels */
    tap(4,BACK); CHECK(!ra_logins);
    tap(5,OPEN); press(ACCEPT,OK); CHECK(ra_logouts==1);  /* Sign out asks first */
    press(ACCEPT,OK);
    tap(9,OPEN); CHECK(app.page==CLASSIC && app_count(&app)==7);   /* Overlay > Classic Consoles: a sub-page, no home tile */
    CHECK(!app_disabled(&app,1));                                    /* Integer Scale is open with Fit (or nothing read yet) */
    { char keep[sizeof app.model.values[0]]; strcpy(keep,app.model.values[0]); strcpy(app.model.values[0],"Fill"); CHECK(app_disabled(&app,1) && !app_disabled(&app,0) && !app_disabled(&app,2)); strcpy(app.model.values[0],keep); }   /* ... and unavailable with Fill */
    press(CANCEL,BACK); CHECK(app.page==OVERLAY);                    /* B returns to Overlay, not Home */
    press(CANCEL,BACK);
    CHECK(app.page==HOME);
    choices(RESOLUTION);
    tap(REPORT,OPEN); tap(0,BACK);   /* no keyboard in the walk: the note prompt cancels */
    tap(3,OK); press(CANCEL,BACK); press(CANCEL,BACK);
    /* Developer: both toggles, addresses and host key (info), show password, new password (asks first) */
    tap(DEVELOPER,OPEN);
    choices(0); choices(1);
    tap(1,OPEN); press(UP,MOVE); press(ACCEPT,ON);
    CHECK(ssh_wifi==1);
    CHECK(adb_usb==0);                            /* USB debugging (adb) is off until turned on */
    tap(2,OPEN); press(UP,MOVE); press(ACCEPT,ON);
    CHECK(adb_usb==1);
    tap(3,OK); press(ACCEPT,OK);                  /* adb status line */
    tap(4,OK); press(ACCEPT,OK);
    tap(5,OK); CHECK(!strcmp(sbm_detail(&app.model),"k7m3q9xt4pwd")); press(ACCEPT,OK);
    CHECK(!*sbm_detail(&app.model));              /* the shown password is wiped on dismiss */
    tap(6,OPEN); press(CANCEL,BACK); CHECK(!strcmp(ssh_pw,"k7m3q9xt4pwd"));
    tap(6,OPEN); press(ACCEPT,OK); CHECK(!strcmp(ssh_pw,"n3wp4ssw0rd2")); press(ACCEPT,OK);
    tap(7,OK); press(ACCEPT,OK);
    /* Developer > Connect over Wi-Fi: a sub-page (no home tile): both addresses, the password once, a new one asks first; B returns to Developer */
    CHECK(app_count(&app)==10);   /* ten rows scroll in the five-row window */
    tap(9,OPEN); CHECK(app.page==CONNECT && app_count(&app)==5);
    tap(1,OK); CHECK(!strcmp(app.message,"http://eternalos.local:8731")); press(ACCEPT,OK);
    tap(2,OK); CHECK(!strcmp(app.message,"http://192.168.1.23:8731")); press(ACCEPT,OK);
    tap(3,OK); CHECK(!strcmp(sbm_detail(&app.model),"hk7m2xq9")); press(ACCEPT,OK);
    CHECK(!*sbm_detail(&app.model));              /* the shown password is wiped on dismiss */
    tap(4,OPEN); press(CANCEL,BACK);              /* declined: nothing changes */
    tap(4,OPEN); press(ACCEPT,OK); CHECK(!strcmp(sbm_detail(&app.model),"zr4n8wc3")); press(ACCEPT,OK);
    CHECK(!*sbm_detail(&app.model));
    press(CANCEL,BACK); CHECK(app.page==DEVELOPER);
    press(CANCEL,BACK);
    tap(ABOUT,OPEN);
    /* Saves live under About (rows 3-7), reachable by d-pad and touch: the list, back up now; restore asks first, then for a number (no keyboard: cancelled) */
    CHECK(app_count(&app)==10);
    tap(3,OK); press(CANCEL,BACK);
    tap(4,OK); press(CANCEL,BACK);
    tap(5,OPEN); press(ACCEPT,BACK);
    app.row=0; for (int k=0;k<7;k++) press(DOWN,MOVE); CHECK(app.row==7);   /* the last Saves row by d-pad */
    press(DOWN,MOVE); CHECK(app.row==8); press(ACCEPT,OPEN); CHECK(app.page==CRASHES);   /* About > Crash Reports: a sub-page, no home tile */
    tap(7,OPEN); CHECK(app.confirm && strstr(app.message,"Delete all")); press(CANCEL,BACK);
    press(CANCEL,BACK); CHECK(app.page==ABOUT);   /* B returns to About, not Home */
    tap(8,OPEN); CHECK(app.page==CRASHES); press(CANCEL,BACK); CHECK(app.page==ABOUT);   /* and by touch */
    CHECK(app_count(&app)==10 && sb_npages==11);
    press(CANCEL,BACK);
    /* Switch System: the last About row opens a page of the other homes (the current one is left out); a home without its files is greyed and
       says so; a switch asks first, then sends mode.switch and closes Settings */
    tap(ABOUT,OPEN);
    CHECK(app_count(&app)==10);
    tap(9,OPEN); CHECK(app.page==SWITCH);
    CHECK(app_count(&app)==4 && !strcmp(app_item(&app,0).label,"DS") && !strcmp(app_item(&app,1).label,"DSi") && !strcmp(app_item(&app,2).label,"3DS apps") && !strcmp(app_item(&app,3).label,"TWiLight Menu++"));
    CHECK(!app_disabled(&app,0) && app_disabled(&app,1) && !app_disabled(&app,2) && app_disabled(&app,3));   /* TWiLight needs the DSi files too */
    switches=0;
    tap(1,ERROR_CUE); CHECK(app.message && strstr(app.message,"Connect") && !switches);   /* greyed: says what to do, sends nothing */
    press(ACCEPT,OK);
    tap(0,OPEN); CHECK(app.confirm && strstr(app.message,"DS") && strstr(app.message,"Save your game") && !switches);
    press(CANCEL,BACK); CHECK(!switches && !app.quit);
    switch_fail=1; tap(0,OPEN); press(ACCEPT,ERROR_CUE); CHECK(!app.quit && strstr(app.message,"Could not")); press(ACCEPT,OK); switch_fail=0;
    tap(0,OPEN); press(ACCEPT,OK); CHECK(switches==1 && !strcmp(switched,"ds") && app.quit);
    press(ACCEPT,OK); app.quit=0;
    press(CANCEL,BACK); CHECK(app.page==ABOUT);   /* B returns to About */
    home_dsi_on=1; strcpy(home_cur,"hb"); tap(9,OPEN);
    CHECK(app_count(&app)==4 && !strcmp(app_item(&app,0).label,"3DS") && !strcmp(app_item(&app,2).label,"DSi") && !app_disabled(&app,2) && !app_disabled(&app,3));   /* the running home is the one left out */
    strcpy(home_cur,"3ds"); home_dsi_on=0;
    press(CANCEL,BACK);
    /* Other: a device without the capability does not list the home in homes.status, so its row is left out (not greyed); listed (the Deck), it is a row like the others */
    home_other=1; tap(9,OPEN);
    CHECK(app_count(&app)==5 && !strcmp(app_item(&app,4).label,"Other") && !app_disabled(&app,4));
    strcpy(home_cur,"other"); press(CANCEL,BACK); tap(9,OPEN);
    CHECK(app_count(&app)==5 && !strcmp(app_item(&app,0).label,"3DS") && !strcmp(app_item(&app,4).label,"TWiLight Menu++"));   /* the running home is left out, listed or not */
    strcpy(home_cur,"3ds"); home_other=0; press(CANCEL,BACK);
    press(CANCEL,BACK);
    tap(ABOUT,OPEN);
    for (int i=0;i<3;i++) { tap(i,OK); press(ACCEPT,OK); }
    char long_text[512];
    memset(long_text,'W',sizeof long_text-1);
    long_text[sizeof long_text-1]=0;
    app.message=app.long_message=long_text;
    press(DOWN,MOVE); CHECK(app.message>long_text);
    press(UP,MOVE); CHECK(app.message==long_text);
    press(UP,ERROR_CUE); press(ACCEPT,OK);
    press(CANCEL,BACK); press(CANCEL,BACK); press(ACCEPT,OK);
    CHECK(app.quit);
    printf("%d silent cue events, %d offscreen frames\n",played,frames);
}


/* SR-06: the device holds the SSH password and SSH-on until the chord on the device. The applets show the prompt, poll, and report the answer. */
static void confirm_flow(void)
{
    static sb_model m;
    sb_transport tr = { fake, NULL };
    sb_ui ui = { prompt, confirm, NULL };
    int p = page_index("developer"), wifi = row_index(p, "SSH over Wi-Fi"), show = row_index(p, "Show password"), neu = row_index(p, "New password"), i;
    confirm_gate = 1; conf_kind = 0; conf_wait = 3; conf_refuse = 0; conf_lost = 0; ssh_wifi = 0; strcpy(ssh_pw, "k7m3q9xt4pwd"); answer_confirm = 1;
    sbm_init(&m, tr, ui); CHECK(sbm_connect(&m) == 0); sbm_open_page(&m, p);

    /* turning SSH over Wi-Fi on: the prompt shows, nothing changes until the chord, then the row reads On */
    sbm_activate(&m, wifi);
    CHECK(sbm_confirm_waiting(&m) && !m.failed && strstr(sbm_status(&m), "Hold L + R for 2 seconds") && strstr(sbm_status(&m), "SSH over Wi-Fi"));
    CHECK(ssh_wifi == 0 && !strcmp(sbm_row_value(&m, wifi), "Off"));
    for (i = 0; i < 3; i++) { CHECK(sbm_poll_confirm(&m) == 0 && sbm_confirm_waiting(&m)); CHECK(strstr(sbm_status(&m), "Hold L + R")); }
    CHECK(sbm_poll_confirm(&m) == 1 && !sbm_confirm_waiting(&m) && !m.failed);
    CHECK(ssh_wifi == 1 && !strcmp(sbm_row_value(&m, wifi), "On"));
    CHECK(sbm_poll_confirm(&m) == 0);                                   /* nothing waiting: nothing sent */

    /* the password: shown only after the chord */
    sbm_activate(&m, show);
    CHECK(sbm_confirm_waiting(&m) && sbm_detail(&m)[0] == 0 && !strstr(sbm_status(&m), "k7m3"));
    for (i = 0; i < 3; i++) sbm_poll_confirm(&m);
    CHECK(sbm_poll_confirm(&m) == 1 && !strcmp(sbm_detail(&m), "k7m3q9xt4pwd") && !m.failed && !strcmp(sbm_status(&m), "Saved"));
    sbm_activate(&m, neu); for (i = 0; i < 4; i++) sbm_poll_confirm(&m);
    CHECK(!strcmp(sbm_detail(&m), "n3wp4ssw0rd2"));

    /* B on the device (or the timeout): Not confirmed, nothing changed, the row stays Off */
    ssh_wifi = 0; sbm_open_page(&m, p); conf_refuse = 1; sbm_activate(&m, wifi);
    for (i = 0; i < 3; i++) sbm_poll_confirm(&m);
    CHECK(sbm_poll_confirm(&m) == 1 && m.failed && !strcmp(sbm_status(&m), "Not confirmed. Nothing was changed."));
    CHECK(ssh_wifi == 0 && !strcmp(sbm_row_value(&m, wifi), "Off") && !sbm_confirm_waiting(&m));
    conf_refuse = 0; conf_lost = 1; sbm_activate(&m, show);                /* the device forgot it (expired and collected) */
    CHECK(sbm_confirm_waiting(&m) && sbm_poll_confirm(&m) == 1 && m.failed && !strcmp(sbm_status(&m), "Not confirmed. Nothing was changed.") && sbm_detail(&m)[0] == 0);
    conf_lost = 0;

    /* one at a time: the second ask shows the device's own sentence and does not replace the first */
    conf_requests = 0; ssh_wifi = 0; sbm_open_page(&m, p); sbm_activate(&m, wifi);
    CHECK(sbm_confirm_waiting(&m) && conf_requests == 1);
    sbm_activate(&m, show);
    CHECK(m.failed && strstr(sbm_status(&m), "Another confirmation") && sbm_confirm_waiting(&m) && conf_requests == 1);
    for (i = 0; i < 4; i++) sbm_poll_confirm(&m);
    CHECK(ssh_wifi == 1);

    /* asking after another page was opened still lands on the right page: a poll never touches what the user moved to */
    ssh_wifi = 0; sbm_open_page(&m, p); sbm_activate(&m, wifi); sbm_open_page(&m, page_index("screen"));
    for (i = 0; i < 4; i++) sbm_poll_confirm(&m);
    CHECK(ssh_wifi == 1 && !m.failed);

    /* no gate on the device (an older system): the old behaviour */
    confirm_gate = 0; ssh_wifi = 0; sbm_open_page(&m, p); sbm_activate(&m, wifi);
    CHECK(!sbm_confirm_waiting(&m) && ssh_wifi == 1);

    /* the 3DS applet: app_tick polls on its own clock and puts the answer in the message box */
    confirm_gate = 1; ssh_wifi = 0; conf_wait = 2; strcpy(ssh_pw, "k7m3q9xt4pwd");
    app_start(&app, tr, ui, record); app.page = DEVELOPER; sbm_open_page(&app.model, DEVELOPER);
    sbm_activate(&app.model, show);
    CHECK(sbm_confirm_waiting(&app.model));
    CHECK(app_tick(&app, 100000) == 0 && sbm_confirm_waiting(&app.model));
    { int before = conf_status_calls; CHECK(app_tick(&app, 100010) == 0 && conf_status_calls == before); }   /* not before its interval */
    CHECK(app_tick(&app, 100400) == 0);
    CHECK(app_tick(&app, 100800) == 1 && !sbm_confirm_waiting(&app.model));
    CHECK(app.message && !strcmp(app.message, "k7m3q9xt4pwd"));
    confirm_gate = 0;
}

int main(void)
{
    static sb_model m;
    sb_transport tr = { fake, NULL };
    sb_ui ui = { prompt, confirm, NULL };
    int p, r;
    sbm_init(&m, tr, ui);
    CHECK(sbm_connect(&m) == 0 && !strcmp(m.device, "qemu-vm"));

    CHECK(sb_npages == 11);   /* no Saves, Crash Reports or Switch System home tile: About links to the Crash Reports and Switch System pages */
    /* Saves: the list (info), back up, restore asks for a number, export, import (a missing file is an error shown as such) */
    CHECK(page_index("saves") < 0); p = page_index("about"); sbm_open_page(&m, p);
    CHECK(!strcmp(sbm_row_value(&m, 3), "No backups yet."));
    sbm_activate(&m, 4); CHECK(saves_backups == 1 && !strncmp(sbm_detail(&m), "Backed up 6 files", 17));
    sbm_open_page(&m, p); CHECK(!strncmp(sbm_row_value(&m, 3), "1  2027-01-15 08:00", 19));
    answer_confirm = 0; saves_cmds = 0; sbm_activate(&m, 5); CHECK(saves_cmds == 0 && !strcmp(sbm_status(&m), "Canceled"));   /* declined: nothing sent */
    answer_confirm = 1; sbm_activate(&m, 5); CHECK(saves_cmds == 1 && !strncmp(saves_number, "it broke (number)", 17) && !strncmp(sbm_detail(&m), "Restored 6 files", 16));
    sbm_activate(&m, 6); CHECK(!strncmp(sbm_detail(&m), "Saved 6 files to transfer/", 26));
    sbm_activate(&m, 7); CHECK(m.failed);
    p = page_index("developer"); CHECK(p == DEVELOPER); sbm_open_page(&m, p);
    CHECK(!strcmp(sbm_row_value(&m, 0), "On") && !strcmp(sbm_row_value(&m, 1), "Off"));   /* USB on, Wi-Fi off by default */
    sbm_activate(&m, 1); CHECK(ssh_wifi == 1 && !strcmp(sbm_row_value(&m, 1), "On"));
    sbm_activate(&m, 1); CHECK(ssh_wifi == 0);
    CHECK(!strcmp(sbm_row_value(&m, 2), "Off") && !strcmp(sbm_row_value(&m, 3), "off"));  /* adb: off by default */
    sbm_activate(&m, 2); CHECK(adb_usb == 1 && !strcmp(sbm_row_value(&m, 2), "On")); sbm_activate(&m, 2); CHECK(adb_usb == 0);
    CHECK(!strncmp(sbm_row_value(&m, 4), "169.254.170.2, ", 15) && !strncmp(sbm_row_value(&m, 7), "SHA256:", 7));
    sbm_activate(&m, 5); CHECK(!strcmp(sbm_detail(&m), "k7m3q9xt4pwd"));
    answer_confirm = 0; sbm_activate(&m, 6); CHECK(!strcmp(sbm_status(&m), "Canceled") && !strcmp(ssh_pw, "k7m3q9xt4pwd"));
    answer_confirm = 1; sbm_activate(&m, 6); CHECK(!strcmp(sbm_detail(&m), "n3wp4ssw0rd2")); strcpy(ssh_pw, "k7m3q9xt4pwd");
    p = page_index("screen"); CHECK(p >= 0);
    sbm_open_page(&m, p);
    CHECK(!strcmp(sbm_row_value(&m, 0), "Fit") && !strcmp(sbm_row_value(&m, 2), "Off"));
    sbm_activate(&m, 0); CHECK(!strcmp(top, "fill") && !strcmp(sbm_row_value(&m, 0), "Fill"));
    sbm_activate(&m, 0); CHECK(!strcmp(top, "matched"));
    sbm_activate(&m, 0); CHECK(!strcmp(top, "fit"));
    sbm_adjust(&m, 0, -1); CHECK(!strcmp(top, "matched"));
    sbm_activate(&m, 0);
    /* Integer scale: a plain toggle, but locked when both screens are Fill (the row says why, nothing is written) */
    CHECK(sbm_choice_count(&m, 2) == 2);
    sbm_activate(&m, 2); CHECK(!strcmp(integer_scale, "true") && !strcmp(sbm_row_value(&m, 2), "On"));
    strcpy(top, "fill"); strcpy(bot, "fill"); sbm_open_page(&m, p);
    CHECK(!strcmp(sbm_row_value(&m, 2), "Not with Fill") && sbm_choice_count(&m, 2) == 0);
    sbm_activate(&m, 2); sbm_adjust(&m, 2, 1); CHECK(sbm_choose(&m, 2, 1) == 0 && !strcmp(integer_scale, "true"));
    strcpy(bot, "fit"); sbm_open_page(&m, p);                     /* one screen still Fit: the toggle applies to it */
    CHECK(!strcmp(sbm_row_value(&m, 2), "On") && sbm_choice_count(&m, 2) == 2);
    sbm_activate(&m, 2); CHECK(!strcmp(integer_scale, "false"));
    strcpy(top, "fit"); strcpy(bot, "fit");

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

    p = page_index("updates");
    hb_missing = 1; sbm_open_page(&m, p);
    CHECK(!m.failed && !*sbm_status(&m));
    sbm_activate(&m, row_index(p, "Check for updates"));
    CHECK(!m.failed && strstr(sbm_status(&m), "0.4.0"));
    /* a manual check that could not reach the server says so; it is never "Up to date" (the server answering "nothing for you" still is) */
    check_unreachable = 1; sbm_activate(&m, row_index(p, "Check for updates"));
    CHECK(m.failed && !m.update_available && !strcmp(sbm_status(&m), "Couldn't check for updates. Check Wi-Fi and try again."));
    check_unreachable = 2; sbm_activate(&m, row_index(p, "Check for updates"));
    CHECK(!m.failed && !m.update_available && !strcmp(sbm_status(&m), "Up to date"));
    check_unreachable = 0;
    hb_missing = 0; sbm_open_page(&m, p);
    r = row_index(p, "EternalOS version"); CHECK(!strcmp(sbm_row_value(&m, r), "0.3.0"));
    r = row_index(p, "Update channel"); CHECK(!strcmp(sbm_row_value(&m, r), "Stable"));
    sbm_activate(&m, r); CHECK(!strcmp(channel, "beta") && !strcmp(sbm_row_value(&m, r), "Beta"));
    r = row_index(p, "Automatic updates"); CHECK(!strcmp(sbm_row_value(&m, r), "On"));
    sbm_activate(&m, r); CHECK(auto_upd == 0 && !strcmp(sbm_row_value(&m, r), "Off"));
    r = row_index(p, "Check for updates"); sbm_activate(&m, r);
    CHECK(strstr(sbm_status(&m), "0.4.0") && !strncmp(sbm_detail(&m), "Fixes\nMore", 10));
    CHECK(!strcmp(sbm_row_value(&m, row_index(p, "Changelog")), "Fixes")); /* first line in the row */
    sbm_activate(&m, row_index(p, "Install update"));
    CHECK(install_requests == 1);
    CHECK(!sbm_poll_update(&m) && reboot_requests == 0);
    install_phase = "error";
    CHECK(sbm_poll_update(&m) && m.failed && reboot_requests == 0);
    CHECK(!strcmp(sbm_status(&m), "Save and close your game before updating."));
    sbm_activate(&m, row_index(p, "Install update"));
    install_phase = "reboot_required";
    CHECK(sbm_poll_update(&m) && !m.failed && reboot_requests == 1);
    r = row_index(p, "Homebrew Launcher"); CHECK(!strcmp(sbm_row_value(&m, r), "v2.4.4, v2.4.5 ready"));      /* the version, and that a verified newer one is ready */
    r = row_index(p, "Update Homebrew Launcher"); sbm_activate(&m, r);
    CHECK(hb_updates == 1 && !strncmp(sbm_detail(&m), "Homebrew Launcher is now v2.4.5.", 32));
    CHECK(!strcmp(sbm_row_value(&m, row_index(p, "Homebrew Launcher")), "v2.4.5"));
    r = row_index(p, "Roll back"); answer_confirm = 0; calls = 0; sbm_activate(&m, r); CHECK(calls == 0 && !strcmp(sbm_status(&m), "Canceled"));
    answer_confirm = 1; sbm_activate(&m, r); CHECK(!strcmp(sbm_status(&m), "No earlier version is saved. Keep using this version."));
    rollback_ok = 1; sbm_activate(&m, r); CHECK(!m.failed && !strcmp(sbm_status(&m), "Rolled back: restart to finish")); rollback_ok = 0;

    p = page_index("report"); rep_begins = 0; sbm_open_page(&m, p);
    CHECK(rep_begins == 1);                                                   /* screenshots are taken once, when the page opens */
    CHECK(!strcmp(sbm_row_value(&m, row_index(p, "Category")), "Bug") && !strcmp(sbm_row_value(&m, row_index(p, "Include screenshots")), "On"));
    CHECK(!strcmp(sbm_row_value(&m, row_index(p, "Waiting to send")), "None"));
    sbm_activate(&m, row_index(p, "Category")); CHECK(!strcmp(rep_cat, "display") && !strcmp(sbm_row_value(&m, row_index(p, "Category")), "Screens or picture"));
    CHECK(rep_begins == 1);                                                   /* a refresh does not capture again */
    sbm_activate(&m, row_index(p, "Include screenshots")); CHECK(rep_shots == 0);
    sbm_activate(&m, row_index(p, "Send report"));
    CHECK(!strncmp(rep_note, "it broke", 8) && !strncmp(sbm_detail(&m), "Sent. Your report code is KR-", 29));
    rep_offline = 1; sbm_activate(&m, row_index(p, "Send report"));
    CHECK(strstr(sbm_detail(&m), "Wi-Fi") && !strcmp(sbm_row_value(&m, row_index(p, "Waiting to send")), "1"));
    { sb_ui none = { NULL, confirm, NULL }; sbm_init(&m, tr, none); sbm_connect(&m); sbm_open_page(&m, p);
      sbm_activate(&m, row_index(p, "Send report")); CHECK(!strcmp(sbm_status(&m), "Canceled")); } /* cancelling the keyboard sends nothing */

    /* RetroAchievements on the 3DS applet: the same schema rows as the DS applets, after the overlay rows on the Overlay page (then Microphone and Motion controls); the Hardcore row (ra.hardcore, DS/DSi) and the classic one (ra.classic.hardcore) follow Achievements */
    sbm_init(&m, tr, ui); sbm_connect(&m);
    p = page_index("overlay"); sbm_open_page(&m, p);
    CHECK(sb_pages[p].nrows == 12);                                            /* Overlay, Hotkey, Sleep on lid close, then the rest */
    { const char *want[] = { "Account", "Sign in", "Sign out", "Achievements", "Hardcore", "Hardcore (classic)" }; int k;
      for (k = 0; k < 6; k++) CHECK(row_index(p, want[k]) == 3 + k); }
    { int q, n = 0; for (q = 0; q < sb_pages[p].nrows; q++) if (sb_pages[p].rows[q].key && !strcmp(sb_pages[p].rows[q].key, "ra.hardcore")) n++; CHECK(n == 1); }
    CHECK(!strcmp(sbm_row_value(&m, row_index(p, "Account")), "Not signed in"));
    ra_logins = 0; sbm_activate(&m, row_index(p, "Sign in"));
    CHECK(ra_logins == 1 && !strcmp(ra_seen_user, "it broke (user)") && !strcmp(ra_seen_pass, "it broke (password)"));   /* the keyboard is asked for user, then password */
    CHECK(!strcmp(sbm_row_value(&m, row_index(p, "Account")), "it broke (user)"));
    ra_fail = 1; sbm_activate(&m, row_index(p, "Sign in"));
    CHECK(!strcmp(sbm_status(&m), "Wrong user name or password.") && !strstr(sbm_status(&m), "bad_credentials"));   /* the message, not the code */
    ra_fail = 0; sbm_activate(&m, row_index(p, "Sign in"));
    ra_logouts = 0; answer_confirm = 0; sbm_activate(&m, row_index(p, "Sign out")); CHECK(!ra_logouts);
    answer_confirm = 1; sbm_activate(&m, row_index(p, "Sign out")); CHECK(ra_logouts == 1 && !strcmp(sbm_row_value(&m, row_index(p, "Account")), "Not signed in"));
    sbm_init(&m, tr, ui); sbm_connect(&m);

    p = page_index("about"); sbm_open_page(&m, p);
    CHECK(!strcmp(sbm_row_value(&m, 1), "qemu-vm"));
    walk();
    theme_follows();
    confirm_flow();
    printf("%d checks, %d failed\n", runs, fails);
    return fails != 0;
}

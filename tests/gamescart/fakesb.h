/* A scripted sysbridge for the Games cart's host tests: an in-process sb_transport answering games.list, games.icon, mode.switch, applet.open and
 * settings.get from a table, with knobs for the failures a card can show (short pages, no service, a refused launch). Synthetic titles only. */
#ifndef FAKESB_H
#define FAKESB_H
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sbproto.h"
#include "sbtransport.h"

typedef struct { const char *id, *title; int homebrew; long played; int icon; int dsi; } FGame;   /* icon: 0 none, else a colour seed; dsi: a DSi-only game */
typedef struct {
    const FGame *games;
    int n;
    int page_cap;            /* the most games one games.list reply holds (the real one stops short of the mailbox size) */
    int down, refuse;        /* 1 = roundtrip fails / mode.switch answers an error */
    int light;
    char last_switch[300];   /* the last mode.switch request line */
    int switches, applets, lists, icons;
    char systems[16];        /* the systems of the last games.list */
} FakeSb;

static int fsb_matches(const FakeSb *s, const FGame *g) { return g->dsi ? strstr(s->systems, "dsi") != NULL : 1; }

static void fsb_icon(char *out, int seed)
{
    int i;
    char *p = out;
    for (i = 0; i < 16; i++) p += sprintf(p, "%04x", i == 0 ? 0 : (seed * 977 + i * 1315) & 0x7FFF);
    for (i = 0; i < 1024; i++) {
        int x = i % 32, y = i / 32, c = (x < 3 || x > 28 || y < 3 || y > 28) ? 0 : 1 + ((x / 8 + y / 8 + seed) % 15);
        *p++ = "0123456789abcdef"[c];
    }
    *p = 0;
}

static int fsb_rt(void *ctx, const char *req, size_t n, char *reply, size_t cap)
{
    FakeSb *s = ctx;
    char cmd[40], v[64], tmp[9000];
    (void)n;
    if (s->down) return 1;
    sb_field(req, "cmd", cmd, sizeof cmd);
    if (strcmp(cmd, "settings.get") == 0) {
        snprintf(tmp, sizeof tmp, "{\"ok\":true,\"result\":{\"value\":\"%s\"}}", s->light ? "light" : "dark");
    } else if (strcmp(cmd, "games.list") == 0) {
        int off = 0, lim = 8, total = 0, i, count = 0;
        char *p = tmp;
        s->lists++;
        sb_field(req, "systems", s->systems, sizeof s->systems);
        if (sb_field(req, "offset", v, sizeof v)) off = atoi(v);
        if (sb_field(req, "limit", v, sizeof v)) lim = atoi(v);
        for (i = 0; i < s->n; i++) total += fsb_matches(s, &s->games[i]);
        p += sprintf(p, "{\"ok\":true,\"result\":{\"total\":%d,\"offset\":%d,\"count\":@@@,\"games\":[", total, off);
        {
            int seen = 0;
            for (i = 0; i < s->n && count < lim && count < s->page_cap; i++) {
                const FGame *g = &s->games[i];
                if (!fsb_matches(s, g)) continue;
                if (seen++ < off) continue;
                p += sprintf(p, "%s{\"id\":\"%s\",\"title\":\"%s\",\"homebrew\":%s,\"played\":%ld,\"system\":\"ds\"}", count ? "," : "", g->id, g->title, g->homebrew ? "true" : "false", g->played);
                count++;
            }
        }
        strcpy(p, "]}}");
        { char num[8]; char *at = strstr(tmp, "@@@"); snprintf(num, sizeof num, "%3d", count); memcpy(at, num, 3); }
    } else if (strcmp(cmd, "games.icon") == 0) {
        int i;
        const FGame *f = NULL;
        s->icons++;
        sb_field(req, "game", v, sizeof v);
        for (i = 0; i < s->n; i++) if (strcmp(s->games[i].id, v) == 0) f = &s->games[i];
        if (!f) snprintf(tmp, sizeof tmp, "{\"ok\":false,\"error\":\"bad_value\"}");
        else if (!f->icon) snprintf(tmp, sizeof tmp, "{\"ok\":true,\"result\":{\"icon\":\"\"}}");
        else { char hex[1100]; fsb_icon(hex, f->icon); snprintf(tmp, sizeof tmp, "{\"ok\":true,\"result\":{\"icon\":\"%s\"}}", hex); }
    } else if (strcmp(cmd, "mode.switch") == 0) {
        s->switches++;
        snprintf(s->last_switch, sizeof s->last_switch, "%s", req);
        snprintf(tmp, sizeof tmp, s->refuse ? "{\"ok\":false,\"error\":\"bad_value\"}" : "{\"ok\":true,\"result\":{}}");
    } else if (strcmp(cmd, "applet.open") == 0) {
        s->applets++;
        snprintf(tmp, sizeof tmp, s->refuse ? "{\"ok\":false,\"error\":\"bad_value\"}" : "{\"ok\":true,\"result\":{}}");
    } else snprintf(tmp, sizeof tmp, "{\"ok\":false,\"error\":\"unknown_cmd\"}");
    if (strlen(tmp) + 1 > cap) return 3;
    strcpy(reply, tmp);
    return 0;
}

static sb_transport fsb_transport(FakeSb *s) { sb_transport t; t.roundtrip = fsb_rt, t.ctx = s; return t; }
#endif

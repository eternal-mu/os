/* Host render of the 3DS applet: drives shared/applet.c against a REAL sysbridge (nds/fake_bridge.py) through every page, row and choice,
 * composites app_draw's blit calls into a software framebuffer (the atlas, tinted the way citro2d multiplies it) and writes one PPM per state:
 * the upper screen (400x240) over the lower (320x240, centred), the lower being what Azahar shows on the RG DS panel.
 *   render3ds SOCKET OUTDIR ATLAS.rgba dark|light      exit 1 when a static string overflows its slot or a sprite leaves the atlas. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include "applet.h"
#include "sbproto.h"
#include "sockrt.h"

enum { TW = 400, SH = 240, GAP = 4 };
static uint32_t fb[2][SH * TW];
static int cur, bad, shots;
static unsigned char *atlas;
static const char *outdir, *theme;

void begin_screen(int bottom, uint32_t bg)
{
    cur = bottom;
    for (int i = 0; i < SH * TW; i++) fb[bottom][i] = (bg & 0xff) << 16 | (bg >> 8 & 0xff) << 8 | (bg >> 16 & 0xff);
}
void overflow(const char *label) { printf("OVERFLOW %s\n", label); bad++; }
void blit(Sprite s, Box b, uint32_t color)
{
    int w = cur ? 320 : TW;
    if (s.x < 0 || s.y < 0 || s.x + s.w > 1024 || s.y + s.h > 512 || b.w <= 0 || b.h <= 0) { printf("BAD sprite\n"); bad++; return; }
    unsigned tr = color ? color & 255 : 255, tg = color ? color >> 8 & 255 : 255, tb = color ? color >> 16 & 255 : 255, ta = color ? color >> 24 : 255;
    for (int dy = 0; dy < b.h; dy++) {
        int y = b.y + dy;
        if (y < 0 || y >= SH) continue;
        for (int dx = 0; dx < b.w; dx++) {
            int x = b.x + dx;
            if (x < 0 || x >= w) continue;
            const unsigned char *p = atlas + 4 * ((s.y + dy * s.h / b.h) * 1024 + s.x + dx * s.w / b.w);
            unsigned a = p[3] * ta / 255;
            uint32_t *d = &fb[cur][y * TW + x];
            unsigned sr = p[0] * tr / 255, sg = p[1] * tg / 255, sb = p[2] * tb / 255;
            unsigned r = (sr * a + (*d >> 16 & 255) * (255 - a)) / 255, g = (sg * a + (*d >> 8 & 255) * (255 - a)) / 255, bl = (sb * a + (*d & 255) * (255 - a)) / 255;
            *d = r << 16 | g << 8 | bl;
        }
    }
}

static void play(Cue c) { (void)c; }
static int prompt(void *ui, const char *label, int secret, char *out, size_t cap) { (void)ui; (void)secret; snprintf(out, cap, "a note (%s)", label); return 1; }

static Applet app;
static void shot(const char *fmt, int n)
{
    char name[96], path[600];
    snprintf(name, sizeof name, fmt, n);
    snprintf(path, sizeof path, "%s/3ds-%s-%s.ppm", outdir, theme, name);
    app_draw(&app, "12/16 (Wed)  10:42", 3, 4);
    FILE *f = fopen(path, "wb");
    if (!f) return;
    fprintf(f, "P6\n%d %d\n255\n", TW, SH * 2 + GAP);
    for (int y = 0; y < SH * 2 + GAP; y++)
        for (int x = 0; x < TW; x++) {
            unsigned char px[3] = {90, 90, 90};
            int s = y < SH ? 0 : 1, yy = y < SH ? y : y - SH - GAP;
            if ((y < SH || y >= SH + GAP) && (!s || (x >= 40 && x < 360))) {
                uint32_t v = fb[s][yy * TW + (s ? x - 40 : x)];
                px[0] = v >> 16; px[1] = v >> 8; px[2] = v;
            }
            fwrite(px, 1, 3, f);
        }
    fclose(f);
    shots++;
}

static void key(Input k) { app_input(&app, k, 0, 0); }
static void dismiss(const char *tag, int n)
{
    if (app.choice) { shot("%s-choice-%d", n); for (int i = 1; i < app_count(&app); i++) { key(DOWN); } shot("%s-choice-last", 0); key(CANCEL); (void)tag; }
    else if (app.message) { shot("%s-message-%d", n); key(CANCEL); }
}

static void visit(int depth)
{
    int page = app.page, n = app_count(&app);
    char nm[64];
    for (int r = 0; r < n; r++) {
        snprintf(nm, sizeof nm, "p%d-row-%%d", page);
        shot(nm, r);
        Item it = app_item(&app, r);
        const sb_row *row = it.model_row >= 0 ? &sb_pages[page].rows[it.model_row] : NULL;
        if (app_disabled(&app, r) || !row) { shot("p%d-disabled", page); }
        else if (row->cmd && !strcmp(row->cmd, "@page") && depth < 3) {
            key(ACCEPT);
            if (app.page != page) { visit(depth + 1); app.page = page; app.row = r; }
        } else if (row->kind == SB_ROW_SETTING || row->kind == SB_ROW_CHOICE || row->kind == SB_ROW_TOGGLE || row->kind == SB_ROW_INFO ||
                   (row->kind == SB_ROW_ACTION && strcmp(row->cmd, "mode.switch"))) {
            key(ACCEPT);
            snprintf(nm, sizeof nm, "p%d-r%d-%%s", page, r);
            if (app.choice) { char t[96]; snprintf(t, sizeof t, "p%d-r%d-choice-%%d", page, r); shot(t, 0); key(CANCEL); }
            else if (app.message) { char t[96]; snprintf(t, sizeof t, "p%d-r%d-message-%%d", page, r); shot(t, 0); key(CANCEL); }
        }
        if (app.page != page || r + 1 >= n) continue;
        key(DOWN);
    }
    (void)dismiss;
}

int main(int argc, char **argv)
{
    if (argc < 5) { fprintf(stderr, "usage: render3ds SOCKET OUTDIR ATLAS.rgba dark|light\n"); return 2; }
    outdir = argv[2]; theme = argv[4];
    atlas = malloc(1024 * 512 * 4);
    FILE *f = fopen(argv[3], "rb");
    if (!f || fread(atlas, 4, 1024 * 512, f) != 1024 * 512) { fprintf(stderr, "atlas\n"); return 2; }
    fclose(f);
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    strncpy(a.sun_path, argv[1], sizeof a.sun_path - 1);
    fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (connect(fd, (struct sockaddr *)&a, sizeof a) != 0) { perror("connect"); return 2; }
    char rep[512], req[160];
    snprintf(req, sizeof req, "{\"id\":1,\"cmd\":\"settings.set\",\"key\":\"ui.appearance\",\"value\":\"%s\"}", theme);
    if (rt(NULL, req, strlen(req), rep, sizeof rep)) return 2;
    app_start(&app, (sb_transport){rt, NULL}, (sb_ui){prompt, NULL, NULL}, play);
    if (app.light != !strcmp(theme, "light")) { printf("FAIL the applet did not take the %s theme at start\n", theme); bad++; }
    shot("home-hero%d", 0);
    key(DOWN);
    for (int h = 0; h < 7; h++) {
        app.page = HOME; app.home = h; app.choice = 0; app.message = NULL;
        shot("home-%d", h);
        key(ACCEPT);
        if (app.choice) { shot("p%d-choice", app.page); key(CANCEL); app.page = HOME; continue; }
        if (app.page == HOME) { printf("FAIL page %d did not open: %s\n", h, app.message ? app.message : "?"); bad++; shot("home-%d-failed", h); continue; }
        visit(0);
    }
    app.page = HOME; app.choice = 0; app.message = NULL;
    key(CANCEL);
    shot("close-confirm%d", 0);
    printf("%s: %d states, %d problems\n", theme, shots, bad);
    return bad ? 1 : 0;
}

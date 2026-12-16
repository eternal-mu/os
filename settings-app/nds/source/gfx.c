#include "gfx.h"

#include <string.h>

#include "assets_gen.h"

static uint16_t *fb;
static int cx0 = 0, cy0 = 0, cx1 = GW, cy1 = GH;

void gfx_target(uint16_t *p) { fb = p; gfx_clip(0, 0, GW, GH); }

void gfx_clip(int x, int y, int w, int h)
{
    cx0 = x < 0 ? 0 : x; cy0 = y < 0 ? 0 : y;
    cx1 = x + w > GW ? GW : x + w; cy1 = y + h > GH ? GH : y + h;
}

static uint16_t pack(uint32_t c) { return (uint16_t)(0x8000 | (((c >> 19) & 31)) | (((c >> 11) & 31) << 5) | (((c >> 3) & 31) << 10)); }

uint32_t gfx_mix(uint32_t over, uint32_t under, int a)
{
    int r = (((over >> 16) & 255) * a + ((under >> 16) & 255) * (255 - a) + 127) / 255;
    int g = (((over >> 8) & 255) * a + ((under >> 8) & 255) * (255 - a) + 127) / 255;
    int b = ((over & 255) * a + (under & 255) * (255 - a) + 127) / 255;
    return (uint32_t)(r << 16 | g << 8 | b);
}

static void plot(int x, int y, uint32_t c, int a)
{
    uint16_t *p;
    if (a <= 0 || x < cx0 || x >= cx1 || y < cy0 || y >= cy1) return;
    p = &fb[y * GW + x];
    if (a >= 255) { *p = pack(c); return; }
    {
        uint16_t u = *p;
        uint32_t under = (uint32_t)(((u & 31) << 3 | (u & 31) >> 2) << 16 | (((u >> 5) & 31) << 3 | ((u >> 5) & 31) >> 2) << 8 | (((u >> 10) & 31) << 3 | ((u >> 10) & 31) >> 2));
        *p = pack(gfx_mix(c, under, a));
    }
}

/* A 32x32 4-bit picture (a DS banner icon: pal = 16 BGR555 words, colour 0 transparent; px = 512 bytes, two pixels each, low nibble first) at scale 1 or 2. */
void gfx_icon32(int x, int y, int scale, const uint16_t *pal, const uint8_t *px)
{
    int i, j;
    for (j = 0; j < 32; j++)
        for (i = 0; i < 32; i++) {
            int n = j * 32 + i, c = (px[n >> 1] >> ((n & 1) * 4)) & 15, v = pal[c];
            if (!c) continue;
            gfx_rect(x + i * scale, y + j * scale, scale, scale, (uint32_t)(((v & 31) * 255 / 31) << 16 | (((v >> 5) & 31) * 255 / 31) << 8 | (((v >> 10) & 31) * 255 / 31)), 255);
        }
}

void gfx_clear(uint32_t c) { int i; uint16_t v = pack(c); for (i = 0; i < GW * GH; i++) fb[i] = v; }

void gfx_rect(int x, int y, int w, int h, uint32_t c, int a)
{
    int i, j;
    for (j = y; j < y + h; j++) for (i = x; i < x + w; i++) plot(i, j, c, a);
}

/* Coverage (0..255) of pixel (i,j) of a w*h rounded box with corner radius r: 255 away from the corners, an exact distance test in them. */
static int rcov(int i, int j, int w, int h, int r)
{
    int dx, dy;
    float d;
    if (r > w / 2) r = w / 2;
    if (r > h / 2) r = h / 2;
    dx = i < r ? r - i : (i >= w - r ? i - (w - r - 1) : 0);
    dy = j < r ? r - j : (j >= h - r ? j - (h - r - 1) : 0);
    if (!dx || !dy) return 255;
    { /* distance from the corner circle's centre, pixel centres at +0.5 */
        float fx = (float)dx - 0.5f, fy = (float)dy - 0.5f, rr = (float)r;
        if (fx * fx + fy * fy <= (rr - 1) * (rr - 1)) return 255;
        if (fx * fx + fy * fy >= (rr + 1) * (rr + 1)) return 0;
        { float q = fx * fx + fy * fy, s = q, t = 0; int k; for (k = 0; k < 6; k++) { t = 0.5f * (s + q / s); s = t; } d = rr - s; }
    }
    d = d + 0.5f;
    return d <= 0 ? 0 : d >= 1 ? 255 : (int)(d * 255);
}

void gfx_rrect(int x, int y, int w, int h, int r, uint32_t c, int a)
{
    int i, j;
    for (j = 0; j < h; j++) for (i = 0; i < w; i++) plot(x + i, y + j, c, rcov(i, j, w, h, r) * a / 255);
}

void gfx_rring(int x, int y, int w, int h, int r, int t, uint32_t c, int a)
{
    int i, j;
    for (j = 0; j < h; j++)
        for (i = 0; i < w; i++) {
            int o = rcov(i, j, w, h, r), in;
            if (!o) continue;
            if (i < t || j < t || i >= w - t || j >= h - t) in = 0;
            else in = rcov(i - t, j - t, w - 2 * t, h - 2 * t, r > t ? r - t : 0);
            plot(x + i, y + j, c, (o - in > 0 ? o - in : 0) * a / 255);
        }
}

void gfx_circle(int cx, int cy, int r, uint32_t c, int a)
{
    gfx_rrect(cx - r, cy - r, 2 * r, 2 * r, r, c, a);
}

void gfx_tri(int x, int y, int w, int h, int up, uint32_t c)
{
    int j, i;
    for (j = 0; j < h; j++) {
        int span = (up ? j + 1 : h - j) * w / h, x0 = x + (w - span) / 2;
        for (i = 0; i < span; i++) plot(x0 + i, y + j, c, 255);
    }
}

static const GFont *const fonts[NFONTS] = {&f9, &f10, &f11, &f12b, &f14b, &f18b};

static const GGlyph *glyph(const GFont *f, unsigned char ch)
{
    return ch >= f->first && ch < f->first + 95 ? &f->g[ch - f->first] : NULL;
}

/* UTF-8 bullets and arrows the pages use are folded to ASCII look-alikes: the atlas is Latin-1-free ASCII. */
static unsigned char fold(const char **s)
{
    unsigned char ch = (unsigned char)**s;
    if (ch >= 0xC2) { /* a multi-byte sequence: skip it, show a middle dot as '.' */
        int n = ch >= 0xF0 ? 4 : ch >= 0xE0 ? 3 : 2, k;
        for (k = 1; k < n && (*s)[k]; k++) ;
        *s += k - 1;
        return '.';
    }
    return ch;
}

int gfx_text_w(int font, const char *s)
{
    const GFont *f = fonts[font];
    int w = 0;
    for (; *s && *s != '\n'; s++) { const GGlyph *g = glyph(f, fold(&s)); if (g) w += g->adv; }
    return w;
}

int gfx_font_h(int font) { return fonts[font]->height; }

int gfx_text(int font, int x, int y, const char *s, uint32_t c, int a)
{
    const GFont *f = fonts[font];
    int pen = x, base = y + f->ascent;
    for (; *s && *s != '\n'; s++) {
        const GGlyph *g = glyph(f, fold(&s));
        int i, j;
        if (!g) continue;
        for (j = 0; j < g->h; j++)
            for (i = 0; i < g->w; i++) {
                int v = f->data[g->off + j * g->w + i];
                if (v) plot(pen + g->xo + i, base + g->yo + j, c, (v * 17) * a / 255);
            }
        pen += g->adv;
    }
    return pen - x;
}

int gfx_icon(const char *name, int px, int x, int y, uint32_t c, int a)
{
    int k, i, j;
    for (k = 0; k < n_icons; k++)
        if (icons[k].px == px && strcmp(icons[k].name, name) == 0) {
            for (j = 0; j < px; j++)
                for (i = 0; i < px; i++) { int v = icons[k].a[j * px + i]; if (v) plot(x + i, y + j, c, (v * 17) * a / 255); }
            return 1;
        }
    return 0;
}

void gfx_mark(int x, int y, int about)
{
    int i, j;
    for (j = 0; j < 44; j++)
        for (i = 0; i < 44; i++) {
            const unsigned char *p = &(about ? upstream_rgba : mark_rgba)[(j * 44 + i) * 4];
            if (p[3]) plot(x + i, y + j, (uint32_t)(p[0] << 16 | p[1] << 8 | p[2]), p[3]);
        }
}

/* ds-os DS/DSi settings applets: a tiny software renderer for one 256x192 RGB555 screen (portable C99; the same code draws on the DS
 * and in the host tests). Text and icons are pre-rasterised alpha masks (assets_gen.h, made by tools/gen-nds-assets.py). */
#ifndef ETERNALOS_GFX_H
#define ETERNALOS_GFX_H
#include <stdint.h>

#define GW 256
#define GH 192

typedef struct { int off, adv, xo, yo, w, h; } GGlyph;
typedef struct { int ascent, height, first; const GGlyph *g; const unsigned char *data; } GFont;
typedef struct { const char *name; int px; const unsigned char *a; } GIcon;

/* All drawing goes to the target set here (GW*GH uint16_t, bit 15 set on output). Colours are 0xRRGGBB, alpha 0..255. */
void gfx_target(uint16_t *fb);
void gfx_clip(int x, int y, int w, int h);   /* later draws are cut to this box; gfx_clip(0,0,GW,GH) resets */
void gfx_clear(uint32_t c);
void gfx_rect(int x, int y, int w, int h, uint32_t c, int alpha);
void gfx_rrect(int x, int y, int w, int h, int r, uint32_t c, int alpha);                    /* anti-aliased corners */
void gfx_rring(int x, int y, int w, int h, int r, int thick, uint32_t c, int alpha);          /* outline of that shape, inside it */
void gfx_circle(int cx, int cy, int r, uint32_t c, int alpha);
void gfx_tri(int x, int y, int w, int h, int up, uint32_t c);                                /* small solid arrow in a w*h box */
uint32_t gfx_mix(uint32_t over, uint32_t under, int alpha);

enum { F9, F10, F11, F12B, F14B, F18B, NFONTS };
int gfx_text_w(int font, const char *s);
int gfx_font_h(int font);
/* Draws s with its baseline-derived top at y; returns the width. Stops at '\n'. */
int gfx_text(int font, int x, int y, const char *s, uint32_t c, int alpha);
int gfx_icon(const char *name, int px, int x, int y, uint32_t c, int alpha);                 /* 1 if that icon/size exists */
void gfx_icon32(int x, int y, int scale, const uint16_t *pal, const uint8_t *px);              /* a banner icon, see gfx.c */
void gfx_mark(int x, int y, int about);                                                                 /* 44px Fold or About credit */
#endif

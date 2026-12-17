/* The ONE palette (dark and light) for every applet: the 3DS applet (draw.c), the DS and DSi applets (ui.c) and the Games cart. Colours are 0xRRGGBB. Contrast is checked by tests/settings-app/palette_test.c. */
#ifndef ETERNALOS_PALETTE_H
#define ETERNALOS_PALETTE_H
#include <stdint.h>

typedef struct { uint32_t bg, surface, surface2, surface3, line, ink, soft, dim, icon, accent, violet, onviolet, tab, tabink, lilac; } Theme;   /* tab, tabink: the bottom button strip (Back, Close, OK); lilac: the A/B badge on it. All follow the theme. */
static const Theme theme_dark = {0x0C0C12, 0x1A1B23, 0x23242F, 0x2C2D3A, 0x1E1E25, 0xF4F4F8, 0xA3A3B5, 0x707186, 0xB9A4F5, 0xB9A4F5, 0x7E50F0, 0xFFFFFF, 0x1A1B23, 0xF4F4F8, 0xB9A4F5};
static const Theme theme_light = {0xF4F4F8, 0xFFFFFF, 0xEDEBF5, 0xE2DFEE, 0xDCDCE0, 0x0C0C12, 0x55566A, 0x85869B, 0x6D44E8, 0x6D44E8, 0x7E50F0, 0xFFFFFF, 0xE2DFEE, 0x0C0C12, 0x5B34D6};
#endif

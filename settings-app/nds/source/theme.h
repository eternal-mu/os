/* ds-os DS/DSi applets: the colour theme (dark and light), shared by the settings applet (ui.c) and the Games cart (gamescart/). Colours are 0xRRGGBB. */
#ifndef ETERNALOS_THEME_H
#define ETERNALOS_THEME_H
#include <stdint.h>

typedef struct { uint32_t bg, surface, surface2, surface3, line, ink, soft, dim, icon, accent, violet, onviolet, tab, tabink; } Theme;
static const Theme theme_dark = {0x0C0C12, 0x1A1B23, 0x23242F, 0x2C2D3A, 0x1E1E25, 0xF4F4F8, 0xA3A3B5, 0x5D5E70, 0xB9A4F5, 0xB9A4F5, 0x8B5CF6, 0xFFFFFF, 0x1A1B23, 0xF4F4F8};
static const Theme theme_light = {0xF4F4F8, 0xFFFFFF, 0xEDEBF5, 0xE2DFEE, 0xDCDCE0, 0x0C0C12, 0x55566A, 0xA3A3B5, 0x6D44E8, 0x6D44E8, 0x8B5CF6, 0xFFFFFF, 0x1A1B23, 0xF4F4F8};
#endif

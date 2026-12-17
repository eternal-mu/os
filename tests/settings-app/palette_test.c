/* The one palette (settings-app/shared/palette.h): every text and control colour keeps its contrast on the surface it is drawn on, in both themes.
 * Text >= 4.5:1 (WCAG AA); disabled text >= 3:1 (WCAG exempts inactive controls; they must still read as text); focus ring and accent against
 * the surfaces >= 3:1. The two themes must differ in every colour that sets a surface or ink (a light theme that kept a dark colour is a bug), the bottom button strip included. */
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "palette.h"

static int fails, runs;
static double lin(unsigned c) { double v = c / 255.0; return v <= 0.03928 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4); }
static double lum(uint32_t c) { return 0.2126 * lin(c >> 16 & 255) + 0.7152 * lin(c >> 8 & 255) + 0.0722 * lin(c & 255); }
static double ratio(uint32_t a, uint32_t b) { double x = lum(a), y = lum(b); if (x < y) { double t = x; x = y; y = t; } return (x + .05) / (y + .05); }
static void need(const char *theme, const char *what, uint32_t fg, uint32_t bg, double min)
{
    double r = ratio(fg, bg);
    runs++;
    if (r < min) { fails++; printf("FAIL %s %s: %.2f:1 < %.1f:1\n", theme, what, r, min); }
}

static void check(const char *n, const Theme *t)
{
    need(n, "ink on bg", t->ink, t->bg, 4.5);
    need(n, "ink on surface", t->ink, t->surface, 4.5);
    need(n, "ink on surface2", t->ink, t->surface2, 4.5);
    need(n, "ink on surface3", t->ink, t->surface3, 4.5);
    need(n, "soft on bg", t->soft, t->bg, 4.5);
    need(n, "soft on surface", t->soft, t->surface, 4.5);
    need(n, "soft on surface2", t->soft, t->surface2, 4.5);
    need(n, "soft on surface3", t->soft, t->surface3, 4.5);
    need(n, "icon (values) on bg", t->icon, t->bg, 4.5);
    need(n, "icon (values) on surface", t->icon, t->surface, 4.5);
    need(n, "icon (values) on surface2", t->icon, t->surface2, 4.5);
    need(n, "accent on surface", t->accent, t->surface, 4.5);
    need(n, "lilac on tab strip (A/B badge)", t->lilac, t->tab, 4.5);
    need(n, "text on violet (primary button, chosen option)", t->onviolet, t->violet, 4.5);
    need(n, "tab ink on tab strip", t->tabink, t->tab, 4.5);
    need(n, "disabled on bg", t->dim, t->bg, 3.0);
    need(n, "disabled on surface", t->dim, t->surface, 3.0);
    need(n, "disabled on surface2", t->dim, t->surface2, 3.0);
    need(n, "focus ring (violet) on bg", t->violet, t->bg, 3.0);
    need(n, "focus ring (violet) on surface", t->violet, t->surface, 3.0);
}

int main(void)
{
    check("dark", &theme_dark);
    check("light", &theme_light);
    runs++;
    if (theme_dark.bg == theme_light.bg || theme_dark.surface == theme_light.surface || theme_dark.ink == theme_light.ink ||
        theme_dark.soft == theme_light.soft || theme_dark.dim == theme_light.dim || theme_dark.surface2 == theme_light.surface2) { fails++; printf("FAIL a light colour equals its dark one\n"); }
    runs++;   /* Kyle 12-17: the Back/Close/OK strip stayed black in light mode. The strip follows the theme. */
    if (theme_dark.tab == theme_light.tab || theme_dark.tabink == theme_light.tabink || theme_dark.lilac == theme_light.lilac ||
        lum(theme_light.tab) < lum(theme_light.ink)) { fails++; printf("FAIL the light tab strip kept a dark colour\n"); }
    printf("palette: %d checks, %d failed\n", runs, fails);
    return fails != 0;
}

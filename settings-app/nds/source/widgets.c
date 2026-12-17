#include "widgets.h"

#include <string.h>

void widget_status(const Theme *t, const char *sys, const char *clock)
{
    gfx_rect(0, 14, GW, 1, t->line, 255);
    gfx_icon("signal", 10, 5, 2, t->soft, 255);
    gfx_text(F9, 19, 2, sys, t->soft, 255);
    gfx_text(F9, GW - 5 - gfx_text_w(F9, clock), 2, clock, t->soft, 255);
}

void widget_tabs(const Theme *t, const WTab *tb, int n)
{
    int i;
    gfx_rect(0, W_CONTENT_H, GW, GH - W_CONTENT_H, t->tab, 255);
    if (n == 2) gfx_rect(128, W_CONTENT_H, 1, GH - W_CONTENT_H, 0xFFFFFF, 31);
    for (i = 0; i < n; i++) {
        int w = 13 + 4 + gfx_text_w(F11, tb[i].text), x = tb[i].x0 + (tb[i].x1 - tb[i].x0 - w) / 2;
        char ch[2] = {tb[i].letter, 0};
        gfx_circle(x + 6, 180, 7, 0xFFFFFF, 41);
        gfx_text(F9, x + 6 - gfx_text_w(F9, ch) / 2, 180 - gfx_font_h(F9) / 2, ch, t->tabink, 255);
        gfx_text(F11, x + 17, 180 - gfx_font_h(F11) / 2 - 1, tb[i].text, t->tabink, 255);
    }
}

void widget_scroll_arrows(const Theme *t, int up, int down)
{
    if (up) { gfx_circle(243, 11, 9, t->surface3, 255); gfx_tri(239, 8, 8, 5, 1, t->ink); }
    if (down) { gfx_circle(243, 155, 9, t->surface3, 255); gfx_tri(239, 153, 8, 5, 0, t->ink); }
}

int widget_wrap(int font, const char *s, int maxw, char lines[][96], int maxl)
{
    int n = 0;
    while (*s && n < maxl) {
        int len = 0, last = -1, w = 0;
        while (s[len] && s[len] != '\n') {
            char save[96];
            int tl = len + 1 < 95 ? len + 1 : 95;
            memcpy(save, s, (size_t)tl), save[tl] = 0;
            w = gfx_text_w(font, save);
            if (w > maxw && last >= 0) { len = last; break; }
            if (w > maxw) break;
            if (s[len] == ' ') last = len;
            len++;
            if (len >= 94) break;
        }
        memcpy(lines[n], s, (size_t)len), lines[n][len] = 0;
        n++;
        s += len;
        if (*s == ' ' || *s == '\n') s++;
    }
    return n;
}

void widget_text_block(int font, int x, int y, int maxw, const char *s, uint32_t c, int lh, int center)
{
    char lines[10][96];
    int n = widget_wrap(font, s, maxw, lines, 10), i;
    for (i = 0; i < n; i++) gfx_text(font, center ? x + (maxw - gfx_text_w(font, lines[i])) / 2 : x, y + i * lh, lines[i], c, 255);
}

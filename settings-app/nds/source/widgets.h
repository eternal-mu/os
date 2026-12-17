/* ds-os DS/DSi applets: the pieces both the settings applet (ui.c) and the Games cart (gamescart/) draw the same way: the status line, the A/B tab
 * strip, the scroll arrows, wrapped text. Portable C99 on top of gfx.h; callers set the target with gfx_target() first. */
#ifndef ETERNALOS_WIDGETS_H
#define ETERNALOS_WIDGETS_H
#include "gfx.h"
#include "theme.h"

enum { W_CONTENT_H = 168, W_SCROLL_X = 234, W_FOCUS_WIDTH = 2,
       W_LIST_X = 8, W_LIST_W = W_SCROLL_X - W_FOCUS_WIDTH - W_LIST_X };

typedef struct { char letter; const char *text; int x0, x1; } WTab;

/* The top screen's status line: signal icon + system name left, clock right, a rule under it (14 px tall). */
void widget_status(const Theme *t, const char *sys, const char *clock);
/* The strip at the bottom of the lower screen (y 168..192): up to two tabs, each a lettered button (A/B) and a label. */
void widget_tabs(const Theme *t, const WTab *tb, int n);
/* Up and down arrows at the right of a list, drawn only when there is more above (up) / below (down). */
void widget_scroll_arrows(const Theme *t, int up, int down);
/* Word wrap: up to maxl lines of at most maxw pixels; returns the line count. */
int widget_wrap(int font, const char *s, int maxw, char lines[][96], int maxl);
void widget_text_block(int font, int x, int y, int maxw, const char *s, uint32_t c, int lh, int center);
#endif

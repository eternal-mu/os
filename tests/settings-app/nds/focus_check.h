/* Observe the real outlines before gfx clips them. One-pixel outlines also
 * mark selectable rows/tiles in the DS theme and the DSi carousel. */
static int focus_right, focus_top, focus_bottom = 168, focus_rings, check_focus;
static int clip_x, clip_y, clip_right, clip_bottom;

void __real_gfx_clip(int x, int y, int w, int h);
void __wrap_gfx_clip(int x, int y, int w, int h)
{
    clip_x = x, clip_y = y, clip_right = x + w, clip_bottom = y + h;
    __real_gfx_clip(x, y, w, h);
}

void __real_gfx_rring(int x, int y, int w, int h, int r, int thick, uint32_t color, int alpha);
void __wrap_gfx_rring(int x, int y, int w, int h, int r, int thick, uint32_t color, int alpha)
{
    if (thick >= 2) focus_rings++;
    if (check_focus) {
        int left = x - 2, top = y - 2, right = x + w + 2, bottom = y + h + 2;
        CHECK(left >= 0 && top >= focus_top && right <= focus_right && bottom <= focus_bottom &&
              left >= clip_x && top >= clip_y && right <= clip_right && bottom <= clip_bottom,
              "focus clearance: (%d,%d %dx%d), grid (0,%d)-(%d,%d), clip (%d,%d)-(%d,%d)",
              x, y, w, h, focus_top, focus_right, focus_bottom, clip_x, clip_y, clip_right, clip_bottom);
    }
    __real_gfx_rring(x, y, w, h, r, thick, color, alpha);
}

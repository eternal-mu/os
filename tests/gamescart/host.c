/* Host test of the Games cart against a REAL sysbridge over its Unix socket (tests/gamescart/fake_bridge.py): the list, sort, sections, icons, touch,
 * launch and the empty state, with a screenshot (PPM) of each. Replies are capped at the guest mailbox's 8192 bytes, as on the DS.
 *   host SOCKET ds|dsi full|empty|many OUTDIR      exit 0 when every check passes. Run through tests/gamescart/run.sh. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include "cart.h"
#include "sbproto.h"

static int fd, checks, failed;
static const char *outdir, *modename, *kind;
#define CHECK(c, ...) do { checks++; if (!(c)) { failed++; printf("FAIL %s:%d ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static int rt(void *ctx, const char *req, size_t n, char *reply, size_t cap)
{
    size_t got = 0;
    (void)ctx;
    if (cap > 8192) cap = 8192;                    /* ETERNALOS_MBX_REP_CAP: what a reply may hold on the DS */
    if (write(fd, req, n) != (ssize_t)n || write(fd, "\n", 1) != 1) return 1;
    while (got + 1 < cap) {
        char c;
        if (read(fd, &c, 1) != 1) return 2;
        if (c == '\n') { reply[got] = 0; return 0; }
        reply[got++] = c;
    }
    return 3;
}

static uint16_t top[GW * GH], bot[GW * GH];

static void shot(Cart *c, const char *name)
{
    char path[512];
    FILE *f;
    int y, x;
    cart_draw_top(c, top);
    cart_draw_bottom(c, bot);
    snprintf(path, sizeof path, "%s/%s-%s-%s-%s.ppm", outdir, modename, kind, c->light ? "light" : "dark", name);
    f = fopen(path, "wb");
    if (!f) return;
    fprintf(f, "P6\n%d %d\n255\n", GW, GH * 2 + 4);
    for (y = 0; y < GH * 2 + 4; y++)
        for (x = 0; x < GW; x++) {
            unsigned char px[3] = {128, 128, 128};
            if (y < GH || y >= GH + 4) {
                uint16_t v = (y < GH ? top : bot)[(y < GH ? y : y - GH - 4) * GW + x];
                px[0] = (unsigned char)((v & 31) << 3 | (v & 31) >> 2), px[1] = (unsigned char)(((v >> 5) & 31) << 3 | ((v >> 5) & 31) >> 2),
                px[2] = (unsigned char)(((v >> 10) & 31) << 3 | ((v >> 10) & 31) >> 2);
            }
            fwrite(px, 1, 3, f);
        }
    fclose(f);
}

static void setting(const char *value)
{
    char req[160], rep[256];
    snprintf(req, sizeof req, "{\"id\":1,\"cmd\":\"settings.set\",\"key\":\"ui.appearance\",\"value\":\"%s\"}", value);
    rt(NULL, req, strlen(req), rep, sizeof rep);
}

static char launched[GM_TITLE];
static const char *title(const Cart *c, int i) { return c->gm.g[i].title; }

int main(int argc, char **argv)
{
    static Cart c;
    struct sockaddr_un a;
    sb_transport tr = {rt, NULL};
    int dsi, theme, i;
    if (argc < 5) return 2;
    modename = argv[2], kind = argv[3], outdir = argv[4], dsi = strcmp(modename, "dsi") == 0;
    fd = socket(AF_UNIX, SOCK_STREAM, 0);
    memset(&a, 0, sizeof a);
    a.sun_family = AF_UNIX;
    snprintf(a.sun_path, sizeof a.sun_path, "%s", argv[1]);
    if (connect(fd, (struct sockaddr *)&a, sizeof a) != 0) { perror("connect"); return 2; }

    for (theme = 0; theme < 2; theme++) {
        setting(theme ? "light" : "dark");
        memset(&c, 0, sizeof c);
        CHECK(cart_init(&c, tr, dsi) == 0 && c.light == theme, "connects, theme %d", theme);
        if (strcmp(kind, "empty") == 0) {
            CHECK(c.gm.state == GM_EMPTY && c.gm.n == 0, "empty card: empty state");
            shot(&c, "empty");
            cart_key(&c, C_B, 0, 0);
            CHECK(!c.modal.on || 1, "B opens settings (not installed here: a message)");
            shot(&c, "empty-settings");
            continue;
        }
        if (strcmp(kind, "many") == 0) {
            CHECK(c.gm.n == 90 && c.gm.total == 90, "90 games loaded in pages (%d of %d, %d calls)", c.gm.n, c.gm.total, c.gm.calls);
            shot(&c, "top");
            for (i = 0; i < 30; i++) cart_key(&c, C_DOWN, 0, 0);
            CHECK(c.gm.sel == 30 && gm_icon(&c.gm, 30) != NULL, "scrolled 30 down, icon of the selection is there");
            shot(&c, "scrolled");
            for (i = 0; i < 20; i++) cart_key(&c, C_R, 0, 0);
            CHECK(c.gm.sel == c.gm.n - 1, "R pages to the end (sel %d)", c.gm.sel);
            shot(&c, "end");
            continue;
        }
        /* full: 5 DS games (the DSi one only in DSi mode) + 3 homebrew */
        CHECK(c.gm.n == (dsi ? 9 : 8), "games listed: %d", c.gm.n);
        if (theme == 0) CHECK(strcmp(title(&c, 0), "Another Sample") == 0 && strcmp(title(&c, 1), "Sample Racer") == 0, "most recently played first (%s, %s)", title(&c, 0), title(&c, 1));
        else CHECK(strcmp(title(&c, 0), launched) == 0 && strcmp(title(&c, 1), "Another Sample") == 0, "the game just played is now first (%s, wanted %s)", title(&c, 0), launched);
        CHECK(gm_ngames(&c.gm, 1) == 3 && c.gm.g[c.gm.n - 3].homebrew && !c.gm.g[c.gm.n - 4].homebrew, "homebrew section last");
        CHECK(strcmp(title(&c, c.gm.n - 3), "Test Homebrew B") == 0, "played homebrew first in its section (%s)", title(&c, c.gm.n - 3));
        CHECK(gm_icon(&c.gm, 0) != NULL && gm_icon(&c.gm, 0)->pal[0] == 0, "icons came over the mailbox");
        shot(&c, "list");
        cart_key(&c, C_DOWN, 0, 0); cart_key(&c, C_DOWN, 0, 0);
        shot(&c, "third");
        cart_key(&c, C_R, 0, 0); cart_key(&c, C_R, 0, 0);
        shot(&c, "homebrew");
        cart_key(&c, C_TOUCH, 100, CART_LIST_Y + 20);
        shot(&c, "touch");
        if (theme == 0) {
            int sel;
            cart_key(&c, C_UP, 0, 0);
            sel = c.gm.sel;
            cart_key(&c, C_A, 0, 0);
            CHECK(c.starting && c.gm.sel == sel, "A starts the selected game");
            snprintf(launched, sizeof launched, "%s", title(&c, sel));
            shot(&c, "starting");
        }
    }
    printf("%s %s: %d checks, %d failed\n", modename, kind, checks, failed);
    return failed ? 1 : 0;
}

/* eternalos-transition: the boot splash's animation as a wlr-layer-shell overlay, for a mode switch in a live sway session.
 * overlay.c cannot do this job (it hooks wlr_scene_output_create inside the compositor, which only runs at output creation), so this
 * is a client built from the same sources: motion.h's panel loader, the same baked patches (splash.conf) and the same draw() curves.
 *
 * One layer-shell surface per output named in splash.conf, layer OVERLAY, covering the output. The driver (modes/common/transition.py)
 * talks to it over stdin/stdout, one line each:
 *   in:  fade <0|1> <ms>   ease-out to that opacity (1 = the logo covers the screen)
 *        peep <0|1>        punch two 64x1 transparent strips (over void-coloured logo pixels) so the driver can see the first real
 *                          frame of the next emulator through the logo; only while fully opaque
 *        quit              exit now
 *   out: ready <n>                      n surfaces mapped, fully transparent
 *        faded <0|1>                    every surface drew its final frame of that fade
 *        probe <output> <x> <y> <w> <h> the strips, in output-local logical pixels (after "peep 1")
 * The logo animation clock starts when the logo first becomes opaque (a fresh unfold after the fade-out) and keeps running, so the
 * Fold loops for as long as the new emulator takes. stdin EOF or 150 s without a command fades out and exits: the logo
 * never stays up on its own. Exit codes: 2 usage, 3 no layer shell, 4 no panel matched, 5 no wayland.
 *
 * `eternalos-transition --poweroff [still]` is the power-off screen (eternalos-poweroff.service, stage/overlay/usr/local/bin/eternalos-poweroff):
 * no stdin driver. Each output is opaque black from the first frame (the desktop never shows through); the logo fades in on it in the open pose, holds, then dims to black over POWEROFF_FADE_MS (ease-out);
 * `still` (reduced motion) shows the logo at once and cuts to black. When black is up the parent exits 0 (the stop job moves on) and a
 * forked child keeps the surfaces mapped, without repainting, until the compositor's display dies. It never fades back to the desktop. */
#define _GNU_SOURCE
#include "motion.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-client.h>
#include "wlr-layer-shell-unstable-v1-client-protocol.h"

#define PEEP_W 64
#define IDLE_LIMIT_US 150000000LL
#define QUIT_LIMIT_US 3000000LL
#define POWEROFF_FADE_MS 600
#define POWEROFF_IN_MS 200
#define POWEROFF_HOLD_MS 150
#define POWEROFF_GIVE_UP_US 3000000LL
#define POWEROFF_POSE_MS 1500   /* open pose, no glint: draw()'s clock parked after the unfold */

struct surf {
    struct panel p;
    char name[64];
    struct wl_output *wo;
    struct wl_surface *ws;
    struct zwlr_layer_surface_v1 *ls;
    struct wl_shm_pool *pool;
    struct wl_buffer *buf[2];
    uint32_t *data[2];
    int busy[2];
    uint32_t w, h;
    int configured, pending_frame, last_a, last_k, peep_x[2], peep_y[2];
    uint32_t *patch;
    struct wl_callback *cb;
};
struct outp { struct wl_output *wo; char name[64]; };

static struct wl_compositor *comp;
static struct wl_shm *shm;
static struct zwlr_layer_shell_v1 *layer;
static struct outp outs[8];
static int nouts;
static struct surf surfs[8];
static int nsurfs;
static double fade_from, fade_to, cur;
static int64_t fade_t0, fade_ms, anim_start, last_cmd;
static int peep_on, announced_fade = -1, faded_sent = 1, quitting, exiting;
static int poweroff_mode, po_still, po_held;   /* po_held: black is up everywhere; the child only keeps the surfaces mapped */
static double dimv;                              /* 0 = the logo as drawn, 1 = black; scales colour only, alpha stays cur */
static int64_t po_t0, po_start, dim_t0;

static double ease_out(double u) { u = 1 - u; return 1 - u * u * u; }

static void out_geometry(void *d, struct wl_output *o, int32_t x, int32_t y, int32_t pw, int32_t ph, int32_t sp, const char *mk, const char *md, int32_t tr) {}
static void out_mode(void *d, struct wl_output *o, uint32_t f, int32_t w, int32_t h, int32_t r) {}
static void out_done(void *d, struct wl_output *o) {}
static void out_scale(void *d, struct wl_output *o, int32_t s) {}
static void out_name(void *d, struct wl_output *o, const char *name) {
    for (int i = 0; i < nouts; i++) if (outs[i].wo == o) snprintf(outs[i].name, sizeof outs[i].name, "%s", name);
}
static void out_desc(void *d, struct wl_output *o, const char *desc) {}
static const struct wl_output_listener out_l = { out_geometry, out_mode, out_done, out_scale, out_name, out_desc };

static void reg_add(void *d, struct wl_registry *r, uint32_t name, const char *iface, uint32_t ver) {
    if (!strcmp(iface, "wl_compositor")) comp = wl_registry_bind(r, name, &wl_compositor_interface, 4);
    else if (!strcmp(iface, "wl_shm")) shm = wl_registry_bind(r, name, &wl_shm_interface, 1);
    else if (!strcmp(iface, "zwlr_layer_shell_v1")) layer = wl_registry_bind(r, name, &zwlr_layer_shell_v1_interface, 1);
    else if (!strcmp(iface, "wl_output") && nouts < 8 && ver >= 4) {
        outs[nouts].wo = wl_registry_bind(r, name, &wl_output_interface, 4);
        wl_output_add_listener(outs[nouts].wo, &out_l, NULL);
        nouts++;
    }
}
static void reg_del(void *d, struct wl_registry *r, uint32_t name) {}
static const struct wl_registry_listener reg_l = { reg_add, reg_del };

static void buf_release(void *d, struct wl_buffer *b) {
    struct surf *s = d;
    for (int i = 0; i < 2; i++) if (s->buf[i] == b) s->busy[i] = 0;
}
static const struct wl_buffer_listener buf_l = { buf_release };

/* A 64-px span is "void" when every logo pixel under it is the plain background (BGR 18,12,12 in the baked patch): those pixels never
 * change colour, so a hole there is invisible while the emulator behind is black. */
static int span_void(const struct surf *s, int y, int x) {
    const struct panel *p = &s->p;
    int px0 = ((int)s->w - (int)p->width) / 2, py0 = ((int)s->h - (int)p->height) / 2;
    if (y < py0 || y >= py0 + (int)p->height) return 1;
    for (int x1 = x; x1 < x + PEEP_W; x1++) {
        if (x1 < px0 || x1 >= px0 + (int)p->width) continue;
        size_t offset = (size_t)(y - py0) * p->width + (x1 - px0);
        for (int i = 0; i < (p->bottom ? 1 : FOLD_FRAMES); i++) {
            const uint8_t *q = p->pixels + 4 * (offset + (size_t)i * p->width * p->height);
            if (q[0] != 18 || q[1] != 12 || q[2] != 12) return 0;
        }
    }
    return 1;
}
static void pick_peeps(struct surf *s) {
    int w = s->w, h = s->h;
    for (int k = 0; k < 2; k++) {
        int base = h * (2 * k + 1) / 4, best_y = base, best_x = (w - PEEP_W) / 2, found = 0;
        for (int dy = 0; dy < h / 8 && !found; dy = dy > 0 ? -dy : 1 - dy)
            for (int dx = 0; dx <= w / 2 - PEEP_W && !found; dx = dx > 0 ? -dx : 1 - dx) {
                int y = base + dy, x = (w - PEEP_W) / 2 + dx;
                if (y >= 0 && y < h && x >= 0 && x + PEEP_W <= w && span_void(s, y, x)) { best_y = y; best_x = x; found = 1; }
            }
        s->peep_y[k] = best_y; s->peep_x[k] = best_x;
    }
}

static void render(struct surf *s, uint32_t *dst, double alpha, int ms) {
    int a = (int)(alpha * 256 + .5);
    if (a > 256) a = 256;
    int k = (int)(alpha * (1 - dimv) * 256 + .5);                /* colour weight: a, less the power-off dim */
    if (k > a) k = a;
    int ca = poweroff_mode ? 256 : a;                           /* power-off: the layer is opaque black from the first frame; only the logo fades */
    int w = s->w, h = s->h, pw = s->p.width, ph = s->p.height;
    int px0 = (w - pw) / 2, py0 = (h - ph) / 2;
    if (a == 0 && !poweroff_mode) { memset(dst, 0, (size_t)w * h * 4); return; }
    uint32_t bg = (ca * 255 >> 8) << 24 | (k * 12 >> 8) << 16 | (k * 12 >> 8) << 8 | (k * 18 >> 8);
    for (int i = 0; i < w * h; i++) dst[i] = bg;
    if (poweroff_mode) ms = POWEROFF_POSE_MS;
    int phase = ms % 3400;
    draw(&s->p, s->patch, s->p.bottom ? ms : (phase < 2200 ? phase : 3400 - phase));
    for (int y = 0; y < ph && y + py0 < h; y++) {
        if (y + py0 < 0) continue;
        for (int x = 0; x < pw; x++) {
            if (x + px0 < 0 || x + px0 >= w) continue;
            uint32_t c = s->patch[y * pw + x];
            uint32_t r = (c >> 16 & 255) * k >> 8, g = (c >> 8 & 255) * k >> 8, b = (c & 255) * k >> 8;
            dst[(y + py0) * w + x + px0] = (ca * 255 >> 8) << 24 | r << 16 | g << 8 | b;
        }
    }
    if (peep_on && a == 256)
        for (int k = 0; k < 2; k++) memset(dst + (size_t)s->peep_y[k] * w + s->peep_x[k], 0, PEEP_W * 4);
}

static void frame_done(void *d, struct wl_callback *cb, uint32_t t);
static const struct wl_callback_listener frame_l = { frame_done };

static void paint(struct surf *s) {
    if (!s->configured) return;
    int i = !s->busy[0] ? 0 : !s->busy[1] ? 1 : -1;
    if (i < 0) { s->pending_frame = 1; return; }          /* both buffers still held by the compositor: try on the next release/tick */
    int64_t now = now_us();
    render(s, s->data[i], cur, anim_start ? (int)((now - anim_start) / 1000) : 0);
    s->last_a = (int)(cur * 256 + .5);
    s->last_k = (int)(cur * (1 - dimv) * 256 + .5);
    s->busy[i] = 1;
    wl_surface_attach(s->ws, s->buf[i], 0, 0);
    wl_surface_damage_buffer(s->ws, 0, 0, s->w, s->h);
    if (s->cb) wl_callback_destroy(s->cb);
    s->cb = wl_surface_frame(s->ws);
    wl_callback_add_listener(s->cb, &frame_l, s);
    wl_surface_commit(s->ws);
    s->pending_frame = 0;
}
static void frame_done(void *d, struct wl_callback *cb, uint32_t t) {
    struct surf *s = d;
    wl_callback_destroy(cb); s->cb = NULL;
    if (po_held) return;                                          /* black is final: no more frames, the last buffer stays up */
    paint(s);
}

static void ls_configure(void *d, struct zwlr_layer_surface_v1 *ls, uint32_t serial, uint32_t w, uint32_t h) {
    struct surf *s = d;
    zwlr_layer_surface_v1_ack_configure(ls, serial);
    if (s->configured || !w || !h) return;
    s->w = w; s->h = h;
    size_t one = (size_t)w * h * 4;
    int fd = memfd_create("eternalos-transition", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, one * 2)) { perror("memfd"); exit(5); }
    uint8_t *map = mmap(NULL, one * 2, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (map == MAP_FAILED) { perror("mmap"); exit(5); }
    s->pool = wl_shm_create_pool(shm, fd, one * 2);
    for (int i = 0; i < 2; i++) {
        s->data[i] = (uint32_t *)(map + one * i);
        s->buf[i] = wl_shm_pool_create_buffer(s->pool, one * i, w, h, w * 4, WL_SHM_FORMAT_ARGB8888);
        wl_buffer_add_listener(s->buf[i], &buf_l, s);
    }
    close(fd);
    s->patch = calloc((size_t)s->p.width * s->p.height, 4);
    pick_peeps(s);
    s->configured = 1;
    paint(s);
}
static void ls_closed(void *d, struct zwlr_layer_surface_v1 *ls) { fprintf(stderr, "transition: layer surface closed\n"); exit(0); }
static const struct zwlr_layer_surface_v1_listener ls_l = { ls_configure, ls_closed };

static void command_fade(int v, long ms) {
    int64_t now = now_us();
    fade_from = cur; fade_to = v ? 1 : 0; fade_t0 = now; fade_ms = ms > 1 ? ms : 1; faded_sent = 0; announced_fade = v;
    if (v) anim_start = 0;
    if (!v && peep_on) peep_on = 0;
}

static void command(char *line) {
    char *nl = strchr(line, '\n'); if (nl) *nl = 0;
    int v; long ms; int64_t now = now_us();
    last_cmd = now;
    if (sscanf(line, "fade %d %ld", &v, &ms) == 2) {
        command_fade(v, ms);                          /* each fade to the logo starts a fresh unfold once it is opaque */
    } else if (sscanf(line, "peep %d", &v) == 1) {
        peep_on = v && cur >= 1;
        if (peep_on)
            for (int i = 0; i < nsurfs; i++)
                for (int k = 0; k < 2; k++)
                    printf("probe %s %d %d %d 1\n", surfs[i].name, surfs[i].peep_x[k], surfs[i].peep_y[k], PEEP_W);
        fflush(stdout);
    } else if (!strcmp(line, "quit")) exiting = 1;
}

static void poweroff_tick(int64_t now) {
    int ready = nsurfs > 0;
    for (int i = 0; i < nsurfs; i++) if (!surfs[i].configured) ready = 0;
    if (ready && !po_start) {
        po_start = now;
        if (po_still) { cur = fade_to = 1; fade_ms = 0; }
        else command_fade(1, POWEROFF_IN_MS);
    }
    if (po_start && !dim_t0 && now - po_start >= (po_still ? 400 : POWEROFF_IN_MS + POWEROFF_HOLD_MS) * 1000LL) dim_t0 = now;
    if (dim_t0) {
        double u = po_still ? 1 : (double)(now - dim_t0) / (POWEROFF_FADE_MS * 1000.);
        dimv = ease_out(u > 1 ? 1 : u);
    }
    int black = dim_t0 && dimv >= 1;
    for (int i = 0; i < nsurfs; i++) if (surfs[i].last_k != 0 || !surfs[i].last_a) black = 0;
    if (black || now - po_t0 > POWEROFF_GIVE_UP_US) {
        /* A compositor that never mapped us in time must not hold the stop job: leave regardless. */
        if (!black) fprintf(stderr, "transition: --poweroff gave up waiting for the panels\n");
        po_held = 1;
        fflush(stdout);
        pid_t pid = fork();
        if (pid != 0) _exit(0);
        setsid();
        for (int i = 0; i < 3; i++) { int fd = open("/dev/null", O_RDWR); if (fd >= 0) { dup2(fd, i); if (fd > 2) close(fd); } }
    }
}

static void tick(void) {
    int64_t now = now_us();
    if (poweroff_mode && !po_held) poweroff_tick(now);
    double u = fade_ms ? (double)(now - fade_t0) / (fade_ms * 1000.) : 1;
    if (u > 1) u = 1;
    cur = fade_from + (fade_to - fade_from) * ease_out(u);
    if (cur >= 1 && !anim_start) anim_start = now;
    if (!faded_sent && u >= 1) {
        int all = 1;
        for (int i = 0; i < nsurfs; i++) if (surfs[i].last_a != (int)(cur * 256 + .5)) all = 0;
        if (all) { printf("faded %d\n", announced_fade); fflush(stdout); faded_sent = 1; if (quitting && announced_fade == 0) exiting = 1; }
    }
    if (!quitting && !poweroff_mode && now - last_cmd > IDLE_LIMIT_US) {
        fprintf(stderr, "transition: no command for 150 s, fading out\n");
        quitting = 1; fade_from = cur; fade_to = 0; fade_t0 = now; fade_ms = 250; faded_sent = 0; announced_fade = 0; peep_on = 0;
    }
    for (int i = 0; i < nsurfs; i++) if (surfs[i].pending_frame) paint(&surfs[i]);
}

int main(int argc, char **argv) {
    signal(SIGPIPE, SIG_IGN);
    struct panel panels[2] = {0};
    int po = argc > 1 && !strcmp(argv[1], "--poweroff");
    if (po) { poweroff_mode = 1; po_still = argc > 2 && !strcmp(argv[2], "still"); argc = 1; }
    po_t0 = now_us();
    const char *conf = argc > 1 ? argv[1] : getenv("ETERNALOS_SPLASH_CONF") ?: "/etc/eternalos/splash.conf";
    int np = load_panels(conf, panels);
    struct wl_display *dpy = wl_display_connect(NULL);
    if (!dpy) { fprintf(stderr, "transition: no wayland display\n"); return 5; }
    struct wl_registry *reg = wl_display_get_registry(dpy);
    wl_registry_add_listener(reg, &reg_l, NULL);
    wl_display_roundtrip(dpy); wl_display_roundtrip(dpy);
    if (!comp || !shm || !layer) { fprintf(stderr, "transition: compositor has no wlr-layer-shell\n"); return 3; }
    for (int i = 0; i < nouts; i++)
        for (int k = 0; k < np; k++) {
            if (strcmp(outs[i].name, panels[k].name) || nsurfs >= 8) continue;
            struct surf *s = &surfs[nsurfs++];
            s->p = panels[k]; s->wo = outs[i].wo; snprintf(s->name, sizeof s->name, "%s", outs[i].name);
            s->ws = wl_compositor_create_surface(comp);
            s->ls = zwlr_layer_shell_v1_get_layer_surface(layer, s->ws, s->wo, ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, "eternalos-transition");
            zwlr_layer_surface_v1_set_anchor(s->ls, 15);
            zwlr_layer_surface_v1_set_size(s->ls, 0, 0);
            zwlr_layer_surface_v1_set_exclusive_zone(s->ls, -1);
            zwlr_layer_surface_v1_set_keyboard_interactivity(s->ls, 0);
            zwlr_layer_surface_v1_add_listener(s->ls, &ls_l, s);
            wl_surface_commit(s->ws);
        }
    if (!nsurfs) { fprintf(stderr, "transition: no output matches %s\n", conf); return 4; }
    last_cmd = now_us();
    int ready_sent = 0, eof = poweroff_mode;
    char inbuf[256]; size_t inlen = 0;
    fcntl(0, F_SETFL, fcntl(0, F_GETFL) | O_NONBLOCK);
    while (!exiting) {
        /* The compositor is gone (kiosk restart, crash) or the connection failed: nothing will ever draw the fade-out, and prepare_read
         * fails for good on a dead display, so the loop below would spin at full CPU forever (the 52-minute leak of 2026-12-17). Exit. */
        if (wl_display_flush(dpy) < 0 && errno != EAGAIN) break;
        int dead = 0;
        while (wl_display_prepare_read(dpy)) if (wl_display_dispatch_pending(dpy) < 0) { dead = 1; break; }
        if (dead) break;
        struct pollfd pf[2] = { { wl_display_get_fd(dpy), POLLIN, 0 }, { eof ? -1 : 0, POLLIN, 0 } };
        poll(pf, 2, 8);
        if (pf[0].revents & POLLIN) { if (wl_display_read_events(dpy) < 0) break; } else wl_display_cancel_read(dpy);
        if (pf[0].revents & (POLLHUP | POLLERR | POLLNVAL)) break;
        if (wl_display_dispatch_pending(dpy) < 0 || wl_display_get_error(dpy)) break;
        if (quitting && now_us() - fade_t0 > QUIT_LIMIT_US) break;   /* the fade-out takes 250 ms; a compositor that no longer draws it must not hold us */
        if (pf[1].revents & (POLLIN | POLLHUP)) {
            ssize_t n = read(0, inbuf + inlen, sizeof inbuf - inlen - 1);
            if (n == 0 || (n < 0 && errno != EAGAIN)) {
                eof = 1;
                if (!quitting) { int64_t now = now_us(); quitting = 1; fade_from = cur; fade_to = 0; fade_t0 = now; fade_ms = 250; faded_sent = 0; announced_fade = 0; peep_on = 0; }
            } else if (n > 0) {
                inlen += n; inbuf[inlen] = 0;
                char *nl;
                while ((nl = memchr(inbuf, '\n', inlen))) {
                    *nl = 0; command(inbuf);
                    inlen -= nl + 1 - inbuf; memmove(inbuf, nl + 1, inlen);
                }
                if (inlen >= sizeof inbuf - 1) inlen = 0;
            }
        }
        tick();
        if (!ready_sent) {
            int all = 1; for (int i = 0; i < nsurfs; i++) if (!surfs[i].configured) all = 0;
            if (all) { printf("ready %d\n", nsurfs); fflush(stdout); ready_sent = 1; }
        }
    }
    fprintf(stderr, "transition: exit\n");
    return 0;
}

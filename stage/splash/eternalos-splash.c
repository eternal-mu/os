/* Animate directly in KMS dumb buffers until the compositor requests master.
 * Keep the framebuffer handles alive through the compositor fade. */
#include "motion.h"
#include <fcntl.h>
#include <glob.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <xf86drm.h>
#include <xf86drmMode.h>
#include <drm_fourcc.h>

struct item {
    struct panel *panel;
    uint8_t *map;
    uint32_t *patch;
    uint32_t fb, pitch;
    int fd, w, h;
};

static void frame(struct item *it, int ms) {
    struct panel *p = it->panel;
    draw(p, it->patch, ms);
    int w = p->width, h = p->height;
    int x0 = (it->w - (p->rot % 180 ? h : w)) / 2;
    int y0 = (it->h - (p->rot % 180 ? w : h)) / 2;
    uint8_t *base = it->map + y0 * it->pitch + x0 * 4;
    for (int y = 0; y < h; y++) {
        uint32_t *row = it->patch + y * w;
        if (!p->rot) {
            memcpy(base + y * it->pitch, row, w * 4);
            continue;
        }
        for (int x = 0; x < w; x++) {
            int u = p->rot == 90 ? h-1-y : p->rot == 180 ? w-1-x : y;
            int v = p->rot == 90 ? x : p->rot == 180 ? h-1-y : w-1-x;
            ((uint32_t *)(base + v * it->pitch))[u] = row[x];
        }
    }
}

static int connector_id(const char *name, int *card) {
    char pat[256], buf[32]; glob_t g;
    snprintf(pat, sizeof pat, "/sys/class/drm/card*-%.63s/connector_id", name);
    if (glob(pat, 0, NULL, &g)) return -1;
    FILE *f = fopen(g.gl_pathv[0], "r"); int id = -1;
    if (f) { if (fgets(buf, sizeof buf, f)) id = atoi(buf); fclose(f); }
    sscanf(g.gl_pathv[0], "/sys/class/drm/card%d-", card);
    globfree(&g); return id;
}

static int paint(struct item *it, uint32_t *used, int *nused, int *master) {
    int card, id = connector_id(it->panel->name, &card); if (id < 0) return -1;
    char dev[32]; snprintf(dev, sizeof dev, "/dev/dri/card%d", card);
    if (card < 0 || card >= 64) return -1;
    int fd = master[card];
    if (fd < 0) fd = open(dev, O_RDWR | O_CLOEXEC);
    if (fd < 0) return -1;
    /* wlroots reads modes with the aspect-ratio cap (flags carry PIC_AR bits). It adopts the CRTC's current mode only when
     * the bytes match, else it modesets (a black flash). Ask for the same view so the mode we set is byte-identical. */
    drmSetClientCap(fd, DRM_CLIENT_CAP_ASPECT_RATIO, 1);
    drmModeRes *res = drmModeGetResources(fd); drmModeConnector *c = res ? drmModeGetConnector(fd, id) : NULL;
    if (!c || c->connection != DRM_MODE_CONNECTED || !c->count_modes) goto fail;
    drmModeModeInfo *m = NULL;
    for (int i = 0; i < c->count_modes; i++) if (c->modes[i].hdisplay == it->panel->w && c->modes[i].vdisplay == it->panel->h) { m = &c->modes[i]; break; }
    if (!m) goto fail;
    uint32_t crtc = 0, cid = (uint32_t)id;                                   /* the connector's current crtc, else any free one its encoders reach */
    for (int e = 0; e < c->count_encoders && !crtc; e++) {
        drmModeEncoder *en = drmModeGetEncoder(fd, c->encoders[e]); if (!en) continue;
        for (int k = 0; k < res->count_crtcs && !crtc; k++) {
            if (!(en->possible_crtcs & (1u << k))) continue;
            int taken = 0; for (int u = 0; u < *nused; u++) if (used[u] == res->crtcs[k]) taken = 1;
            if (!taken) crtc = res->crtcs[k];
        }
        drmModeFreeEncoder(en);
    }
    if (!crtc) goto fail;
    struct drm_mode_create_dumb cd = { .width = m->hdisplay, .height = m->vdisplay, .bpp = 32 };
    if (drmIoctl(fd, DRM_IOCTL_MODE_CREATE_DUMB, &cd)) goto fail;
    uint32_t fb, h[4] = { cd.handle }, p[4] = { cd.pitch }, o[4] = { 0 };
    if (drmModeAddFB2(fd, cd.width, cd.height, DRM_FORMAT_XRGB8888, h, p, o, &fb, 0)) goto destroy;
    struct drm_mode_map_dumb md = { .handle = cd.handle };
    if (drmIoctl(fd, DRM_IOCTL_MODE_MAP_DUMB, &md)) goto remove_fb;
    uint8_t *px = mmap(0, cd.size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, md.offset); if (px == MAP_FAILED) goto remove_fb;
    it->w = cd.width; it->h = cd.height;
    it->map = px; it->pitch = cd.pitch; it->fb = fb;
    for (uint32_t y = 0; y < cd.height; y++)
        for (uint32_t x = 0; x < cd.width; x++)
            ((uint32_t *)(px + y * cd.pitch))[x] = VOID_RGB;
    if (drmModeSetCrtc(fd, crtc, fb, 0, 0, &cid, 1, m)) {
        munmap(px, cd.size);
        goto remove_fb;
    }
    used[(*nused)++] = crtc;
    master[card] = it->fd = fd;
    drmModeFreeConnector(c);
    drmModeFreeResources(res);
    return 0;
remove_fb:
    drmModeRmFB(fd, fb);
destroy:
    drmModeDestroyDumbBuffer(fd, cd.handle);
fail:
    if (c) drmModeFreeConnector(c);
    if (res) drmModeFreeResources(res);
    if (master[card] < 0) close(fd);
    return -1;
}

int main(int argc, char **argv) {
    if (argc < 2) return 2;
    struct panel panels[2];
    struct item items[2] = {0};
    int n = load_panels(argv[1], panels);
    if (!n) return 1;
    int master[64];
    for (int i = 0; i < 64; i++) master[i] = -1;
    for (int i = 0; i < n; i++) {
        items[i].panel = &panels[i];
        items[i].fd = -1;
        items[i].patch = calloc(panels[i].width * panels[i].height, 4);
        if (!items[i].patch) return 1;
    }
    uint32_t used[2];
    int nused = 0, frames = 0;
    int64_t start = 0, next = now_us(), timeout = next + 60000000;
    while (now_us() < timeout && access("/run/eternalos/takeover", F_OK) &&
           (argc < 3 || access(argv[2], F_OK))) {
        for (int i = 0; i < n; i++) {
            struct item *it = &items[i];
            if (it->fd < 0 && paint(it, used, &nused, master)) continue;
            if (!start) {
                start = now_us();
                fprintf(stderr, "splash start %.3f\n", start / 1e6);
                FILE *f = fopen("/run/eternalos/epoch", "w");
                if (f) { fprintf(f, "%lld\n", (long long)start); fclose(f); }
            }
            frame(it, (now_us() - start) / 1000);
            if (!strncmp(it->panel->name, "Virtual-", 8)) drmModeDirtyFB(it->fd, it->fb, NULL, 0); // virtio-gpu requires a flush
        }
        if (start) frames++;
        do next += 16667; while (next <= now_us());
        struct timespec t = { next / 1000000, next % 1000000 * 1000 };
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &t, NULL);
    }
    for (int i = 0; i < 64; i++) if (master[i] >= 0) drmDropMaster(master[i]);
    FILE *released = fopen("/run/eternalos/released", "w");
    if (released) fclose(released);
    fprintf(stderr, "splash %d outputs %d frames %.2f fps\n", nused, frames,
            frames * 1e6 / (now_us() - start));
    if (argc > 2) for (int i = 0; i < 180 && access(argv[2], F_OK); i++) sleep(1);
    return nused ? 0 : 1;
}

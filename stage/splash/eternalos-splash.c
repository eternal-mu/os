/* eternalos-splash: paint a picture on each panel straight through DRM/KMS (dumb buffers), no compositor, no libs but libdrm.
 * usage: eternalos-splash /etc/eternalos/splash.conf [done-file]
 *   splash.conf lines:  <connector name, e.g. DSI-2> <W>x<H> <file.raw | solid:RRGGBB>      (raw = W*H*4 bytes, B,G,R,X)
 * Polls until each connector exists (the GPU driver loads a second or two after this starts), sets its mode, scans the buffer
 * out, drops DRM master (so the compositor can take over) and stays alive holding the buffers until <done-file> appears. */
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

struct item { char name[64]; int w, h; char src[256]; int fd, done; };

static int connector_id(const char *name, int *card) {
    char pat[256], buf[32]; glob_t g;
    snprintf(pat, sizeof pat, "/sys/class/drm/card*-%.63s/connector_id", name);
    if (glob(pat, 0, NULL, &g)) return -1;
    FILE *f = fopen(g.gl_pathv[0], "r"); int id = -1;
    if (f) { if (fgets(buf, sizeof buf, f)) id = atoi(buf); fclose(f); }
    sscanf(g.gl_pathv[0], "/sys/class/drm/card%d-", card);
    globfree(&g); return id;
}

static int paint(struct item *it, uint32_t *used, int *nused) {
    int card, id = connector_id(it->name, &card); if (id < 0) return -1;
    char dev[32]; snprintf(dev, sizeof dev, "/dev/dri/card%d", card);
    int fd = open(dev, O_RDWR | O_CLOEXEC); if (fd < 0) return -1;
    drmModeRes *res = drmModeGetResources(fd); drmModeConnector *c = res ? drmModeGetConnector(fd, id) : NULL;
    if (!c || c->connection != DRM_MODE_CONNECTED || !c->count_modes) goto fail;
    drmModeModeInfo *m = &c->modes[0];
    for (int i = 0; i < c->count_modes; i++) if (c->modes[i].hdisplay == it->w && c->modes[i].vdisplay == it->h) { m = &c->modes[i]; break; }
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
    if (drmModeAddFB2(fd, cd.width, cd.height, DRM_FORMAT_XRGB8888, h, p, o, &fb, 0)) goto fail;
    struct drm_mode_map_dumb md = { .handle = cd.handle };
    if (drmIoctl(fd, DRM_IOCTL_MODE_MAP_DUMB, &md)) goto fail;
    uint8_t *px = mmap(0, cd.size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, md.offset); if (px == MAP_FAILED) goto fail;
    if (!strncmp(it->src, "solid:", 6)) {
        uint32_t v = strtoul(it->src + 6, 0, 16);
        for (uint32_t y = 0; y < cd.height; y++) for (uint32_t x = 0; x < cd.width; x++) ((uint32_t *)(px + y * cd.pitch))[x] = v;
    } else {
        FILE *f = fopen(it->src, "rb"); if (!f) goto fail;
        for (uint32_t y = 0; y < cd.height; y++) if (fread(px + y * cd.pitch, 4, cd.width, f) != cd.width) break;
        fclose(f);
    }
    if (drmModeSetCrtc(fd, crtc, fb, 0, 0, &cid, 1, m)) goto fail;
    used[(*nused)++] = crtc; drmDropMaster(fd); it->fd = fd; return 0;
fail:
    close(fd); return -1;
}

int main(int argc, char **argv) {
    if (argc < 2) return 2;
    struct item items[8]; int n = 0; char line[512];
    FILE *f = fopen(argv[1], "r"); if (!f) return 1;
    while (n < 8 && fgets(line, sizeof line, f)) {
        struct item *it = &items[n]; memset(it, 0, sizeof *it); it->fd = -1;
        if (sscanf(line, "%63s %dx%d %255s", it->name, &it->w, &it->h, it->src) == 4 && it->name[0] != '#') n++;
    }
    fclose(f);
    uint32_t used[16]; int nused = 0, left = n;
    for (int t = 0; t < 3000 && left; t++) {             /* up to ~60 s at 20 ms */
        for (int i = 0; i < n; i++) if (!items[i].done && paint(&items[i], used, &nused) == 0) { items[i].done = 1; left--; }
        if (left) nanosleep(&(struct timespec){ 0, 20000000 }, NULL);
    }
    if (argc > 2) while (access(argv[2], F_OK)) sleep(1); else pause();
    return 0;
}

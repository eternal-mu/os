#pragma once
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define FOLD_FRAMES 24
#define VOID_RGB 0x0c0c12
struct panel {
    char name[64];
    int w, h, rot, bottom;
    uint32_t width, height;
    uint8_t *pixels;
};

static int64_t now_us(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000LL + t.tv_nsec / 1000;
}

static int load_panels(const char *path, struct panel *panels) {
    FILE *conf = fopen(path, "r");
    if (!conf) return 0;
    char src[256];
    int n = 0;
    while (n < 2) {
        struct panel *p = &panels[n];
        if (fscanf(conf, "%63s %dx%d %d %d %255s", p->name, &p->w, &p->h,
                   &p->rot, &p->bottom, src) != 6) break;
        FILE *f = fopen(src, "rb");
        if (!f) continue;
        if (fread(&p->width, 4, 1, f) && fread(&p->height, 4, 1, f) &&
            p->width && p->height && p->width <= 4096 && p->height <= 4096 &&
            p->w >= (int)p->width && p->h >= (int)p->width &&
            p->w >= (int)p->height && p->h >= (int)p->height) {
            size_t len = p->width * p->height * 4;
            len *= p->bottom ? 1 : FOLD_FRAMES;
            p->pixels = malloc(len);
            if (p->pixels && fread(p->pixels, 1, len, f) == len) n++;
            else free(p->pixels);
        }
        fclose(f);
    }
    fclose(conf);
    return n;
}

static int clamp(int x) { return x < 0 ? 0 : x > 256 ? 256 : x; }

// All three clients use the same monotonic epoch. Boot holds the open pose
// after 1.2 s. The layer-shell transition reverses the hinge between holds.
static void draw(const struct panel *p, uint32_t *dst, int ms) {
    int shine[256];
    if (ms < 0) ms = 0;
    int frame = ms < 1200 ? ms * FOLD_FRAMES / 1200 : FOLD_FRAMES - 1;
    int glint = ms < 1200 ? ms / 4 - 32 : ((ms - 1200) % 3400) / 8 - 80;
    for (int i = 0; i < 256; i++) {
        int d = abs(glint - i);
        shine[i] = clamp(256 - d * 6) * (p->bottom ? 185 : 42) / 256;
    }
    const uint8_t *s = p->pixels;
    if (!p->bottom) s += (size_t)frame * p->width * p->height * 4;
    for (unsigned i = 0; i < p->width * p->height; i++, s += 4) {
        int b = shine[s[3]];
        int r = s[2], g = s[1], blue = s[0];
        if (blue > 18 && b) {
            if (blue < 110) b = b * (blue - 18) / 92;
            r += (244 - r) * b >> 8;
            g += (244 - g) * b >> 8;
            blue += (255 - blue) * b >> 8;
        }
        dst[i] = r << 16 | g << 8 | blue;
    }
}

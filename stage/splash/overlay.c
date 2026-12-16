// Debian trixie cage and sway both create wlroots scene outputs. Insert a
// top layer before their first render, including sway's initial modeset.
#define _GNU_SOURCE
#define WLR_USE_UNSTABLE
#include <dlfcn.h>
#include <unistd.h>
#include <string.h>
#include <drm_fourcc.h>
#include <wlr/interfaces/wlr_buffer.h>
#include <wlr/types/wlr_output.h>
#include <wlr/types/wlr_compositor.h>
#include <wlr/render/wlr_texture.h>
#include <wlr/types/wlr_scene.h>
#include "motion.h"

struct patch {
    struct wlr_buffer base;
    uint32_t data[];
};

static bool read_patch(struct wlr_buffer *buf, uint32_t flags, void **data,
                       uint32_t *format, size_t *stride) {
    if (flags & WLR_BUFFER_DATA_PTR_ACCESS_WRITE) return false;
    *format = DRM_FORMAT_XRGB8888;
    *stride = buf->width * 4;
    *data = ((struct patch *)buf)->data;
    return true;
}
static void end_read(struct wlr_buffer *buf) {}
static void release(struct wlr_buffer *buf) { free(buf); }
static const struct wlr_buffer_impl impl = {
    .destroy = release, .begin_data_ptr_access = read_patch, .end_data_ptr_access = end_read
};

struct overlay {
    struct panel panel;
    struct wlr_scene_output *out;
    struct wlr_scene_tree *tree;
    struct wlr_scene_rect *bg;
    struct wlr_scene_buffer *patch;
    struct wl_event_source *timer;
    struct wl_listener destroy;
    int64_t epoch, start, probe;
    bool ready;
    int frames;
};

// Probe only the centre of a mapped application surface. A slow emulator
// can still be sending black frames long after the first NDM call.
static struct wlr_scene_output *pending;
static int active, ready;
static int64_t fade, first_visible;

static void probe_client(struct wlr_scene_buffer *buf, int x, int y, void *data) {
    struct overlay *o = data;
    struct wlr_scene_surface *surface = wlr_scene_surface_try_from_buffer(buf);
    if (o->ready || !surface) return;
    struct wlr_texture *t = wlr_surface_get_texture(surface->surface);
    if (!t || t->width < 160 || t->height < 120) return;
    uint32_t row[64];
    // Azahar's "Now Loading" text is white on black in the middle. Look
    // away from that strip, in both halves of a combined cage window.
    bool visible = true;
    for (int k = 1; k <= 3; k += 2) {
        struct wlr_texture_read_pixels_options opts = {
            .data = row, .format = DRM_FORMAT_ARGB8888, .stride = sizeof row,
            .src_box = { t->width / 2 - 32, t->height * k / 4, 64, 1 },
        };
        if (!wlr_texture_read_pixels(t, &opts)) return;
        int lit = 0;
        for (int i = 0; i < 64; i++) lit += !!(row[i] & 0xc0c0c0);
        if (lit < 16) {
            visible = false;
            break;
        }
    }
    if (visible) {
        fprintf(stderr, "splash %s client ready %.3f\n", o->panel.name, now_us() / 1e6);
        o->ready = true;
        if (!ready) first_visible = now_us();
        ready++;
    }
}

static void finish(struct overlay *o) {
    if (pending == o->out) pending = NULL;
    if (o->ready) ready--;
    if (--active == 0 && fade) {
        FILE *f = fopen("/run/eternalos/splash-done", "w");
        if (f) fclose(f);
    }
    wl_list_remove(&o->destroy.link);
    wl_event_source_remove(o->timer);
    wlr_scene_node_destroy(&o->tree->node);
    free(o->panel.pixels);
    free(o);
}

static void output_gone(struct wl_listener *listener, void *data) {
    struct overlay *o = wl_container_of(listener, o, destroy);
    finish(o);
}

static int update(void *data) {
    struct overlay *o = data;
    struct panel *p = &o->panel;
    int64_t now = now_us();
    if (!fade && !o->ready && now >= o->probe) {
        o->probe = now + 80000;
        if (!access("/run/eternalos/firstboot-frame", F_OK)) {
            // The first-boot setup client (firstboot/) reports its own first paint. Its dark UI never passes the
            // lit-pixel probe below, which would hold the splash over the setup screen until the 150 s limit.
            fprintf(stderr, "splash %s setup client ready %.3f\n", p->name, now / 1e6);
            o->ready = true;
            if (!ready) first_visible = now;
            ready++;
        } else if (!access("/run/eternalos/fade", F_OK))
            wlr_scene_output_for_each_buffer(o->out, probe_client, o);
    }
    // Some external GPU textures can't be read back. Allow the sibling
    // window two seconds after the first visible HOME surface in that case.
    if (!fade && (ready == active || (ready && now - first_visible > 2000000) ||
                  now - o->start > 150000000)) fade = now;
    // Keep clients visible to the scene so they get frame callbacks during startup.
    float alpha = fade ? 1.f - (now - fade) / 350000.f : .9999f;
    if (alpha <= 0) {
        fprintf(stderr, "splash %s fade %.3f-%.3f, %d updates\n",
                p->name, fade / 1e6, now / 1e6, o->frames);
        finish(o);
        return 0;
    }
    float color[] = {12/255.f * alpha, 12/255.f * alpha, 18/255.f * alpha, alpha};
    wlr_scene_rect_set_color(o->bg, color);
    int w, h;
    wlr_output_effective_resolution(o->out->output, &w, &h);
    if (w > 0 && h > 0) {
        wlr_scene_rect_set_size(o->bg, w, h);
        wlr_scene_node_set_position(&o->patch->node, (w - (int)p->width) / 2, (h - (int)p->height) / 2);
    }
    wlr_scene_node_set_position(&o->tree->node, o->out->x, o->out->y);
    wlr_scene_node_raise_to_top(&o->tree->node);
    struct patch *b = calloc(1, sizeof(*b) + 4 * p->width * p->height);
    if (b) {
        wlr_buffer_init(&b->base, &impl, p->width, p->height);
        draw(p, b->data, (now - o->epoch) / 1000);
        wlr_scene_buffer_set_buffer(o->patch, &b->base);
        wlr_scene_buffer_set_opacity(o->patch, alpha);
        wlr_buffer_drop(&b->base);
    }
    o->frames++;
    wl_event_source_timer_update(o->timer, 16);
    return 0;
}

__attribute__((constructor)) static void compositor_only(void) {
    unsetenv("LD_PRELOAD");
}

struct wlr_scene_output *wlr_scene_output_create(struct wlr_scene *scene, struct wlr_output *output) {
    typeof(wlr_scene_output_create) *create = dlsym(RTLD_NEXT, "wlr_scene_output_create");
    struct wlr_scene_output *out = create(scene, output);
    // wlroots adopts the CRTC's current mode only when it matches the splash's bytes. With
    // no current mode its first commit is a modeset, which blanks the panel.
    // tests/splash-gap.sh fails on a "modeset" line.
    if (out && access("/run/eternalos/splash-done", F_OK))
        fprintf(stderr, "splash handoff %s %s\n", output->name, output->current_mode ? "adopted" : "modeset");
    if (!out || !access("/run/eternalos/splash-done", F_OK)) return out;
    struct panel panels[2];
    int n = load_panels(getenv("ETERNALOS_SPLASH_CONF") ?: "/etc/eternalos/splash.conf", panels);
    for (int i = 0; i < n; i++) {
        struct panel p = panels[i];
        if (strcmp(p.name, output->name)) { free(p.pixels); continue; }
        struct overlay *o = calloc(1, sizeof(*o));
        if (!o) { free(p.pixels); continue; }
        active++;
        o->panel = p;
        o->out = out;
        pending = out;
        // Sway normally positions outputs after its first commit. Its generated
        // layout puts the bottom panel immediately to the right of the top.
        if (p.bottom && n == 2) {
            struct panel top = panels[0];
            wlr_scene_output_set_position(out, top.rot % 180 ? top.h : top.w, 0);
        }
        o->start = now_us();
        long long epoch;
        FILE *f = fopen("/run/eternalos/epoch", "r");
        o->epoch = f && fscanf(f, "%lld", &epoch) == 1 ? epoch : o->start;
        if (f) fclose(f);
        int w = p.rot % 180 ? p.h : p.w, h = p.rot % 180 ? p.w : p.h;
        o->tree = wlr_scene_tree_create(&scene->tree);
        o->bg = wlr_scene_rect_create(o->tree, w, h, (float[]){0, 0, 0, 1});
        o->patch = wlr_scene_buffer_create(o->tree, NULL);
        wlr_scene_node_set_position(&o->patch->node, (w - p.width) / 2, (h - p.height) / 2);
        o->destroy.notify = output_gone;
        wl_signal_add(&out->events.destroy, &o->destroy);
        o->timer = wl_event_loop_add_timer(output->event_loop, update, o);
        update(o);
    }
    return out;
}

// Cage enables its single output before its first frame callback. Without
// a buffer in that commit wlroots allocates a blank one. Render the same
// scene into that first modeset, as sway already does in its backend commit.
bool wlr_output_commit_state(struct wlr_output *output, const struct wlr_output_state *state) {
    static typeof(wlr_output_commit_state) *commit;
    if (!commit) commit = dlsym(RTLD_NEXT, "wlr_output_commit_state");
    if (pending && pending->output == output && (state->committed & WLR_OUTPUT_STATE_ENABLED)
            && state->enabled && !(state->committed & WLR_OUTPUT_STATE_BUFFER)) {
        struct wlr_scene_output *out = pending;
        pending = NULL;
        struct wlr_output_state first;
        wlr_output_state_init(&first);
        bool ok = wlr_output_state_copy(&first, state) &&
            wlr_scene_output_build_state(out, &first, NULL) && commit(output, &first);
        wlr_output_state_finish(&first);
        if (ok) return true;
    }
    return commit(output, state);
}

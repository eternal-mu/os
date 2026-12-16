/* ds-os settings app (3DS). A native homebrew title: reads and writes the ds-os system settings through eos:sb.
 * This file is the only 3DS-specific UI. What the pages contain, their ranges and how a value is changed lives in
 * ../../shared (generated from sysbridge/schema.py). The look is a deliberately plain placeholder until the approved
 * mockup is applied. */
#include <3ds.h>
#include <citro2d.h>
#include <stdio.h>
#include <string.h>

#include "model.h"
#include "transport_eternalos.h"

#define TOP_W 400
#define BOT_W 320
#define SCR_H 240
#define ROW_H 28
#define ROW_Y0 34

enum { C_BG = 0xFFF2F2F2, C_BAR = 0xFF404040, C_TEXT = 0xFF202020, C_DIM = 0xFF707070, C_SEL = 0xFFE8C080, C_ROW = 0xFFFFFFFF, C_ERR = 0xFF2020C0 };

static C2D_TextBuf g_buf;
static sb_model g_model;
static int g_page = -1;   /* -1 = page list */
static int g_sel;
static int g_nrows_total;

static void text(const char *s, float x, float y, u32 color, float scale, float wrap)
{
    C2D_Text t;
    C2D_TextParse(&t, g_buf, s);
    C2D_TextOptimize(&t);
    if (wrap > 0) C2D_DrawText(&t, C2D_WithColor | C2D_WordWrap, x, y, 0.5f, scale, scale, color, wrap);
    else C2D_DrawText(&t, C2D_WithColor, x, y, 0.5f, scale, scale, color);
}

static void rect(float x, float y, float w, float h, u32 c) { C2D_DrawRectSolid(x, y, 0.4f, w, h, c); }

/* ---- sb_ui: text entry and confirmation ---- */
static int ui_prompt(void *ui, const char *label, int secret, char *out, size_t cap)
{
    SwkbdState kb;
    (void)ui;
    swkbdInit(&kb, SWKBD_TYPE_NORMAL, 2, (int)cap - 1);
    swkbdSetHintText(&kb, label);
    if (secret) swkbdSetPasswordMode(&kb, SWKBD_PASSWORD_HIDE_DELAY);
    swkbdSetButton(&kb, SWKBD_BUTTON_LEFT, "Cancel", false);
    swkbdSetButton(&kb, SWKBD_BUTTON_RIGHT, "OK", true);
    if (swkbdInputText(&kb, out, cap) != SWKBD_BUTTON_RIGHT) { out[0] = 0; return 0; }
    return out[0] != 0;
}

static C3D_RenderTarget *g_top, *g_bot;

static int ui_confirm(void *ui, const char *message)
{
    (void)ui;
    while (aptMainLoop()) {
        u32 kd;
        touchPosition tp;
        hidScanInput();
        kd = hidKeysDown();
        if (kd & KEY_A) return 1;
        if (kd & KEY_B) return 0;
        if (kd & KEY_TOUCH) { hidTouchRead(&tp); return tp.py < 120 ? 0 : tp.px < 160; }
        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        C2D_TextBufClear(g_buf);
        C2D_TargetClear(g_top, C_BG);
        C2D_TargetClear(g_bot, C_BG);
        C2D_SceneBegin(g_top);
        text(message, 20, 100, C_TEXT, 0.6f, TOP_W - 40);
        C2D_SceneBegin(g_bot);
        rect(10, 130, 140, 60, C_SEL);
        rect(170, 130, 140, 60, C_ROW);
        text("Yes (A)", 50, 150, C_TEXT, 0.6f, 0);
        text("No (B)", 215, 150, C_TEXT, 0.6f, 0);
        C3D_FrameEnd(0);
    }
    return 0;
}

/* ---- drawing ---- */
static void draw_top(void)
{
    char line[128];
    rect(0, 0, TOP_W, 26, C_BAR);
    text("ds-os Settings", 8, 4, 0xFFFFFFFF, 0.6f, 0);
    if (g_page < 0) {
        snprintf(line, sizeof line, "Device: %s", g_model.device[0] ? g_model.device : "unknown");
        text(line, 8, 40, C_TEXT, 0.5f, 0);
        text("Up/Down + A, or tap a page.  START: back to HOME", 8, 60, C_DIM, 0.45f, TOP_W - 16);
    } else {
        text(sb_pages[g_page].title, 8, 34, C_TEXT, 0.6f, 0);
        if (sbm_detail(&g_model)[0]) text(sbm_detail(&g_model), 8, 62, C_TEXT, 0.42f, TOP_W - 16);
    }
    if (sbm_status(&g_model)[0]) text(sbm_status(&g_model), 8, SCR_H - 24, strncmp(sbm_status(&g_model), "Error", 5) == 0 || strncmp(sbm_status(&g_model), "Cannot", 6) == 0 ? C_ERR : C_DIM, 0.45f, TOP_W - 16);
}

static void draw_bottom(void)
{
    int i, n = g_page < 0 ? sb_npages : sb_pages[g_page].nrows;
    g_nrows_total = n;
    for (i = 0; i < n; i++) {
        float y = ROW_Y0 + i * ROW_H;
        const char *label, *value = "";
        rect(4, y, BOT_W - 8, ROW_H - 2, i == g_sel ? C_SEL : C_ROW);
        if (g_page < 0) label = sb_pages[i].title;
        else { label = sb_pages[g_page].rows[i].label; value = sbm_row_value(&g_model, i); }
        text(label, 10, y + 5, C_TEXT, 0.5f, 0);
        if (value[0]) text(value, 190, y + 5, C_DIM, 0.5f, 0);
    }
    rect(0, 0, BOT_W, 26, C_BAR);
    text(g_page < 0 ? "Pages" : "< Back (B)", 8, 4, 0xFFFFFFFF, 0.55f, 0);
}

static void open_page(int p)
{
    g_page = p;
    g_sel = 0;
    if (p >= 0) sbm_open_page(&g_model, p);
    else g_model.status[0] = g_model.detail[0] = 0;
}

static void activate(int i)
{
    if (g_page < 0) open_page(i);
    else sbm_activate(&g_model, i);
}

/* Scripted run for tests: `sdmc:/eternalos-selftest` holds one sysbridge request per line; replies go to `sdmc:/eternalos-selftest.out`. */
static int selftest(void)
{
    FILE *in = fopen("sdmc:/eternalos-selftest", "r"), *out;
    char line[512], reply[SB_REPLY_MAX];
    sb_transport tr = eternalos_transport();
    if (!in) return 0;
    out = fopen("sdmc:/eternalos-selftest.out", "w");
    while (out && fgets(line, sizeof line, in)) {
        size_t n = strlen(line);
        while (n && (line[n - 1] == '\n' || line[n - 1] == '\r')) line[--n] = 0;
        if (!n) continue;
        if (tr.roundtrip(tr.ctx, line, n, reply, sizeof reply) != 0) fprintf(out, "TRANSPORT_FAIL\n");
        else fprintf(out, "%s\n", reply);
    }
    if (out) fclose(out);
    fclose(in);
    remove("sdmc:/eternalos-selftest");
    return 1;
}

int main(void)
{
    sb_ui ui = { ui_prompt, ui_confirm, NULL };
    int open_rc;

    gfxInitDefault();
    C3D_Init(C3D_DEFAULT_CMDBUF_SIZE);
    C2D_Init(C2D_DEFAULT_MAX_OBJECTS);
    C2D_Prepare();
    g_top = C2D_CreateScreenTarget(GFX_TOP, GFX_LEFT);
    g_bot = C2D_CreateScreenTarget(GFX_BOTTOM, GFX_LEFT);
    g_buf = C2D_TextBufNew(8192);
    romfsInit();
    open_rc = eternalos_transport_open();
    if (open_rc == 0 && selftest()) goto done;
    sbm_init(&g_model, eternalos_transport(), ui);
    if (open_rc != 0) snprintf(g_model.status, sizeof g_model.status, "Error: eos:sb unavailable (%08X)", (unsigned)open_rc);
    else sbm_connect(&g_model);

    while (aptMainLoop()) {
        u32 kd;
        touchPosition tp;
        hidScanInput();
        kd = hidKeysDown();
        if (kd & KEY_START) break;
        if (kd & KEY_DOWN) g_sel = g_nrows_total ? (g_sel + 1) % g_nrows_total : 0;
        if (kd & KEY_UP) g_sel = g_nrows_total ? (g_sel + g_nrows_total - 1) % g_nrows_total : 0;
        if (kd & KEY_A) activate(g_sel);
        if (g_page >= 0 && (kd & KEY_LEFT)) sbm_adjust(&g_model, g_sel, -1);
        if (g_page >= 0 && (kd & KEY_RIGHT)) sbm_adjust(&g_model, g_sel, 1);
        if ((kd & KEY_B) && g_page >= 0) open_page(-1);
        if (kd & KEY_TOUCH) {
            hidTouchRead(&tp);
            if (tp.py < 26) { if (g_page >= 0) open_page(-1); }
            else {
                int i = (tp.py - ROW_Y0) / ROW_H;
                if (tp.py >= ROW_Y0 && i >= 0 && i < g_nrows_total) { g_sel = i; activate(i); }
            }
        }
        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        C2D_TextBufClear(g_buf);
        C2D_TargetClear(g_top, C_BG);
        C2D_TargetClear(g_bot, C_BG);
        C2D_SceneBegin(g_top);
        draw_top();
        C2D_SceneBegin(g_bot);
        draw_bottom();
        C3D_FrameEnd(0);
    }
done:
    eternalos_transport_close();
    C2D_TextBufDelete(g_buf);
    C2D_Fini();
    C3D_Fini();
    gfxExit();
    return 0;
}

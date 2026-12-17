/* Native 3DS platform adapters for the two-screen settings applet. */
#include <time.h>
#include <stdlib.h>
#include "applet.h"
#include <3ds.h>
#include <citro2d.h>
#include <stdio.h>
#include <string.h>

#include "model.h"
#include "transport_eternalos.h"


static Applet app;
static C3D_RenderTarget *screens[2];
static C2D_Image image;
void audio_start(void);
void audio_play(Cue);
void audio_end(void);

void begin_screen(int bottom, uint32_t bg)
{
    C2D_TargetClear(screens[bottom],bg);
    C2D_SceneBegin(screens[bottom]);
}

void blit(Sprite s, Box b, uint32_t color)
{
    Tex3DS_SubTexture sub = {
        .width=s.w, .height=s.h,
        .left=s.x/1024.f, .right=(s.x+s.w)/1024.f,
        .top=1-s.y/512.f, .bottom=1-(s.y+s.h)/512.f
    };
    C2D_Image region = { image.tex, &sub };
    C2D_ImageTint tint;
    /* The atlas masks are white, so tint by multiplying. The solid tint (texenv interpolate) draws untinted white on stock Azahar's
     * Vulkan renderer on the RG DS; multiply works there and on the VM. */
    C2D_SetTintMode(color ? C2D_TintMult : C2D_TintSolid);
    C2D_PlainImageTint(&tint,color,1.f);
    C2D_DrawImageAt(region,b.x,b.y,.5f,color?&tint:NULL,(float)b.w/s.w,(float)b.h/s.h);
}

void overflow(const char *label) { (void)label; }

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


extern const unsigned char atlas[], atlas_end[];

int main(void)
{
    gfxInitDefault();
    C3D_Init(C3D_DEFAULT_CMDBUF_SIZE);
    C2D_Init(2048);
    C2D_Prepare();
    screens[0] = C2D_CreateScreenTarget(GFX_TOP,GFX_LEFT);
    screens[1] = C2D_CreateScreenTarget(GFX_BOTTOM,GFX_LEFT);
    C2D_SpriteSheet sheet = C2D_SpriteSheetLoadFromMem(atlas,atlas_end-atlas);
    if (!sheet) goto done;
    image = C2D_SpriteSheetGetImage(sheet,0);
    audio_start();
    ptmuInit();
    acInit();
    /* last, after every other service is open: the eos:sb open may never return (see transport_eternalos.c) */
    app_connecting(&app,audio_play);
    eternalos_transport_start();
    u64 began=osGetTime();
    int selftested=0;
    char clock[40]="";
    u8 battery=0;
    u32 wifi=0;
    time_t last=0;
    while (aptMainLoop() && !app.quit) {
        hidScanInput();
        u32 kd = hidKeysDown();
        touchPosition tp={0};
        if (kd & KEY_START) { audio_play(BACK); break; }
        if (app.offline==APP_CONNECTING) {
            int state=eternalos_transport_state();
            if (state==1 && !selftested) {
                selftested=1;
                if (selftest()) break;
            }
            app_poll_service(&app,state,(unsigned)(osGetTime()-began),eternalos_transport(),(sb_ui){ui_prompt,NULL,NULL});
        }
        if (kd & KEY_TOUCH) hidTouchRead(&tp);
        const u32 keys[] = {KEY_UP,KEY_DOWN,KEY_LEFT,KEY_RIGHT,KEY_A,KEY_B,KEY_TOUCH};
        for (int i=0; i<=TOUCH; i++) if (kd & keys[i]) {
            app_input(&app,i,tp.px,tp.py);
            break;
        }
        app_tick(&app,(unsigned)osGetTime());   /* the system theme may change under an open applet */
        time_t now=time(NULL);
        if (now!=last) {
            last=now;
            strftime(clock,sizeof clock,"%m/%d (%a)  %H:%M",localtime(&now));
            PTMU_GetBatteryLevel(&battery);
            ACU_GetWifiStatus(&wifi);
        }
        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        app_draw(&app,clock,battery,wifi?4:0);
        C3D_FrameEnd(0);
    }
    acExit();
    ptmuExit();
    audio_end();
done:
    eternalos_transport_close();
    if (sheet) C2D_SpriteSheetFree(sheet);
    C2D_Fini();
    C3D_Fini();
    gfxExit();
    return 0;
}

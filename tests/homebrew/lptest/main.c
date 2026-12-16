/* A tiny homebrew that keeps a title "running" for the local-play room proof (tests/azahar/headless-room.sh): fills the top screen blue for about
 * five minutes, then exits; Start leaves early. No assets, no Nintendo code; built from this file only (tests/homebrew/hbtest/build.sh OUT.3dsx tests/homebrew/lptest). */
#include <3ds.h>

int main(void)
{
    int frames;
    gfxInitDefault();
    gfxSetDoubleBuffering(GFX_TOP, false);
    for (frames = 0; aptMainLoop() && frames < 18000; frames++) {
        u16 w, h;
        u8 *fb = gfxGetFramebuffer(GFX_TOP, GFX_LEFT, &w, &h);
        u32 i, n = (u32)w * h;
        for (i = 0; i < n; i++) { fb[3 * i] = 0x00; fb[3 * i + 1] = 0x00; fb[3 * i + 2] = 0xFF; }
        hidScanInput();
        if (hidKeysDown() & KEY_START) break;
        gfxFlushBuffers();
        gfxSwapBuffers();
        gspWaitForVBlank();
    }
    gfxExit();
    return 0;
}

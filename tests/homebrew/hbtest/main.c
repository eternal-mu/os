/* A tiny homebrew for the Homebrew Launcher release check (tests/homebrew/verify-hbmenu.sh): fills the top screen magenta for about six seconds,
 * then exits. No assets, no Nintendo code; built from this file only (build.sh). Start leaves early. */
#include <3ds.h>

int main(void)
{
    int frames;
    gfxInitDefault();
    gfxSetDoubleBuffering(GFX_TOP, false);
    for (frames = 0; aptMainLoop() && frames < 480; frames++) {
        u16 w, h;
        u8 *fb = gfxGetFramebuffer(GFX_TOP, GFX_LEFT, &w, &h);
        u32 i, n = (u32)w * h;
        for (i = 0; i < n; i++) { fb[3 * i] = 0xFF; fb[3 * i + 1] = 0x00; fb[3 * i + 2] = 0xFF; }
        hidScanInput();
        if (hidKeysDown() & KEY_START) break;
        gfxFlushBuffers();
        gfxSwapBuffers();
        gspWaitForVBlank();
    }
    gfxExit();
    return 0;
}

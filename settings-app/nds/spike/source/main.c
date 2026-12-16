// EternalOS DSi menu spike: test pattern + the word "EternalOS" on both screens.
#include <nds.h>
#include <stdio.h>

static void pattern(u16 *fb) {
    for (int y = 0; y < 192; y++)
        for (int x = 0; x < 256; x++) {
            int bar = x / 32;
            u16 c = ((x ^ y) & 8) ? RGB15(31, 31, 31) : RGB15(2, 2, 2);
            if (y < 24 || y >= 168) c = RGB15((bar & 1) ? 31 : 0, (bar & 2) ? 31 : 0, (bar & 4) ? 31 : 0);
            fb[y * 256 + x] = c | BIT(15);
        }
}

int main(void) {
    videoSetMode(MODE_FB0);
    vramSetBankA(VRAM_A_LCD);
    pattern(VRAM_A);
    videoSetModeSub(MODE_0_2D);
    consoleDemoInit();
    printf("\n\n\n\n\n\n\n        EternalOS\n\n   DSi menu spike\n");
    // The top screen text: draw big blocky letters via the console is not possible in FB mode,
    // so the top pattern carries a banner row drawn below.
    for (int y = 80; y < 112; y++)
        for (int x = 64; x < 192; x++)
            VRAM_A[y * 256 + x] = RGB15(0, 0, 8) | BIT(15);
    while (1) swiWaitForVBlank();
}

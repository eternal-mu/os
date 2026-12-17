// EternalOS test title (own code, CC0): writes a save file under ms0:/PSP/SAVEDATA/EOSHB0001/ once, then animates the screen until closed.
// Build: tests/ppsspp/hb/build.sh (pspdev docker image). Not a game; used by the PSP home run 4 checks (docs/spikes/psp-home.md).
#include <pspkernel.h>
#include <pspdisplay.h>
#include <pspiofilemgr.h>
#include <string.h>
PSP_MODULE_INFO("EOSSAVEHB", 0, 1, 0);
PSP_MAIN_THREAD_ATTR(PSP_THREAD_ATTR_USER);
static int done(int a, int b, void *c) { sceKernelExitGame(); return 0; }
static int cbthread(SceSize s, void *p) { int id = sceKernelCreateCallback("exit", done, NULL); sceKernelRegisterExitCallback(id); sceKernelSleepThreadCB(); return 0; }
int main(void) {
	int t = sceKernelCreateThread("cb", cbthread, 0x11, 0xFA0, 0, NULL); if (t >= 0) sceKernelStartThread(t, 0, NULL);
	static const char dir[] = "ms0:/PSP/SAVEDATA/EOSHB0001";
	sceIoMkdir("ms0:/PSP/SAVEDATA", 0777); sceIoMkdir(dir, 0777);
	// a counter: each start adds one launch, so a later start proves the earlier save survived
	int n = 0; int fd = sceIoOpen("ms0:/PSP/SAVEDATA/EOSHB0001/DATA.BIN", PSP_O_RDONLY, 0);
	if (fd >= 0) { sceIoRead(fd, &n, sizeof n); sceIoClose(fd); }
	n++; fd = sceIoOpen("ms0:/PSP/SAVEDATA/EOSHB0001/DATA.BIN", PSP_O_WRONLY | PSP_O_CREAT | PSP_O_TRUNC, 0777);
	if (fd >= 0) { sceIoWrite(fd, &n, sizeof n); sceIoClose(fd); }
	static unsigned int fb[512 * 272] __attribute__((aligned(64)));
	for (unsigned f = 0;; f++) {
		for (int y = 0; y < 272; y++) for (int x = 0; x < 480; x++) fb[y * 512 + x] = 0xFF000000u | ((x + f * 3) & 255) | (((y + f) & 255) << 8) | ((n * 40 & 255) << 16);
		sceKernelDcacheWritebackAll();
		sceDisplaySetMode(0, 480, 272); sceDisplaySetFrameBuf(fb, 512, PSP_DISPLAY_PIXEL_FORMAT_8888, PSP_DISPLAY_SETBUF_NEXTFRAME);
		if (f % 60 == 0) {   // progress: the frame counter, so a run can tell a title that was brought back (counter continues) from one that started over (counter at 0)
			int pf = sceIoOpen("ms0:/PSP/SAVEDATA/EOSHB0001/FRAMES.BIN", PSP_O_WRONLY | PSP_O_CREAT | PSP_O_TRUNC, 0777);
			if (pf >= 0) { sceIoWrite(pf, &f, sizeof f); sceIoClose(pf); }
		}
		sceDisplayWaitVblankStart();
	}
	return 0;
}

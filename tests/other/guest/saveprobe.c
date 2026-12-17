// EternalOS test title for the Other home (tests/other/headless_launch_proof.py). Our own code, built with devkitPPC and wut (tests/other/guest/build.sh);
// no Nintendo code or assets. What it does: draws its launch count on both screens, bumps a counter kept in its own save (/vol/save/common/counter.txt), and
// leaves the process (exit, the guest's quit) when A is pressed, so a headless run can prove launch, save and quit-to-menu.
#include <coreinit/cache.h>
#include <coreinit/filesystem.h>
#include <coreinit/memdefaultheap.h>
#include <coreinit/screen.h>
#include <coreinit/time.h>
#include <nn/save.h>
#include <vpad/input.h>
#include <whb/proc.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static FSClient client;
static FSCmdBlock block;

static int bump_counter(void)
{
    int n = 0;
    FSFileHandle h;
    static char buf[64] __attribute__((aligned(64))); // the file system wants 64-byte aligned buffers
    memset(buf, 0, sizeof(buf));
    if (SAVEOpenFile(&client, &block, 255, "/counter.txt", "r", &h, FS_ERROR_FLAG_ALL) == FS_STATUS_OK) {
        FSReadFile(&client, &block, (uint8_t *)buf, 1, sizeof(buf) - 1, h, 0, FS_ERROR_FLAG_NONE);
        FSCloseFile(&client, &block, h, FS_ERROR_FLAG_NONE);
        n = atoi(buf);
    }
    n++;
    snprintf(buf, sizeof(buf), "%d\n", n);
    if (SAVEOpenFile(&client, &block, 255, "/counter.txt", "w", &h, FS_ERROR_FLAG_ALL) == FS_STATUS_OK) {
        FSWriteFile(&client, &block, (uint8_t *)buf, 1, strlen(buf), h, 0, FS_ERROR_FLAG_NONE);
        FSCloseFile(&client, &block, h, FS_ERROR_FLAG_NONE);
        SAVEFlushQuota(&client, &block, 255, FS_ERROR_FLAG_ALL);
    }
    return n;
}

int main(void)
{
    WHBProcInit();
    FSInit();
    FSAddClient(&client, 0);
    FSInitCmdBlock(&block);
    SAVEInit();
    SAVEInitSaveDir(255);
    const int count = bump_counter();

    OSScreenInit();
    const uint32_t tvSize = OSScreenGetBufferSizeEx(SCREEN_TV), drcSize = OSScreenGetBufferSizeEx(SCREEN_DRC);
    void *tv = MEMAllocFromDefaultHeapEx(tvSize, 0x100), *drc = MEMAllocFromDefaultHeapEx(drcSize, 0x100);
    OSScreenSetBufferEx(SCREEN_TV, tv);
    OSScreenSetBufferEx(SCREEN_DRC, drc);
    OSScreenEnableEx(SCREEN_TV, 1);
    OSScreenEnableEx(SCREEN_DRC, 1);

    char line[64];
    snprintf(line, sizeof(line), "SAVEPROBE LAUNCH %d", count);
    int quit = 0;
    while (!quit && WHBProcIsRunning()) {
        VPADStatus st;
        VPADReadError err;
        VPADRead(VPAD_CHAN_0, &st, 1, &err);
        if (err == VPAD_READ_SUCCESS && (st.hold & VPAD_BUTTON_A))
            quit = 1;
        for (int s = 0; s < 2; s++) {
            const OSScreenID id = s ? SCREEN_DRC : SCREEN_TV;
            OSScreenClearBufferEx(id, 0x002060FF);
            OSScreenPutFontEx(id, 0, 0, line);
            OSScreenPutFontEx(id, 0, 1, "PRESS A TO QUIT");
        }
        DCFlushRange(tv, tvSize);
        DCFlushRange(drc, drcSize);
        OSScreenFlipBuffersEx(SCREEN_TV);
        OSScreenFlipBuffersEx(SCREEN_DRC);
    }
    OSScreenShutdown();
    WHBProcShutdown();
    return 0;
}

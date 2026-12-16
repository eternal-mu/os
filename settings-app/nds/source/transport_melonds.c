#include "transport_melonds.h"

#include <nds.h>

#include "mailbox_guest.h"

#define TIMEOUT_FRAMES 3600 /* an update check can take a while; the emulator does not block on it */

static eternalos_mailbox mbx; /* aligned(16) in the type; main RAM, found by the emulator's scan for its magic */
static int frames_left;

static int wait_frame(void *ctx)
{
    (void)ctx;
    swiWaitForVBlank();
    DC_InvalidateRange(&mbx, sizeof mbx); /* a no-op in the emulator; correct on a real cache */
    return --frames_left > 0;
}

static int roundtrip(void *ctx, const char *req, size_t n, char *reply, size_t cap)
{
    int rc;
    (void)ctx;
    frames_left = TIMEOUT_FRAMES;
    rc = eternalos_mbx_roundtrip(&mbx, req, n, reply, cap, wait_frame, NULL);
    DC_InvalidateRange(&mbx, sizeof mbx);
    return rc;
}

sb_transport melonds_transport(void)
{
    sb_transport t;
    eternalos_mbx_init(&mbx);
    DC_FlushRange(&mbx, sizeof mbx);
    t.roundtrip = roundtrip, t.ctx = NULL;
    return t;
}

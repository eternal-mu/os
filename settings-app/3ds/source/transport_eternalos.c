/* ds-os settings app, 3DS transport: one sb_transport over the eos:sb service (azahar/overlay/.../eternalos_sb.cpp).
 * Everything above this file speaks sysbridge JSON lines; only this file knows they travel as IPC mapped buffers. */
#include <3ds.h>
#include <string.h>

#include "sbtransport.h"
#include "transport_eternalos.h"

static Handle g_h;
static int g_open;
/* mapped buffers want page alignment */
static char g_req[8192] __attribute__((aligned(0x1000)));
static char g_rep[SB_REPLY_MAX] __attribute__((aligned(0x1000)));

int eternalos_transport_open(void)
{
    /* Stock Azahar otherwise suspends this thread indefinitely for an absent service. */
    srvSetBlockingPolicy(true);
    Result rc = srvGetServiceHandle(&g_h, "eos:sb");
    srvSetBlockingPolicy(false);
    g_open = R_SUCCEEDED(rc);
    return g_open ? 0 : (int)rc;
}

void eternalos_transport_close(void)
{
    if (g_open) svcCloseHandle(g_h);
    g_open = 0;
}

static int roundtrip(void *ctx, const char *req, size_t req_len, char *reply, size_t cap)
{
    u32 *cb;
    Result rc;
    u32 n;
    (void)ctx;
    if (!g_open || req_len == 0 || req_len >= sizeof g_req || cap == 0) return 1;
    if (cap > sizeof g_rep) cap = sizeof g_rep;
    memcpy(g_req, req, req_len);
    cb = getThreadCommandBuffer();
    cb[0] = IPC_MakeHeader(0x0001, 2, 4);
    cb[1] = (u32)req_len;
    cb[2] = (u32)(cap - 1);
    cb[3] = IPC_Desc_Buffer(req_len, IPC_BUFFER_R);
    cb[4] = (u32)g_req;
    cb[5] = IPC_Desc_Buffer(cap - 1, IPC_BUFFER_W);
    cb[6] = (u32)g_rep;
    rc = svcSendSyncRequest(g_h);
    if (R_FAILED(rc)) return 2;
    rc = cb[1];
    n = cb[2];
    memset(g_req, 0, sizeof g_req); /* a request may carry a password */
    if (R_FAILED(rc) || n >= cap) return 3;
    memcpy(reply, g_rep, n);
    reply[n] = 0;
    return 0;
}

sb_transport eternalos_transport(void)
{
    sb_transport t;
    t.roundtrip = roundtrip;
    t.ctx = NULL;
    return t;
}

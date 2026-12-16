/* ds-os: the guest (ARM9) side of the melonDS mailbox, C99, no SDK. Used by settings-app/nds/source/transport_melonds.c.
 * Layout and handshake: mailbox.h (host side) and docs/melonds-patch.md. Put the block anywhere in main RAM, 16-byte aligned (a static
 * array in the applet is fine); the emulator finds it by its magic. */
#ifndef ETERNALOS_MAILBOX_GUEST_H
#define ETERNALOS_MAILBOX_GUEST_H
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define ETERNALOS_MBX_REQ_CAP 1024
#define ETERNALOS_MBX_REP_CAP 8192

typedef struct {
    char magic[8];
    volatile uint32_t version, req_cap, rep_cap, req_seq, req_len, rep_seq, rep_len, status, reserved[6];
    char req[ETERNALOS_MBX_REQ_CAP];
    char rep[ETERNALOS_MBX_REP_CAP];
} __attribute__((aligned(16))) eternalos_mailbox;

static inline void eternalos_mbx_init(eternalos_mailbox *m) {
    memset(m, 0, sizeof *m);
    m->version = 1;
    m->req_cap = ETERNALOS_MBX_REQ_CAP;
    m->rep_cap = ETERNALOS_MBX_REP_CAP;
    __sync_synchronize();
    memcpy(m->magic, "ETOSMBX1", 8); /* last: the emulator binds only to a finished header */
}

/* One request line -> one reply line. wait() is called while polling (e.g. swiWaitForVBlank) and returns 0 to give up (timeout).
 * Returns 0 and a NUL-terminated reply in `out`, or nonzero (too long, timed out, bad status, reply does not fit). */
static inline int eternalos_mbx_roundtrip(eternalos_mailbox *m, const char *req, size_t n, char *out, size_t cap, int (*wait)(void *), void *ctx) {
    if (n >= ETERNALOS_MBX_REQ_CAP) return 1;
    memcpy(m->req, req, n);
    m->req[n] = 0;
    m->req_len = (uint32_t)n;
    uint32_t seq = m->req_seq + 1;
    __sync_synchronize();
    m->req_seq = seq;
    while (m->rep_seq != seq)
        if (!wait(ctx)) return 2;
    if (m->status != 0 || m->rep_len >= cap) return 3;
    memcpy(out, m->rep, m->rep_len + 1);
    return 0;
}
#endif

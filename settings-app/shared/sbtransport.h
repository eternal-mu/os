/* ds-os settings app: the transport seam. The codec (sbproto) builds and reads lines; a transport moves one request line to the
 * daemon and brings one reply line back. On the 3DS that is the eos:sb service; a melonDS build would implement the same two
 * functions over its own mailbox. Nothing above this header knows which. */
#ifndef ETERNALOS_SBTRANSPORT_H
#define ETERNALOS_SBTRANSPORT_H

#include <stddef.h>

typedef struct sb_transport {
    /* Sends req (req_len bytes, no newline) and writes the reply line (NUL-terminated, no newline) into reply[cap].
     * Returns 0 on success, nonzero if the line could not be delivered or the reply did not fit. */
    int (*roundtrip)(void *ctx, const char *req, size_t req_len, char *reply, size_t cap);
    void *ctx;
} sb_transport;

#endif

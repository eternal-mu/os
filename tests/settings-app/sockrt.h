/* Host-test transport: one request line -> one reply line over the connected Unix socket `fd` (a real sysbridge, nds/fake_bridge.py). */
#ifndef ETERNALOS_SOCKRT_H
#define ETERNALOS_SOCKRT_H
#include <stddef.h>
#include <sys/types.h>
#include <unistd.h>

static int fd;

static int rt(void *ctx, const char *req, size_t n, char *reply, size_t cap)
{
    size_t got = 0;
    (void)ctx;
    if (write(fd, req, n) != (ssize_t)n || write(fd, "\n", 1) != 1) return 1;
    while (got + 1 < cap) {
        char c;
        if (read(fd, &c, 1) != 1) return 2;
        if (c == '\n') { reply[got] = 0; return 0; }
        reply[got++] = c;
    }
    return 3;
}
#endif

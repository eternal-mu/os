// ds-os: sysbridge transport (see sb_client.h).
#include "core/eternalos/sb_client.h"

#include <cstdio>
#include <cstdlib>
#ifdef __linux__
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>
#endif

namespace EternalOS {

static const char kUnavailable[] = "{\"v\":1,\"ok\":false,\"error\":\"unavailable\"}";
static constexpr size_t kMaxReply = 1 << 20;

std::string SbRoundTrip(const std::string& line, int timeout_ms) {
#ifdef __linux__
    const char* path = std::getenv("ETERNALOS_SYSBRIDGE");
    sockaddr_un addr{};
    addr.sun_family = AF_UNIX;
    std::snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", path ? path : "/run/sysbridge.sock");
    const int fd = ::socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return kUnavailable;
    timeval tv{timeout_ms / 1000, (timeout_ms % 1000) * 1000};
    ::setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    ::setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
    if (::connect(fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) != 0) {
        ::close(fd);
        return kUnavailable;
    }
    const std::string out = line + "\n";
    for (size_t sent = 0; sent < out.size();) {
        const ssize_t n = ::send(fd, out.data() + sent, out.size() - sent, MSG_NOSIGNAL);
        if (n <= 0) {
            ::close(fd);
            return kUnavailable;
        }
        sent += static_cast<size_t>(n);
    }
    std::string reply;
    char buf[2048];
    while (reply.size() < kMaxReply) {
        const ssize_t n = ::recv(fd, buf, sizeof(buf), 0);
        if (n <= 0)
            break;
        reply.append(buf, static_cast<size_t>(n));
        if (reply.find('\n') != std::string::npos)
            break;
    }
    ::close(fd);
    const size_t nl = reply.find('\n');
    if (nl == std::string::npos)
        return kUnavailable;
    reply.resize(nl);
    return reply;
#else
    (void)line;
    (void)timeout_ms;
    return kUnavailable;
#endif
}

} // namespace EternalOS

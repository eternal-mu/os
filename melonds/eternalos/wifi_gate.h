// ds-os: does the emulated access point answer? (docs/home-settings.md "Connection test", docs/ds-dsi-integration.md row 1)
// melonDS' built-in access point always lets scan, association and DHCP succeed, so the DS menu and DSi settings could never say "not connected"
// before the Internet stage. While the handheld's own link is down (sysbridge `wifi.status` linked=false, or Wi-Fi switched off) the patched core
// (melonds/patches/0008) lets the AP stay silent instead: no beacons, no scan result, no association, no traffic, so the guest's test fails at its
// first stage with the console's own message.
//
// Pure and host-tested (tests/melonds/wifi_gate_test.cpp): the link source and the clock are passed in. The sysbridge poll thread calls Poll() (one
// round trip per period at most); the emulation thread calls Linked() per packet, which only reads two atomics. Fail open: no sysbridge, an error
// reply, a reply without a linked flag, or a "down" nobody refreshed for `stale` seconds all mean "linked", so a working setup is never broken.
#pragma once
#include <atomic>
#include <chrono>
#include <functional>
#include <string>
#include "core/eternalos/overlay_json.h"

namespace EternalOS {

enum class Link { Unknown = -1, Down = 0, Up = 1 };

/// A `wifi.status` reply line -> Up/Down; Unknown for anything that is not an ok reply carrying a boolean `linked`.
inline Link ParseWifiLinked(const std::string& reply) {
    const auto doc = ParseJson(reply);
    if (!doc || !doc->Bool("ok")) return Link::Unknown;
    const JVal* res = doc->Get("result");
    if (!res) return Link::Unknown;
    const JVal* l = res->Get("linked");
    if (!l || l->t != JVal::T::Bool) return Link::Unknown;
    return l->b ? Link::Up : Link::Down;
}

class LinkGate {
public:
    /// `stale`: seconds after which an unrefreshed "down" no longer counts. `period`: minimum seconds between two source calls in Poll().
    explicit LinkGate(double stale = 10.0, double period = 2.0) : stale_(stale), period_(period) {}

    void Set(Link l, double now) {
        stamp_ = now;
        state_ = static_cast<int>(l);
    }
    /// False only while a fresh "down" stands. Reads atomics only: safe and cheap on the emulation thread, per packet.
    bool Linked(double now) const {
        return state_.load() != static_cast<int>(Link::Down) || now - stamp_.load() > stale_;
    }
    /// Poll thread: ask `status_reply` (the `wifi.status` line, "" when sysbridge is missing) unless one was asked less than `period` ago.
    void Poll(const std::function<std::string()>& status_reply, double now) {
        if (now < next_poll_) return;
        next_poll_ = now + period_;
        Set(ParseWifiLinked(status_reply()), now);
    }

private:
    const double stale_, period_;
    std::atomic<int> state_{static_cast<int>(Link::Unknown)};
    std::atomic<double> stamp_{0};
    std::atomic<double> next_poll_{0};
};

/// The one gate of the process: the poll thread feeds it, the patched core asks it (Platform::EternalOSWifiLinked, melonds/patches/0008).
inline LinkGate& WifiLinkGate() {
    static LinkGate g;
    return g;
}
inline double MonoSecs() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

} // namespace EternalOS

// ds-os: the polling schedule of NetBridge (core/hle/service/ac/ac_net.cpp), pure so it is host-tested (tests/azahar/net_poll_test.cpp).
// wifi.status every 3 s (the status bar needs no more); sysbridge's settings revision every 1 s (an in-memory read, no forks), and
// settings.all only when the revision moved, so volume / brightness following Linux stays within a second. docs/performance.md 5.2.
#pragma once
#include <cstdint>

namespace EternalOS {

constexpr int kStatusEveryMs = 3000;
constexpr int kRevEveryMs = 1000;
constexpr int64_t kNoRev = -1; ///< sysbridge too old to answer settings.rev

class NetPoll {
public:
    bool StatusDue(int64_t now_ms) const {
        return !status_seen || now_ms - last_status_ms >= kStatusEveryMs;
    }
    void StatusDone(int64_t now_ms) {
        status_seen = true;
        last_status_ms = now_ms;
    }
    /// Whether settings.all must be fetched. `rev` is what settings.rev said (kNoRev when it did not answer); without a revision the
    /// values are refetched on the status cadence only (`status_pass`), never every second.
    bool SettingsStale(int64_t rev, bool status_pass = true) const {
        if (!settings_seen)
            return true;
        if (rev == kNoRev)
            return status_pass;
        return rev != settings_rev; // != so a restarted sysbridge (counter back at its start) refetches too
    }
    void SettingsFetched(int64_t rev) {
        settings_seen = true;
        settings_rev = rev;
    }

private:
    bool status_seen = false, settings_seen = false;
    int64_t last_status_ms = 0, settings_rev = kNoRev;
};

} // namespace EternalOS

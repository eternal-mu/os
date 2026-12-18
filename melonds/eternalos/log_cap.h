// ds-os: cap on melonDS's Debug-level log lines (patch 0011, tests/melonds/log_cap_test.cpp).
// The emulated Wi-Fi chip prints "wifi: switching to channel %d" and "wifi: TRX power ON/OFF" at Debug level 40-50 times a second, and the frontend writes
// every Platform::Log line to melonds.log without a limit: the file grows by megabytes an hour on the handheld's card. A kind of message (one call site,
// keyed by its format string literal, so a changing channel number does not make every line a new kind) gets one line per 10 s window; the rest are counted
// and the next window's first line reports how many were dropped. Warnings and errors are never limited. A quiet kind is never cut.
#pragma once
#include <chrono>
#include <cstdint>
#include <mutex>

namespace EternalOS {

class LogCap {
public:
    explicit LogCap(unsigned perWindow = 1, unsigned windowMs = 10000) : per_(perWindow), win_(windowMs) {}

    /// May this line be printed? `noisy`: it is a Debug line (anything else always passes). `key`: its format string. `now`: a monotonic clock in ms.
    /// `dropped`: set to the number of lines of this kind that were cut since the last printed one (report it when non-zero).
    bool Allow(bool noisy, const void* key, uint64_t now, unsigned& dropped) {
        dropped = 0;
        if (!noisy) return true;
        std::lock_guard<std::mutex> lk(m_);
        Slot* s = nullptr;
        Slot* oldest = &slots_[0];
        for (Slot& c : slots_) {
            if (c.key == key) { s = &c; break; }
            if (c.start < oldest->start) oldest = &c;
        }
        if (!s) {                                    // an unseen kind: take the least recently started slot (the table stays bounded)
            s = oldest;
            *s = Slot{key, now, 0, 0};
        } else if (now < s->start || now - s->start >= win_) {      // next window (a clock that went backwards counts as one)
            dropped = s->dropped;
            s->start = now;
            s->count = 0;
            s->dropped = 0;
        }
        if (s->count < per_) { s->count++; return true; }
        s->dropped++;
        return false;
    }

private:
    struct Slot { const void* key = nullptr; uint64_t start = 0; unsigned count = 0; unsigned dropped = 0; };
    static constexpr int N = 16;
    Slot slots_[N];
    std::mutex m_;
    unsigned per_, win_;
};

inline LogCap& DebugLogCap() { static LogCap c; return c; }

inline uint64_t MonoMillis() {
    return (uint64_t)std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

}  // namespace EternalOS

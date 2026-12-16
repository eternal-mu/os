// ds-os quick overlay: the open/close trigger. Pure and portable (no Qt, no Azahar).
// The key itself is not ours: the system-key daemon (sysbridge/buttons.py, per-device devices/<id>/buttons.toml) turns the device's
// overlay key into sysbridge `overlay.toggle`, which bumps a counter that `overlay.state` returns. The frontend polls the counter and
// feeds it here; a rise means "toggle". Game buttons are never involved, so the overlay can never steal one.
#pragma once
#include <cstdint>

namespace EternalOS {

class ToggleWatcher {
public:
    /// overlay.enabled. While off, presses are swallowed (counted, not fired), so enabling later does not replay them.
    void SetEnabled(bool on) { enabled_ = on; }
    bool Enabled() const { return enabled_; }

    /// Feed every `overlay.state` reading. Returns the number of toggles to perform (normally 0 or 1; presses faster than the poll are
    /// collapsed to their parity, so an even number cancels out, as two quick presses would).
    int Feed(int64_t counter) {
        if (!seen_ || counter < last_) { // first reading, or sysbridge restarted: take it as the baseline, never replay old presses
            seen_ = true;
            last_ = counter;
            return 0;
        }
        const int64_t n = counter - last_;
        last_ = counter;
        return enabled_ ? static_cast<int>(n % 2) : 0;
    }

private:
    bool enabled_ = true, seen_ = false;
    int64_t last_ = 0;
};

} // namespace EternalOS

// The 3DS shell (lid) as the system software sees it, driven by sysbridge's lid report (power.status `lid`) and the overlay.lid.close setting.
// A real 3DS closing: PTM's GetShellState turns false and every applet gets the sleep notifications (SleepQuery, they answer with ReplySleepQuery, then
// SleepAccepted); opening gives SleepAwake, or SleepCancelledByOpen when it opens before the answer. Azahar answers ReplySleepQuery with a stub, so the
// patch (azahar/patches/0012-lid-shell.patch) calls Reply() from it. Pure and portable: the patch only carries out the actions.
#pragma once
#include <vector>

namespace EternalOS {

/// Same numbers as Service::APT::Notification (applet_manager.h); the patch static_asserts them.
enum class LidNote : unsigned { SleepQuery = 3, SleepCancelledByOpen = 4, SleepAccepted = 5, SleepAwake = 6 };

struct LidStep {
    enum class Type { ShellOpen, Notify } type;
    bool open = true;               ///< ShellOpen: the value GetShellState answers
    LidNote note = LidNote::SleepQuery; ///< Notify: sent to every registered applet
};

class LidShell {
public:
    enum class Phase { Awake, Asking, Asleep };
    /// `lid` = -1 unknown (sysbridge silent: nothing happens), 0 open, 1 closed; `follow` = the overlay.lid.close setting. Call on every poll; acts on changes only.
    std::vector<LidStep> Update(int lid, bool follow) {
        const bool want_closed = follow && lid == 1;
        std::vector<LidStep> out;
        if (lid < 0)
            return out; // sysbridge silent: keep what the game was last told
        if (want_closed && phase_ == Phase::Awake) {
            phase_ = Phase::Asking;
            out.push_back({LidStep::Type::ShellOpen, false});
            out.push_back({LidStep::Type::Notify, true, LidNote::SleepQuery});
        } else if (!want_closed && phase_ != Phase::Awake) {
            out.push_back({LidStep::Type::ShellOpen, true});
            out.push_back({LidStep::Type::Notify, true, phase_ == Phase::Asking ? LidNote::SleepCancelledByOpen : LidNote::SleepAwake});
            phase_ = Phase::Awake;
        }
        return out;
    }
    /// An applet answered SleepQuery (any answer: the first one ends the question). Sends SleepAccepted once.
    std::vector<LidStep> Reply() {
        std::vector<LidStep> out;
        if (phase_ == Phase::Asking) {
            phase_ = Phase::Asleep;
            out.push_back({LidStep::Type::Notify, true, LidNote::SleepAccepted});
        }
        return out;
    }
    Phase GetPhase() const { return phase_; }

private:
    Phase phase_ = Phase::Awake;
};

} // namespace EternalOS

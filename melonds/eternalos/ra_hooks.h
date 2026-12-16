// EternalOS RetroAchievements inside melonDS (docs/retroachievements.md). One per emulator instance, owned by EternalOS::Hooks.
// Emulation-thread entry points: Tick, Allow, OnReset, Mailbox. Everything else (network, toasts) lives on its own threads.
#pragma once
#include <memory>
#include <string>

#include "ra_rules.h"

class EmuInstance;
class EmuThread;
namespace melonDS { class NDS; }

namespace EternalOS {

class RaHooks {
public:
    RaHooks(EmuInstance* ei, EmuThread* et); ///< GUI thread
    ~RaHooks();

    /// Once per pass of the emulation loop (running or paused): deliver network answers, spot a new cart, run rcheevos once per emulated frame
    /// (once a second while paused), clear cheats while hardcore, hand toasts to the GUI.
    void Tick(melonDS::NDS* nds, bool running);
    /// A feature hardcore may forbid. False = refuse (a toast tells the player why).
    bool Allow(Ra::Feature f);
    bool Permits(Ra::Feature f) const; ///< Allow without the toast: may the player use `f` right now (false only while hardcore forbids it); any thread
    void OnReset(); ///< the console was reset (EmuInstance::reset)
    /// A load of a state the player did not ask for (the sleep keeper's resume): hardcore ends for this session.
    void ResumedFromState();
    /// `ra.*` requests from the guest (the settings applet). True = answered here, `reply` is the JSON line. The password never leaves this process.
    bool Mailbox(const std::string& req, std::string& reply);
    void SetHardcore(bool on); ///< control line `ra hardcore on|off`
    void TestUnlock();         ///< control line `ra fake` (ETERNALOS_TEST_HOOKS only): a toast without a server
    std::string Summary() const;    ///< the overlay's progress row ("" = none); any thread
    std::string StatusJson() const; ///< the `ra` object of the status file; any thread

private:
    struct Impl;
    std::unique_ptr<Impl> d;
};

} // namespace EternalOS

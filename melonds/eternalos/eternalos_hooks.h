// ds-os melonDS patch: everything the system needs from the emulator that cannot be done from outside (docs/melonds-patch.md).
// One object per emulator instance, created by EmuInstance on the GUI thread, ticked by EmuThread::run on the emulation thread.
#pragma once
#include <memory>

class EmuInstance;

namespace EternalOS {

class Hooks {
public:
    explicit Hooks(EmuInstance* ei); ///< GUI thread: starts the sysbridge, control and status threads and installs the overlay
    ~Hooks();
    /// Emulation thread, once per pass of the loop (running or paused): liveness beat, battery/lid/brightness/power button into the guest,
    /// the mailbox, queued actions. Cheap: no I/O (sockets live on the other threads).
    void Tick();

    /// Features RetroAchievements hardcore may forbid; the patched melonDS asks on the emulation thread before it acts (melonds/patches/0003).
    enum class Gate { StateLoad, UndoStateLoad, SlowMo, FrameStep, Cheats };
    bool Allow(Gate g);
    void OnReset(); ///< EmuInstance::reset ran

private:
    struct Impl;
    std::unique_ptr<Impl> d;
};

} // namespace EternalOS

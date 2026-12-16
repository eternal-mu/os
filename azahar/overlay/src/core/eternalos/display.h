// ds-os: live display settings from sysbridge (per-screen mode, screen swap, internal resolution incl. Auto).
#pragma once
#include <atomic>
#include "core/eternalos/layout_fit.h"

namespace Core {
class System;
}
namespace Layout {
struct FramebufferLayout;
}
namespace EternalOS {

struct DisplayState {
    std::atomic<bool> active{false}; ///< true once sysbridge has answered; until then Azahar's own layout is untouched
    std::atomic<int> top{0};         ///< ScreenMode of the 3DS top screen
    std::atomic<int> bottom{0};      ///< ScreenMode of the 3DS bottom screen
    std::atomic<bool> integer{false}; ///< Integer scale (screen.integer): one switch for both screens
};
DisplayState& Display();

/// Post-process a computed layout for the per-screen modes. Handles the stacked (Default) and SeparateWindows layouts;
/// anything else (and portrait/upright) is left as Azahar made it.
void AdjustLayout(Layout::FramebufferLayout& layout, bool is_secondary);

/// Starts the 500 ms sysbridge poll thread (once).
void StartPolling();

/// Emulation-thread tick (every 250 ms): applies the polled settings and runs the Auto resolution controller.
void Tick(Core::System& system);

} // namespace EternalOS

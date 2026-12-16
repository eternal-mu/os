// ds-os quick overlay, Qt frontend of Azahar: the hotkey, the pause, the two overlay windows and their drawing.
// The logic is the pure EternalOS::OverlayModel / ChordMatcher (core/eternalos/overlay_*.h); the look is EternalOS::Style3ds() (overlay_style.h).
// This file only connects them to Qt, sysbridge and the emulator (through OverlayHost, so GMainWindow stays the only code that
// touches Azahar internals).
#pragma once
#include <functional>
#include <vector>
#include "core/eternalos/overlay_model.h"

class QWidget;

namespace EternalOS {

struct OverlayHost {
    std::function<bool()> game_running;                 ///< a title is running (the overlay is for games, not for HOME alone)
    std::function<void(bool)> pause;                    ///< true = pause the core and mute; false = resume exactly where it paused
    std::function<std::vector<Slot>()> list_states;     ///< slots 1..OverlayModel::kSlots
    std::function<void(int)> save_state, load_state;    ///< slot 1-based
    std::function<void(bool)> fast_forward;
    std::function<void()> screenshot;
    std::function<void()> return_home;
    std::function<QWidget*()> top_window;               ///< the window that shows the top screen
    std::function<QWidget*()> bottom_window;            ///< the separate bottom-screen window when shown, else null
};

/// Starts the sysbridge watcher and arms the chord. Call once, after the main window exists.
void InstallQuickOverlay(OverlayHost host);

/// Offer a key event of the game windows to the overlay. True = it was a hotkey key (swallow it; nothing reaches the game).
bool QuickOverlayKey(int qt_key, bool pressed, bool auto_repeat);

} // namespace EternalOS

// ds-os quick overlay, Qt frontend of Azahar: the hotkey, the pause, the two overlay windows and their drawing.
// The logic is the pure EternalOS::OverlayModel / ToggleWatcher (core/eternalos/overlay_*.h); the look is EternalOS::Style3ds() (overlay_style.h).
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
    std::function<std::string()> states_dir;         ///< this game's state folder (states/<system>/<id>, core/eternalos/states_cheats.h); "" = none, list_states is used
    std::function<Naming()> naming;                  ///< slot file names inside it (default slotNN.state); Azahar keeps Core's <TID>.NN.cst
    std::function<void(int)> delete_state;           ///< user slot 1..kSlots; the implementation goes through EternalOS::DeleteSlot (fail-safe)
    std::function<void(int)> save_thumb;             ///< after a save: write the slot's thumbnail png (ThumbPath)
    std::function<std::string()> load_blocked;       ///< why loading a state is off (RetroAchievements hardcore); "" = allowed
    std::function<std::vector<CheatItem>()> list_cheats; ///< this game's cheats with their saved on/off; empty = none
    std::function<std::string()> cheats_blocked;     ///< why cheats are off (RetroAchievements on); "" = allowed
    std::function<void(int, bool)> set_cheat;        ///< cheat index 0-based: apply live and persist
    std::function<void(bool)> fast_forward;
    std::function<void()> screenshot;
    std::function<void()> return_home;
    std::function<bool()> menu_in_front;                ///< the home's own menu (not an app or game) is on screen; unset = the Homebrew Launcher check (hb:ldr)
    std::function<bool()> save_for_switch;              ///< save a state before a switch (a home that cannot tell menu from game); false = it failed, do not switch
    std::function<QWidget*()> top_window;               ///< the window that shows the top screen
    std::function<QWidget*()> bottom_window;            ///< the separate bottom-screen window when shown, else null
};

/// Starts the sysbridge watcher (the overlay key arrives as `overlay.toggle`). Call once, after the main window exists.
void InstallQuickOverlay(OverlayHost host);

} // namespace EternalOS

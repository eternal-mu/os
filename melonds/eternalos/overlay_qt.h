// ds-os quick overlay, melonDS Qt frontend: the same overlay as Azahar's (azahar/overlay/src/citra_qt/eternalos_overlay.cpp, which this file's
// .cpp was taken from), with the DS/DSi style and rows. Logic = core/eternalos/overlay_model.h (shared, pure); look = style_ds.h; this connects them
// to Qt, sysbridge and the emulator through OverlayHost, so only eternalos_hooks.cpp touches melonDS internals.
// Follow-up: the two copies should become one library under overlay/ once Azahar's patch can be touched (the diff is the host struct,
// the pad polling and the style); until then Azahar's files stay as they are.
#pragma once
#include <cstdint>
#include <functional>
#include <string>
#include <vector>
#include "core/eternalos/overlay_model.h"

class QWidget;

namespace EternalOS {

struct OverlayHost {
    static constexpr uint32_t kA = 1u << 0, kB = 1u << 1, kUp = 1u << 6, kDown = 1u << 7, kLeft = 1u << 5, kRight = 1u << 4; ///< melonDS key mask bits
    bool dsi = false;
    std::function<bool()> game_running;              ///< the emulator runs (a game or the firmware/DSi Menu: the overlay works in all of them)
    std::function<void(bool)> pause;                 ///< true = pause the core (audio muted by it); false = resume exactly there
    std::function<std::vector<Slot>()> list_states;  ///< slots 1..OverlayModel::kSlots
    std::function<void(int)> save_state, load_state; ///< slot 1-based
    std::function<std::string()> states_dir;         ///< this game's state folder (states/<system>/<id>, core/eternalos/states_cheats.h); "" = none, list_states is used
    std::function<Naming()> naming;                  ///< slot file names inside it (default slotNN.state); Azahar keeps Core's <TID>.NN.cst
    std::function<void(int)> delete_state;           ///< user slot 1..kSlots; the implementation goes through EternalOS::DeleteSlot (fail-safe)
    std::function<void(int)> save_thumb;             ///< after a save: write the slot's thumbnail png (ThumbPath)
    std::function<std::string()> load_blocked;       ///< why loading a state is off (RetroAchievements hardcore); "" = allowed
    std::function<std::vector<CheatItem>()> list_cheats; ///< this game's cheats with their saved on/off; empty = none
    std::function<std::string()> cheats_blocked;     ///< why cheats are off (RetroAchievements on); "" = allowed
    std::function<void(int, bool)> set_cheat;        ///< cheat index 0-based: apply live and persist
    std::function<void(bool)> fast_forward;
    std::function<std::string()> ra_summary;         ///< "Achievements 12/40 · Hardcore" for the progress row; "" = no row (RetroAchievements off or no game)
    std::function<void()> screenshot;
    std::function<bool()> has_lid;                   ///< this handheld has a lid switch: shows the "Lid closes the game's lid" row
    std::function<void()> restart_game;              ///< "Restart game to apply": reset the running game
    std::function<bool()> save_for_switch;           ///< save a state before a switch (TWiLight cannot tell menu from game); false = it failed, do not switch
    std::function<std::string()> return_plan;        ///< /run/eternalos/home.json text ("" = none): the origin home HOME returns to (ds_rows.h ReturnPlan)
    std::function<void()> return_home;               ///< DSi: power-button tap (the guest goes to the DSi Menu); DS: boot the firmware menu
    std::function<uint32_t()> pad_mask;              ///< DS key mask now (controller buttons; also the user's keys while the overlay is closed)
    std::function<uint32_t(int)> key_bit;            ///< a Qt key -> the mask bit the user mapped it to (0 = none)
    std::function<QWidget*()> top_window;            ///< the window that shows the top screen
    std::function<QWidget*()> bottom_window;         ///< the separate bottom-screen window when shown, else null
};

/// Starts the sysbridge watcher (the overlay key arrives as `overlay.toggle`). GUI thread, once, after the main window exists.
void InstallQuickOverlay(OverlayHost host);
/// 0 toggle, 1 open, -1 close. GUI thread (the control line and tests reach it through a queued call).
void OverlayToggle(int mode);
bool OverlayIsOpen();

} // namespace EternalOS

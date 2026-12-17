// ds-os melonDS patch: the overlay's DS and DSi pages. The rows come from sysbridge `overlay.rows` (the 3DS list); this keeps the ones that
// mean something in melonDS and renames the last one, so the schema stays the single source and a new quick key still appears by itself.
// Pure (needs only overlay_model.h), host-tested.
#pragma once
#include <algorithm>
#include <set>
#include <string>
#include "core/eternalos/overlay_model.h"
#include "core/eternalos/row_extras.h"

namespace EternalOS {

/// Rows kept, in sysbridge's order. Dropped: Screen mode and Internal resolution (Azahar's display service; melonDS sizes its own windows).
inline void AdaptRowsForDs(RowSet& rs, bool dsi) {
    static const std::set<std::string> keep = {"resume",     "state.save",   "state.load", "fast.forward", "screenshot", "display.brightness",
                                               "audio.volume", "screen.swap", "wifi.enable", "power.sleep", "home.return"};
    auto& r = rs.rows;
    r.erase(std::remove_if(r.begin(), r.end(), [&](const Row& x) { return !keep.count(x.id); }), r.end());
    // "Settings": direct-boots this system's settings applet (sysbridge applet.open; docs/ds-dsi-applets.md 1). It replaces the running game, so it asks.
    Row settings;
    settings.id = "settings.open", settings.kind = "action", settings.label = "Settings", settings.icon = "settings", settings.src = "cmd";
    settings.cmd = "applet.open", settings.help = "Open the Settings for this system.";
    settings.confirm = "Open Settings?\nThe game closes: save it first.";
    r.insert(std::find_if(r.begin(), r.end(), [](const Row& x) { return x.id == "home.return"; }), settings);
    for (auto& x : r)
        if (x.id == "home.return") {
            x.help = dsi ? "Close the game and return to the DSi Menu." : "Close the game and return to the DS menu.";
            x.label = dsi ? "Return to DSi Menu" : "Return to menu";
            x.confirm = std::string(dsi ? "Return to the DSi Menu?" : "Return to the DS menu?") + "\nUnsaved progress will be lost.";
        }
}

/// Where "Return to ..." goes (homes design D5): read from /run/eternalos/home.json, written by eternalos-mode from modes.json "origins".
/// label = the row's text ("" = keep the system's own); native = the emulator's own shortcut does it (DS firmware relaunch, DSi power button),
/// false = the origin is another home: the row asks sysbridge `mode.return` (eternalos-mode return, with the mode transition).
struct ReturnPlan {
    std::string label;
    bool native = true;
};

/// Junk, empty or missing JSON is "no origin": today's behaviour.
inline ReturnPlan ParseReturnPlan(const std::string& json) {
    ReturnPlan p;
    if (auto j = ParseJson(json)) {
        p.label = j->Str("label");
        p.native = j->Bool("native", true);
    }
    return p;
}

/// Idempotent: call it on a fresh copy of the adapted rows each time the overlay opens (the origin can change between sessions).
inline void ApplyReturnRow(RowSet& rs, const ReturnPlan& plan) {
    for (auto& x : rs.rows)
        if (x.id == "home.return") {
            if (!plan.label.empty()) {
                x.label = plan.label;
                x.confirm = plan.label + "?\nUnsaved progress will be lost.";
            }
            if (!plan.native) x.src = "cmd", x.cmd = "mode.return", x.arg.clear();
        }
}

/// The RetroAchievements progress row ("Achievements 12/40 · Hardcore"): there only while `summary` is not empty (signed in, a known game with
/// achievements). It shows state; pressing it does nothing. Idempotent: call it on a fresh copy of the adapted rows each time the overlay opens.
inline void ApplyRaRow(RowSet& rs, const std::string& summary) {
    auto& r = rs.rows;
    r.erase(std::remove_if(r.begin(), r.end(), [](const Row& x) { return x.id == "ra.progress"; }), r.end());
    if (summary.empty()) return;
    Row row;
    row.id = "ra.progress", row.kind = "action", row.label = summary, row.icon = "mark", row.src = "native";
    row.help = "Your RetroAchievements progress in this game. Sign in and set Hardcore in Settings.";
    r.insert(std::find_if(r.begin(), r.end(), [](const Row& x) { return x.id == "settings.open" || x.id == "home.return"; }), row);
}

} // namespace EternalOS

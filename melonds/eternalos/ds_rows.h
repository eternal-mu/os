// ds-os melonDS patch: the overlay's DS and DSi pages. The rows come from sysbridge `overlay.rows` (the 3DS list); this keeps the ones that
// mean something in melonDS and renames the last one, so the schema stays the single source and a new quick key still appears by itself.
// Pure (needs only overlay_model.h), host-tested.
#pragma once
#include <algorithm>
#include <set>
#include <string>
#include "core/eternalos/overlay_model.h"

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
            x.label = dsi ? "Return to DSi Menu" : "Return to menu";
            x.confirm = std::string(dsi ? "Return to the DSi Menu?" : "Return to the DS menu?") + "\nUnsaved progress will be lost.";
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

// Quick overlay rows that appear only when they apply, shared by the melonDS and Azahar overlays (pure, host-tested in tests/melonds/hooks_test.cpp).
//   "Restart game to apply": right under a setting that needs a restart, only while its value differs from the one the game started with.
//   "Close lid with the RG DS lid": the physical lid closes the DS/3DS lid in the game; on by default.
#pragma once
#include <algorithm>
#include <map>
#include <string>
#include "overlay_model.h"

namespace EternalOS {

/// Idempotent: call it on a fresh or already adapted row list each time the overlay opens and after a setting changes.
/// `start` = each setting's value when the game started (text of its JSON scalar, as OverlayModel::Value), `now` = the values right now.
inline void ApplyRestartRow(RowSet& rs, const std::map<std::string, std::string>& start, const std::map<std::string, std::string>& now) {
    auto& r = rs.rows;
    r.erase(std::remove_if(r.begin(), r.end(), [](const Row& x) { return x.id == "restart.game"; }), r.end());
    auto val = [](const std::map<std::string, std::string>& m, const std::string& k) {
        auto it = m.find(k);
        return it == m.end() ? std::string() : it->second;
    };
    for (size_t i = 0; i < r.size(); ++i) {
        if (!r[i].restart || r[i].key.empty() || val(start, r[i].key) == val(now, r[i].key))
            continue;
        Row row;
        row.id = "restart.game", row.kind = "action", row.label = "Restart game to apply", row.icon = "resume", row.src = "native";
        row.help = "Starts the game again so the change above takes effect.";
        row.confirm = "Restart the game?\nUnsaved progress will be lost.";
        r.insert(r.begin() + static_cast<std::ptrdiff_t>(i) + 1, std::move(row));
        ++i;
    }
}

/// The lid row, only where the device has a lid switch (`device_has_lid`). Idempotent.
inline void ApplyLidRow(RowSet& rs, bool device_has_lid) {
    auto& r = rs.rows;
    r.erase(std::remove_if(r.begin(), r.end(), [](const Row& x) { return x.id == "lid.close"; }), r.end());
    if (!device_has_lid)
        return;
    Row row;
    row.id = "lid.close", row.kind = "toggle", row.label = "Lid closes the game's lid", row.icon = "sleep", row.src = "setting", row.key = "overlay.lid.close";
    row.help = "Closing the handheld puts the game in sleep mode, as on the real lid.";
    r.insert(std::find_if(r.begin(), r.end(), [](const Row& x) { return x.id == "power.sleep" || x.id == "settings.open" || x.id == "home.return"; }), std::move(row));
}

enum class LidAction { None, GameLid, SystemSleep };

/// What the physical lid does. `setting` = overlay.lid.close (default on), `system_sleeps_on_lid` = the system already suspends on the lid
/// (logind's lid handling). On: the game's lid closes. Off: the system keeps whatever it did before this setting existed.
inline LidAction DecideLid(bool setting, bool system_sleeps_on_lid) {
    if (setting)
        return LidAction::GameLid;
    return system_sleeps_on_lid ? LidAction::SystemSleep : LidAction::None;
}

} // namespace EternalOS

// ds-os quick overlay: the "Switch system" entry. Pure and portable (no Qt, no Azahar, no melonDS); host-tested (tests/azahar, tests/melonds).
//
// Rule (docs/overlay.md): switching never happens over a running game, because the switch restarts the emulator and the game is lost.
//   hb (3DS apps, Azahar)  the Homebrew Launcher in front = AtMenu: offered. A chained app or game running = Hidden: "Return to ..." first.
//   twilight (melonDS)     TWiLight Menu++ starts games through nds-bootstrap inside the same emulator, so a menu cannot be told from a game:
//                          always SaveFirst: offered behind "EternalOS saves your progress before switching", the frontend saves a state, then switches.
//   3ds, ds, dsi           Hidden: their Settings app has Switch System (docs/ds-dsi-applets.md).
// An entry needs the home list (homes.status): none known, or nothing enabled to go to, is no entry.
#pragma once
#include <algorithm>
#include <string>
#include <vector>
#include "core/eternalos/overlay_model.h"

namespace EternalOS {

struct Home {
    std::string id, label;
    bool enabled = true;
};
enum class SwitchRule { Hidden, AtMenu, SaveFirst };

/// homes.status reply (a whole line or its result object) -> the homes in the reply's order; empty for anything else.
inline std::vector<Home> ParseHomes(const std::string& reply) {
    std::vector<Home> out;
    auto doc = ParseJson(reply);
    if (!doc || doc->t != JVal::T::Obj || (doc->Get("ok") && !doc->Bool("ok")))
        return out;
    const JVal* res = doc->Get("result") ? doc->Get("result") : &*doc;
    const JVal* arr = res->Get("homes");
    if (arr && arr->t == JVal::T::Arr)
        for (const auto& h : arr->a)
            if (!h.Str("id").empty())
                out.push_back({h.Str("id"), h.Str("label").empty() ? h.Str("id") : h.Str("label"), h.Bool("enabled", true)});
    return out;
}

/// mode.current reply -> the running home's id ("" when unreadable).
inline std::string ParseCurrentMode(const std::string& reply) {
    auto doc = ParseJson(reply);
    if (!doc || doc->t != JVal::T::Obj || (doc->Get("ok") && !doc->Bool("ok")))
        return {};
    const JVal* res = doc->Get("result") ? doc->Get("result") : &*doc;
    return res->Str("mode");
}

/// `menu_in_front`: the home's own menu is what is on screen (Azahar: hb:ldr has not chained an app). Ignored by homes that cannot tell.
inline SwitchRule RuleFor(const std::string& mode, bool menu_in_front) {
    if (mode == "hb")
        return menu_in_front ? SwitchRule::AtMenu : SwitchRule::Hidden;
    if (mode == "twilight")
        return SwitchRule::SaveFirst;
    return SwitchRule::Hidden;
}

/// Adds (or removes) the "Switch system" row just before "Return": a list of every other home, a home without its files greyed.
/// Idempotent: call it on a fresh or already adapted row set each time the overlay opens or the home list arrives.
inline void ApplySwitchRow(RowSet& rs, const std::string& mode, bool menu_in_front, const std::vector<Home>& homes) {
    auto& r = rs.rows;
    r.erase(std::remove_if(r.begin(), r.end(), [](const Row& x) { return x.id == "switch.system"; }), r.end());
    const SwitchRule rule = RuleFor(mode, menu_in_front);
    if (rule == SwitchRule::Hidden)
        return;
    Row row;
    row.id = "switch.system", row.kind = "choice", row.label = "Switch system", row.icon = "swap", row.src = "switch";
    row.help = "Restart as another system. Your games and saves stay where they are.";
    row.arg = rule == SwitchRule::SaveFirst ? "save" : "";
    row.confirm = rule == SwitchRule::SaveFirst ? "EternalOS saves your progress before switching." : "Your games and saves stay where they are.";
    bool any = false;
    for (const auto& h : homes)
        if (h.id != mode) {
            row.choices.push_back({h.id, h.label, !h.enabled});
            any = any || h.enabled;
        }
    if (!any)
        return;
    r.insert(std::find_if(r.begin(), r.end(), [](const Row& x) { return x.id == "home.return"; }), row);
}

} // namespace EternalOS

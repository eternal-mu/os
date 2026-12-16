// ds-os RetroAchievements: the pure rules (no melonDS, no Qt, no rcheevos): which emulator features hardcore blocks, the client identity RA sees,
// and the redaction of secrets from anything that may be logged. Host-tested (tests/melonds/ra_test.cpp). Rule source: RA's "Hardcore Compliance
// Requirements" (docs.retroachievements.org/general/hardcore-compliance-requirements) and the rcheevos wiki's rc_client-integration page.
#pragma once
#include <string>
#include <vector>

namespace EternalOS::Ra {

/// What a player can ask the emulator for. melonDS has no rewind; it stays in the table so a future one cannot slip through.
enum class Feature { StateSave, StateLoad, UndoStateLoad, FastForward, SlowMo, FrameStep, Rewind, Cheats, Pause };

/// Hardcore rule table. Pause is allowed but throttled by rc_client_can_pause (follow-up: the overlay does not enforce the throttle yet).
inline bool AllowedInHardcore(Feature f) {
    switch (f) {
    case Feature::StateSave:     return true;  // saving is fine; the saved state cannot be loaded while hardcore is on
    case Feature::FastForward:   return true;  // "the only exception to altering speed is fast-forward, which is allowed" (RA FAQ)
    case Feature::Pause:         return true;
    case Feature::StateLoad:     return false;  // auto-fail criterion
    case Feature::UndoStateLoad: return false;  // it loads a state
    case Feature::SlowMo:        return false;  // auto-fail criterion
    case Feature::FrameStep:     return false;  // "slowdown and frame advance are disabled"
    case Feature::Rewind:        return false;  // auto-fail criterion
    case Feature::Cheats:        return false;  // auto-fail criterion (Action Replay codes)
    }
    return false;
}

inline const char* FeatureName(Feature f) {
    switch (f) {
    case Feature::StateSave: return "saving a state";
    case Feature::StateLoad: return "loading a state";
    case Feature::UndoStateLoad: return "undoing a state load";
    case Feature::FastForward: return "fast forward";
    case Feature::SlowMo: return "slow motion";
    case Feature::FrameStep: return "frame advance";
    case Feature::Rewind: return "rewind";
    case Feature::Cheats: return "cheats";
    case Feature::Pause: return "pausing";
    }
    return "this";
}

/// The line shown when hardcore refuses something.
inline std::string BlockedText(Feature f) { return std::string("Hardcore is on: ") + FeatureName(f) + " is off."; }

/// A DS-only game on a DSi console is not allowed in hardcore (rcheevos' own rule for melonDS, rc_libretro.c: melonds_console_mode=dsi on the DS
/// console id): the memory map and timing differ from the DS the achievements were made on. `game_console` is RA's id: 18 DS, 78 DSi.
inline bool HardcorePossible(int game_console, bool running_dsi) { return !(game_console == 18 && running_dsi); }

/// RA console id for a cart header's unit code (bit 1 set = DSi-enhanced or DSi-only; only DSi-only carts are RA's DSi console).
inline int ConsoleForUnitCode(unsigned unit_code) { return unit_code == 0x02 ? 78 : 18; }

/// `EternalOS-melonDS/<version> (Linux) rcheevos/<ver>` (RA wants a unique, stable name and a numeric, increasing version; no "/" inside the name).
inline std::string UserAgent(const std::string& version, const std::string& rc_clause) {
    return "EternalOS-melonDS/" + version + " (Linux)" + (rc_clause.empty() ? "" : " " + rc_clause);
}

/// Replace every secret in `line` with "***". Secrets shorter than 4 characters are ignored (they would match everywhere).
inline std::string Redact(std::string line, const std::vector<std::string>& secrets) {
    for (const auto& s : secrets) {
        if (s.size() < 4) continue;
        for (size_t at = line.find(s); at != std::string::npos; at = line.find(s, at + 3)) line.replace(at, s.size(), "***");
    }
    return line;
}

} // namespace EternalOS::Ra

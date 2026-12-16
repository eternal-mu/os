// ds-os quick overlay: save-state slots per game, safe slot delete, cheat files (Gateway for Azahar, Action Replay for melonDS), toggle
// persistence and the RetroAchievements gate. Pure and portable (no Qt, no emulator): the filesystem comes in as FsOps so tests use a fake
// card. Shared by both overlays (melonDS includes it through the same core/eternalos/ path as overlay_model.h). Docs: docs/overlay.md "States and cheats".
//
// Layout on the card (root = /storage/eternalos):
//   states/<system>/<game-id>/slot01.state .. slot04.state (+ slotNN.png thumbnail), slot99.state = the sleep keeper's, never listed or deleted
//   cheats/<system>/<title-id or game code>.txt             user file, the emulator's own text format, read only for us
//   cheats/<system>/.state/<same id>.on                     which cheats are on (one name per line); absent = the file's own flags
#pragma once
#include <algorithm>
#include <cctype>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <functional>
#include <set>
#include <sstream>
#include <string>
#include <system_error>
#include <utility>
#include <vector>

namespace EternalOS {

inline constexpr int kUserSlots = 4;  ///< slots the user sees (must equal OverlayModel::kSlots, checked in a test)
inline constexpr int kSleepSlot = 99; ///< the sleep keeper's slot (docs/sleep.md): hidden, never deleted from here

struct FsOps {
    std::function<bool(const std::string&)> exists;
    std::function<bool(const std::string&)> is_regular; ///< a regular file, not a symlink or directory
    std::function<bool(const std::string&)> remove;
    std::function<long long(const std::string&)> mtime; ///< seconds since the epoch (0 = unknown)
    bool Usable() const { return exists && is_regular && remove && mtime; }
};

struct StateSlot {
    bool used = false;
    std::string when, thumb; ///< `when` is formatted by the frontend; `thumb` is the png path, empty when there is none
    long long mtime = 0;
    StateSlot() = default;
    StateSlot(bool u, std::string w, std::string t = {}, long long m = 0) : used(u), when(std::move(w)), thumb(std::move(t)), mtime(m) {}
};

struct CheatItem {
    std::string name;
    bool on = false;
};

enum class DeleteResult { Deleted, Missing, Refused };

inline bool ValidSystem(const std::string& s) { return s == "3ds" || s == "ds" || s == "dsi"; }

/// A games-index id, a 3DS title id or a DS game code: short, no separators, no dots at the start or doubled, no control bytes.
inline bool ValidGameId(const std::string& id) {
    if (id.empty() || id.size() > 64 || id.front() == '.' || id.find("..") != std::string::npos)
        return false;
    return std::all_of(id.begin(), id.end(), [](unsigned char c) { return std::isalnum(c) || c == '-' || c == '_' || c == '.'; });
}

inline std::string StatesDir(const std::string& root, const std::string& system, const std::string& id) {
    if (root.empty() || !ValidSystem(system) || !ValidGameId(id))
        return {};
    return root + "/states/" + system + "/" + id;
}

/// File names inside a game dir: `<prefix><slot:02>.<ext>`. Default slot01.state (melonDS); Azahar keeps Core's own name (<TID>.01.cst) and
/// only has its StatesDir pointed at the game dir, so the sleep keeper and Core need no other change.
struct Naming {
    std::string prefix = "slot", ext = "state", thumb_ext = "png";
};
inline Naming AzaharNaming(const std::string& tid16) { return {tid16 + ".", "cst", "png"}; }

inline std::string SlotName(int slot, const Naming& n, bool thumb) {
    char b[16];
    std::snprintf(b, sizeof b, "%02d.", slot);
    return n.prefix + b + (thumb ? n.thumb_ext : n.ext);
}
inline bool SlotOk(int slot) { return slot >= 1 && slot <= kUserSlots; }
inline std::string SlotPath(const std::string& dir, int slot, const Naming& n = {}) {
    return dir.empty() || !(SlotOk(slot) || slot == kSleepSlot) ? std::string() : dir + "/" + SlotName(slot, n, false);
}
inline std::string ThumbPath(const std::string& dir, int slot, const Naming& n = {}) {
    return dir.empty() || !SlotOk(slot) ? std::string() : dir + "/" + SlotName(slot, n, true);
}

/// The user slots 1..kUserSlots of a game dir (always kUserSlots entries; an unusable fs or dir gives all-empty).
inline std::vector<StateSlot> ListSlots(const FsOps& fs, const std::string& dir, const std::function<std::string(long long)>& fmt, const Naming& nm = {}) {
    std::vector<StateSlot> out(kUserSlots);
    if (dir.empty() || !fs.Usable())
        return out;
    for (int i = 1; i <= kUserSlots; ++i) {
        const std::string p = SlotPath(dir, i, nm);
        if (!fs.exists(p) || !fs.is_regular(p))
            continue;
        StateSlot& s = out[i - 1];
        s.used = true;
        s.mtime = fs.mtime(p);
        s.when = fmt ? fmt(s.mtime) : std::string();
        const std::string t = ThumbPath(dir, i, nm);
        if (fs.exists(t) && fs.is_regular(t))
            s.thumb = t;
    }
    return out;
}

/// Deletes one user slot (its state and thumbnail). Fail-safe: only a path built here from a valid system, id and user slot is ever touched,
/// the sleep slot and anything out of range is Refused, a symlink or directory in the slot position is not followed or removed.
inline DeleteResult DeleteSlot(const FsOps& fs, const std::string& root, const std::string& system, const std::string& id, int slot,
                              const Naming& nm = {}) {
    const std::string dir = StatesDir(root, system, id);
    if (dir.empty() || !SlotOk(slot) || !fs.Usable())
        return DeleteResult::Refused;
    const std::string p = SlotPath(dir, slot, nm);
    if (!fs.exists(p))
        return DeleteResult::Missing;
    if (!fs.is_regular(p))
        return DeleteResult::Refused;
    if (!fs.remove(p))
        return DeleteResult::Refused;
    const std::string t = ThumbPath(dir, slot, nm);
    if (fs.exists(t) && fs.is_regular(t))
        fs.remove(t);
    return DeleteResult::Deleted;
}

/// melonDS numbers the sleep keeper's slot with ETERNALOS_STATE_SLOT (default 8); in a game folder that slot is the hidden slot 99.
/// A configured slot inside the user's 1..4 stays a user slot (the keeper then shares it, as it always did).
inline int FolderSlot(int slot, int sleep_cfg) { return slot == sleep_cfg && sleep_cfg > kUserSlots ? kSleepSlot : slot; }

/// The 4-character game code of a DS/DSi ROM header (offset 0x0C), or "" when it is not a safe file name (the cheat file's name).
inline std::string GameCodeFromHeader(const std::string& header) {
    if (header.size() < 0x10)
        return {};
    const std::string c = header.substr(0x0C, 4);
    return std::all_of(c.begin(), c.end(), [](unsigned char ch) { return std::isalnum(ch); }) ? c : std::string();
}

/// The real card. is_regular is false for a symlink, so a link planted in a slot position is never followed.
inline FsOps RealFs() {
    namespace fs = std::filesystem;
    return {[](const std::string& p) { std::error_code e; return fs::symlink_status(p, e).type() != fs::file_type::not_found && !e; },
            [](const std::string& p) { std::error_code e; return fs::symlink_status(p, e).type() == fs::file_type::regular && !e; },
            [](const std::string& p) { std::error_code e; return fs::remove(p, e) && !e; },
            [](const std::string& p) {
                std::error_code e;
                const auto t = fs::last_write_time(p, e);
                if (e)
                    return 0LL;
                return static_cast<long long>(std::chrono::duration_cast<std::chrono::seconds>(
                                                  (t - fs::file_time_type::clock::now()) + std::chrono::system_clock::now().time_since_epoch())
                                                  .count());
            }};
}

// ---- cheats

inline std::string Trim(std::string s) {
    s.erase(std::remove(s.begin(), s.end(), '\0'), s.end());
    const char* ws = " \t\r\n";
    const auto b = s.find_first_not_of(ws);
    if (b == std::string::npos)
        return {};
    return s.substr(b, s.find_last_not_of(ws) - b + 1);
}

template <class F> inline void EachLine(const std::string& text, F f) {
    std::istringstream in(text);
    std::string line;
    while (std::getline(in, line))
        f(Trim(line));
}

/// Azahar's Gateway file: `[name]`, `*citra_enabled` (on), `*comment`, then code lines. A cheat needs at least one code line.
inline std::vector<CheatItem> ParseGateway(const std::string& text) {
    std::vector<CheatItem> out;
    std::string name;
    bool on = false, has_code = false;
    auto flush = [&] {
        if (has_code)
            out.push_back({name, on});
        on = has_code = false;
    };
    EachLine(text, [&](const std::string& l) {
        if (l.size() >= 2 && l.front() == '[') {
            flush();
            name = Trim(l.substr(1, l.size() - 2));
        } else if (!l.empty() && l.front() == '*') {
            if (l == "*citra_enabled")
                on = true;
        } else if (!l.empty()) {
            has_code = true;
        }
    });
    flush();
    return out;
}

/// One `XXXXXXXX XXXXXXXX` line of an Action Replay code: two hex words, nothing else.
inline bool ParseArLine(const std::string& l, uint32_t& a, uint32_t& b) {
    std::istringstream in(l);
    std::string x, y, z;
    if (!(in >> x >> y) || (in >> z))
        return false;
    auto hex = [](const std::string& t, uint32_t& v) {
        if (t.empty() || t.size() > 8 || !std::all_of(t.begin(), t.end(), [](unsigned char c) { return std::isxdigit(c); }))
            return false;
        v = static_cast<uint32_t>(std::stoul(t, nullptr, 16));
        return true;
    };
    return hex(x, a) && hex(y, b);
}

/// melonDS's Action Replay file as its cheat editor writes it: `CAT name`, `CODE 0|1 name`, then `XXXXXXXX XXXXXXXX` lines. A code needs at
/// least one valid line. `words` (optional) gets each kept code's words in order, for the emulator's own engine.
inline std::vector<CheatItem> ParseActionReplay(const std::string& text, std::vector<std::vector<uint32_t>>* words = nullptr) {
    std::vector<CheatItem> out;
    CheatItem cur;
    std::vector<uint32_t> cw;
    bool open = false;
    auto flush = [&] {
        if (open && !cw.empty()) {
            out.push_back(cur);
            if (words)
                words->push_back(cw);
        }
        open = false;
        cw.clear();
    };
    EachLine(text, [&](const std::string& l) {
        if (l.rfind("CODE", 0) == 0 && (l.size() == 4 || l[4] == ' ')) {
            flush();
            std::string rest = Trim(l.substr(4));
            cur = {};
            if (!rest.empty() && (rest[0] == '0' || rest[0] == '1')) {
                cur.on = rest[0] == '1';
                rest = Trim(rest.substr(1));
            }
            if (rest.size() >= 2 && rest.front() == '"' && rest.back() == '"')
                rest = rest.substr(1, rest.size() - 2);
            cur.name = rest;
            open = !cur.name.empty();
        } else if (l.rfind("CAT", 0) == 0) {
            flush();
        } else if (open) {
            uint32_t a, b;
            if (ParseArLine(l, a, b))
                cw.push_back(a), cw.push_back(b);
        }
    });
    flush();
    return out;
}

inline std::string CheatsDir(const std::string& root, const std::string& system, const std::string& id) {
    return root.empty() || !ValidSystem(system) || !ValidGameId(id) ? std::string() : root + "/cheats/" + system;
}
inline std::string CheatFilePath(const std::string& root, const std::string& system, const std::string& id) {
    const std::string d = CheatsDir(root, system, id);
    return d.empty() ? d : d + "/" + id + ".txt";
}
inline std::string EnabledPath(const std::string& root, const std::string& system, const std::string& id) {
    const std::string d = CheatsDir(root, system, id);
    return d.empty() ? d : d + "/.state/" + id + ".on";
}

inline std::set<std::string> ParseEnabled(const std::string& text) {
    std::set<std::string> out;
    EachLine(text, [&](const std::string& l) {
        if (!l.empty())
            out.insert(l);
    });
    return out;
}
inline std::string FormatEnabled(const std::vector<CheatItem>& items) {
    std::string out;
    for (const auto& c : items) {
        std::string n = c.name;
        std::replace(n.begin(), n.end(), '\n', ' ');
        std::replace(n.begin(), n.end(), '\r', ' ');
        n = Trim(n);
        if (c.on && !n.empty())
            out += n + "\n";
    }
    return out;
}
/// `saved` = the sidecar's set, or null when there is no sidecar (the file's own flags then stand).
inline void ApplyEnabled(std::vector<CheatItem>& items, const std::set<std::string>* saved) {
    if (!saved)
        return;
    for (auto& c : items) {
        std::string n = c.name;
        std::replace(n.begin(), n.end(), '\n', ' ');
        c.on = saved->count(Trim(n)) > 0;
    }
}

/// "" = cheats may run. Any RetroAchievements session (softcore or hardcore) turns them off: cheats would void the points.
inline std::string CheatsBlockedReason(bool ra_active, bool hardcore) {
    return ra_active || hardcore ? "Cheats are off while RetroAchievements is on." : std::string();
}

} // namespace EternalOS

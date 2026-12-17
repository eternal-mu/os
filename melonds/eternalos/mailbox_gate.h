// ds-os: who may use the mailbox (SR-05, docs/security-review.md). A DS/DSi guest asks sysbridge for things through the ETOSMBX1 mailbox in its RAM.
// Any ROM can plant that magic, so melonDS forwards a request only while the running ROM is one of ours: the settings or the Games applet in the image's
// applet folder. The ROM is named by the host-written launch.json, never by the guest. Resolved paths are compared (symlinks, ".." and a copy of our
// file name in another folder do not count).
#pragma once
#include <filesystem>
#include <string>
#include <system_error>

namespace EternalOS {

inline constexpr const char* kOwnRoms[] = {"eternalos-settings-ds.nds", "eternalos-settings-dsi.nds", "eternalos-games-ds.nds", "eternalos-games-dsi.nds"};

/// True when `game` (a path) is one of kOwnRoms inside `applets_dir` (both after resolving). False for "", a missing file, or anything else.
inline bool RomMayUseSysbridge(const std::string& game, const std::string& applets_dir) {
    namespace fs = std::filesystem;
    if (game.empty() || applets_dir.empty()) return false;
    std::error_code ec;
    const fs::path g = fs::canonical(game, ec);
    if (ec) return false;
    const fs::path dir = fs::canonical(applets_dir, ec);
    if (ec) return false;
    for (const char* name : kOwnRoms) {
        const fs::path own = fs::canonical(dir / name, ec);
        if (!ec && own == g) return true;
        ec.clear();
    }
    return false;
}

} // namespace EternalOS

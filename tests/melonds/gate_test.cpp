// Host-built test for the mailbox gate (mailbox_gate.h): melonDS forwards a guest's request to sysbridge only while the running ROM is one of ours.
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <string>
#include <unistd.h>   // mkdtemp on macOS
#include "mailbox_gate.h"

namespace fs = std::filesystem;
static int fails = 0, runs = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)
static void touch(const fs::path& p) { std::ofstream(p) << "x"; }

int main() {
    char tmpl[] = "/tmp/gate-test-XXXXXX";
    const fs::path root = mkdtemp(tmpl);
    const fs::path apps = root / "applets", games = root / "games", evil = root / "applets-evil";
    fs::create_directories(apps), fs::create_directories(games), fs::create_directories(evil);
    for (const char* n : {"eternalos-settings-ds.nds", "eternalos-settings-dsi.nds", "eternalos-games-ds.nds", "eternalos-games-dsi.nds"}) {
        touch(apps / n);
        touch(evil / n);        // same names in another folder
        touch(games / n);       // and among the user's games
    }
    touch(apps / "other.nds");
    touch(games / "retail.nds");
    using EternalOS::RomMayUseSysbridge;
    const std::string A = apps.string();

    for (const char* n : {"eternalos-settings-ds.nds", "eternalos-settings-dsi.nds", "eternalos-games-ds.nds", "eternalos-games-dsi.nds"})
        CHECK(RomMayUseSysbridge((apps / n).string(), A));
    CHECK(RomMayUseSysbridge(A + "/./eternalos-settings-ds.nds", A));
    CHECK(RomMayUseSysbridge(A + "/", A) == false);
    CHECK(!RomMayUseSysbridge((apps / "other.nds").string(), A));          // a file in the applet folder that is not an applet
    CHECK(!RomMayUseSysbridge((games / "retail.nds").string(), A));
    CHECK(!RomMayUseSysbridge((games / "eternalos-settings-ds.nds").string(), A));   // our name, not our folder
    CHECK(!RomMayUseSysbridge((evil / "eternalos-games-dsi.nds").string(), A));
    CHECK(!RomMayUseSysbridge(A + "/../applets-evil/eternalos-settings-ds.nds", A)); // climbing out and back in
    CHECK(!RomMayUseSysbridge((apps / "missing.nds").string(), A));
    CHECK(!RomMayUseSysbridge((apps / "eternalos-settings-gba.nds").string(), A));
    CHECK(!RomMayUseSysbridge("", A));                                      // the firmware menu: launch.json names no ROM
    CHECK(!RomMayUseSysbridge((apps / "eternalos-settings-ds.nds").string(), ""));
    CHECK(!RomMayUseSysbridge((apps / "eternalos-settings-ds.nds").string(), (root / "nowhere").string()));
    // a symlink among the user's games that points at a real applet resolves to the applet: still ours
    fs::create_symlink(apps / "eternalos-games-ds.nds", games / "link-to-ours.nds");
    CHECK(RomMayUseSysbridge((games / "link-to-ours.nds").string(), A));
    // a symlink in the games folder to a foreign ROM, named like ours, is not
    fs::create_symlink(games / "retail.nds", games / "eternalos-settings-dsi-link.nds");
    CHECK(!RomMayUseSysbridge((games / "eternalos-settings-dsi-link.nds").string(), A));
    // the applet folder itself as a symlink target the user cannot write: a link named like ours but pointing out
    fs::create_symlink(games / "retail.nds", evil / "link.nds");
    CHECK(!RomMayUseSysbridge((evil / "link.nds").string(), A));

    fs::remove_all(root);
    std::printf("gate_test: %d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}

// Host-built test for eos:sb's title policy (eternalos_sb_policy.h).
#include <cstdio>
#include "eternalos_sb_policy.h"

static int fails = 0, runs = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)
using EternalOS::TitleMayUseSysbridge;

int main() {
    CHECK(TitleMayUseSysbridge(0x0004000000D5B100ULL));   // the settings app
    CHECK(TitleMayUseSysbridge(0x0004000000D5B000ULL));   // first applet slot
    CHECK(TitleMayUseSysbridge(0x0004000000D5BFFFULL));   // last applet slot
    CHECK(TitleMayUseSysbridge(0x0004000000D5C000ULL));   // first forwarder
    CHECK(TitleMayUseSysbridge(0x0004000000D5FFFFULL));   // last forwarder
    CHECK(!TitleMayUseSysbridge(0x0004000000D5AFFFULL));  // just below
    CHECK(!TitleMayUseSysbridge(0x0004000000D60000ULL));  // just above
    CHECK(!TitleMayUseSysbridge(0));                      // no process or no codeset
    CHECK(!TitleMayUseSysbridge(~0ULL));                  // 3DSX homebrew style ids
    CHECK(!TitleMayUseSysbridge(0x00040000001B5000ULL));  // a retail game
    CHECK(!TitleMayUseSysbridge(0x0004003000008F02ULL));  // HOME Menu
    CHECK(!TitleMayUseSysbridge(0x0005000000D5B100ULL));  // the same unique id under another title type
    std::printf("eternalos_sb_policy_test: %d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}

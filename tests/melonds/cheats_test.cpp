// melonDS side of states and cheats: how hooks.cpp uses core/eternalos/states_cheats.h (slot mapping, RA gate against the hardcore rule table,
// Action Replay words for the engine). The shared parser/path/delete tests are in tests/azahar/states_cheats_test.cpp. tests/melonds/run.sh
#include <cstdio>
#include "core/eternalos/states_cheats.h"
#include "ra_rules.h"

static int fails = 0, runs = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)
using namespace EternalOS;

int main() {
    // the sleep keeper's slot (ETERNALOS_STATE_SLOT, default 8) is the hidden slot 99 inside a game folder; user slots map to themselves
    CHECK(FolderSlot(8, 8) == kSleepSlot && FolderSlot(1, 8) == 1 && FolderSlot(4, 8) == 4 && FolderSlot(7, 8) == 7);
    CHECK(FolderSlot(3, 3) == 3);   // a keeper slot configured inside 1..4 is not hidden away
    CHECK(SlotPath("/d", FolderSlot(8, 8)) == "/d/slot99.state" && SlotPath("/d", FolderSlot(7, 8)).empty());   // other test slots fall back to the emulator's folder
    // hardcore forbids cheats in the RA rule table; the overlay gate must agree with it, and also close for softcore RA
    CHECK(!Ra::AllowedInHardcore(Ra::Feature::Cheats) && !Ra::AllowedInHardcore(Ra::Feature::StateLoad));
    CHECK(!CheatsBlockedReason(false, !Ra::AllowedInHardcore(Ra::Feature::Cheats)).empty());   // hardcore on, Summary empty
    CHECK(!CheatsBlockedReason(true, false).empty());                                          // softcore RA with a game
    CHECK(CheatsBlockedReason(false, false).empty());                                          // RA off: cheats run
    // an Action Replay file as melonDS writes it: the engine gets the words of the switched-on codes only, in file order
    std::vector<std::vector<uint32_t>> words;
    auto items = ParseActionReplay("CAT A\nCODE 1 One\n94000130 FFFFFBFE\nCODE 0 Two\nD2000000 00000000\nCODE 1 Three\n1 2\n", &words);
    CHECK(items.size() == 3 && words.size() == 3);
    const std::set<std::string> saved = {"Two"};
    ApplyEnabled(items, &saved);                                         // the saved toggles win over the file's 0/1
    CHECK(!items[0].on && items[1].on && !items[2].on);
    std::vector<uint32_t> engine;
    for (size_t k = 0; k < items.size(); ++k) if (items[k].on) engine.insert(engine.end(), words[k].begin(), words[k].end());
    CHECK(engine == (std::vector<uint32_t>{0xD2000000u, 0u}));
    CHECK(words[2] == (std::vector<uint32_t>{1u, 2u}));
    std::printf("cheats_test: %d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}

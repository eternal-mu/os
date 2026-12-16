// The gamepad -> wizard key map (src/evdev_pad.h). Pure; no device needed.
#include "evdev_pad.h"
#include <cstdio>
using Fb::Key;
static int fails = 0;
#define CHECK(c) do { if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)
int main() {
    Key k{};
    CHECK(EvdevPad::map(EV_KEY, BTN_EAST, 1, k) && k == Key::A);
    CHECK(EvdevPad::map(EV_KEY, BTN_SOUTH, 1, k) && k == Key::B);
    CHECK(EvdevPad::map(EV_KEY, BTN_NORTH, 1, k) && k == Key::X);
    CHECK(EvdevPad::map(EV_KEY, BTN_WEST, 1, k) && k == Key::X);
    CHECK(EvdevPad::map(EV_KEY, BTN_DPAD_LEFT, 1, k) && k == Key::Left);
    CHECK(EvdevPad::map(EV_ABS, ABS_HAT0Y, -1, k) && k == Key::Up);
    CHECK(EvdevPad::map(EV_ABS, ABS_HAT0Y, 1, k) && k == Key::Down);
    CHECK(EvdevPad::map(EV_ABS, ABS_HAT0X, 1, k) && k == Key::Right);
    CHECK(!EvdevPad::map(EV_KEY, BTN_EAST, 0, k));      // release does nothing
    CHECK(!EvdevPad::map(EV_KEY, BTN_EAST, 2, k));      // key repeat does nothing
    CHECK(!EvdevPad::map(EV_ABS, ABS_HAT0X, 0, k));     // hat centred
    CHECK(!EvdevPad::map(EV_KEY, BTN_START, 1, k));     // unmapped buttons never act
    std::printf("pad map: %s\n", fails ? "FAILED" : "ok"); return fails ? 1 : 0;
}

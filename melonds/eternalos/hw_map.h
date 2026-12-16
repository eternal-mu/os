// ds-os melonDS patch: how sysbridge values map onto what the guest can see. Pure (no melonDS, no Qt), host-tested.
#pragma once
#include <cstdint>

namespace EternalOS {

/// DS: the Powerman "battery OK" bit. sysbridge `power.status.percent` (-1 when there is no battery: treated as fine).
inline bool DsBatteryOkay(int percent) { return percent < 0 || percent > 10; }

/// DSi: BPTWL battery level from sysbridge's 3DS-scale `level` 0..5 (GBATEK "BPTWL Chip", reg 20h: F/B/7/3/1 = 5..1, 0 = empty).
inline uint8_t DsiBatteryLevel(int level) {
    static const uint8_t m[6] = {0x0, 0x1, 0x3, 0x7, 0xB, 0xF};
    return m[level < 0 ? 0 : level > 5 ? 5 : level];
}

/// DSi brightness: BPTWL reg 0x41 has 5 steps (0..4); sysbridge `display.brightness` is 1..100. The two are one value: the guest step is a
/// quantisation of the store value, and a step the guest sets is written back as that step's percentage, so they never disagree after a change.
inline int BrightnessToStep(int pct) { return pct <= 20 ? 0 : pct <= 40 ? 1 : pct <= 62 ? 2 : pct <= 87 ? 3 : 4; }
inline int StepToBrightness(int step) {
    static const int p[5] = {10, 30, 50, 75, 100};
    return p[step < 0 ? 0 : step > 4 ? 4 : step];
}

} // namespace EternalOS

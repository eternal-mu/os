// EternalOS PPSSPP patch: the display refresh rate the menu's frame throttle divides by. Pure function, host-tested (tests/ppsspp/display_test.cpp).
// A compositor output that reports no rate (a headless sway output, a VM's virtual display) gives 0. PPSSPP's NativeFrame then sleeps
// 1e6 * (1/0 - dt) us: the int cast of infinity is INT_MIN on x86 (no sleep, so nothing showed) and INT_MAX on arm64 (a 35 minute sleep after
// frame 2). A rate outside what a panel can have is replaced by 60; every real rate passes through, so a device's own panel is unchanged.
#pragma once

namespace EternalOS {

inline float SaneRefreshRate(float hz) {
	return (hz >= 20.0f && hz <= 1000.0f) ? hz : 60.0f;   // false for NaN, 0, negatives and infinity too
}

}  // namespace EternalOS

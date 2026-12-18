// Host test of ppsspp/eternalos/display.h (no PPSSPP needed):  g++ -std=c++17 -Wall -I ppsspp/eternalos tests/ppsspp/display_test.cpp -o /tmp/ppsspp_display_test && /tmp/ppsspp_display_test
// The refresh rate the menu's frame throttle divides by. A display that reports 0 (a headless compositor output) made the throttle sleep
// 1e6 * (1/0 - dt) us = inf; the int cast is INT_MIN on x86 (no sleep) and INT_MAX on arm64 (sleep for 35 minutes after frame 2).
#include "display.h"
#include <cmath>
#include <initializer_list>
#include <cstdio>
#include <limits>
using namespace EternalOS;
static int fails = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #c); ++fails; } } while (0)

// PPSSPP's NativeFrame throttle (UI/NativeApp.cpp), with the cast saturating the way arm64 does.
static int ThrottleUs(float rate, double diff) {
	double us = 1000000 * ((1.0 / rate) - diff);
	if (std::isnan(us)) return 0;
	if (us >= 2147483647.0) return 2147483647;
	if (us <= -2147483648.0) return (int)-2147483648LL;
	return (int)us;
}

int main() {
	const float inf = std::numeric_limits<float>::infinity(), nan = std::numeric_limits<float>::quiet_NaN();
	// invalid rates become 60, so the throttle sleeps at most one frame
	for (float bad : {0.0f, -1.0f, -60.0f, nan, inf, -inf, 0.001f, 5.0f, 100000.0f}) {
		const float r = SaneRefreshRate(bad);
		CHECK(r == 60.0f);
		CHECK(ThrottleUs(r, 0.0) > 0 && ThrottleUs(r, 0.0) <= 50000);
	}
	// real panels pass through untouched (the RG DS and the Deck are not changed)
	for (float good : {24.0f, 50.0f, 59.94f, 60.0f, 72.0f, 90.0f, 120.0f, 144.0f, 240.0f}) CHECK(SaneRefreshRate(good) == good);
	// the stall itself: the raw value saturates, the sane one does not
	CHECK(ThrottleUs(0.0f, 0.0) == 2147483647);
	CHECK(ThrottleUs(SaneRefreshRate(0.0f), 0.0) < 100000);
	std::printf(fails ? "FAILED\n" : "ok\n");
	return fails ? 1 : 0;
}

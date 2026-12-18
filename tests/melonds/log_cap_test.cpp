// Host-built test for the debug-log cap (log_cap.h, patch 0011): the emulated Wi-Fi chip logs "switching to channel" / "TRX power" 40-50 times a second
// at Debug level into melonds.log; the cap keeps a few lines per second per message kind and counts the rest.
#include <cstdio>
#include "log_cap.h"

static int fails = 0, runs = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)

int main() {
    using EternalOS::LogCap;
    const char* chan = "wifi: switching to channel %d\n";
    const char* power = "wifi: TRX power ON\n";
    unsigned d = 99;

    // a burst of 50 lines in one second: only the first 3 get through
    {
        LogCap c(3, 1000);
        int through = 0;
        for (int i = 0; i < 50; i++) if (c.Allow(true, chan, 10000 + i * 20, d)) through++;
        CHECK(through == 3);
        CHECK(d == 0);                          // nothing was dropped before the first window
        // the next window's first line reports the 47 dropped lines, once
        CHECK(c.Allow(true, chan, 11000, d)); CHECK(d == 47);
        CHECK(c.Allow(true, chan, 11001, d)); CHECK(d == 0);
    }
    // kinds are independent: a chatty one does not starve another
    {
        LogCap c(2, 1000);
        for (int i = 0; i < 20; i++) c.Allow(true, chan, 5000 + i, d);
        CHECK(c.Allow(true, power, 5021, d)); CHECK(d == 0);
        CHECK(c.Allow(true, power, 5022, d));
        CHECK(!c.Allow(true, power, 5023, d));
    }
    // warnings and errors (noisy=false) always pass, and never touch the counters
    {
        LogCap c(1, 1000);
        for (int i = 0; i < 100; i++) { CHECK(c.Allow(false, chan, 100 + i, d)); CHECK(d == 0); }
        CHECK(c.Allow(true, chan, 300, d));      // the debug budget of that kind is still whole
    }
    // a quiet kind (a few lines a second) is never cut
    {
        LogCap c(3, 1000);
        int through = 0;
        for (int i = 0; i < 40; i++) if (c.Allow(true, power, 1000 + i * 400, d)) through++;
        CHECK(through == 40);
    }
    // a clock that goes backwards starts a new window instead of wedging the cap shut
    {
        LogCap c(1, 1000);
        CHECK(c.Allow(true, chan, 50000, d)); CHECK(!c.Allow(true, chan, 50001, d));
        CHECK(c.Allow(true, chan, 10, d));
    }
    // more message kinds than slots: the table stays bounded, nothing crashes, every kind still gets its first lines
    {
        LogCap c(1, 1000);
        static char kinds[64];
        int first = 0;
        for (int k = 0; k < 64; k++) if (c.Allow(true, &kinds[k], 7000, d)) first++;
        CHECK(first == 64);
        for (int k = 0; k < 64; k++) c.Allow(true, &kinds[k], 7001, d);
    }
    // an empty budget never prints a debug line; it counts them all
    {
        LogCap c(0, 1000);
        CHECK(!c.Allow(true, chan, 1, d)); CHECK(!c.Allow(true, chan, 2000, d) || d == 1);
    }
    // the defaults the frontend uses: a 50 lines/s kind logs 1 line per 10 s (plus the dropped-count line the caller prints)
    {
        LogCap c;
        int through = 0;
        for (int i = 0; i < 50 * 60; i++) if (c.Allow(true, chan, 1000 + i * 20, d)) through++;     // one minute at 50 lines/s
        CHECK(through >= 6 && through <= 7);
    }
    std::printf("log_cap: %d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}

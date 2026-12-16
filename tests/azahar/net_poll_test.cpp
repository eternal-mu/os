// Host test for azahar/overlay/src/core/eternalos/net_poll.h (the schedule behind NetBridge::Run; no Azahar needed).
#include <cstdio>
#include "net_poll.h"
using namespace EternalOS;
static int runs = 0, fails = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)

int main() {
    // intervals: wifi.status every 3 s, the settings revision every 1 s (was: wifi.status + settings.all every 1 s)
    CHECK(kStatusEveryMs == 3000 && kRevEveryMs == 1000);

    NetPoll p;
    CHECK(p.StatusDue(0));                       // the first pass asks at once
    p.StatusDone(0);
    CHECK(!p.StatusDue(1000) && !p.StatusDue(2999));
    CHECK(p.StatusDue(3000) && p.StatusDue(5000));
    p.StatusDone(3000);
    CHECK(!p.StatusDue(5999) && p.StatusDue(6000));

    // settings.all is fetched only when the revision moved
    NetPoll q;
    CHECK(q.SettingsStale(5));                   // nothing fetched yet
    q.SettingsFetched(5);
    CHECK(!q.SettingsStale(5));
    CHECK(q.SettingsStale(6));                   // a change
    CHECK(q.SettingsStale(4));                   // sysbridge restarted (counter went back): refetch
    q.SettingsFetched(6);
    CHECK(!q.SettingsStale(6));

    // an older sysbridge without settings.rev (unknown revision): fall back to fetching with every status pass, never every second
    NetPoll r;
    CHECK(r.SettingsStale(kNoRev));
    r.SettingsFetched(kNoRev);
    CHECK(!r.SettingsStale(kNoRev, /*status_pass=*/false));
    CHECK(r.SettingsStale(kNoRev, /*status_pass=*/true));

    // a failed fetch keeps the old revision, so the next pass retries
    NetPoll s;
    s.SettingsFetched(7);
    CHECK(s.SettingsStale(8));
    // (no SettingsFetched(8) because the request failed)
    CHECK(s.SettingsStale(8));

    std::printf("net_poll_test: %d checks, %d failures\n", runs, fails);
    return fails ? 1 : 0;
}

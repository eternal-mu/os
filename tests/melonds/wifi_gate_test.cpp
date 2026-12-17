// Host-built test for the Wi-Fi link gate (melonds/eternalos/wifi_gate.h): while the handheld's link is down melonDS' emulated access point stays silent,
// so the DS menu and DSi settings connection test fails at its first stage. Link source and clock are fakes; nothing here opens a socket.
#include <cstdio>
#include <string>
#include "wifi_gate.h"

static int fails = 0, runs = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)

static const std::string kUp   = R"({"ok":true,"result":{"enabled":true,"linked":true,"ssid":"home","signal":70,"slot":1,"level":3,"ip":"10.0.0.2"}})";
static const std::string kDown = R"({"ok":true,"result":{"enabled":true,"linked":false,"ssid":null,"signal":0,"slot":0,"level":0,"ip":null}})";
static const std::string kOff  = R"({"ok":true,"result":{"enabled":false,"linked":false,"ssid":null,"signal":0,"slot":0,"level":0,"ip":null}})";

int main() {
    using EternalOS::Link;
    using EternalOS::LinkGate;
    using EternalOS::ParseWifiLinked;

    // ---- the reply parser: only an explicit linked flag in an ok reply counts; anything else is "unknown" (= behave as linked)
    CHECK(ParseWifiLinked(kUp) == Link::Up);
    CHECK(ParseWifiLinked(kDown) == Link::Down);
    CHECK(ParseWifiLinked(kOff) == Link::Down);                                     // Wi-Fi switched off: no link
    CHECK(ParseWifiLinked("") == Link::Unknown);                                    // sysbridge missing / timed out
    CHECK(ParseWifiLinked("garbage") == Link::Unknown);
    CHECK(ParseWifiLinked(R"({"ok":false,"error":"unknown_cmd"})") == Link::Unknown); // fake or old sysbridge
    CHECK(ParseWifiLinked(R"({"ok":true,"result":{"enabled":true}})") == Link::Unknown); // no linked key
    CHECK(ParseWifiLinked(R"({"ok":true,"result":{"linked":"no"}})") == Link::Unknown);  // wrong type
    CHECK(ParseWifiLinked(R"({"ok":false,"result":{"linked":false}})") == Link::Unknown); // an error reply never gates

    // ---- the gate: fail open until it has been told, closed only on a fresh "down"
    LinkGate g;
    CHECK(g.Linked(0));                       // nothing polled yet
    g.Set(Link::Up, 1);
    CHECK(g.Linked(1.5));
    g.Set(Link::Down, 2);
    CHECK(!g.Linked(2.0));
    CHECK(!g.Linked(5.0));
    g.Set(Link::Up, 6);
    CHECK(g.Linked(6));                       // link came back: the AP answers again
    g.Set(Link::Down, 7);
    g.Set(Link::Unknown, 8);                  // sysbridge went away after reporting down: never stuck closed
    CHECK(g.Linked(8));

    // ---- a "down" that nobody refreshed is not trusted (the poller died or sysbridge stopped answering)
    LinkGate s(10.0);
    s.Set(Link::Down, 100);
    CHECK(!s.Linked(109.9));
    CHECK(s.Linked(110.1));
    CHECK(s.Linked(1000));

    // ---- Poll(): the source runs at most once per period however often it is called, and a failing source reopens the gate
    int calls = 0;
    std::string reply = kDown;
    auto src = [&] { ++calls; return reply; };
    LinkGate p(10.0, 2.0);
    p.Poll(src, 0);
    CHECK(calls == 1 && !p.Linked(0.1));
    p.Poll(src, 0.5), p.Poll(src, 1.9);
    CHECK(calls == 1);                        // cached: no per-call socket round trip
    reply = kUp;
    p.Poll(src, 2.0);
    CHECK(calls == 2 && p.Linked(2.0));
    reply = kDown;
    p.Poll(src, 4.0);
    CHECK(calls == 3 && !p.Linked(4.0));
    reply = "";                               // sysbridge stopped answering
    p.Poll(src, 6.0);
    CHECK(calls == 4 && p.Linked(6.0));

    // ---- Linked() itself never calls the source (the emulation thread reads it per packet)
    const int before = calls;
    for (int i = 0; i < 1000; ++i) (void)p.Linked(6.0 + i * 0.001);
    CHECK(calls == before);

    // ---- the process-wide gate used by the patched core starts open
    CHECK(EternalOS::WifiLinkGate().Linked(0));

    std::printf("wifi_gate_test: %d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}

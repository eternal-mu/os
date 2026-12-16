// Host-built unit tests for the pure ds-os Azahar pieces: AutoRes, layout_fit, mini_json.   tests/azahar/run.sh
#include <cstdio>
#include <cstdlib>
#include "autores.h"
#include "layout_fit.h"
#include "mini_json.h"

static int fails = 0, runs = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)
using namespace EternalOS;

// A fake machine: load = base * level^2 (GPU-bound). Returns {final level, number of level changes}.
static std::pair<int, int> Sim(double base, double seconds, AutoRes& a, double t0 = 0, double (*spike)(double) = nullptr) {
    int changes = 0, prev = a.Level();
    for (double t = t0; t < t0 + seconds; t += 0.25) {
        double load = base * prev * prev + (spike ? spike(t) : 0.0);
        int l = a.Update(load, t);
        if (l != prev) { ++changes; prev = l; }
    }
    return {a.Level(), changes};
}

static void test_autores() {
    { AutoRes a; auto r = Sim(0.03, 120, a); CHECK(r.first == 4); }          // very light: climbs to 4x
    { AutoRes a; auto r = Sim(0.30, 300, a); CHECK(r.first == 1); }          // 2x=1.2: too heavy, drops to 1x (0.3)
    { AutoRes a; auto r = Sim(0.10, 300, a); CHECK(r.first == 2 && r.second <= 2); } // 3x would be 0.9: stays at 2x
    { AutoRes a; auto r = Sim(0.06, 600, a); CHECK(r.second <= 4); }         // no flapping over 10 minutes
    { AutoRes a; auto r = Sim(0.12, 600, a); CHECK(r.second <= 4); }         // borderline machine: bounded changes
    { // a spike drops it at once and it recovers slowly
        AutoRes a; Sim(0.03, 120, a); CHECK(a.Level() == 4);
        int l = a.Level();
        for (double t = 200; t < 201.5; t += 0.25) l = a.Update(2.0, t);
        CHECK(l < 4);
    }
    { // a level that failed soon after entry is banned: no immediate retry
        AutoRes a;
        // force: pretend 4x fails right after being entered
        int guard = 0; double t = 100;
        while (a.Level() < 4 && guard++ < 400) { a.Update(0.03 * a.Level() * a.Level(), t); t += 0.25; }
        CHECK(a.Level() == 4);
        for (int i = 0; i < 4; ++i) { a.Update(1.5, t); t += 0.25; }
        CHECK(a.Level() == 3);
        for (double u = t; u < t + 60; u += 0.25) a.Update(0.03 * 9, u);      // lots of headroom at 3x...
        CHECK(a.Level() == 3);                                               // ...but 4x is banned for 120 s
        for (double u = t + 60; u < t + 200; u += 0.25) a.Update(0.03 * a.Level() * a.Level(), u);
        CHECK(a.Level() == 4);                                               // ban expired
    }
    { AutoRes::Config c; c.max_level = 2; AutoRes a(c); Sim(0.01, 200, a); CHECK(a.Level() == 2); }
    { AutoRes a; a.Reset(3); CHECK(a.Level() == 3); a.Reset(9); CHECK(a.Level() == 4); a.Reset(0); CHECK(a.Level() == 1); }
}

static void test_fit() {
    Rect slot{0, 0, 1280, 400}, stock{306, 0, 973, 400};
    CHECK(Fit(slot, 400, 240, ScreenMode::Original, stock) == stock);
    CHECK(Fit(slot, 400, 240, ScreenMode::Fill, stock) == slot);
    Rect i = Fit(slot, 400, 240, ScreenMode::Integer, stock);              // 1280x400: scale min(3.2,1.67)=1 -> 400x240 centred
    CHECK(i.W() == 400 && i.H() == 240 && i.left == 440 && i.top == 80);
    Rect big{0, 0, 1920, 1080};
    Rect j = Fit(big, 400, 240, ScreenMode::Integer, stock);               // min(4.8,4.5)=4 -> 1600x960
    CHECK(j.W() == 1600 && j.H() == 960 && j.left == 160 && j.top == 60);
    Rect small{0, 0, 200, 120};
    Rect k = Fit(small, 400, 240, ScreenMode::Integer, stock);             // below 1x: aspect fit
    CHECK(k.W() == 200 && k.H() == 120);
    Rect b = Fit({0, 400, 1280, 800}, 320, 240, ScreenMode::Integer, stock);  // bottom 320x240 in a 1280x400 slot -> 1x
    CHECK(b.W() == 320 && b.H() == 240 && b.top == 480);
    CHECK(StackedSlot(1280, 800, {306, 0, 973, 400}) == (Rect{0, 0, 1280, 400}));
    CHECK(StackedSlot(1280, 800, {373, 400, 906, 800}) == (Rect{0, 400, 1280, 800}));
    CHECK(ParseMode("fill") == ScreenMode::Fill && ParseMode("integer") == ScreenMode::Integer && ParseMode("x") == ScreenMode::Original);
}

static void test_json() {
    const char* r = R"({"v": 1, "id": 7, "ok": true, "result": {"values": {"screen.top.mode": "fill", "gfx.resolution": "auto", "screen.swap": false, "display.brightness": 80}}})";
    CHECK(Field(r, "screen.top.mode") == "fill");
    CHECK(Field(r, "gfx.resolution") == "auto");
    CHECK(Field(r, "screen.swap") == "false");
    CHECK(Field(r, "display.brightness") == "80");
    CHECK(!Field(r, "nope").has_value());
    CHECK(Field(r, "ok") == "true");
    CHECK(Field("{\"a\":\"x\\\"y\"}", "a") == "x\"y");
}

int main() {
    test_autores(); test_fit(); test_json();
    std::printf("%d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}

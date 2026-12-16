// Host-built unit tests for the pure ds-os Azahar pieces: AutoRes, layout_fit, mini_json.   tests/azahar/run.sh
#include <cstdio>
#include <cstdlib>
#include "autores.h"
#include "layout_fit.h"
#include "panels_json.h"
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
    CHECK(Fit(slot, 400, 240, ScreenMode::Fit, false, stock) == stock);                // Fit alone: the stock (3DS aspect) rectangle
    CHECK(Fit(slot, 400, 240, ScreenMode::Fill, false, stock) == slot);
    CHECK(Fit(slot, 400, 240, ScreenMode::Fill, true, stock) == slot);                 // Fill ignores Integer scale
    Rect i = Fit(slot, 400, 240, ScreenMode::Fit, true, stock);                        // 1280x400: scale min(3.2,1.67)=1 -> 400x240 centred
    CHECK(i.W() == 400 && i.H() == 240 && i.left == 440 && i.top == 80);
    Rect big{0, 0, 1920, 1080};
    Rect j = Fit(big, 400, 240, ScreenMode::Fit, true, stock);                         // min(4.8,4.5)=4 -> 1600x960
    CHECK(j.W() == 1600 && j.H() == 960 && j.left == 160 && j.top == 60);
    Rect small{0, 0, 200, 120};
    Rect k = Fit(small, 400, 240, ScreenMode::Fit, true, stock);                       // below 1x: aspect fit
    CHECK(k.W() == 200 && k.H() == 120);
    Rect b = Fit({0, 400, 1280, 800}, 320, 240, ScreenMode::Fit, true, stock);         // bottom 320x240 in a 1280x400 slot -> 1x
    CHECK(b.W() == 320 && b.H() == 240 && b.top == 480);
    CHECK(StackedSlot(1280, 800, {306, 0, 973, 400}) == (Rect{0, 0, 1280, 400}));
    CHECK(StackedSlot(1280, 800, {373, 400, 906, 800}) == (Rect{0, 400, 1280, 800}));
    CHECK(ParseMode("fill") == ScreenMode::Fill && ParseMode("matched") == ScreenMode::Matched && ParseMode("fit") == ScreenMode::Fit);
    CHECK(ParseMode("x") == ScreenMode::Fit && ParseMode("original") == ScreenMode::Fit);
}

static bool Near(double a, double b, double tol) { return std::fabs(a - b) <= tol; }

static void test_matched() {
    const Panel rg{640, 480, 81.28, 60.96};                       // RG DS: two equal 4" 640x480 panels
    const Panel thor_top{1920, 1080, 132.8, 74.7}, thor_bot{1240, 1080, 74.7, 65.06};   // a 6" and a 3.9" panel
    // RG DS, DS: both pictures identical, filling both panels; Integer scale -> 2x on both
    CHECK(Near(MatchedScaleMm(rg, 256, 192, rg, 256, 192, false), 81.28 / 256, 1e-9));
    CHECK(PlaceMatched({0, 0, 640, 480}, rg, 256, 192, MatchedScaleMm(rg, 256, 192, rg, 256, 192, false)) == (Rect{0, 0, 640, 480}));
    const double s_int = MatchedScaleMm(rg, 256, 192, rg, 256, 192, true);
    CHECK(PlaceMatched({0, 0, 640, 480}, rg, 256, 192, s_int) == (Rect{64, 48, 576, 432}));
    // RG DS, 3DS: 400x240 and 320x240 keep the console's ratio
    const double s3 = MatchedScaleMm(rg, 400, 240, rg, 320, 240, false);
    CHECK(PlaceMatched({0, 0, 640, 480}, rg, 400, 240, s3).W() == 640 && PlaceMatched({0, 0, 640, 480}, rg, 400, 240, s3).H() == 384);
    CHECK(PlaceMatched({0, 0, 640, 480}, rg, 320, 240, s3).W() == 512);
    // Thor-like pair, DS: the bottom (3.9") limits at ~4.84x; the top picture has the same physical size
    const double sd = MatchedScaleMm(thor_top, 256, 192, thor_bot, 256, 192, false);
    const Rect bd = PlaceMatched({0, 0, 1240, 1080}, thor_bot, 256, 192, sd), td = PlaceMatched({0, 0, 1920, 1080}, thor_top, 256, 192, sd);
    CHECK(bd.W() == 1240 && Near(bd.W() / 256.0, 4.84, 0.01));
    CHECK(Near(td.W(), 1085, 8) && Near(td.H(), 814, 8));
    // ... with Integer scale the limiting (bottom) screen gets a whole number (4x), the top keeps its physical size
    const double si = MatchedScaleMm(thor_top, 256, 192, thor_bot, 256, 192, true);
    CHECK(PlaceMatched({0, 0, 1240, 1080}, thor_bot, 256, 192, si).W() == 1024);
    CHECK(Near(PlaceMatched({0, 0, 1920, 1080}, thor_top, 256, 192, si).W(), 1024 * (74.7 / 1240) / (132.8 / 1920), 1.0));
    // Thor-like pair, 3DS: top ~1357 wide
    const double s3t = MatchedScaleMm(thor_top, 400, 240, thor_bot, 320, 240, false);
    const Rect t3 = PlaceMatched({0, 0, 1920, 1080}, thor_top, 400, 240, s3t);
    CHECK(Near(t3.W(), 1357, 12) && Near(t3.H(), 814, 12));
    // centring inside a slot larger than the picture, and a rounding that never exceeds the slot
    CHECK(Near(t3.left, (1920 - t3.W()) / 2.0, 1.0));
    // Retroid Pocket Duo (published specs, unmeasured): same-height panels, so Matched is Fit within a pixel or two
    const Panel duo_top{1920, 1080, 121.7, 68.6}, duo_bot{1280, 960, 91.44, 68.58};
    const Rect st_top{240, 0, 1680, 1080};                                          // the stock aspect-fit rectangle of a DS screen in 1920x1080
    CHECK(Fit({0, 0, 1920, 1080}, 256, 192, ScreenMode::Fit, false, st_top).W() == 1440);
    CHECK(Fit({0, 0, 1920, 1080}, 256, 192, ScreenMode::Fit, true, st_top).W() == 1280);          // Integer scale: DS top 1280x960
    CHECK(Fit({0, 0, 1920, 1080}, 400, 240, ScreenMode::Fit, true, {60, 0, 1860, 1080}).W() == 1600);   // 3DS top 1600x960
    const double sduo = MatchedScaleMm(duo_top, 256, 192, duo_bot, 256, 192, false);
    CHECK(PlaceMatched({0, 0, 1280, 960}, duo_bot, 256, 192, sduo).W() == 1280);
    CHECK(Near(PlaceMatched({0, 0, 1920, 1080}, duo_top, 256, 192, sduo).W(), 1440, 3));
    CHECK(Near(PlaceMatched({0, 0, 1920, 1080}, duo_top, 400, 240, MatchedScaleMm(duo_top, 400, 240, duo_bot, 320, 240, false)).W(), 1800, 4));
    // one panel, stacked: one scale for both screens, the pair centred as a block
    Pair p = MatchedStacked({0, 0, 1280, 800}, 400, 240, 320, 240, false);          // k = min(3.2, 800/480=1.667)
    CHECK(p.top.W() == 667 && p.top.H() == 400 && p.bottom.W() == 533 && p.bottom.H() == 400);
    CHECK(p.top.bottom == p.bottom.top && p.top.top == 0 && p.bottom.bottom == 800);
    CHECK(Near((p.top.left + p.top.right) / 2.0, 640, 1.0) && Near((p.bottom.left + p.bottom.right) / 2.0, 640, 1.0));
    Pair q = MatchedStacked({0, 0, 1920, 1080}, 400, 240, 320, 240, true);          // whole 2x: 800x480 over 640x480, 960 tall in 1080
    CHECK(q.top.W() == 800 && q.top.H() == 480 && q.bottom.W() == 640 && q.bottom.H() == 480 && q.top.top == 60);
}

static void test_panels_json() {
    const char* ok = R"({"v": 1, "id": 2, "ok": true, "result": {"panels": {"top": {"w_px": 1920, "h_px": 1080, "w_mm": 132.8, "h_mm": 74.7}, "bottom": {"w_px": 1240, "h_px": 1080, "w_mm": 74.7, "h_mm": 65.06}}}})";
    auto p = ParsePanels(ok);
    CHECK(p && p->top.w_px == 1920 && p->bottom.w_px == 1240 && Near(p->bottom.h_mm, 65.06, 1e-9) && Near(p->top.w_mm, 132.8, 1e-9));
    CHECK(!ParsePanels(R"({"ok": true, "result": {"panels": {}}})"));
    CHECK(!ParsePanels(R"({"result": {"panels": {"top": {"w_px": 1, "h_px": 1, "w_mm": 1, "h_mm": 1}, "bottom": {"w_px": 0, "h_px": 1, "w_mm": 1, "h_mm": 1}}}})"));
    CHECK(!ParsePanels(""));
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
    test_autores(); test_fit(); test_matched(); test_panels_json(); test_json();
    std::printf("%d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}

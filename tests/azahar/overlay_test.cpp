// Host-built unit tests for the quick overlay's pure pieces: JSON reader, toggle watcher, row model.   tests/azahar/run.sh
#include <cstdio>
#include <fstream>
#include <sstream>
#include "overlay_trigger.h"
#include "overlay_model.h"
#include "overlay_style.h"

static int fails = 0, runs = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)
using namespace EternalOS;

static void test_json() {
    auto v = ParseJson(R"({"a":[1,2.5,{"b":"xé\n"}],"t":true,"n":null, "s":"q\"z"})");
    CHECK(v && v->t == JVal::T::Obj);
    CHECK(v->Get("a")->a.size() == 3 && v->Get("a")->a[2].Str("b") == "x\xC3\xA9\n");
    CHECK(v->Bool("t") && v->Str("s") == "q\"z" && !v->Get("missing"));
    CHECK(!ParseJson("{\"a\":") && !ParseJson("{} x") && !ParseJson("[1,]") && !ParseJson(""));
    CHECK(!ParseJson(std::string(100, '[')));  // depth guard
}

static void test_trigger() {
    ToggleWatcher w;
    CHECK(w.Feed(5) == 0);                    // the first reading is a baseline: presses from before we looked are not replayed
    CHECK(w.Feed(5) == 0 && w.Feed(6) == 1);  // a press toggles once
    CHECK(w.Feed(6) == 0);                    // and only once
    CHECK(w.Feed(8) == 0 && w.Feed(9) == 1);  // two presses between polls cancel out, one more toggles
    CHECK(w.Feed(2) == 0 && w.Feed(3) == 1);  // sysbridge restarted (counter went back): rebaseline, then count again
    // disabled: nothing fires, and the swallowed presses are not replayed on enabling
    w.SetEnabled(false);
    CHECK(w.Feed(4) == 0 && w.Feed(5) == 0);
    w.SetEnabled(true);
    CHECK(w.Feed(5) == 0 && w.Feed(6) == 1);
    CHECK(w.Enabled());
}

static std::string ReadFile(const char* p) {
    std::ifstream f(p);
    std::stringstream ss;
    ss << f.rdbuf();
    return ss.str();
}

static bool HasEffect(const std::vector<Effect>& e, Effect::Type t, const std::string& id = {}) {
    for (const auto& x : e)
        if (x.type == t && (id.empty() || x.id == id || x.key == id || x.cmd == id))
            return true;
    return false;
}

static void test_model(const char* fixture) {
    auto rs = ParseRows(ReadFile(fixture));
    CHECK(rs.has_value());
    if (!rs)
        return;
    CHECK(rs->rows.front().id == "resume" && rs->rows.back().id == "home.return");
    OverlayModel m;
    m.SetRows(*rs);
    m.SetValue("display.brightness", "100");
    m.SetValue("audio.volume", "60");
    m.SetValue("screen.top.mode", "original");
    m.SetValue("gfx.resolution", "auto");
    m.SetValue("screen.swap", "false");
    m.SetValue("wifi.enable", "true");
    const int n = static_cast<int>(m.Rows().size());
    CHECK(n == 13 && m.PageCount() == 4 && m.PageRows().size() == 4);
    CHECK(OverlayModel::Pages(6).size() == 2 && OverlayModel::Pages(6)[0].second == 3);   // the mockup's 3+3 rule
    // row ids in order: resume, save, load, fast, screenshot, brightness, volume, mode, res, swap, wifi, sleep, home
    auto idx = [&](const char* id) { for (int i = 0; i < n; ++i) if (m.Rows()[i].id == id) return i; return -1; };

    // navigation: down crosses pages, up comes back; left/right change page on a plain row
    for (int i = 0; i < 4; ++i) m.Press(Input::Down);
    CHECK(m.Page() == 1 && m.Focus() == 0);
    m.Press(Input::Up);
    CHECK(m.Page() == 0 && m.Focus() == 3);
    m.Press(Input::Right);
    CHECK(m.Page() == 1);
    m.Press(Input::Left);
    CHECK(m.Page() == 0);

    // B closes; A on Resume closes
    CHECK(HasEffect(m.Press(Input::B), Effect::Type::Close));
    m.Reset();
    CHECK(HasEffect(m.Press(Input::A), Effect::Type::Close));

    // Load state is greyed with nothing saved, and does nothing
    const Row& load = m.Rows()[idx("state.load")];
    CHECK(!m.Disabled(load).empty());
    m.TapRow(idx("state.load"));
    CHECK(m.GetMode() == OverlayModel::Mode::Rows);
    m.SetSlots({{false, ""}, {true, "Today 14:05"}, {false, ""}});
    CHECK(m.Disabled(load).empty());

    // save into an empty slot: pick it, A, effect; into a used slot: confirm first
    m.TapRow(idx("state.save"));
    CHECK(m.GetMode() == OverlayModel::Mode::Slots);
    auto e = m.Press(Input::A);
    CHECK(e.size() == 1 && e[0].id == "state.save" && e[0].slot == 1 && m.GetMode() == OverlayModel::Mode::Rows);
    m.TapRow(idx("state.save"));
    m.TapOption(1);
    CHECK(m.Press(Input::A).empty() && m.GetMode() == OverlayModel::Mode::Modal);
    CHECK(m.Press(Input::B).empty() && m.GetMode() == OverlayModel::Mode::Slots);     // cancel goes back to the slots
    e = m.Press(Input::A);
    e = m.Press(Input::A);
    CHECK(e.size() == 1 && e[0].id == "state.save" && e[0].slot == 2 && m.GetMode() == OverlayModel::Mode::Rows);
    // load: an empty slot is refused, a used one loads then closes
    m.TapRow(idx("state.load"));
    CHECK(m.Describe() == "Slot 2 \xC2\xB7 Today 14:05");                              // opens on the first used slot
    m.TapOption(0);
    m.Press(Input::A);
    CHECK(m.GetMode() == OverlayModel::Mode::Modal && m.ModalText() == "This slot is empty." && !m.ModalCancellable());
    m.Press(Input::A);
    CHECK(m.GetMode() == OverlayModel::Mode::Slots);
    m.TapOption(1);
    m.Press(Input::A);
    e = m.Press(Input::A);
    CHECK(e.size() == 2 && e[0].id == "state.load" && e[0].slot == 2 && e[1].type == Effect::Type::Close);

    // fast forward toggles natively
    m.TapPage(0);
    e = m.TapRow(idx("fast.forward"));
    CHECK(e.size() == 1 && e[0].type == Effect::Type::Native && e[0].id == "fast.forward" && e[0].json == "true");
    CHECK(m.ValueText(m.Rows()[idx("fast.forward")]) == "ON");
    CHECK(HasEffect(m.TapRow(idx("fast.forward")), Effect::Type::Native, "fast.forward") && m.Value("fast.forward") == "false");

    // sliders: brightness 1..100 in 5 levels, volume 0..100; plus/minus tap and left/right
    const Row& br = m.Rows()[idx("display.brightness")];
    const Row& vo = m.Rows()[idx("audio.volume")];
    CHECK(m.Level(br) == 5 && m.LevelValue(br, 1) == 1 && m.LevelValue(br, 5) == 100);
    CHECK(m.Level(vo) == 3 && m.LevelValue(vo, 0) == 0 && m.LevelValue(vo, 5) == 100);
    for (int l = 1; l <= 5; ++l) { m.SetValue("display.brightness", std::to_string(m.LevelValue(br, l))); CHECK(m.Level(br) == l); }
    m.SetValue("display.brightness", "100");
    m.TapPage(1);
    e = m.TapRow(idx("display.brightness"), -1);
    CHECK(e.size() == 1 && e[0].type == Effect::Type::SetKey && e[0].key == "display.brightness" && e[0].json == "75");
    e = m.TapRow(idx("display.brightness"), +1);
    CHECK(e[0].json == "100");
    e = m.TapRow(idx("display.brightness"), +1);
    CHECK(e[0].json == "100");                                           // clamped
    m.SetValue("audio.volume", "0");
    CHECK(m.TapRow(idx("audio.volume"), -1)[0].json == "0");             // volume reaches 0, brightness never does
    for (int i = 0; i < 6; ++i) e = m.TapRow(idx("display.brightness"), -1);
    CHECK(e[0].json == "1");

    // choice: screen mode writes both screens' keys
    m.TapRow(idx("screen.mode"));
    CHECK(m.GetMode() == OverlayModel::Mode::Choice && m.Active()->id == "screen.mode");
    m.Press(Input::Down);
    e = m.Press(Input::A);
    CHECK(e.size() == 2 && e[0].key == "screen.top.mode" && e[1].key == "screen.bottom.mode" && e[0].json == "\"fill\"");
    CHECK(m.ValueText(m.Rows()[idx("screen.mode")]) == "Fill");
    m.TapPage(2);
    m.TapRow(idx("gfx.resolution"));
    m.TapOption(3);
    CHECK(m.Press(Input::A)[0].json == "\"3x\"");
    m.TapRow(idx("gfx.resolution"));
    CHECK(m.Press(Input::B).empty() && m.GetMode() == OverlayModel::Mode::Rows);   // B cancels the list, not the overlay

    // toggles: setting (swap), command (wifi)
    m.TapPage(2);
    e = m.TapRow(idx("screen.swap"));
    CHECK(e.size() == 1 && e[0].type == Effect::Type::SetKey && e[0].key == "screen.swap" && e[0].json == "true");
    e = m.TapRow(idx("wifi.enable"));
    CHECK(e.size() == 1 && e[0].type == Effect::Type::SbCmd && e[0].cmd == "wifi.enable" && e[0].arg == "enabled" && e[0].json == "false");
    CHECK(m.ValueText(m.Rows()[idx("wifi.enable")]) == "OFF");
    // sleep: a plain command
    e = m.TapRow(idx("power.sleep"));
    CHECK(e.size() == 1 && e[0].type == Effect::Type::SbCmd && e[0].cmd == "power.sleep");

    // Return to HOME asks first and is handled by the overlay itself
    m.TapPage(3);
    CHECK(m.TapRow(idx("home.return")).empty() && m.GetMode() == OverlayModel::Mode::Modal);
    CHECK(m.Press(Input::B).empty() && m.GetMode() == OverlayModel::Mode::Rows);
    m.TapRow(idx("home.return"));
    e = m.Press(Input::A);
    CHECK(e.size() == 1 && e[0].type == Effect::Type::Native && e[0].id == "home.return");
    // no row opens the full settings applet
    for (const auto& r : m.Rows()) CHECK(r.id.find("settings") == std::string::npos && r.cmd.find("settings") == std::string::npos);

    // a bad reply is refused
    CHECK(!ParseRows("{\"v\":1,\"ok\":false,\"error\":\"unavailable\"}") && !ParseRows("nonsense"));
}

static void test_style() {
    const Style& s = Style3ds();
    CHECK(s.topW == 400 && s.botW == 320 && s.topH == 240 && s.botH == 240);
    CHECK(s.palette(true).bg.r == 0x0C && s.palette(false).bg.r == 0xF4 && s.palette(true).violet.r == 0x8B);
    CHECK(!s.sounds && s.rowX + s.rowW <= s.botW);
}

int main(int argc, char** argv) {
    test_json();
    test_trigger();
    test_model(argc > 1 ? argv[1] : "overlay_rows.json");
    test_style();
    std::printf("overlay_test: %d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}

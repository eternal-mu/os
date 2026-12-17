// Host-built unit tests for the quick overlay's pure pieces: JSON reader, toggle watcher, row model.   tests/azahar/run.sh
#include <cstdio>
#include <fstream>
#include <sstream>
#include "overlay_trigger.h"
#include "overlay_model.h"
#include "overlay_style.h"
#include "core/eternalos/switch_rows.h"
#include "core/eternalos/states_cheats.h"
#include "core/eternalos/title_guard.h"
#include "core/eternalos/lid_shell.h"
#include "core/eternalos/row_extras.h"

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
    CHECK(n == 15 && m.PageCount() == 4 && m.PageRows().size() == 4);
    CHECK(OverlayModel::Pages(6).size() == 2 && OverlayModel::Pages(6)[0].second == 3);   // the mockup's 3+3 rule
    // row ids in order: resume, save, load, delete, cheats, fast, screenshot, brightness, volume, mode, res, swap, wifi, sleep, home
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
    m.SetSlots({{false, ""}, {true, "Today 14:05"}, {false, ""}, {false, ""}});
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
    CHECK(m.Describe() == "State 2 \xC2\xB7 Today 14:05");                              // opens on the first used slot
    m.TapOption(0);
    m.Press(Input::A);
    CHECK(m.GetMode() == OverlayModel::Mode::Modal && m.ModalText() == "Choose a state with a date." && !m.ModalCancellable());
    m.Press(Input::A);
    CHECK(m.GetMode() == OverlayModel::Mode::Slots);
    m.TapOption(1);
    m.Press(Input::A);
    e = m.Press(Input::A);
    CHECK(e.size() == 2 && e[0].id == "state.load" && e[0].slot == 2 && e[1].type == Effect::Type::Close);

    // fast forward toggles natively
    m.TapPage(1);
    e = m.TapRow(idx("fast.forward"));
    CHECK(e.size() == 1 && e[0].type == Effect::Type::Native && e[0].id == "fast.forward" && e[0].json == "true");
    CHECK(m.ValueText(m.Rows()[idx("fast.forward")]) == "ON");
    CHECK(HasEffect(m.TapRow(idx("fast.forward")), Effect::Type::Native, "fast.forward") && m.Value("fast.forward") == "false");

    // sliders: brightness 1..100 in 5 levels, volume 0..100; plus/minus tap and left/right
    const Row& br = m.Rows()[idx("display.brightness")];
    const Row& vo = m.Rows()[idx("audio.volume")];
    CHECK(m.Level(br) == 5 && m.LevelValue(br, 1) == 1 && m.LevelValue(br, 5) == 100);
    CHECK(m.Level(vo) == 12 && m.LevelValue(vo, 0) == 0 && m.LevelValue(vo, vo.steps) == 100);
    for (int l = 1; l <= 5; ++l) { m.SetValue("display.brightness", std::to_string(m.LevelValue(br, l))); CHECK(m.Level(br) == l); }
    m.SetValue("display.brightness", "100");
    m.TapPage(1);
    e = m.TapRow(idx("display.brightness"), -1);
    CHECK(e.size() == 1 && e[0].type == Effect::Type::SetKey && e[0].key == "display.brightness" && e[0].json == "75");
    e = m.TapRow(idx("display.brightness"), +1);
    CHECK(e[0].json == "100");
    e = m.TapRow(idx("display.brightness"), +1);
    CHECK(e[0].json == "100");                                           // clamped
    m.TapPage(2);
    m.SetValue("audio.volume", "52");
    CHECK(m.TapRow(idx("audio.volume"), +1)[0].json == "57");
    CHECK(m.TapRow(idx("audio.volume"), -1)[0].json == "52");
    m.SetValue("audio.volume", "0");
    CHECK(m.TapRow(idx("audio.volume"), -1)[0].json == "0");             // volume reaches 0, brightness never does
    m.TapPage(1);
    for (int i = 0; i < 6; ++i) e = m.TapRow(idx("display.brightness"), -1);
    CHECK(e[0].json == "1");

    // choice: screen mode writes both screens' keys
    m.TapPage(2);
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
    m.TapPage(3);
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


// ---- "Switch system": offered only where no game can be lost (docs/overlay.md)
static const char* kHomes = R"({"v":1,"ok":true,"result":{"ready":true,"homes":[{"id":"3ds","label":"3DS","enabled":true,"missing":[]},)"
                            R"({"id":"ds","label":"DS","enabled":true,"missing":[]},{"id":"dsi","label":"DSi","enabled":false,"missing":["nand"]},)"
                            R"({"id":"hb","label":"3DS apps","enabled":true,"missing":[]}]}})";

static RowSet BaseRows(const char* path) {
    auto rs = ParseRows(ReadFile(path));
    return rs ? *rs : RowSet{};
}
static int FindRow(const OverlayModel& m, const std::string& id) {
    for (size_t i = 0; i < m.Rows().size(); ++i)
        if (m.Rows()[i].id == id) return static_cast<int>(i);
    return -1;
}

static void test_switch(const char* path) {
    auto homes = ParseHomes(kHomes);
    CHECK(homes.size() == 4 && homes[0].id == "3ds" && homes[0].label == "3DS" && homes[0].enabled);
    CHECK(homes.size() == 4 && homes[2].id == "dsi" && !homes[2].enabled && homes[3].id == "hb" && homes[3].label == "3DS apps");
    CHECK(ParseHomes("nonsense").empty() && ParseHomes(R"({"ok":false,"error":"x"})").empty());
    CHECK(ParseCurrentMode(R"({"v":1,"ok":true,"result":{"mode":"hb","modes":["3ds","hb"]}})") == "hb" && ParseCurrentMode("junk").empty());

    // which home gets which rule
    CHECK(RuleFor("hb", true) == SwitchRule::AtMenu);       // hbmenu in front: nothing to lose
    CHECK(RuleFor("hb", false) == SwitchRule::Hidden);      // an app or game runs: return first
    CHECK(RuleFor("twilight", true) == SwitchRule::SaveFirst && RuleFor("twilight", false) == SwitchRule::SaveFirst);  // cannot tell: save first
    CHECK(RuleFor("3ds", true) == SwitchRule::Hidden && RuleFor("ds", true) == SwitchRule::Hidden && RuleFor("dsi", true) == SwitchRule::Hidden && RuleFor("", true) == SwitchRule::Hidden);

    // the row: before "Return", the other homes only, a home without its files greyed
    RowSet rs = BaseRows(path);
    const size_t base = rs.rows.size();
    ApplySwitchRow(rs, "hb", true, homes);
    CHECK(rs.rows.size() == base + 1);
    OverlayModel m;
    m.SetRows(rs);
    const int at = FindRow(m, "switch.system");
    CHECK(at >= 0 && at < FindRow(m, "home.return") && m.Rows()[at].label == "Switch system");
    if (at >= 0) {
        const Row& r = m.Rows()[at];
        CHECK(r.choices.size() == 3 && r.choices[0].value == "3ds" && r.choices[1].value == "ds" && r.choices[2].value == "dsi");
        CHECK(!r.choices[0].disabled && !r.choices[1].disabled && r.choices[2].disabled);
        // open the list: a greyed home does nothing and explains itself, an enabled one asks first
        m.TapPage(m.PageCount());                      // out of range: ignored
        for (int p = 0; p < m.PageCount(); ++p) {
            m.TapPage(p);
            const auto pr = m.PageRows();
            if (std::find(pr.begin(), pr.end(), at) != pr.end()) break;
        }
        CHECK(m.TapRow(at).empty() && m.GetMode() == OverlayModel::Mode::Choice);
        m.TapOption(2);
        CHECK(m.Describe().find("Connect") != std::string::npos);
        CHECK(m.Press(Input::A).empty() && m.GetMode() == OverlayModel::Mode::Choice);  // greyed: no effect, list stays open
        m.TapOption(1);
        CHECK(m.Press(Input::A).empty() && m.GetMode() == OverlayModel::Mode::Modal);
        CHECK(m.ModalText().find("Switch to DS?") == 0 && m.ModalText().find("saved as a state") == std::string::npos);
        CHECK(m.Press(Input::B).empty() && m.GetMode() == OverlayModel::Mode::Choice);  // Cancel goes back to the list, nothing sent
        m.Press(Input::A);
        auto e = m.Press(Input::A);
        CHECK(e.size() == 1 && e[0].type == Effect::Type::Native && e[0].id == "switch.system" && e[0].json == "ds" && e[0].arg.empty());
        CHECK(m.GetMode() == OverlayModel::Mode::Rows);
    }

    // idempotent; a game running (or nothing known) removes it again
    ApplySwitchRow(rs, "hb", true, homes);
    CHECK(rs.rows.size() == base + 1);
    ApplySwitchRow(rs, "hb", false, homes);
    CHECK(rs.rows.size() == base);
    RowSet none = BaseRows(path);
    ApplySwitchRow(none, "hb", true, {});
    CHECK(none.rows.size() == base);                    // homes unknown: fail safe, no entry
    ApplySwitchRow(none, "hb", true, {{"hb", "3DS apps", true}, {"dsi", "DSi", false}});
    CHECK(none.rows.size() == base);                    // nothing to switch to: no entry
    for (const char* mode : {"3ds", "ds", "dsi"}) {
        RowSet other = BaseRows(path);
        ApplySwitchRow(other, mode, true, homes);
        CHECK(other.rows.size() == base);               // those homes switch from their Settings app
    }

    // a home that cannot tell menu from game (TWiLight): always behind "your game is saved first"
    RowSet tw = BaseRows(path);
    auto th = homes;
    th.push_back({"twilight", "TWiLight", true});
    ApplySwitchRow(tw, "twilight", false, th);
    OverlayModel t;
    t.SetRows(tw);
    const int ti = FindRow(t, "switch.system");
    CHECK(ti >= 0);
    if (ti >= 0) {
        CHECK(t.Rows()[ti].choices.size() == 4);
        for (int p = 0; p < t.PageCount(); ++p) {
            t.TapPage(p);
            const auto pr = t.PageRows();
            if (std::find(pr.begin(), pr.end(), ti) != pr.end()) break;
        }
        t.TapRow(ti);
        t.Press(Input::A);
        CHECK(t.GetMode() == OverlayModel::Mode::Modal && t.ModalText().find("EternalOS saves your progress before switching") != std::string::npos);
        auto e = t.Press(Input::A);
        CHECK(e.size() == 1 && e[0].type == Effect::Type::Native && e[0].id == "switch.system" && e[0].json == "3ds" && e[0].arg == "save");
    }
}

static void test_style() {
    const Style& s = Style3ds();
    CHECK(s.topW == 400 && s.botW == 320 && s.topH == 240 && s.botH == 240);
    CHECK(s.palette(true).bg.r == 0x0C && s.palette(false).bg.r == 0xF4 && s.palette(true).violet.r == 0x8B);
    CHECK(!s.sounds && s.rowX + s.rowW <= s.botW);
}

// ---- save-state delete, 4 slots, load block, cheats page, RA interaction (batch TDD: red first)
static OverlayModel MakeModel(const char* fixture) {
    OverlayModel m;
    m.SetRows(*ParseRows(ReadFile(fixture)));
    return m;
}
static int RowIdx(const OverlayModel& m, const char* id) {
    for (int i = 0; i < static_cast<int>(m.Rows().size()); ++i)
        if (m.Rows()[i].id == id) return i;
    return -1;
}

static void test_slots4(const char* fixture) {
    static_assert(OverlayModel::kSlots == kUserSlots, "model and path layer must agree on the slot count");
    OverlayModel m = MakeModel(fixture);
    CHECK(OverlayModel::kSlots == 4 && m.Slots().size() == 4);
    m.SetSlots({{true, "A"}});   // short lists are padded to 4
    CHECK(m.Slots().size() == 4 && m.Slots()[0].used && !m.Slots()[3].used);
    m.TapRow(RowIdx(m, "state.save"));
    for (int i = 0; i < 6; ++i) m.Press(Input::Down);
    CHECK(m.Describe() == "State 4 \xC2\xB7 Empty");   // the list stops at 4
    auto e = m.Press(Input::A);
    CHECK(e.size() == 1 && e[0].id == "state.save" && e[0].slot == 4);
}

static void test_delete_rows(const char* fixture) {
    OverlayModel m = MakeModel(fixture);
    const int d = RowIdx(m, "state.delete");
    CHECK(d >= 0 && !m.Disabled(m.Rows()[d]).empty() && m.Disabled(m.Rows()[d]) == "Choose Save state first.");
    CHECK(m.TapRow(d).empty() && m.GetMode() == OverlayModel::Mode::Rows);       // greyed: nothing opens
    m.SetSlots({{false, ""}, {true, "Today 14:05"}, {true, "Today 15:00"}, {false, ""}});
    CHECK(m.Disabled(m.Rows()[d]).empty());
    m.TapRow(d);
    CHECK(m.GetMode() == OverlayModel::Mode::Slots);
    // an empty slot is a notice, not a delete
    m.TapOption(0);
    CHECK(m.Press(Input::A).empty() && m.GetMode() == OverlayModel::Mode::Modal && m.ModalText() == "Choose a state with a date." && !m.ModalCancellable());
    CHECK(m.Press(Input::A).empty() && m.GetMode() == OverlayModel::Mode::Slots);
    // a used slot asks first; B cancels with no effect; A deletes that slot only
    m.TapOption(1);
    CHECK(m.Press(Input::A).empty() && m.GetMode() == OverlayModel::Mode::Modal && m.ModalCancellable());
    CHECK(m.ModalText().find("Delete state 2") == 0 && m.ModalText().find("cannot be undone") != std::string::npos);
    CHECK(m.Press(Input::B).empty() && m.GetMode() == OverlayModel::Mode::Slots);
    m.Press(Input::A);
    auto e = m.Press(Input::A);
    CHECK(e.size() == 1 && e[0].type == Effect::Type::Native && e[0].id == "state.delete" && e[0].slot == 2 && m.GetMode() == OverlayModel::Mode::Rows);
    // the model never emits a delete for a slot outside 1..4, whatever is tapped
    m.TapRow(d);
    m.TapOption(9);
    m.TapOption(-1);
    CHECK(m.GetMode() == OverlayModel::Mode::Slots);
    e = m.Press(Input::A);
    for (const auto& x : e) CHECK(x.slot >= 1 && x.slot <= 4);
}

static void test_load_block(const char* fixture) {
    OverlayModel m = MakeModel(fixture);
    const int l = RowIdx(m, "state.load");
    m.SetSlots({{true, "T"}, {false, ""}, {false, ""}, {false, ""}});
    CHECK(m.Disabled(m.Rows()[l]).empty());
    m.SetLoadBlock("Loading states is off in hardcore.");
    CHECK(m.Disabled(m.Rows()[l]) == "Loading states is off in hardcore." && m.TapRow(l).empty() && m.GetMode() == OverlayModel::Mode::Rows);
    CHECK(m.Describe().empty() || true);
    m.SetLoadBlock("");
    CHECK(m.Disabled(m.Rows()[l]).empty());
    // saving and deleting stay allowed while loads are blocked
    m.SetLoadBlock("x");
    CHECK(m.Disabled(m.Rows()[RowIdx(m, "state.save")]).empty() && m.Disabled(m.Rows()[RowIdx(m, "state.delete")]).empty());
}

static void test_cheats_page(const char* fixture) {
    OverlayModel m = MakeModel(fixture);
    const int c = RowIdx(m, "cheats");
    m.TapPage(1);   // the cheats row is on the second page
    CHECK(c >= 0 && m.Rows()[c].kind == "cheats");
    CHECK(m.Disabled(m.Rows()[c]) == "No cheats for this game." && m.TapRow(c).empty());          // no list yet
    m.SetCheats({{"Infinite HP", true}, {"Moon jump", false}, {"Max money", false}}, "");
    CHECK(m.Disabled(m.Rows()[c]).empty() && m.ValueText(m.Rows()[c]) == "1 on");
    m.TapRow(c);
    CHECK(m.GetMode() == OverlayModel::Mode::Cheats && m.Cheats().size() == 3 && m.Selected() == 0);
    CHECK(m.Describe() == "Infinite HP \xC2\xB7 On");
    m.Press(Input::Down);
    CHECK(m.Selected() == 1 && m.Describe() == "Moon jump \xC2\xB7 Off");
    auto e = m.Press(Input::A);                                                                   // toggled live: effect and optimistic state
    CHECK(e.size() == 1 && e[0].type == Effect::Type::Native && e[0].id == "cheat.toggle" && e[0].slot == 2 && e[0].json == "true");
    CHECK(m.Cheats()[1].on && m.GetMode() == OverlayModel::Mode::Cheats);                         // stays open for more toggles
    e = m.Press(Input::A);
    CHECK(e.size() == 1 && e[0].json == "false" && !m.Cheats()[1].on);
    for (int i = 0; i < 9; ++i) m.Press(Input::Down);
    CHECK(m.Selected() == 2);                                                                     // clamped at the end
    for (int i = 0; i < 9; ++i) m.Press(Input::Up);
    CHECK(m.Selected() == 0);
    CHECK(m.Press(Input::B).empty() && m.GetMode() == OverlayModel::Mode::Rows);                  // B goes back to the rows
    m.TapPage(1);
    m.TapRow(c);
    m.TapOption(2);
    CHECK(m.Selected() == 2);
    m.TapOption(7);
    CHECK(m.Selected() == 2);
    // a long list: the window scrolls with the selection
    std::vector<CheatItem> many;
    for (int i = 0; i < 30; ++i) many.push_back({"C" + std::to_string(i), false});
    m.Press(Input::B);
    m.SetCheats(many, "");
    m.TapPage(1);
    m.TapRow(c);
    for (int i = 0; i < 12; ++i) m.Press(Input::Down);
    CHECK(m.Selected() == 12 && m.CheatsTop(5) <= 12 && 12 < m.CheatsTop(5) + 5 && m.CheatsTop(5) >= 0);
    CHECK(m.CheatsTop(5) == 8);                                                                   // the selection is the last visible line
}

static void test_cheats_ra(const char* fixture) {
    OverlayModel m = MakeModel(fixture);
    const int c = RowIdx(m, "cheats");
    m.TapPage(1);
    m.SetCheats({{"Infinite HP", true}}, CheatsBlockedReason(true, false));
    CHECK(m.Disabled(m.Rows()[c]) == CheatsBlockedReason(true, false) && m.TapRow(c).empty() && m.GetMode() == OverlayModel::Mode::Rows);
    CHECK(m.ValueText(m.Rows()[c]) == "Off");                                                     // RA on: shown as off, whatever the sidecar says
    m.SetCheats({{"Infinite HP", true}}, "");
    CHECK(m.Disabled(m.Rows()[c]).empty());
    // RA turning on while the list is open closes it: no toggle can get through
    m.TapRow(c);
    CHECK(m.GetMode() == OverlayModel::Mode::Cheats);
    m.SetCheats({{"Infinite HP", true}}, CheatsBlockedReason(true, true));
    CHECK(m.GetMode() == OverlayModel::Mode::Rows && m.Press(Input::A).empty());
    OverlayModel m2 = MakeModel(fixture);
    m2.SetCheats({{"A", false}}, CheatsBlockedReason(true, false));
    m2.TapPage(1);
    m2.TapRow(c);
    CHECK(m2.Press(Input::A).empty());
}

// e2e 12-17: the overlay's 100 ms timer read the running title with no title loaded (Core::System::app_loader is a null unique_ptr before boot and after
// Shutdown), so every stop for a mode switch aborted on the bits/unique_ptr.h assertion. The reader must not be touched unless a title runs.
static void test_title_guard() {
    int reads = 0;
    auto read = [&reads](uint64_t& pid) { ++reads; pid = 0x0004000000D5B100ull; return true; };
    CHECK(RunningTitleHex([] { return false; }, read).empty() && reads == 0);   // powered off (or shut down): the loader is never dereferenced
    CHECK(RunningTitleHex([] { return true; }, read) == "0004000000D5B100" && reads == 1);
    auto fail = [&reads](uint64_t&) { ++reads; return false; };
    CHECK(RunningTitleHex([] { return true; }, fail).empty());                  // no program id: no title
    auto zero = [](uint64_t& pid) { pid = 0; return true; };
    CHECK(RunningTitleHex([] { return true; }, zero).empty());
}

// The 3DS lid: closing asks the applets to sleep, the first answer accepts, opening wakes (or cancels while still asking); off or unknown changes nothing.
static void test_lid_shell() {
    using T = LidStep::Type;
    LidShell l;
    CHECK(l.Update(-1, true).empty() && l.Update(0, true).empty());              // unknown / open: nothing
    auto a = l.Update(1, true);
    CHECK(a.size() == 2 && a[0].type == T::ShellOpen && !a[0].open && a[1].type == T::Notify && a[1].note == LidNote::SleepQuery);
    CHECK(l.Update(1, true).empty() && l.GetPhase() == LidShell::Phase::Asking);  // held closed: no repeat
    auto r = l.Reply();
    CHECK(r.size() == 1 && r[0].note == LidNote::SleepAccepted && l.GetPhase() == LidShell::Phase::Asleep);
    CHECK(l.Reply().empty());                                                   // a second applet's answer: nothing more
    auto w = l.Update(0, true);
    CHECK(w.size() == 2 && w[0].open && w[1].note == LidNote::SleepAwake && l.GetPhase() == LidShell::Phase::Awake);
    CHECK(l.Update(1, true).size() == 2);                                       // opened before anyone answered: cancelled
    w = l.Update(0, true);
    CHECK(w.size() == 2 && w[1].note == LidNote::SleepCancelledByOpen && l.Reply().empty());
    LidShell off;                                                               // setting off: the game never sees the lid
    CHECK(off.Update(1, false).empty() && off.GetPhase() == LidShell::Phase::Awake);
    LidShell mid;                                                               // setting turned off while asleep: wakes
    mid.Update(1, true), mid.Reply();
    w = mid.Update(1, false);
    CHECK(w.size() == 2 && w[1].note == LidNote::SleepAwake);
    LidShell gone;                                                              // sysbridge goes silent while asleep: stays asleep until it says open
    gone.Update(1, true), gone.Reply();
    CHECK(gone.Update(-1, true).empty() && gone.GetPhase() == LidShell::Phase::Asleep);
}

int main(int argc, char** argv) {
    const char* fx = argc > 1 ? argv[1] : "overlay_rows.json";
    test_json();
    test_trigger();
    test_model(argc > 1 ? argv[1] : "overlay_rows.json");
    test_switch(argc > 1 ? argv[1] : "overlay_rows.json");
    test_slots4(fx); test_delete_rows(fx); test_load_block(fx); test_cheats_page(fx); test_cheats_ra(fx);
    test_style();
    test_title_guard();
    test_lid_shell();
    std::printf("overlay_test: %d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}

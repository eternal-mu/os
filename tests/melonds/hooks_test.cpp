// Host-built unit tests for the pure melonDS-patch pieces: mailbox codec, hardware maps, control parser, DS rows.   tests/melonds/run.sh
#include <cstdio>
#include <fstream>
#include <sstream>
#include <vector>
#include "ctl.h"
#include "ds_rows.h"
#include "core/eternalos/switch_rows.h"
#include "hw_map.h"
#include "mailbox.h"
#include "mailbox_guest.h" // the guest half the applets use (settings-app/nds/source/transport_melonds.c), run here against the real host Port

static int fails = 0, runs = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)
using namespace EternalOS;
using namespace EternalOS::Mailbox;

// the guest side, written the way mailbox_guest.h does it
static void guest_init(std::vector<uint8_t>& ram, size_t at, uint32_t rc = 256, uint32_t pc = 1024) {
    uint8_t* h = ram.data() + at;
    Wr32(h + oVersion, 1), Wr32(h + oReqCap, rc), Wr32(h + oRepCap, pc);
    std::memcpy(h, kMagic, 8);
}
static void guest_send(std::vector<uint8_t>& ram, size_t at, const std::string& s) {
    uint8_t* h = ram.data() + at;
    std::memcpy(h + kHeaderSize, s.data(), s.size()), h[kHeaderSize + s.size()] = 0;
    Wr32(h + oReqLen, static_cast<uint32_t>(s.size()));
    Wr32(h + oReqSeq, Rd32(h + oReqSeq) + 1);
}
static bool guest_done(const std::vector<uint8_t>& ram, size_t at) { return Rd32(&ram[at + oRepSeq]) == Rd32(&ram[at + oReqSeq]); }
static std::string guest_reply(const std::vector<uint8_t>& ram, size_t at, uint32_t rc) {
    return std::string(reinterpret_cast<const char*>(&ram[at + kHeaderSize + rc]), Rd32(&ram[at + oRepLen]));
}

// The applet's real guest code (eternalos_mbx_init / eternalos_mbx_roundtrip) against the host Port, one "frame" per wait() call, the way the emulator pumps it.
struct Frame {
    std::vector<uint8_t>* ram;
    Port* port;
    std::string (*answer)(const std::string&);
    int frames = 0, drop_after = -1;
};
static int frame_wait(void* ctx) {
    auto* f = static_cast<Frame*>(ctx);
    std::string req;
    if (f->port && f->port->Poll(f->ram->data(), f->ram->size(), req)) f->port->Reply(f->ram->data(), f->ram->size(), f->answer(req));
    return ++f->frames != f->drop_after;
}
static void test_guest_transport() {
    std::vector<uint8_t> ram(4 << 20);
    auto* m = reinterpret_cast<eternalos_mailbox*>(ram.data() + 0x40000); // 16-aligned, anywhere in main RAM
    eternalos_mbx_init(m);
    Port p;
    Frame f{&ram, &p, [](const std::string& q) { return R"({"v":1,"ok":true,"echo":)" + std::to_string(q.size()) + "}"; }};
    char out[256];
    for (int i = 0; i < Port::kScanEvery + 1 && !p.Bound(); ++i) { std::string r; p.Poll(ram.data(), ram.size(), r); }
    CHECK(p.Bound() && p.Offset() == 0x40000); // bound by the guest's magic, written last
    const char* q1 = R"({"id":1,"cmd":"hello"})";
    CHECK(eternalos_mbx_roundtrip(m, q1, std::strlen(q1), out, sizeof out, frame_wait, &f) == 0 && std::string(out) == R"({"v":1,"ok":true,"echo":22})");
    CHECK(f.frames >= 1 && p.Served() == 1);
    const char* q2 = R"({"id":2,"cmd":"settings.set","key":"gfx.filter","value":"smooth"})"; // a second request: sequence numbers advance
    CHECK(eternalos_mbx_roundtrip(m, q2, std::strlen(q2), out, sizeof out, frame_wait, &f) == 0 && std::string(out).find("\"echo\":" + std::to_string(std::strlen(q2))) != std::string::npos);
    CHECK(p.Served() == 2);
    // a request longer than the block: refused by the guest before anything is sent
    std::string big(ETERNALOS_MBX_REQ_CAP, 'x');
    CHECK(eternalos_mbx_roundtrip(m, big.data(), big.size(), out, sizeof out, frame_wait, &f) == 1 && p.Served() == 2);
    // a reply that does not fit the caller's buffer: error, not a truncated line
    char tiny[8];
    CHECK(eternalos_mbx_roundtrip(m, q1, std::strlen(q1), tiny, sizeof tiny, frame_wait, &f) == 3);
    // the host never answers: the guest's wait() gives up (timeout)
    Frame dead{&ram, &p, f.answer};
    dead.drop_after = 3;
    dead.port = nullptr; // nothing serves the request
    CHECK(eternalos_mbx_roundtrip(m, q1, std::strlen(q1), out, sizeof out, frame_wait, &dead) == 2);
    // a reply bigger than rep_cap comes back as status 3 from the host
    Frame huge{&ram, &p, [](const std::string&) { return std::string(ETERNALOS_MBX_REP_CAP + 10, 'z'); }};
    CHECK(eternalos_mbx_roundtrip(m, q1, std::strlen(q1), out, sizeof out, frame_wait, &huge) == 3);
}

static void test_mailbox() {
    std::vector<uint8_t> ram(4 << 20);
    const size_t at = 0x12340; // 16-aligned
    Port p;
    std::string req;
    CHECK(!p.Poll(ram.data(), ram.size(), req) && !p.Bound()); // nothing there yet
    guest_init(ram, at);
    for (int i = 0; i < Port::kScanEvery + 1 && !p.Bound(); ++i) p.Poll(ram.data(), ram.size(), req); // rescans while unbound
    CHECK(p.Bound() && p.Offset() == at && req.empty());
    CHECK(!p.Poll(ram.data(), ram.size(), req)); // no request

    guest_send(ram, at, R"({"id":1,"cmd":"ping"})");
    CHECK(p.Poll(ram.data(), ram.size(), req) && req == R"({"id":1,"cmd":"ping"})" && p.Pending());
    CHECK(!p.Poll(ram.data(), ram.size(), req)); // already in flight: not forwarded twice
    CHECK(!guest_done(ram, at));                  // the guest still waits
    CHECK(p.Reply(ram.data(), ram.size(), R"({"v":1,"id":1,"ok":true,"result":{"pong":true}})"));
    CHECK(guest_done(ram, at) && guest_reply(ram, at, 256) == R"({"v":1,"id":1,"ok":true,"result":{"pong":true}})");
    CHECK(Rd32(&ram[at + oStatus]) == kOk && p.Served() == 1 && !p.Pending());
    CHECK(!p.Reply(ram.data(), ram.size(), "x")); // nothing pending

    guest_send(ram, at, "second");
    CHECK(p.Poll(ram.data(), ram.size(), req) && req == "second");
    CHECK(p.Reply(ram.data(), ram.size(), std::string(2000, 'z'))); // reply bigger than rep_cap: status, empty, still completes
    CHECK(guest_done(ram, at) && Rd32(&ram[at + oStatus]) == kRepTooBig && Rd32(&ram[at + oRepLen]) == 0);

    Wr32(&ram[at + oReqLen], 9999);
    Wr32(&ram[at + oReqSeq], Rd32(&ram[at + oReqSeq]) + 1); // request longer than req_cap
    CHECK(!p.Poll(ram.data(), ram.size(), req) && guest_done(ram, at) && Rd32(&ram[at + oStatus]) == kReqTooLong && p.Rejected() == 1);

    guest_send(ram, at, "third"); // guest reuses the block: header destroyed while a request is pending
    CHECK(p.Poll(ram.data(), ram.size(), req) && p.Pending());
    std::memset(&ram[at], 0, 8);
    CHECK(!p.Reply(ram.data(), ram.size(), "late") && !p.Bound() && !p.Pending());

    // bad headers are never bound: caps out of range, block runs past the end of RAM
    std::vector<uint8_t> r2(1 << 16);
    Port q;
    guest_init(r2, 0, 8, 1024);
    CHECK(!q.Find(r2.data(), r2.size()));
    guest_init(r2, 0, 256, 1 << 20);
    CHECK(!q.Find(r2.data(), r2.size()));
    std::memset(r2.data(), 0, 8);
    guest_init(r2, (1 << 16) - 128, 256, 1024);
    CHECK(!q.Find(r2.data(), r2.size()));
    std::memset(&r2[(1 << 16) - 128], 0, 8);
    guest_init(r2, 0x100, 256, 1024);
    CHECK(q.Find(r2.data(), r2.size()) && q.Offset() == 0x100);
}

static void test_maps() {
    CHECK(DsBatteryOkay(100) && DsBatteryOkay(11) && !DsBatteryOkay(10) && !DsBatteryOkay(0) && DsBatteryOkay(-1));
    CHECK(DsiBatteryLevel(5) == 0xF && DsiBatteryLevel(4) == 0xB && DsiBatteryLevel(3) == 0x7 && DsiBatteryLevel(2) == 0x3 &&
          DsiBatteryLevel(1) == 0x1 && DsiBatteryLevel(0) == 0 && DsiBatteryLevel(-3) == 0 && DsiBatteryLevel(9) == 0xF);
    for (int s = 0; s < 5; ++s) CHECK(BrightnessToStep(StepToBrightness(s)) == s); // one value: a guest step survives the round trip
    CHECK(BrightnessToStep(1) == 0 && BrightnessToStep(100) == 4 && BrightnessToStep(50) == 2 && BrightnessToStep(37) == 1);
    int prev = -1;
    for (int p = 1; p <= 100; ++p) {
        int s = BrightnessToStep(p);
        CHECK(s >= prev && s >= 0 && s <= 4); // monotonic
        prev = s;
    }
}

static void test_ctl() {
    CHECK(ParseCtl("lid closed").t == CtlCmd::T::Lid && ParseCtl("lid closed").arg == "closed" && ParseCtl("lid ajar").t == CtlCmd::T::Bad);
    CHECK(ParseCtl("power hold").t == CtlCmd::T::Power && ParseCtl("power sing").t == CtlCmd::T::Bad);
    CHECK(ParseCtl("state save 8").t == CtlCmd::T::StateSave && ParseCtl("state save 8").n == 8 && ParseCtl("state load 0").t == CtlCmd::T::StateLoad);
    CHECK(ParseCtl("state save 10").t == CtlCmd::T::Bad && ParseCtl("state wipe 1").t == CtlCmd::T::Bad && ParseCtl("state save").t == CtlCmd::T::Bad);
    CHECK(ParseCtl("overlay toggle").t == CtlCmd::T::Overlay && ParseCtl("ff on").arg == "on" && ParseCtl("status").t == CtlCmd::T::Status);
    CHECK(ParseCtl("hang 30").t == CtlCmd::T::Hang && ParseCtl("hang 30").n == 30 && ParseCtl("hang -1").t == CtlCmd::T::Bad && ParseCtl("hang 9999").t == CtlCmd::T::Bad);
    CHECK(ParseCtl("guestbright 3").t == CtlCmd::T::GuestBright && ParseCtl("guestbright 3").n == 3 && ParseCtl("guestbright 5").t == CtlCmd::T::Bad);
    CHECK(ParseCtl("ra hardcore on").t == CtlCmd::T::RaHardcore && ParseCtl("ra hardcore on").arg == "on" && ParseCtl("ra hardcore off").arg == "off");
    CHECK(ParseCtl("ra hardcore maybe").t == CtlCmd::T::Bad && ParseCtl("ra hardcore").t == CtlCmd::T::Bad && ParseCtl("ra fake").t == CtlCmd::T::RaFake && ParseCtl("ra login x y").t == CtlCmd::T::Bad);
    // local play (docs/local-play.md): LAN mode without the Qt dialogs
    {
        auto h = ParseCtl("lan host Ann 4");
        CHECK(h.t == CtlCmd::T::LanHost && h.arg == "Ann" && h.n == 4);
        auto j = ParseCtl("lan join 10.0.0.7 Ann_Lee");
        CHECK(j.t == CtlCmd::T::LanJoin && j.arg == "10.0.0.7" && j.arg2 == "Ann_Lee");
        CHECK(ParseCtl("lan leave").t == CtlCmd::T::LanLeave && ParseCtl("lan status").t == CtlCmd::T::LanStatus);
        CHECK(ParseCtl("lan host Ann 2").t == CtlCmd::T::LanHost && ParseCtl("lan host Ann 16").n == 16);
        for (const char* bad : {"lan", "lan host", "lan host Ann", "lan host Ann 1", "lan host Ann 17", "lan host Ann 4x", "lan host Ann 04x", "lan host Ann 4 extra",
                                "lan host A!n 4", "lan host Ann\x01 4", "lan host aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa 4", "lan join", "lan join 10.0.0.7",
                                "lan join evil.example.com Ann", "lan join 10.0.0 Ann", "lan join 300.1.1.1 Ann", "lan join 010.0.0.1 Ann", "lan join 1.2.3.4.5 Ann", "lan join 1..2.3 Ann", "lan join 10.0.0.7 Ann extra", "lan join ::1 Ann",
                                "lan join 10.0.0.7 A;n", "lan leave now", "lan status now", "lan wipe", "lan host x/y 4"})
            CHECK(ParseCtl(bad).t == CtlCmd::T::Bad);
        CHECK(LanStatusJson("host", 2, 4) == R"({"mode":"host","players":2,"max":4})");
        CHECK(LanStatusJson("off", 0, 0) == R"({"mode":"off","players":0,"max":0})");
        CHECK(LanStatusJson("client", 2, 4) == R"({"mode":"client","players":2,"max":4})");
        CHECK(LanStatusJson("bogus", 1, 1) == R"({"mode":"off","players":1,"max":1})"); // only the three known modes ever leave
    }
    CHECK(ParseCtl("").t == CtlCmd::T::Bad && ParseCtl("format disk").t == CtlCmd::T::Bad && ParseCtl("pause now").t == CtlCmd::T::Bad);
}

static void test_rows(const char* rows_json) {
    std::ifstream f(rows_json);
    std::stringstream ss;
    ss << f.rdbuf();
    auto rs = ParseRows(ss.str());
    CHECK(rs && rs->rows.size() == 15);
    if (!rs) return;
    AdaptRowsForDs(*rs, true);
    std::string ids;
    for (auto& r : rs->rows) ids += r.id + " ";
    CHECK(rs->rows.size() == 12 && ids.find("gfx.resolution") == std::string::npos && ids.find("screen.mode") == std::string::npos);
    CHECK(rs->rows[rs->rows.size() - 2].id == "settings.open" && rs->rows[rs->rows.size() - 2].cmd == "applet.open" && rs->rows[rs->rows.size() - 2].src == "cmd");
    CHECK(rs->rows.front().id == "resume" && rs->rows.back().id == "home.return" && rs->rows.back().label == "Return to DSi Menu");
    CHECK(rs->rows.back().confirm.find("Unsaved progress") != std::string::npos && rs->rows.back().confirm.find("HOME") == std::string::npos);
    auto ds = ParseRows(ss.str());
    AdaptRowsForDs(*ds, false);
    CHECK(ds->rows.back().label == "Return to menu");
    OverlayModel m;
    m.SetRows(*ds);
    m.Reset();
    CHECK(m.PageCount() == 3); // 12 rows in pages of four
    // the RetroAchievements progress row: absent without a summary, once with one (idempotent), before settings/home, shown but inert
    auto ra = ParseRows(ss.str());
    AdaptRowsForDs(*ra, false);
    const size_t before = ra->rows.size();
    ApplyRaRow(*ra, "");
    CHECK(ra->rows.size() == before);
    ApplyRaRow(*ra, "Achievements 3/12");
    ApplyRaRow(*ra, "Achievements 4/12");
    CHECK(ra->rows.size() == before + 1);
    size_t at = 0, n = 0;
    for (size_t i = 0; i < ra->rows.size(); ++i) if (ra->rows[i].id == "ra.progress") at = i, ++n;
    CHECK(n == 1 && ra->rows[at].label == "Achievements 4/12" && ra->rows.back().id == "home.return");
    ApplyRaRow(*ra, "");
    CHECK(ra->rows.size() == before);
}

// Switch system in the melonDS overlay: DS and DSi switch from their Settings app (no entry); a TWiLight home cannot tell its menu from a
// running game (nds-bootstrap runs inside the same melonDS), so it always asks "your game is saved first" and the frontend saves a state.
static void test_switch_row(const char* rows_json) {
    std::ifstream f(rows_json);
    std::stringstream ss;
    ss << f.rdbuf();
    const std::vector<Home> homes = {{"3ds", "3DS", true}, {"ds", "DS", true}, {"dsi", "DSi", true}, {"twilight", "TWiLight", true}};
    auto rows = [&](bool dsi) { auto rs = ParseRows(ss.str()); AdaptRowsForDs(*rs, dsi); return *rs; };
    for (const char* mode : {"ds", "dsi"}) {
        RowSet rs = rows(std::string(mode) == "dsi");
        const size_t n = rs.rows.size();
        ApplySwitchRow(rs, mode, true, homes);
        CHECK(rs.rows.size() == n);
    }
    RowSet rs = rows(true);
    const size_t n = rs.rows.size();
    ApplySwitchRow(rs, "twilight", true, homes);
    CHECK(rs.rows.size() == n + 1);
    int at = -1;
    for (size_t i = 0; i < rs.rows.size(); ++i)
        if (rs.rows[i].id == "switch.system") at = static_cast<int>(i);
    CHECK(at >= 0 && at + 1 < static_cast<int>(rs.rows.size()) && rs.rows[at + 1].id == "home.return");   // just before Return
    CHECK(at >= 0 && rs.rows[at].choices.size() == 3 && rs.rows[at].arg == "save");                          // every other home; save first
    ApplyReturnRow(rs, ReturnPlan{"Return to menu", false});   // the rows' other adapters keep working with it
    CHECK(rs.rows.size() == n + 1);
}

// Return to the origin home: the overlay's last row follows /run/eternalos/home.json (label, native) written by eternalos-mode.
static void test_return_row(const char* rows_json) {
    std::ifstream f(rows_json);
    std::stringstream ss;
    ss << f.rdbuf();
    auto base = [&](bool dsi) { auto rs = ParseRows(ss.str()); AdaptRowsForDs(*rs, dsi); return *rs; };
    auto last = [](const RowSet& r) { return r.rows.back(); };
    // no origin, or the DSi Menu in DSi mode: nothing changes, the emulator's own shortcut does it
    for (bool dsi : {false, true}) {
        RowSet rs = base(dsi);
        const Row before = last(rs);
        ApplyReturnRow(rs, ReturnPlan{});
        CHECK(last(rs).label == before.label && last(rs).src == "native" && last(rs).confirm == before.confirm);
    }
    RowSet dsi_menu = base(true);
    ApplyReturnRow(dsi_menu, ReturnPlan{"Return to DSi Menu", true});
    CHECK(last(dsi_menu).label == "Return to DSi Menu" && last(dsi_menu).src == "native" && last(dsi_menu).id == "home.return");
    // origin 3DS: the row asks sysbridge for mode.return, from DS and DSi, with the origin's label and a confirm that names it
    for (bool dsi : {false, true}) {
        RowSet rs = base(dsi);
        ApplyReturnRow(rs, ReturnPlan{"Return to HOME Menu", false});
        const Row r = last(rs);
        CHECK(r.id == "home.return" && r.label == "Return to HOME Menu" && r.src == "cmd" && r.cmd == "mode.return" && r.kind == "action");
        CHECK(r.confirm.rfind("Return to HOME Menu?", 0) == 0 && r.confirm.find("Unsaved progress") != std::string::npos);
        const std::string once = r.label + r.confirm;
        ApplyReturnRow(rs, ReturnPlan{"Return to HOME Menu", false}); // idempotent
        CHECK(last(rs).label + last(rs).confirm == once && rs.rows.size() == base(dsi).rows.size());
    }
    RowSet cart = base(false);
    ApplyReturnRow(cart, ReturnPlan{"Return to Games", false});
    CHECK(last(cart).label == "Return to Games" && last(cart).cmd == "mode.return");
    // a leave without a label (cart not installed, other mode) keeps the default text but still leaves
    RowSet nolabel = base(true);
    const std::string def = last(nolabel).label;
    ApplyReturnRow(nolabel, ReturnPlan{"", false});
    CHECK(last(nolabel).label == def && last(nolabel).cmd == "mode.return");
    // junk plan files fall back to today's behaviour
    CHECK(ParseReturnPlan("").label.empty() && ParseReturnPlan("").native);
    CHECK(ParseReturnPlan("not json").label.empty() && ParseReturnPlan("not json").native);
    CHECK(ParseReturnPlan("{\"label\":null,\"native\":true}").native && ParseReturnPlan("{\"label\":null,\"native\":true}").label.empty());
    const ReturnPlan p = ParseReturnPlan("{\"origin\":\"3ds\",\"mode\":\"3ds\",\"label\":\"Return to HOME Menu\",\"native\":false}");
    CHECK(p.label == "Return to HOME Menu" && !p.native);
    CHECK(ParseReturnPlan("{\"label\":\"x\"}").native); // missing native = the safe default
    // the row still gets its RetroAchievements neighbour in front and stays last
    RowSet ra = base(false);
    ApplyReturnRow(ra, ReturnPlan{"Return to HOME Menu", false});
    ApplyRaRow(ra, "Achievements 1/2");
    CHECK(ra.rows.back().id == "home.return" && ra.rows.back().cmd == "mode.return" && ra.rows[ra.rows.size() - 3].id == "ra.progress");
}

// Bottom-screen help: every row the DS overlay can show has one plain line, and the lid and restart rows add their own.
static void test_help_restart_lid(const char* rows_json) {
    std::ifstream f(rows_json);
    std::stringstream ss;
    ss << f.rdbuf();
    for (bool dsi : {false, true}) {
        auto rs = ParseRows(ss.str());
        AdaptRowsForDs(*rs, dsi);
        ApplyLidRow(*rs, true);
        ApplyRaRow(*rs, "Achievements 1/2");
        for (const auto& r : rs->rows) CHECK(!r.help.empty() && r.help.back() == '.' && r.help.size() < 90);
    }
    // restart: nothing until a flagged setting differs from its value at game start; then one row right under it; back to the start value, gone
    RowSet rs;
    Row a; a.id = "a", a.kind = "toggle", a.src = "setting", a.key = "x.a", a.label = "A";
    Row b = a; b.id = "b", b.key = "x.b", b.restart = true, b.label = "B";
    Row c = a; c.id = "c", c.key = "x.c", c.label = "C";
    rs.rows = {a, b, c};
    const std::map<std::string, std::string> start = {{"x.a", "true"}, {"x.b", "false"}, {"x.c", "true"}};
    auto now = start;
    RowSet r1 = rs;
    ApplyRestartRow(r1, start, now);
    CHECK(r1.rows.size() == 3);
    now["x.a"] = "false"; // changes live: no restart row
    ApplyRestartRow(r1, start, now);
    CHECK(r1.rows.size() == 3);
    now["x.b"] = "true";
    ApplyRestartRow(r1, start, now);
    ApplyRestartRow(r1, start, now); // idempotent
    CHECK(r1.rows.size() == 4 && r1.rows[2].id == "restart.game" && r1.rows[2].label == "Restart game to apply" && r1.rows[1].id == "b");
    CHECK(!r1.rows[2].confirm.empty() && !r1.rows[2].help.empty() && r1.rows[2].src == "native");
    now["x.b"] = "false";
    ApplyRestartRow(r1, start, now);
    CHECK(r1.rows.size() == 3);
    OverlayModel m; // pressing it asks, then the frontend restarts
    r1 = rs, now["x.b"] = "true", ApplyRestartRow(r1, start, now);
    m.SetRows(r1);
    for (auto& [k, v] : now) m.SetValue(k, v);
    auto eff = m.TapRow(2);
    CHECK(eff.empty() && m.GetMode() == OverlayModel::Mode::Modal);
    eff = m.Press(Input::A);
    CHECK(eff.size() == 1 && eff[0].type == Effect::Type::Native && eff[0].id == "restart.game");
    // lid: the row only where the device reports a lid; on by default; the decision keeps system sleep when the setting is off
    RowSet l;
    ApplyLidRow(l, false);
    CHECK(l.rows.empty());
    ApplyLidRow(l, true);
    ApplyLidRow(l, true);
    CHECK(l.rows.size() == 1 && l.rows[0].id == "lid.close" && l.rows[0].kind == "toggle" && l.rows[0].key == "overlay.lid.close");
    CHECK(DecideLid(true, true) == LidAction::GameLid);
    CHECK(DecideLid(true, false) == LidAction::GameLid);
    CHECK(DecideLid(false, true) == LidAction::SystemSleep);
    CHECK(DecideLid(false, false) == LidAction::None);
}

int main(int argc, char** argv) {
    test_mailbox();
    test_guest_transport();
    test_maps();
    test_ctl();
    if (argc > 1) test_rows(argv[1]), test_return_row(argv[1]), test_switch_row(argv[1]), test_help_restart_lid(argv[1]);
    std::printf("%d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}

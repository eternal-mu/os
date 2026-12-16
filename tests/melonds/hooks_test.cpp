// Host-built unit tests for the pure melonDS-patch pieces: mailbox codec, hardware maps, control parser, DS rows.   tests/melonds/run.sh
#include <cstdio>
#include <fstream>
#include <sstream>
#include <vector>
#include "ctl.h"
#include "ds_rows.h"
#include "hw_map.h"
#include "mailbox.h"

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
    CHECK(ParseCtl("").t == CtlCmd::T::Bad && ParseCtl("format disk").t == CtlCmd::T::Bad && ParseCtl("pause now").t == CtlCmd::T::Bad);
}

static void test_rows(const char* rows_json) {
    std::ifstream f(rows_json);
    std::stringstream ss;
    ss << f.rdbuf();
    auto rs = ParseRows(ss.str());
    CHECK(rs && rs->rows.size() == 13);
    if (!rs) return;
    AdaptRowsForDs(*rs, true);
    std::string ids;
    for (auto& r : rs->rows) ids += r.id + " ";
    CHECK(rs->rows.size() == 11 && ids.find("gfx.resolution") == std::string::npos && ids.find("screen.mode") == std::string::npos);
    CHECK(rs->rows.front().id == "resume" && rs->rows.back().id == "home.return" && rs->rows.back().label == "Return to DSi Menu");
    CHECK(rs->rows.back().confirm.find("Unsaved progress") != std::string::npos && rs->rows.back().confirm.find("HOME") == std::string::npos);
    auto ds = ParseRows(ss.str());
    AdaptRowsForDs(*ds, false);
    CHECK(ds->rows.back().label == "Return to menu");
    OverlayModel m;
    m.SetRows(*ds);
    m.Reset();
    CHECK(m.PageCount() == 3); // 11 rows in pages of four
}

int main(int argc, char** argv) {
    test_mailbox();
    test_maps();
    test_ctl();
    if (argc > 1) test_rows(argv[1]);
    std::printf("%d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}

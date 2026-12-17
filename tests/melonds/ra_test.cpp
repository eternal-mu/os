// Host tests for the RetroAchievements glue (melonds/eternalos/ra_*.{h,cpp}) against the real rcheevos rc_client, with a fake RA server
// (our own server_call: nothing leaves the machine) and a fake RAM. No melonDS, no Qt.   tests/melonds/run.sh
#include <algorithm>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <map>
#include <sstream>
#include <sys/stat.h>
#include <vector>
#include "ra_client.h"
#include "ra_mem.h"
#include "ra_rules.h"
#include "ra_token.h"

namespace fs = std::filesystem;
using namespace EternalOS::Ra;

static int fails = 0, runs = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)

// ------------------------------------------------------------------------------------------------ fixtures
static const char* kPassword = "Pa$$w0rd-secret";
static const char* kToken = "ApiTokenXYZ123";
// A synthetic DS ROM (deterministic, no game data). Its RA hash (md5 of the 0x160 header bytes, arm9, arm7 and the icon block) was computed
// independently in Python from the same bytes: 98b40f23e9cd9929878bbbdb2584bd96.
static std::vector<uint8_t> MakeRom(uint8_t unit = 0) {
    std::vector<uint8_t> r(0x5000);
    for (size_t i = 0x200; i < r.size(); ++i) r[i] = static_cast<uint8_t>(i * 7 + 3);
    std::memcpy(r.data(), "ETERNLTESTRA", 12);
    auto w32 = [&](size_t o, uint32_t v) { for (int k = 0; k < 4; ++k) r[o + k] = static_cast<uint8_t>(v >> (8 * k)); };
    w32(0x20, 0x4000), w32(0x2C, 0x200), w32(0x30, 0x4200), w32(0x3C, 0x100), w32(0x68, 0x4400);
    r[0x12] = unit;
    return r;
}
static const char* kRomHash = "98b40f23e9cd9929878bbbdb2584bd96";

static std::string UrlDecode(const std::string& s) {
    std::string o;
    for (size_t i = 0; i < s.size(); ++i)
        if (s[i] == '%' && i + 2 < s.size()) o += static_cast<char>(std::stoi(s.substr(i + 1, 2), nullptr, 16)), i += 2;
        else o += s[i] == '+' ? ' ' : s[i];
    return o;
}
static std::map<std::string, std::string> Params(const std::string& body) {
    std::map<std::string, std::string> m;
    std::stringstream ss(body);
    for (std::string kv; std::getline(ss, kv, '&');) {
        const size_t e = kv.find('=');
        if (e != std::string::npos) m[kv.substr(0, e)] = UrlDecode(kv.substr(e + 1));
    }
    return m;
}

static const char* kPatch =
    "{\"Success\":true,\"GameId\":1234,\"Title\":\"Test Homebrew\",\"ConsoleId\":18,\"ImageIconUrl\":\"http://media/Images/112233.png\","
    "\"RichPresenceGameId\":1234,\"RichPresencePatch\":\"\",\"Sets\":[{\"AchievementSetId\":1111,\"GameId\":1234,\"Title\":null,\"Type\":\"core\","
    "\"ImageIconUrl\":\"http://media/Images/112233.png\",\"Achievements\":["
    "{\"ID\":5501,\"Title\":\"Ach1\",\"Description\":\"Desc1\",\"Flags\":3,\"Points\":5,\"MemAddr\":\"0xH0001=3_0xH0002=7\",\"Author\":\"U\","
    "\"BadgeName\":\"00234\",\"Created\":1367266583,\"Modified\":1376929305},"
    "{\"ID\":5502,\"Title\":\"Ach2\",\"Description\":\"Desc2\",\"Flags\":3,\"Points\":2,\"MemAddr\":\"0xH0001=2_0x0002=9\",\"Author\":\"U\","
    "\"BadgeName\":\"00235\",\"Created\":1376970283,\"Modified\":1376970283}],\"Leaderboards\":[]}]}";

struct Rig {
    // the fake server
    bool online = true;
    int award_failures = 0;                  // answer the next N awards with "no answer"
    std::vector<std::map<std::string, std::string>> seen; // every request, parsed
    std::vector<std::string> all_bodies;     // raw, to prove what was sent where
    std::string good_token = kToken;
    // the fake console
    std::vector<uint8_t> ram = std::vector<uint8_t>(0x400000);
    uint64_t clock = 1000;
    int resets = 0;
    std::vector<std::string> logs;
    std::string dir;
    std::unique_ptr<Client> c;

    int Count(const char* r) const { return static_cast<int>(std::count_if(seen.begin(), seen.end(), [&](auto& m) { auto i = m.find("r"); return i != m.end() && i->second == r; })); }
    const std::map<std::string, std::string>* Last(const char* r) const {
        for (auto it = seen.rbegin(); it != seen.rend(); ++it) if (it->count("r") && it->at("r") == r) return &*it;
        return nullptr;
    }

    explicit Rig(const std::string& name, bool make = true) {
        dir = (fs::temp_directory_path() / ("ra_test_" + name + "_" + std::to_string(::getpid()))).string();
        fs::remove_all(dir), fs::create_directories(dir);
        if (make) Make();
    }
    ~Rig() { c.reset(), fs::remove_all(dir); }
    std::string TokenPath() const { return dir + "/ra-token.json"; }

    void Make() {
        Env e;
        e.token_path = TokenPath();
        e.user_agent = UserAgent("0.1.0", "rcheevos/12.5");
        e.http = [this](HttpRequest r, HttpDone done) {
            auto p = Params(r.body);
            seen.push_back(p), all_bodies.push_back(r.body);
            if (!online) return done(0, "");
            const std::string& rq = p["r"];
            if (rq == "login2") {
                const bool ok = p.count("p") ? p["p"] == kPassword : p["t"] == good_token;
                if (!ok) return done(200, "{\"Success\":false,\"Error\":\"Invalid User/Password combination.\",\"Code\":\"invalid_credentials\"}");
                return done(200, std::string("{\"Success\":true,\"User\":\"") + p["u"] + "\",\"DisplayName\":\"" + p["u"] + "\",\"Token\":\"" + kToken +
                                     "\",\"Score\":100,\"SoftcoreScore\":10,\"Messages\":0,\"Permissions\":1,\"AccountType\":\"Registered\"}");
            }
            if (rq == "achievementsets") return done(200, p["m"] == kRomHash ? kPatch : "{\"Success\":false,\"Error\":\"Unknown game\",\"Code\":\"not_found\"}");
            if (rq == "startsession") return done(200, "{\"Success\":true,\"Unlocks\":[],\"HardcoreUnlocks\":[]}");
            if (rq == "awardachievement") {
                if (award_failures > 0) return --award_failures, done(0, "");
                return done(200, "{\"Success\":true,\"Score\":105,\"SoftcoreScore\":10,\"AchievementID\":5501,\"AchievementsRemaining\":1}");
            }
            done(200, "{\"Success\":true}");
        };
        e.read = [this](uint32_t a, uint8_t* b, uint32_t n) { return ReadMem({ram.data(), 0x400000, nullptr, 0}, a, b, n); };
        e.now_ms = [this] { return clock; };
        e.reset_game = [this] { ++resets; };
        e.log = [this](const std::string& s) { logs.push_back(s); };
        c = std::make_unique<Client>(std::move(e));
    }
    void Settle(int rounds = 6) { for (int i = 0; i < rounds; ++i) c->Pump(); }
    void SignedInWithGame(bool hardcore = true, uint8_t unit = 0, bool dsi = false) {
        c->SetEnabled(true);
        c->SetHardcoreAllowed(true); // the flag is off by default (softcore-only release); these tests exercise the hardcore rules
        c->SetHardcore(hardcore);
        c->SignIn("Tester", kPassword);
        Settle();
        const auto rom = MakeRom(unit);
        c->GameLoaded(rom.data(), rom.size(), ConsoleForUnitCode(unit), dsi);
        Settle();
    }
    void Prime() { for (int i = 0; i < 2; ++i) c->Frame(), Settle(); } // a trigger that is true at load waits for one false frame first (rcheevos)
    bool AnyFileHolds(const std::string& needle) const {
        for (auto& e : fs::recursive_directory_iterator(dir)) {
            if (!e.is_regular_file()) continue;
            std::ifstream f(e.path(), std::ios::binary);
            std::stringstream ss;
            ss << f.rdbuf();
            if (ss.str().find(needle) != std::string::npos) return true;
        }
        return false;
    }
    bool LogsHold(const std::string& needle) const {
        for (auto& l : logs) if (l.find(needle) != std::string::npos) return true;
        return false;
    }
};

// ------------------------------------------------------------------------------------------------ tests
static void test_login_stores_token_not_password() {
    Rig r("login");
    r.c->SetEnabled(true);
    r.c->SignIn("Tester", kPassword);
    CHECK(r.c->GetStatus().login == Status::Login::Pending);
    r.Settle();
    const Status s = r.c->GetStatus();
    CHECK(s.login == Status::Login::SignedIn && s.user == "Tester");
    CHECK(r.Count("login2") == 1 && r.Last("login2")->at("p") == kPassword); // the password went to RA, once, in the login
    CHECK(fs::exists(r.TokenPath()));
    struct stat st{};
    CHECK(::stat(r.TokenPath().c_str(), &st) == 0 && (st.st_mode & 0777) == 0600);
    CHECK(TokenStore(r.TokenPath()).Load().token == kToken && TokenStore(r.TokenPath()).Load().user == "Tester");
    CHECK(!r.AnyFileHolds(kPassword));       // not in the token file, not in any file
    CHECK(!r.LogsHold(kPassword) && !r.LogsHold(kToken)); // not in the log
    for (auto& b : r.all_bodies) if (b.find("r=login2") == std::string::npos) CHECK(b.find("p=") == std::string::npos); // never again after the login
    CHECK(!fs::exists(r.TokenPath() + ".tmp"));
}

static void test_login_wrong_password() {
    Rig r("badpw");
    r.c->SignIn("Tester", "wrong-password-1");
    r.Settle();
    CHECK(r.c->GetStatus().login == Status::Login::Failed);
    CHECK(!fs::exists(r.TokenPath()));
    CHECK(r.c->GetStatus().error.find("wrong-password-1") == std::string::npos && !r.c->GetStatus().error.empty());
    CHECK(!r.LogsHold("wrong-password-1"));
}

static void test_stored_token() {
    Rig r("stored");
    CHECK(TokenStore(r.TokenPath()).Save({"Tester", kToken}));
    r.c->SignInWithStoredToken();
    r.Settle();
    CHECK(r.c->GetStatus().login == Status::Login::SignedIn);
    CHECK(r.Last("login2")->count("p") == 0 && r.Last("login2")->at("t") == kToken); // token, no password
    // a revoked token is deleted; an offline start keeps it
    Rig bad("stored_bad");
    bad.good_token = "other";
    TokenStore(bad.TokenPath()).Save({"Tester", kToken});
    bad.c->SignInWithStoredToken();
    bad.Settle();
    CHECK(bad.c->GetStatus().login == Status::Login::Failed && !fs::exists(bad.TokenPath()));
    Rig off("stored_off");
    off.online = false;
    TokenStore(off.TokenPath()).Save({"Tester", kToken});
    off.c->SignInWithStoredToken();
    off.Settle();
    CHECK(fs::exists(off.TokenPath()) && off.c->GetStatus().login != Status::Login::SignedIn);
}

static void test_sign_out_removes_token() {
    Rig r("signout");
    r.SignedInWithGame();
    CHECK(fs::exists(r.TokenPath()));
    r.c->SignOut();
    CHECK(!fs::exists(r.TokenPath()) && !fs::exists(r.TokenPath() + ".tmp"));
    const Status s = r.c->GetStatus();
    CHECK(s.login == Status::Login::SignedOut && s.user.empty() && !s.game_loaded);
    CHECK(!r.AnyFileHolds(kToken));
    CHECK(r.c->Allow(Feature::StateLoad)); // no account, no hardcore
    TokenStore(r.TokenPath()).Clear(); // clearing a missing file is fine
    CHECK(TokenStore("").Clear() && !TokenStore("").Save({"a", "bcde"}));
}

static void test_identify_by_hash() {
    Rig r("ident");
    r.SignedInWithGame();
    CHECK(r.Count("achievementsets") == 1 && r.Last("achievementsets")->at("m") == kRomHash);
    const Status s = r.c->GetStatus();
    CHECK(s.game_known && s.game_title == "Test Homebrew" && s.achievements == 2 && s.unlocked == 0 && s.points == 7);
    CHECK(r.c->Summary().find("Achievements 0/2") == 0);
    // not in RA's database: no error toast, no hardcore gate
    Rig u("unknown");
    u.c->SetEnabled(true), u.c->SignIn("Tester", kPassword), u.Settle();
    auto rom = MakeRom();
    rom[0x200] ^= 0xFF; // a different arm9: different hash
    rom[0x4000] ^= 0xFF;
    u.c->GameLoaded(rom.data(), rom.size(), 18, false), u.Settle();
    CHECK(u.c->GetStatus().game_loaded && !u.c->GetStatus().game_known && u.c->Allow(Feature::StateLoad) && u.c->Summary().empty());
    for (auto& t : u.c->TakeToasts()) CHECK(t.kind != Toast::Kind::Error);
}

static void test_unlock_from_ram() {
    Rig r("unlock");
    r.SignedInWithGame();
    r.c->TakeToasts();
    for (int i = 0; i < 3; ++i) r.c->Frame(), r.Settle();
    CHECK(r.Count("awardachievement") == 0);
    r.ram[1] = 3, r.ram[2] = 7;
    r.c->Frame(), r.Settle();
    CHECK(r.Count("awardachievement") == 1);
    const auto* a = r.Last("awardachievement");
    CHECK(a && a->at("a") == "5501" && a->at("h") == "1" && a->at("m") == kRomHash); // hardcore unlock
    auto t = r.c->TakeToasts();
    CHECK(t.size() >= 1 && t[0].kind == Toast::Kind::Unlock && t[0].title == "Ach1" && t[0].points == 5 && t[0].hardcore);
    CHECK(t[0].badge_url.find("00234") != std::string::npos);
    r.c->Frame(), r.Settle();
    CHECK(r.Count("awardachievement") == 1); // once
    CHECK(r.c->GetStatus().unlocked == 1 && r.c->Frames() == 5);
}

static void test_softcore_unlock_flag() {
    Rig r("soft");
    r.SignedInWithGame(false);
    r.Prime();
    r.ram[1] = 3, r.ram[2] = 7;
    r.c->Frame(), r.Settle();
    CHECK(r.Last("awardachievement") && r.Last("awardachievement")->at("h") == "0");
    CHECK(!r.c->GetStatus().hardcore_active);
}

static void test_hardcore_gate_table() {
    // the rule table itself
    struct { Feature f; bool hc; } t[] = {{Feature::StateSave, true},  {Feature::StateLoad, false}, {Feature::UndoStateLoad, false},
                                          {Feature::FastForward, true}, {Feature::SlowMo, false},    {Feature::FrameStep, false},
                                          {Feature::Rewind, false},    {Feature::Cheats, false},    {Feature::Pause, true}};
    for (auto& x : t) CHECK(AllowedInHardcore(x.f) == x.hc);
    // through a live session
    Rig r("gate");
    r.SignedInWithGame(true);
    CHECK(r.c->GetStatus().hardcore_active);
    for (auto& x : t) CHECK(r.c->Allow(x.f) == x.hc);
    CHECK(BlockedText(Feature::StateLoad).find("loading a state") != std::string::npos);
    r.c->SetHardcore(false); // hardcore -> softcore is allowed mid-session
    for (auto& x : t) CHECK(r.c->Allow(x.f));
    CHECK(r.resets == 0);
    // signed in with hardcore wanted but no account yet, or a game with nothing to earn: nothing to protect
    Rig n("gate_none");
    n.c->SetEnabled(true), n.c->SetHardcore(true);
    CHECK(n.c->Allow(Feature::StateLoad));
}

static void test_hardcore_never_while_flag_off() {   // ra.hardcore_allowed=false (the default): a stored/ctl "hardcore on" changes nothing
    Rig r("flag_off");
    r.c->SetEnabled(true);
    r.c->SetHardcore(true);
    r.c->SignIn("Tester", kPassword);
    r.Settle();
    const auto rom = MakeRom(0);
    r.c->GameLoaded(rom.data(), rom.size(), ConsoleForUnitCode(0), false);
    r.Settle();
    r.c->Frame(), r.c->Frame();
    CHECK(!r.c->HardcoreOn() && !r.c->GetStatus().hardcore_active && !r.c->GetStatus().hardcore_wanted);
    CHECK(r.c->Allow(Feature::StateLoad) && r.resets == 0);
}

static void test_hardcore_on_midgame_resets() {
    Rig r("midgame");
    r.SignedInWithGame(false);
    CHECK(r.resets == 0);
    r.c->SetHardcore(true);
    r.c->Frame(); // rcheevos raised the reset request; it is served at the end of the frame
    CHECK(r.resets == 1);
    r.c->Frame(), r.c->Frame();
    CHECK(r.resets == 1 && r.c->GetStatus().hardcore_active);
}

static void test_ds_game_on_dsi_is_softcore() {
    Rig r("dsi");
    r.SignedInWithGame(true, 0 /*DS-only cart*/, true /*DSi console*/);
    const Status s = r.c->GetStatus();
    CHECK(!s.hardcore_active && !s.softcore_reason.empty() && r.c->Allow(Feature::StateLoad));
    r.Prime();
    r.ram[1] = 3, r.ram[2] = 7, r.c->Frame(), r.Settle();
    CHECK(r.Last("awardachievement") && r.Last("awardachievement")->at("h") == "0");
    CHECK(HardcorePossible(18, false) && HardcorePossible(78, true) && HardcorePossible(78, false) && !HardcorePossible(18, true));
    CHECK(ConsoleForUnitCode(0) == 18 && ConsoleForUnitCode(3) == 18 && ConsoleForUnitCode(2) == 78);
}

static void test_resume_drops_to_softcore() {
    Rig r("resume");
    r.SignedInWithGame(true);
    CHECK(!r.c->Allow(Feature::StateLoad));
    r.Prime();
    r.c->DropToSoftcore("Resumed from sleep");
    CHECK(!r.c->GetStatus().hardcore_active && r.c->Allow(Feature::StateLoad));
    r.ram[1] = 3, r.ram[2] = 7, r.c->Frame(), r.Settle();
    CHECK(r.Last("awardachievement") && r.Last("awardachievement")->at("h") == "0");
    r.c->Reset(); // a reset is a fresh session: hardcore comes back
    CHECK(r.c->GetStatus().hardcore_active && !r.c->Allow(Feature::StateLoad));
}

static void test_offline_queue_then_flush() {
    Rig r("offline");
    r.SignedInWithGame(true);
    r.c->TakeToasts();
    r.Prime();
    r.online = false;
    r.ram[1] = 3, r.ram[2] = 7;
    for (int i = 0; i < 5; ++i) { r.clock += 1000; r.c->Frame(), r.Settle(); }   // no Wi-Fi: no crash, no hang, the game goes on
    for (int i = 0; i < 5; ++i) { r.clock += 5000; r.c->Idle(), r.Settle(); }
    CHECK(r.c->GetStatus().offline);
    CHECK(r.Count("awardachievement") >= 1);           // tried
    bool saw_offline = false;
    for (auto& t : r.c->TakeToasts()) saw_offline |= (t.title == "Offline");
    CHECK(saw_offline);
    r.online = true;                                   // Wi-Fi back: rcheevos retries on its timer
    for (int i = 0; i < 40 && r.c->GetStatus().offline; ++i) { r.clock += 5000; r.c->Frame(), r.c->Idle(), r.Settle(); }
    CHECK(!r.c->GetStatus().offline);
    const auto* a = r.Last("awardachievement");
    CHECK(a && a->at("a") == "5501");
    bool back = false;
    for (auto& t : r.c->TakeToasts()) back |= (t.title == "Back online");
    CHECK(back);
    // and a flaky award that fails twice then goes through
    Rig f("flaky");
    f.SignedInWithGame(true);
    f.Prime();
    f.award_failures = 2;
    f.ram[1] = 3, f.ram[2] = 7;
    int awards_ok = 0;
    for (int i = 0; i < 60; ++i) { f.clock += 5000; f.c->Frame(), f.c->Idle(), f.Settle(); }
    awards_ok = f.Count("awardachievement");
    CHECK(awards_ok >= 3 && !f.c->GetStatus().offline);
}

static void test_no_network_at_all_never_hangs() {
    Rig r("nonet");
    r.online = false;
    r.c->SetEnabled(true), r.c->SignInWithStoredToken(), r.c->SignIn("Tester", kPassword), r.Settle();
    CHECK(r.c->GetStatus().login != Status::Login::SignedIn);
    const auto rom = MakeRom();
    r.c->GameLoaded(rom.data(), rom.size(), 18, false);
    for (int i = 0; i < 30; ++i) { r.clock += 1000; r.c->Frame(), r.c->Idle(), r.Settle(); }
    CHECK(r.c->Allow(Feature::StateLoad) && r.c->Frames() == 30); // nothing signed in: nothing blocked, frames counted
    Rig d("disabled");
    d.c->SetEnabled(false);
    d.c->SignIn("Tester", kPassword), d.c->Frame(), d.c->Idle();
    CHECK(d.c->Frames() == 1);
}

static void test_memory_map() {
    std::vector<uint8_t> ram(0x400000), dtcm(0x4000);
    for (size_t i = 0; i < ram.size(); ++i) ram[i] = static_cast<uint8_t>(i);
    dtcm[0x10] = 0xAB, dtcm[0x3FFF] = 0xCD;
    MemMap ds{ram.data(), 0x400000, dtcm.data(), 0x4000};
    uint8_t b[4] = {};
    CHECK(ReadMem(ds, 0x100, b, 4) == 4 && b[0] == 0 && b[1] == 1);
    CHECK(ReadMem(ds, 0x3FFFFC, b, 4) == 4);
    CHECK(ReadMem(ds, 0x3FFFFE, b, 4) == 0);        // crosses the end of RAM
    CHECK(ReadMem(ds, 0x400000, b, 1) == 0);        // the DSi-only gap on a DS
    CHECK(ReadMem(ds, 0x1000010, b, 1) == 1 && b[0] == 0xAB);
    CHECK(ReadMem(ds, 0x1003FFF, b, 1) == 1 && b[0] == 0xCD);
    CHECK(ReadMem(ds, 0x1003FFF, b, 2) == 0 && ReadMem(ds, 0x1004000, b, 1) == 0 && ReadMem(ds, 0x2000000, b, 1) == 0);
    CHECK(ReadMem(ds, 0, b, 0) == 0 && ReadMem({}, 0, b, 1) == 0);
}

static void test_tokenstore_and_redact() {
    Rig r("store");
    TokenStore s(r.TokenPath());
    CHECK(!s.Save({"Te\"st", "abcd"}) && !s.Save({"Test", "ab\ncd"}) && !s.Save({"", "abcd"}) && !fs::exists(r.TokenPath()));
    CHECK(s.Save({"Tester", "tok-1234"}) && s.Load().token == "tok-1234");
    CHECK(s.Save({"Tester", "tok-5678"}) && s.Load().token == "tok-5678"); // overwritten in place, still 0600
    struct stat st{};
    ::stat(r.TokenPath().c_str(), &st);
    CHECK((st.st_mode & 0777) == 0600);
    { std::ofstream f(r.TokenPath(), std::ios::trunc); f << "garbage"; }
    CHECK(!s.Load().ok());                           // a broken file is "no token", never a crash
    CHECK(s.Clear() && s.Clear() && !fs::exists(r.TokenPath()));
    CHECK(Redact("login pw=hunter22 ok", {"hunter22"}) == "login pw=*** ok");
    CHECK(Redact("abc", {"abc"}) == "abc" && Redact("x tok tok", {"tok"}) == "x tok tok"); // under 4 characters: not redacted
    CHECK(UserAgent("0.1.0", "rcheevos/12.5") == "EternalOS-melonDS/0.1.0 (Linux) rcheevos/12.5");
}

static void test_user_agent_sent() {
    Rig r("ua");
    std::string seen_ua;
    Env e;
    e.user_agent = UserAgent("0.1.0", "");
    e.http = [&](HttpRequest q, HttpDone d) { seen_ua = q.user_agent; d(200, "{\"Success\":false}"); };
    Client c(std::move(e));
    c.SignIn("Tester", kPassword);
    c.Pump();
    CHECK(seen_ua == "EternalOS-melonDS/0.1.0 (Linux)");
}

int main() {
    test_login_stores_token_not_password();
    test_login_wrong_password();
    test_stored_token();
    test_sign_out_removes_token();
    test_identify_by_hash();
    test_unlock_from_ram();
    test_softcore_unlock_flag();
    test_hardcore_gate_table();
    test_hardcore_never_while_flag_off();
    test_hardcore_on_midgame_resets();
    test_ds_game_on_dsi_is_softcore();
    test_resume_drops_to_softcore();
    test_offline_queue_then_flush();
    test_no_network_at_all_never_hangs();
    test_memory_map();
    test_tokenstore_and_redact();
    test_user_agent_sent();
    std::printf("ra_test: %d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}

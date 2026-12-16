// Headless test of the wizard model with a fake backend: g++ -std=c++17 -I../src model_test.cpp && ./a.out   (firstboot/build.sh --test)
#include "model.h"
#include <cstdio>
#include <cstdlib>
using namespace Fb;
static int fails = 0, checks = 0;
#define CHECK(c) do { ++checks; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)

struct Fake : Backend {
    std::vector<Net> nets{{"HomeNet", "wpa2", 88}, {"CafeGuest", "open", 61}, {"Far", "wpa2", 20}, {"A", "wpa2", 10}, {"B", "wpa2", 9}};
    bool ready = false, storage = true, wifiOn = true, isInstalled = false, powered = false, enabledCalled = false; std::string detect = "America/Chicago", connectErr, password, completedLang, completedZone, completeErr;
    InstallState inst; int startCalls = 0;
    std::vector<Lang> languages() override { std::vector<Lang> l; const char* n[] = {"English", "Français", "Deutsch", "Español", "Italiano", "Nederlands", "Português"}; for (int i = 0; i < 7; ++i) l.push_back({i, n[i], n[i]}); return l; }
    std::vector<Zone> zones() override { return {{"America/Chicago", "Chicago", "UTC-6 · Central Time"}, {"Europe/Paris", "Paris", "UTC+1 · Central Europe"}}; }
    bool wifiEnabled() override { return wifiOn; }
    void wifiEnable() override { enabledCalled = true; wifiOn = true; }
    std::vector<Net> scan() override { return wifiOn ? nets : std::vector<Net>{}; }
    std::string connect(const Net&, const std::string& pw) override { password = pw; return connectErr; }
    std::string detectZone() override { return detect; }
    Files files() override { Files f; f.ready = ready; f.storage = storage; f.start = startHomes; f.startDefault = startDefault; f.items = {{"3ds.home", "3ds", "HOME Menu data", true, ready}, {"3ds.keys", "3ds", "Console keys", true, ready}, {"ds.files", "ds", "DS BIOS and firmware", false, false}}; return f; }
    bool installed() override { return isInstalled; }
    bool startInstall() override { ++startCalls; return true; }
    InstallState install() override { return inst; }
    std::string complete(const std::string& l, const std::string& z, const std::string& st) override { completedLang = l; completedZone = z; completedStart = st; return completeErr; }
    std::string completedStart; std::vector<HomeOpt> startHomes; std::string startDefault;
    std::string setCrashReports(const std::string& c) override { crashChoice = c; return crashErr; }
    std::string crashChoice, crashErr;
    void powerOff() override { powered = true; }
};

static const Button& bt(const View& v, size_t i) { static const Button none; return i < v.btns.size() ? v.btns[i] : none; }   // a missing button reads as blank, so a red run fails on assertions
static void walkTo(Wizard& w, const char* id) { for (int i = 0; i < 20 && w.screen() != id; ++i) w.key(Key::B); }

int main() {
    { // the whole wizard, no Wi-Fi: welcome, language, skip, manual zone, files, install, done
        Fake f; Wizard w(f, Mode::Wizard);
        CHECK(w.screen() == "welcome"); CHECK(w.view().top == View::Hero);
        w.key(Key::A); CHECK(w.screen() == "language"); CHECK(w.view().step == 0);
        w.key(Key::Down); w.key(Key::A); CHECK(w.language() == "Français");
        auto v = w.view(); CHECK(v.pages == 2); CHECK(v.btns.size() == 4); CHECK(v.btns[1].chosen);
        for (int i = 0; i < 4; ++i) { w.key(Key::Down); }
        CHECK(w.view().page == 1); CHECK(w.view().btns.size() == 3);   // list pages like the mockup
        w.key(Key::X); CHECK(w.screen() == "wifi");
        w.key(Key::X); CHECK(w.screen() == "tz");                       // Skip: manual zone
        CHECK(w.view().btns.size() == 2);
        w.key(Key::Down); w.key(Key::A); CHECK(w.zone() == "Europe/Paris");
        w.key(Key::X); CHECK(w.screen() == "privacy"); CHECK(w.view().step == 3); CHECK(w.view().btns.size() == 3);
        CHECK(w.view().focus == 1 && w.view().btns[1].chosen && w.view().btns[1].text == "Ask each time");   // the safe answer is the default
        CHECK(w.view().btns[0].text == "Yes" && w.view().btns[2].text == "Never"); CHECK(f.crashChoice.empty());
        w.key(Key::Down); w.key(Key::A); CHECK(w.view().btns[2].chosen && !w.view().btns[1].chosen); CHECK(f.crashChoice.empty());   // choosing alone writes nothing
        w.key(Key::X); CHECK(f.crashChoice == "never"); CHECK(w.screen() == "files");
        // Continue is dim and refused until the 3DS files are present; nothing is written
        w.key(Key::Down); w.key(Key::Down); w.key(Key::Down); CHECK(w.view().focus == 3); CHECK(w.view().btns[3].dim);
        w.key(Key::A); CHECK(w.modalOpen()); CHECK(f.completedLang.empty()); w.key(Key::A); CHECK(!w.modalOpen());
        f.ready = true; w.tick(); CHECK(!w.view().btns[3].dim);         // live: found without leaving the screen
        auto rows = w.view().rows; CHECK(rows.size() == 5); CHECK(rows[0].header && rows[0].text == "3DS" && rows[0].status == ""); CHECK(rows[1].state == 0 && rows[4].state == 2 && rows[4].status == "Not added (optional)");
        w.key(Key::A);
        CHECK(f.completedLang == "Français" && f.completedZone == "Europe/Paris"); CHECK(w.screen() == "setup"); CHECK(f.startCalls == 1);
        f.inst = {true, 40, "Preparing 1 of 2", "", ""}; w.tick(); CHECK(w.view().pct == 40); CHECK(w.screen() == "setup");
        f.inst = {false, 100, "Done", "done", ""}; w.tick(); CHECK(w.screen() == "done");
        CHECK(!w.finished()); w.key(Key::A); CHECK(w.finished());
    }
    { // already installed (primed image): files step goes straight to done, no install
        Fake f; f.ready = true; f.isInstalled = true; Wizard w(f, Mode::Wizard); w.key(Key::A); walkTo(w, "language"); w.key(Key::X); w.key(Key::X); w.key(Key::X); w.key(Key::X);
        CHECK(f.crashChoice == "ask");   // Next on the default is an answer too
        CHECK(w.screen() == "files"); w.key(Key::Down); w.key(Key::Down); w.key(Key::Down); w.key(Key::A); CHECK(w.screen() == "done"); CHECK(f.startCalls == 0);
    }
    { // open network, then a secured one with a typed password; the zone is detected after the link
        Fake f; Wizard w(f, Mode::Wizard); w.key(Key::A); w.key(Key::X); CHECK(w.screen() == "wifi"); CHECK(w.view().pages == 2);
        w.key(Key::Down); w.key(Key::A); CHECK(w.modalOpen()); CHECK(w.view().msg.find("Connected to CafeGuest") == 0);
        w.key(Key::A); CHECK(w.screen() == "tz"); CHECK(w.zone() == "America/Chicago"); CHECK(w.view().body == "Detected from your network"); CHECK(w.view().btns[0].text == "Use Chicago");
        w.key(Key::A); CHECK(w.screen() == "privacy"); w.key(Key::Up); CHECK(w.view().focus == 0); w.key(Key::A); w.key(Key::X); CHECK(f.crashChoice == "automatic"); CHECK(w.screen() == "files");
        { Fake g; g.crashErr = "bad_value"; Wizard x(g, Mode::Wizard); x.key(Key::A); x.key(Key::X); x.key(Key::X); x.key(Key::X); x.key(Key::X); CHECK(x.screen() == "privacy"); CHECK(x.modalOpen()); x.key(Key::A); CHECK(x.screen() == "privacy"); }   // a failed save does not move on
        { Wizard y(f, Mode::Wizard); y.key(Key::A); y.key(Key::X); y.key(Key::X); y.key(Key::X); y.key(Key::B); CHECK(y.screen() == "tz"); }   // Back goes to the zone
    }
    { // password keyboard: type, shift, backspace; a wrong password keeps you on the keyboard's list
        Fake f; f.connectErr = "bad_password"; Wizard w(f, Mode::Wizard); w.key(Key::A); w.key(Key::X); w.key(Key::A);       // HomeNet (wpa2)
        CHECK(w.screen() == "wifipw"); auto v = w.view(); CHECK(v.keyboard && v.fieldEmpty && v.btns.size() == 10 + 10 + 9 + 9 + 2);
        auto press = [&](char c) { for (auto& b : w.view().btns) if (b.sub[0] == c) { w.tap(b.i); return; } CHECK(false); };
        press('h'); press('^'); press('i'); press('2'); press('x'); press('<'); CHECK(!w.view().fieldEmpty); CHECK(w.view().field == "***");
        press('\n'); CHECK(f.password == "hI2"); CHECK(w.modalOpen()); CHECK(w.view().msg.find("Check the password") != std::string::npos);
        w.key(Key::A); CHECK(w.screen() == "wifipw"); w.key(Key::B); CHECK(w.screen() == "wifi");
        // D-pad moves between keys on the grid
        w.key(Key::A); w.key(Key::Right); w.key(Key::Down); CHECK(w.view().focus != 0);
    }
    { // no detection: manual list; a failed join is not fatal
        Fake f; f.detect = ""; Wizard w(f, Mode::Wizard); w.key(Key::A); w.key(Key::X); w.key(Key::Down); w.key(Key::A); w.key(Key::A);
        CHECK(w.screen() == "tz"); CHECK(w.view().btns.size() == 2); CHECK(w.view().btns[0].kind == Kind::Opt);
    }
    { // Wi-Fi switched off: it is enabled for the user
        Fake f; f.wifiOn = false; Wizard w(f, Mode::Wizard); w.key(Key::A); w.key(Key::X); CHECK(f.enabledCalled); CHECK(w.view().btns.size() == 4);
    }
    { // power off asks first
        Fake f; Wizard w(f, Mode::Wizard); w.key(Key::B); CHECK(w.modalOpen()); w.key(Key::B); CHECK(!f.powered); w.key(Key::B); w.key(Key::A); CHECK(f.powered);
    }
    { // complete() refusing the choices keeps the user on the screen
        Fake f; f.ready = true; f.completeErr = "bad_value"; Wizard w(f, Mode::Wizard); w.key(Key::A); w.key(Key::X); w.key(Key::X); w.key(Key::X); w.key(Key::X);
        w.key(Key::Down); w.key(Key::Down); w.key(Key::Down); w.key(Key::A); CHECK(w.screen() == "files"); CHECK(w.modalOpen());
    }
    { // how-to modals
        Fake f; Wizard w(f, Mode::Wizard); w.key(Key::A); w.key(Key::X); w.key(Key::X); w.key(Key::X); w.key(Key::X); w.key(Key::A);
        auto v = w.view(); CHECK(v.top == View::How); CHECK(v.how[0] == "Connect over USB"); CHECK(v.btns.empty()); w.key(Key::A); CHECK(w.view().top == View::Files);
    }
    { // missing-files screen: never exits while files are missing; leaves when they come back; power off asks first
        Fake f; Wizard w(f, Mode::Missing); CHECK(w.screen() == "missing"); CHECK(w.view().top == View::Warn); CHECK(w.view().btns[2].dim);
        for (int i = 0; i < 3; ++i) { w.tick(); CHECK(!w.finished()); } w.key(Key::B); CHECK(w.modalOpen()); w.key(Key::B); CHECK(!w.finished());
        f.ready = true; w.tick(); CHECK(w.finished());
    }
    { // install mode: progress, then done exits at once; a failure explains and exits so the session can show the missing screen
        Fake f; Wizard w(f, Mode::Install); CHECK(w.screen() == "setup"); CHECK(f.startCalls == 1); CHECK(w.view().step == -1);
        f.inst = {true, 10, "x", "", ""}; w.tick(); CHECK(!w.finished()); f.inst = {false, 100, "", "done", ""}; w.tick(); CHECK(w.finished());
        Fake g; Wizard x(g, Mode::Install); g.inst = {false, 5, "", "failed", "step_failed"}; x.tick(); CHECK(x.modalOpen()); CHECK(!x.finished()); x.key(Key::A); CHECK(x.finished());
    }
    { // every screen of the wizard produces a view with a title and at least one tab or button (no blank screen)
        Fake f; f.ready = true; Wizard w(f, Mode::Wizard);
        for (const char* id : {"welcome", "language", "wifi", "tz", "files"}) { auto v = w.view(); CHECK(!v.title.empty()); CHECK(!v.btns.empty()); w.key(Key::A); if (w.screen() == "welcome") w.key(Key::A); (void)id; w.key(Key::X); }
    }
    { // the card's ETERNALOS volume isn't mounted: a clear warning on the files step and the missing screen, never a file list; Continue explains
        Fake f; f.storage = false; Wizard w(f, Mode::Missing);
        CHECK(w.view().top == View::Warn); CHECK(w.view().title == "Card storage not ready"); CHECK(w.view().rows.empty());
        Fake g; g.storage = false; g.ready = true; Wizard x(g, Mode::Wizard); x.key(Key::A); x.key(Key::X); x.key(Key::X); x.key(Key::X); x.key(Key::X); CHECK(x.screen() == "files");
        CHECK(x.view().title == "Card storage not ready");
        x.key(Key::Down); x.key(Key::Down); x.key(Key::Down); x.key(Key::A); CHECK(x.modalOpen()); CHECK(g.completedLang.empty());
        Fake h; Wizard y(h, Mode::Missing); CHECK(y.view().title == "System files missing");   // mounted: the normal screen
        auto how = Wizard::howtoFor(2); CHECK(how.size() == 5); CHECK(how[2].find("ETERNALOS") != std::string::npos); CHECK(how[4].find("system/3ds") != std::string::npos);
    }
    { // "Start in": several enabled homes ask; the first is preselected; the choice is saved with complete(); nothing is saved before Next
        Fake f; f.ready = true; f.startHomes = {{"3ds", "3DS"}, {"ds", "DS"}, {"dsi", "DSi"}}; f.startDefault = "3ds";
        Wizard w(f, Mode::Wizard); w.key(Key::A); w.key(Key::X); w.key(Key::X); w.key(Key::X); w.key(Key::X); CHECK(w.screen() == "files");
        w.key(Key::Down); w.key(Key::Down); w.key(Key::Down); w.key(Key::A);
        CHECK(w.screen() == "start"); CHECK(w.view().step == 4); CHECK(f.completedLang.empty() && f.startCalls == 0);
        auto v = w.view(); CHECK(v.btns.size() == 3); CHECK(bt(v, 0).text == "3DS" && bt(v, 1).text == "DS" && bt(v, 2).text == "DSi");
        CHECK(v.focus == 0 && bt(v, 0).chosen && !bt(v, 1).chosen);
        w.key(Key::Down); w.key(Key::A); CHECK(bt(w.view(), 1).chosen && !bt(w.view(), 0).chosen); CHECK(f.completedLang.empty());
        w.key(Key::X); CHECK(f.completedStart == "ds"); CHECK(w.screen() == "setup"); CHECK(f.startCalls == 1);
        f.inst = {false, 100, "Done", "done", ""}; w.tick(); CHECK(w.screen() == "done"); CHECK(w.view().body.find("Starts in DS") != std::string::npos);
    }
    { // Next on the preselected home is an answer; the default may be a later home (3DS files not added); Back leaves without saving
        Fake f; f.ready = true; f.startHomes = {{"ds", "DS"}, {"dsi", "DSi"}}; f.startDefault = "ds"; f.isInstalled = true;
        Wizard w(f, Mode::Wizard); w.key(Key::A); w.key(Key::X); w.key(Key::X); w.key(Key::X); w.key(Key::X);
        w.key(Key::Down); w.key(Key::Down); w.key(Key::Down); w.key(Key::A); CHECK(w.screen() == "start"); CHECK(w.view().btns.size() == 2);
        CHECK(bt(w.view(), 0).text == "DS" && bt(w.view(), 0).chosen);
        w.key(Key::B); CHECK(w.screen() == "files"); CHECK(f.completedLang.empty());
        w.key(Key::A); CHECK(w.screen() == "start"); w.key(Key::X); CHECK(f.completedStart == "ds"); CHECK(w.screen() == "done");
    }
    { // one enabled home: no question, that home is saved and named on the done screen
        Fake f; f.ready = true; f.isInstalled = true; f.startHomes = {{"dsi", "DSi"}}; f.startDefault = "dsi";
        Wizard w(f, Mode::Wizard); w.key(Key::A); w.key(Key::X); w.key(Key::X); w.key(Key::X); w.key(Key::X);
        w.key(Key::Down); w.key(Key::Down); w.key(Key::Down); w.key(Key::A);
        CHECK(w.screen() != "start"); CHECK(f.completedStart == "dsi"); CHECK(w.view().body.find("Starts in DSi") != std::string::npos);
    }
    { // a refused save keeps the user on the question
        Fake f; f.ready = true; f.completeErr = "bad_value"; f.startHomes = {{"ds", "DS"}, {"dsi", "DSi"}}; f.startDefault = "ds";
        Wizard w(f, Mode::Wizard); w.key(Key::A); w.key(Key::X); w.key(Key::X); w.key(Key::X); w.key(Key::X);
        w.key(Key::Down); w.key(Key::Down); w.key(Key::Down); w.key(Key::A); w.key(Key::X); CHECK(w.screen() == "start"); CHECK(w.modalOpen());
    }
    { // nothing offered by the backend: the old flow, nothing sent
        Fake f; f.ready = true; Wizard w(f, Mode::Wizard); w.key(Key::A); w.key(Key::X); w.key(Key::X); w.key(Key::X); w.key(Key::X);
        w.key(Key::Down); w.key(Key::Down); w.key(Key::Down); w.key(Key::A); CHECK(w.screen() == "setup"); CHECK(f.completedStart.empty());
    }
    std::printf("%d checks, %d failed\n", checks, fails);
    return fails ? 1 : 0;
}

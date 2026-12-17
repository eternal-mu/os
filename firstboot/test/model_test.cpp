// Headless test of the first-boot client's model with a fake backend: g++ -std=c++17 -I../src model_test.cpp && ./a.out   (firstboot/build.sh --test)
// Two screens only: the install progress and files-missing. The device never asks for system files (they come with the EternalOS Connect install).
#include "model.h"
#include <cstdio>
#include <cstdlib>
using namespace Fb;
static int fails = 0, checks = 0;
#define CHECK(c) do { ++checks; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)

struct Fake : Backend {
    bool ready = false, storage = true, isInstalled = false, powered = false; InstallState inst; int startCalls = 0, filesCalls = 0;
    Files files() override { ++filesCalls; Files f; f.ready = ready; f.storage = storage; return f; }
    bool installed() override { return isInstalled; }
    bool startInstall() override { ++startCalls; return true; }
    InstallState install() override { return inst; }
    void powerOff() override { powered = true; }
};

static bool hasAny(const View& v, std::initializer_list<const char*> words) {
    std::string all = v.title + "\n" + v.body + "\n" + v.body2 + "\n" + v.label + "\n" + v.aside + "\n" + v.msg;
    for (auto& b : v.btns) all += "\n" + b.text;
    for (auto& t : v.tabs) all += "\n" + t.label;
    for (const char* w : words) if (all.find(w) != std::string::npos) return true;
    return false;
}

int main() {
    { // install mode: progress, then done exits at once; a failure explains and exits so the session can show the missing screen
        Fake f; Wizard w(f, Mode::Install); CHECK(w.screen() == "setup"); CHECK(f.startCalls == 1); CHECK(w.view().step == -1);
        CHECK(w.view().label == "Installing system files"); CHECK(w.view().title == "Setting Up"); CHECK(w.view().body == "Preparing your system files…");
        f.inst = {true, 10, "x", "", ""}; w.tick(); CHECK(!w.finished()); CHECK(w.view().pct == 10); f.inst = {false, 100, "", "done", ""}; w.tick(); CHECK(w.finished());
        Fake g; Wizard x(g, Mode::Install); g.inst = {false, 5, "", "failed", "step_failed"}; x.tick(); CHECK(x.modalOpen()); CHECK(!x.finished()); x.key(Key::A); CHECK(x.finished());
        Fake h; Wizard y(h, Mode::Install); y.key(Key::B); CHECK(y.screen() == "setup"); CHECK(!y.modalOpen());   // nothing to go back to while installing
    }
    { // files missing: says to set the card up again with EternalOS Connect; no on-device "add files" flow
        Fake f; Wizard w(f, Mode::Missing); auto v = w.view();
        CHECK(w.screen() == "missing"); CHECK(v.top == View::Warn); CHECK(v.title == "System files missing");
        CHECK(v.body.find("EternalOS Connect") != std::string::npos); CHECK(v.body.find("eternal.mu/os") != std::string::npos);
        CHECK(v.btns.size() == 2); CHECK(v.btns[0].text == "Retry"); CHECK(v.btns[1].text == "Power Off");
        CHECK(!hasAny(v, {"Add", "Copy to the card", "USB", "Check again", "Check Again"}));
    }
    { // the screen never leaves by itself (no polling loop); Retry re-checks once and leaves only when the files are back
        Fake f; Wizard w(f, Mode::Missing); const int base = f.filesCalls;
        for (int i = 0; i < 3; ++i) { w.tick(); CHECK(!w.finished()); } CHECK(f.filesCalls == base);
        f.ready = true; w.tick(); CHECK(!w.finished());                        // files appeared, but only Retry looks
        w.key(Key::A); CHECK(w.modalOpen()); CHECK(w.view().msg.find("Starting") != std::string::npos); w.key(Key::A); CHECK(w.finished());
        Fake g; Wizard x(g, Mode::Missing); x.key(Key::A); CHECK(x.modalOpen()); CHECK(x.view().msg.find("EternalOS Connect") != std::string::npos);
        CHECK(x.view().msg.find("Add") == std::string::npos); x.key(Key::A); CHECK(!x.modalOpen()); CHECK(!x.finished()); CHECK(x.screen() == "missing");
    }
    { // power off asks first, from the button and from B
        Fake f; Wizard w(f, Mode::Missing); w.key(Key::B); CHECK(w.modalOpen()); w.key(Key::B); CHECK(!w.modalOpen()); CHECK(!f.powered);
        w.key(Key::Down); CHECK(w.view().focus == 1); w.key(Key::A); CHECK(w.modalOpen()); CHECK(!f.powered); w.key(Key::A); CHECK(f.powered);
    }
    { // the card's ETERNALOS volume isn't mounted: a clear warning, never a file list; mounted: the normal screen
        Fake f; f.storage = false; Wizard w(f, Mode::Missing);
        CHECK(w.view().top == View::Warn); CHECK(w.view().title == "Card storage not ready"); CHECK(!hasAny(w.view(), {"Add your", "USB"}));
        Fake h; Wizard y(h, Mode::Missing); CHECK(y.view().title == "System files missing");
    }
    std::printf("%d checks, %d failed\n", checks, fails);
    return fails ? 1 : 0;
}

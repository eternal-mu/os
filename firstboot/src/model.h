// EternalOS first-boot client: the two screens the device itself shows, and what each press does. Pure C++ (no Qt, no sockets): the view draws a
// `View`, the backend talks to sysbridge, and tests/firstboot (model_test.cpp) drives this class with a fake backend. The device never asks for
// system files: they come with the EternalOS Connect install (docs/native-onboarding.md). Screens: "setup" (3DS install progress) and "missing".
#pragma once
#include <algorithm>
#include <functional>
#include <string>
#include <vector>

namespace Fb {

struct Files { bool ready = false, storage = true; };  // ready: at least one home is complete; storage: the card's ETERNALOS volume is mounted
struct InstallState { bool running = false; int pct = 0; std::string label, state, error; };  // state: "" | done | failed

/// Everything the client needs from the system. SysbridgeBackend implements it over the socket; tests use a fake.
struct Backend {
    virtual ~Backend() = default;
    virtual Files files() = 0;
    virtual bool installed() = 0;                                                  ///< HOME Menu already installed
    virtual bool startInstall() = 0;
    virtual InstallState install() = 0;
    virtual void powerOff() = 0;
};

enum class Mode { Install, Missing };
enum class Key { Up, Down, Left, Right, A, B, X };
enum class Kind { Primary, Pill, Tile, Opt, Key, KeyFn, KeyGo, Net };

struct Button {
    int i = 0; Kind kind = Kind::Pill; float x = 0, y = 0, w = 0, h = 0;
    std::string text, value, icon, sub; bool dim = false, chosen = false;
};
struct Tab { char pos = 'l'; std::string label; char key = 'B'; };  // pos l, r, or f (full width)

struct View {
    enum Top { Hero, Panel, Warn } top = Panel;
    std::string icon, title, body, body2, aside;
    int step = -1, steps = 6;
    std::string label; std::vector<Button> btns; std::vector<Tab> tabs;
    int page = 0, pages = 0, focus = -1, pct = -1;
    bool keyboard = false; std::string field; bool fieldEmpty = false;
    std::string msg;  // bottom screen text of a modal; empty when none
};

class Wizard {
public:
    Wizard(Backend& b, Mode m) : b_(b) {
        if (m == Mode::Install) { st_.push_back({"setup", 0}); startInstall(); }
        else { st_.push_back({"missing", 0}); files_ = b_.files(); }
    }
    bool finished() const { return finished_; }
    std::string screen() const { return st_.back().id; }
    bool modalOpen() const { return modal_.open; }

    // ---- input ----
    void key(Key k) {
        if (modal_.open) { if (k == Key::A) closeModal(true); else if (k == Key::B && modal_.cancel) closeModal(false); return; }
        if (k == Key::A) { activate(st_.back().sel); return; }
        if (k == Key::B) { back(); return; }
        if (k == Key::X) return;
        const int step = (k == Key::Up || k == Key::Left) ? -1 : (k == Key::Down || k == Key::Right) ? 1 : 0;
        const int n = (int)buttons().size(); if (n) st_.back().sel = std::max(0, std::min(n - 1, st_.back().sel + step));
    }
    void tap(int i) { if (modal_.open) { closeModal(true); return; } st_.back().sel = i; activate(i); }
    void tab(char key) { key == 'A' ? key_(Key::A) : key == 'B' ? key_(Key::B) : key_(Key::X); }
    /// Poll while idle (about once a second): install progress. The missing screen is not polled: only Retry looks again.
    void tick() {
        if (screen() != "setup") return;
        const InstallState s = b_.install(); pct_ = s.pct; label_ = s.label;
        if (s.state == "done") finished_ = true;
        else if (s.state == "failed") say("Couldn't set up the system files.\nSet the card up again\nwith EternalOS Connect.", false, [this] { finished_ = true; });  // the session then shows the missing screen
    }

    // ---- the view ----
    View view() const { return build(); }

private:
    struct Frame { std::string id; int sel = 0; };
    struct Modal { bool open = false, cancel = false; std::string text; std::function<void()> ok; } modal_;
    Backend& b_;
    Files files_; std::vector<Frame> st_; bool finished_ = false;
    int pct_ = 0; std::string label_;

    void key_(Key k) { key(k); }
    void say(const std::string& t, bool cancel = false, std::function<void()> ok = nullptr) { modal_ = {true, cancel, t, std::move(ok)}; }
    void closeModal(bool ok) { auto f = modal_.ok; modal_ = Modal{}; if (ok && f) f(); }
    void startInstall() { b_.startInstall(); pct_ = 0; label_ = ""; }
    void back() { if (screen() == "missing") say("Turn the system off?", true, [this] { b_.powerOff(); }); }

    // The buttons of the current screen, in focus order. Same numbers as the mockup.
    std::vector<Button> buttons() const {
        std::vector<Button> o;
        if (screen() == "missing") {
            Button r; r.i = 0; r.kind = Kind::Primary; r.x = 21; r.y = 92; r.w = 278; r.h = 50; r.text = "Retry"; r.icon = "again"; o.push_back(r);
            Button p; p.i = 1; p.kind = Kind::Pill; p.x = 32; p.y = 152; p.w = 256; p.h = 30; p.text = "Power Off"; p.icon = "power"; o.push_back(p);
        }
        return o;
    }
    void activate(int i) {
        if (screen() != "missing") return;
        if (i == 0) {
            files_ = b_.files();
            if (files_.ready && files_.storage) say("Files found.\nStarting…", false, [this] { finished_ = true; });
            else if (!files_.storage) say("The card storage isn't ready.\nPower off, check the card,\nthen try again.");
            else say("The system files are still missing.\nSet the card up again\nwith EternalOS Connect.");
        } else if (i == 1) say("Turn the system off?", true, [this] { b_.powerOff(); });
    }

    View build() const {
        View v; const std::string id = screen(); v.btns = buttons(); v.focus = st_.back().sel;
        if (id == "setup") { v.icon = "clock"; v.title = "Setting Up"; v.body = "Preparing your system files…"; v.body2 = "This takes a few minutes the first time.\nKeep the system on."; v.label = label_.empty() ? "Installing 3DS system files" : label_; v.pct = pct_; }
        else if (!files_.storage) { v.top = View::Warn; v.title = "Card storage not ready"; v.body = "The ETERNALOS storage on the card can't be used yet.\nA new card finishes preparing on its first start.\nIf this stays, set the card up again\nwith EternalOS Connect."; }
        else { v.top = View::Warn; v.title = "System files missing"; v.body = "This card is missing its system files.\nSet the card up again with EternalOS Connect\non a computer: eternal.mu/os"; }
        if (modal_.open) { v.msg = modal_.text; v.btns.clear(); v.tabs = modal_.cancel ? std::vector<Tab>{{'l', "Cancel", 'B'}, {'r', "OK", 'A'}} : std::vector<Tab>{{'r', "OK", 'A'}}; }
        return v;
    }
};

}  // namespace Fb

// EternalOS first-boot setup: the screens and what each press does. Pure C++ (no Qt, no sockets): the view draws a `View`, the backend
// talks to sysbridge, and tests/firstboot (model_test.cpp) drives this class with a fake backend. Mirrors the approved mockup
// (mockups/firstboot/index.html): same screens, same order, same layout numbers (design pixels: top 400x240, bottom 320x240).
#pragma once
#include <algorithm>
#include <cmath>
#include <functional>
#include <string>
#include <vector>

namespace Fb {

struct Net { std::string ssid, security; int signal = 0; };
struct FileItem { std::string id, mode, label; bool required = false, found = false; };
struct HomeOpt { std::string id, label; };  // an enabled home setup can start in
struct Files { std::vector<HomeOpt> start; std::string startDefault; bool ready = false, storage = true, three = true; std::vector<FileItem> items; std::vector<std::string> off; };  // ready: at least one home is complete; three: the 3DS files are; off: labels of the homes without files  // storage: the card's ETERNALOS volume is mounted
struct Lang { int id = 0; std::string name, english; };
struct Zone { std::string zone, city, label; };
struct InstallState { bool running = false; int pct = 0; std::string label, state, error; };  // state: "" | done | failed

/// Everything the wizard needs from the system. SysbridgeBackend implements it over the socket; tests use a fake.
struct Backend {
    virtual ~Backend() = default;
    virtual std::vector<Lang> languages() = 0;
    virtual std::vector<Zone> zones() = 0;
    virtual bool wifiEnabled() = 0;
    virtual void wifiEnable() = 0;
    virtual std::vector<Net> scan() = 0;
    virtual std::string connect(const Net& n, const std::string& password) = 0;  ///< "" = linked, else the sysbridge error code
    virtual std::string detectZone() = 0;                                         ///< IANA name or ""
    virtual Files files() = 0;
    virtual bool installed() = 0;                                                  ///< HOME Menu already installed
    virtual bool startInstall() = 0;
    virtual InstallState install() = 0;
    virtual std::string complete(const std::string& language, const std::string& zone, const std::string& start) = 0;  ///< "" = ok
    virtual std::string setCrashReports(const std::string& choice) = 0;  ///< automatic | ask | never (the `reports.auto` setting); "" = ok
    virtual void powerOff() = 0;
};

enum class Mode { Wizard, Install, Missing };
enum class Key { Up, Down, Left, Right, A, B, X };
enum class Kind { Primary, Pill, Tile, Opt, Key, KeyFn, KeyGo, Net };

struct Button {
    int i = 0; Kind kind = Kind::Pill; float x = 0, y = 0, w = 0, h = 0;
    std::string text, value, icon, sub; bool dim = false, chosen = false;
};
struct Tab { char pos = 'l'; std::string label; char key = 'B'; };  // pos l, r, or f (full width)
struct Row { bool header = false; std::string text, status; int state = 0; };  // state: 0 found, 2 not added (optional: no home needs any one set, only one complete home is needed)

struct View {
    enum Top { Hero, Panel, Files, How, Warn } top = Panel;
    std::string icon, title, body, body2, aside;
    std::vector<Row> rows; std::vector<std::string> how;  // Files rows; How lines
    int step = -1, steps = 6;
    std::string label; std::vector<Button> btns; std::vector<Tab> tabs;
    int page = 0, pages = 0, focus = -1, pct = -1;
    bool keyboard = false; std::string field; bool fieldEmpty = false;
    std::string msg;  // bottom screen text of a modal; empty when none
};

class Wizard {
public:
    Wizard(Backend& b, Mode m) : b_(b), mode_(m) {
        langs_ = b_.languages(); zones_ = b_.zones();
        for (auto& l : langs_) if (l.name == "English") lang_ = l.name;
        if (lang_.empty() && !langs_.empty()) lang_ = langs_[0].name;
        if (!zones_.empty()) zone_ = zones_[0].zone;
        files_ = b_.files(); installed_ = b_.installed();
        if (m == Mode::Install) { push("setup"); startInstall(); }
        else if (m == Mode::Missing) push("missing");
        else push("welcome");
    }
    bool finished() const { return finished_; }
    std::string screen() const { return st_.back().id; }
    bool modalOpen() const { return modal_.open; }
    const std::string& language() const { return lang_; }
    const std::string& zone() const { return zone_; }

    // ---- input ----
    void key(Key k) {
        if (modal_.open) { if (k == Key::A) closeModal(true); else if (k == Key::B && modal_.cancel) closeModal(false); return; }
        if (k == Key::A) { activate(focus()); return; }
        if (k == Key::B) { back(); return; }
        if (k == Key::X) { sideKey(); return; }
        move(k == Key::Left ? -1 : k == Key::Right ? 1 : 0, k == Key::Up ? -1 : k == Key::Down ? 1 : 0);
    }
    void tap(int i) { if (modal_.open) { closeModal(true); return; } st_.back().sel = i; activate(i); }
    void tab(char key) { key == 'A' ? key_(Key::A) : key == 'B' ? key_(Key::B) : key_(Key::X); }
    /// Poll while idle (about once a second): live file status, install progress.
    void tick() {
        const std::string id = screen();
        if (id == "files" || id == "missing") {
            files_ = b_.files();
            if (id == "missing" && files_.ready && !modal_.open) finished_ = true;  // the files are back: the session starts the install
        }
        if (id == "setup") {
            const InstallState s = b_.install(); pct_ = s.pct; label_ = s.label;
            if (s.state == "done") { installed_ = true; mode_ == Mode::Install ? (void)(finished_ = true) : (void)swapTo("done"); }
            else if (s.state == "failed") { say("Couldn't set up the system files.\nCheck them and try again.", false, [this] { if (mode_ == Mode::Install) { finished_ = true; } else { st_.pop_back(); } }); }
        }
    }
    void connectDone() {}

    // ---- the view ----
    View view() const { return build(); }

    static std::vector<std::string> howtoFor(int which) { return howto(which); }  ///< the two how-to pages (for tests)
private:
    struct Frame { std::string id; int sel = 0; };
    struct Modal { bool open = false, cancel = false; int top = 0; std::string text; std::function<void()> ok; } modal_;
    Backend& b_; Mode mode_;
    std::vector<Lang> langs_; std::vector<Zone> zones_; std::vector<Net> nets_; Files files_;
    std::vector<Frame> st_; std::string lang_, zone_, start_, pw_, reports_ = "ask"; Net net_; bool shift_ = false, autoZone_ = false, installed_ = false, finished_ = false, wifiOn_ = true, netsLoaded_ = false;
    int pct_ = 0; std::string label_;

    void key_(Key k) { key(k); }
    void push(const std::string& id, int sel = 0) { st_.push_back({id, id == "privacy" ? 1 : sel}); if (id == "wifi") { wifiOn_ = b_.wifiEnabled(); if (!wifiOn_) { b_.wifiEnable(); wifiOn_ = b_.wifiEnabled(); } nets_ = b_.scan(); } if (id == "files" || id == "missing") files_ = b_.files(); }
    void swapTo(const std::string& id) { st_.pop_back(); push(id); }
    int focus() const { return st_.back().sel; }
    void say(const std::string& t, bool cancel = false, std::function<void()> ok = nullptr, int top = 0) { modal_ = {true, cancel, top, t, std::move(ok)}; }
    void closeModal(bool ok) { auto f = modal_.ok; bool wasOk = ok; modal_ = Modal{}; if (wasOk && f) f(); }

    int pagesOf(int n) const { return (n + 3) / 4; }
    void startInstall() { b_.startInstall(); pct_ = 0; label_ = ""; }

    void back() {
        const std::string id = screen();
        if (id == "welcome") { say("Turn the system off?", true, [this] { b_.powerOff(); }); return; }
        if (id == "missing" || id == "setup" || id == "done") { if (id == "missing") say("Turn the system off?", true, [this] { b_.powerOff(); }); return; }
        if (st_.size() > 1) st_.pop_back();
    }
    void sideKey() {
        const std::string id = screen();
        if (id == "language") push("wifi");
        else if (id == "wifi") push("tz");
        else if (id == "tz" && !autoZone_) push("privacy");
        else if (id == "privacy") nextFromPrivacy();
        else if (id == "start") finish();
        else if (id == "tzlist") st_.pop_back();
    }

    /// The one-time question (docs/crash-reports.md): saved when the user moves on, so Next on the default is an answer too.
    void nextFromPrivacy() { const std::string e = b_.setCrashReports(reports_); if (!e.empty()) { say("Couldn't save your choice.\n(" + e + ")"); return; } push("files"); }

    // The buttons of the current screen, in focus order. Same numbers as the mockup.
    std::vector<Button> buttons() const {
        const std::string id = screen(); const int sel = st_.back().sel; std::vector<Button> o;
        auto B = [&](int i, Kind k, float x, float y, float w, float h, std::string t, std::string v = "", std::string ic = "") { Button b; b.i = i; b.kind = k; b.x = x; b.y = y; b.w = w; b.h = h; b.text = t; b.value = v; b.icon = ic; o.push_back(b); return &o.back(); };
        const int page = sel / 4;
        if (id == "welcome") B(0, Kind::Primary, 21, 72, 278, 62, "Get Started");
        else if (id == "language") { for (int k = 0; k < 4 && page * 4 + k < (int)langs_.size(); ++k) { auto* b = B(page * 4 + k, Kind::Opt, 22, 34 + k * 42, 276, 36, langs_[page * 4 + k].name, langs_[page * 4 + k].english); b->chosen = langs_[page * 4 + k].name == lang_; } }
        else if (id == "wifi") { for (int k = 0; k < 4 && page * 4 + k < (int)nets_.size(); ++k) { const Net& n = nets_[page * 4 + k]; B(page * 4 + k, Kind::Net, 22, 34 + k * 42, 276, 36, n.ssid, std::to_string(n.signal) + "%", n.security == "open" ? "" : "lock"); } }
        else if (id == "wifipw") return keyboard();
        else if (id == "privacy") {
            static const char* L[3] = {"Yes", "Ask each time", "Never"}; static const char* V[3] = {"automatic", "ask", "never"};
            for (int k = 0; k < 3; ++k) { auto* b = B(k, Kind::Opt, 22, 34 + k * 42, 276, 36, L[k]); b->chosen = reports_ == V[k]; }
        }
        else if (id == "start") { for (int k = 0; k < 4 && page * 4 + k < (int)files_.start.size(); ++k) { auto* b = B(page * 4 + k, Kind::Opt, 22, 34 + k * 42, 276, 36, files_.start[page * 4 + k].label); b->chosen = files_.start[page * 4 + k].id == start_; } }
        else if (id == "tz" && autoZone_) { B(0, Kind::Primary, 21, 18, 278, 58, "Use " + cityOf(zone_)); B(1, Kind::Pill, 32, 96, 256, 34, "Choose another", "", "pin"); }
        else if (id == "tz" || id == "tzlist") { for (int k = 0; k < 4 && page * 4 + k < (int)zones_.size(); ++k) { auto* b = B(page * 4 + k, Kind::Opt, 22, 34 + k * 42, 276, 36, zones_[page * 4 + k].city, offsetOf(zones_[page * 4 + k].label)); b->chosen = zones_[page * 4 + k].zone == zone_; } }
        else if (id == "files") {
            B(0, Kind::Tile, 22, 28, 136, 58, "Connect over USB", "", "usb"); B(1, Kind::Tile, 162, 28, 136, 58, "Copy to the card", "", "card");
            B(2, Kind::Pill, 32, 96, 256, 32, "Check again", "", "again"); B(3, Kind::Primary, 21, 142, 278, 50, "Continue")->dim = !files_.ready;
        } else if (id == "missing") {
            B(0, Kind::Tile, 22, 18, 136, 58, "Connect over USB", "", "usb"); B(1, Kind::Tile, 162, 18, 136, 58, "Copy to the card", "", "card");
            B(2, Kind::Primary, 21, 92, 278, 50, "Check Again", "", "again")->dim = !files_.ready; B(3, Kind::Pill, 32, 152, 256, 30, "Power Off", "", "power");
        } else if (id == "done") B(0, Kind::Primary, 21, 72, 278, 62, "Start");
        return o;
    }
    std::vector<Button> keyboard() const {
        std::vector<Button> o; static const char* rows[3] = {"1234567890", "qwertyuiop", "asdfghjkl"}; int i = 0;
        auto add = [&](char ch, float x, float y, float w, float h, Kind k, const std::string& t) { Button b; b.i = i++; b.kind = k; b.x = x; b.y = y; b.w = w; b.h = h; b.text = t; b.sub = std::string(1, ch); o.push_back(b); };
        for (int r = 0; r < 3; ++r) { const std::string s = rows[r]; const float x0 = (320 - (s.size() * 30 - 2)) / 2; for (size_t k = 0; k < s.size(); ++k) add(s[k], x0 + k * 30, 36 + r * 34, 28, 30, Kind::Key, key_label(s[k])); }
        float x = 8; const float y = 36 + 3 * 34; add('^', x, y, 36, 30, Kind::KeyFn, "up"); x += 39;
        for (char c : std::string("zxcvbnm")) { add(c, x, y, 28, 30, Kind::Key, key_label(c)); x += 31; }
        add('<', x, y, 36, 30, Kind::KeyFn, "back");
        add(' ', 41, 36 + 4 * 34, 168, 30, Kind::KeyFn, "space"); add('\n', 215, 36 + 4 * 34, 64, 30, Kind::KeyGo, "Join");
        return o;
    }
    std::string key_label(char c) const { return std::string(1, shift_ && c >= 'a' && c <= 'z' ? char(c - 32) : c); }
    static std::string cityOf(const std::string& zone) { const size_t p = zone.rfind('/'); std::string c = p == std::string::npos ? zone : zone.substr(p + 1); std::replace(c.begin(), c.end(), '_', ' '); return c; }
    static std::string offsetOf(const std::string& label) { const size_t p = label.find(" · "); return p == std::string::npos ? label : label.substr(0, p); }
    std::string cityFor(const std::string& zone) const { for (auto& z : zones_) if (z.zone == zone) return z.city; return cityOf(zone); }
    std::string labelFor(const std::string& zone) const { for (auto& z : zones_) if (z.zone == zone) return z.label; return ""; }

    void activate(int i) {
        const std::string id = screen(); auto bs = buttons(); const Button* b = nullptr; for (auto& x : bs) if (x.i == i) b = &x; if (!b) return;
        st_.back().sel = i;
        if (id == "welcome") push("language", (int)(std::find_if(langs_.begin(), langs_.end(), [&](const Lang& l) { return l.name == lang_; }) - langs_.begin()));
        else if (id == "language") lang_ = langs_[i].name;
        else if (id == "wifi") { net_ = nets_[i]; pw_.clear(); if (net_.security == "open") connect(); else push("wifipw"); }
        else if (id == "wifipw") typeKey(b->sub[0]);
        else if (id == "tz" && autoZone_) { if (i == 0) push("privacy"); else { size_t k = 0; for (; k < zones_.size(); ++k) if (zones_[k].zone == zone_) break; autoZone_ = false; push("tzlist", (int)(k < zones_.size() ? k : 0)); } }
        else if (id == "tz" || id == "tzlist") zone_ = zones_[i].zone;
        else if (id == "start") start_ = files_.start[i].id;
        else if (id == "privacy") { static const char* V[3] = {"automatic", "ask", "never"}; reports_ = V[i]; }
        else if (id == "files" || id == "missing") filesButton(id, i);
        else if (id == "done") { finished_ = true; }
    }
    void filesButton(const std::string& id, int i) {
        if (i == 0) say("Connect over USB", false, nullptr, 1); else if (i == 1) say("Copy to the card", false, nullptr, 2);
        else if (id == "files" && i == 2) files_ = b_.files();
        else if (id == "files" && i == 3) {
            files_ = b_.files();
            if (!files_.storage) { say("The card storage isn't ready.\nPower off, check the card,\nthen start again."); return; }
            if (!files_.ready) { say("No system files yet.\nAdd the files for any one system\n(3DS, DS or DSi), then check again."); return; }
            if (files_.start.size() > 1) {   // several homes are on: ask which one starts (the first is preselected)
                size_t k = 0; for (size_t j = 0; j < files_.start.size(); ++j) if (files_.start[j].id == files_.startDefault) k = j;
                start_ = files_.start[k].id; push("start", (int)k); return;
            }
            start_ = files_.start.size() == 1 ? files_.start[0].id : "";   // one home: no question, it starts
            finish();
        } else if (id == "missing" && i == 2) { files_ = b_.files(); if (files_.ready) say("Files found.\nStarting…", false, [this] { finished_ = true; }); }
        else if (id == "missing" && i == 3) say("Turn the system off?", true, [this] { b_.powerOff(); });
    }
    /// Save the language, zone and start home, then install (3DS files not installed yet) or finish.
    void finish() {
        const std::string err = b_.complete(lang_, zone_, start_);
        if (!err.empty()) { say("Couldn't save your choices.\n(" + err + ")"); return; }
        if (b_.installed()) { installed_ = true; swapTo("done"); }
        else if (!files_.three) swapTo("done");          // a DS or DSi only card: nothing to install, that home starts
        else { startInstall(); push("setup"); }
    }
    void typeKey(char c) {
        if (c == '^') shift_ = !shift_;
        else if (c == '<') { if (!pw_.empty()) pw_.pop_back(); }
        else if (c == '\n') connect();
        else { pw_ += shift_ && c >= 'a' && c <= 'z' ? char(c - 32) : c; shift_ = false; }
    }
    void connect() {
        const std::string err = b_.connect(net_, pw_);
        if (err.empty()) {
            say("Connected to " + net_.ssid + ".\nSetting your time zone…", false, [this] {
                const std::string z = b_.detectZone(); autoZone_ = !z.empty(); if (autoZone_) zone_ = z;
                while (screen() != "wifi") st_.pop_back();
                push("tz");
            });
        } else {
            const bool wrong = err == "bad_password";  // wrong password: stay on the keyboard; anything else: back to the list
            say("Couldn't connect to " + net_.ssid + (wrong ? ".\nCheck the password and try again." : ".\nTry again or skip."), false, [this, wrong] { if (!wrong) { while (screen() != "wifi") st_.pop_back(); } });
        }
    }
    void move(int dx, int dy) {
        const std::string id = screen(); Frame& f = st_.back(); auto bs = buttons(); if (bs.empty()) return;
        if (id == "wifipw") {
            const Button* c = nullptr; for (auto& b : bs) if (b.i == f.sel) c = &b; if (!c) c = &bs[0];
            const float cx = c->x + c->w / 2, cy = c->y + c->h / 2; const Button* best = nullptr; float bd = 1e9f;
            for (auto& b : bs) { if (&b == c) continue; const float bx = b.x + b.w / 2, by = b.y + b.h / 2;
                if (dx && (((bx - cx) > 0) - ((bx - cx) < 0) != dx || std::fabs(by - cy) > 4)) continue;
                if (dy && (((by - cy) > 0) - ((by - cy) < 0)) != dy) continue;
                const float d = dx ? std::fabs(bx - cx) : std::fabs(by - cy) * 4 + std::fabs(bx - cx); if (d < bd) { bd = d; best = &b; } }
            if (best) f.sel = best->i;
            return;
        }
        const int step = dy ? dy : dx;
        if (id == "privacy") { f.sel = std::max(0, std::min(2, f.sel + step)); }
        else if (id == "language" || id == "start" || id == "wifi" || id == "tzlist" || (id == "tz" && !autoZone_)) {
            const int n = id == "language" ? (int)langs_.size() : id == "start" ? (int)files_.start.size() : id == "wifi" ? (int)nets_.size() : (int)zones_.size(); if (n) f.sel = (f.sel + step + n) % n;
        } else if (id == "files" || id == "missing") {
            static const int g[3][2] = {{0, 1}, {2, -1}, {3, -1}}; int r = 0; for (int k = 0; k < 3; ++k) if (g[k][0] == f.sel || g[k][1] == f.sel) r = k;
            if (dy) { const int nr = std::max(0, std::min(2, r + dy)); const int col = g[r][1] == f.sel ? 1 : 0; f.sel = g[nr][col == 1 && g[nr][1] >= 0 ? 1 : 0]; }
            else if (dx && r == 0) f.sel = dx > 0 ? 1 : 0;
        } else { int idx = 0; for (size_t k = 0; k < bs.size(); ++k) if (bs[k].i == f.sel) idx = (int)k; f.sel = bs[std::max(0, std::min((int)bs.size() - 1, idx + step))].i; }
    }

    int stepOf(const std::string& id) const { static const char* S[] = {"language", "wifi", "tz", "privacy", "files", "setup"}; for (int k = 0; k < 6; ++k) if (id == S[k]) return k; if (id == "start") return 4; if (id == "wifipw") return 1; if (id == "tzlist") return 2; return -1; }

    View build() const {
        View v; const std::string id = screen(); const Frame& f = st_.back(); v.btns = buttons(); v.focus = f.sel; v.step = mode_ == Mode::Wizard ? stepOf(id) : -1;
        const int n = id == "language" ? (int)langs_.size() : id == "start" ? (int)files_.start.size() : id == "wifi" ? (int)nets_.size() : (id == "tz" && !autoZone_) || id == "tzlist" ? (int)zones_.size() : 0;
        if (n > 4) { v.pages = pagesOf(n); v.page = f.sel / 4; }
        if (id == "welcome") { v.top = View::Hero; v.title = "Welcome to EternalOS"; v.body = "Let's set up your system · about two minutes"; v.tabs = {{'l', "Power Off", 'B'}}; }
        else if (id == "language") { v.icon = "globe"; v.title = "Language"; v.body = "Menus, system apps and all three modes (3DS, DS and DSi) use this language."; v.aside = "Selected: " + lang_; v.tabs = {{'l', "Back", 'B'}, {'r', "Next", 'X'}}; }
        else if (id == "wifi") { v.icon = "wifi"; v.title = "Wi-Fi"; v.body = "Connect to a network so we can set your time zone and find updates."; v.body2 = "You can skip this and join later in Settings."; if (!wifiOn_ || nets_.empty()) v.label = wifiOn_ ? "No networks found." : "Wi-Fi is off."; v.tabs = {{'l', "Back", 'B'}, {'r', "Skip", 'X'}}; }
        else if (id == "wifipw") { v.icon = "lock"; v.title = "Password"; v.body = "Enter the password for"; v.body2 = net_.ssid; v.aside = net_.security + " · signal " + std::to_string(net_.signal) + "%"; v.keyboard = true; v.fieldEmpty = pw_.empty(); v.field = pw_.empty() ? "Password" : std::string(std::min<size_t>(pw_.size(), 20), '*'); v.tabs = {{'l', "Cancel", 'B'}}; }
        else if (id == "tz" && autoZone_) { v.icon = "clock"; v.title = "Time Zone"; v.body = "Detected from your network"; v.body2 = cityFor(zone_); v.aside = labelFor(zone_); v.tabs = {{'l', "Back", 'B'}}; }
        else if (id == "tz" || id == "tzlist") { v.icon = id == "tz" ? "clock" : "pin"; v.title = id == "tz" ? "Time Zone" : "Choose Time Zone"; const Zone& z = zones_[std::min<size_t>(f.sel, zones_.size() - 1)]; v.body = id == "tz" ? "No network time zone here. Pick the zone you are in." : z.city; v.body2 = z.city + " · " + z.label; v.aside = "Current: " + cityFor(zone_); v.tabs = id == "tz" ? std::vector<Tab>{{'l', "Back", 'B'}, {'r', "Next", 'X'}} : std::vector<Tab>{{'l', "Back", 'B'}}; }
        else if (id == "privacy") { v.icon = "lock"; v.title = "Crash Reports"; v.body = "Send crash reports automatically?"; v.body2 = "Logs only, with names and addresses removed. Never your games or saves."; v.aside = "Change it any time in Settings."; v.tabs = {{'l', "Back", 'B'}, {'r', "Next", 'X'}}; }
        else if (id == "start") { v.icon = "power"; v.title = "Start In"; v.body = "Which system starts when you turn the device on?"; v.body2 = "Change it any time in Settings."; v.aside = "Selected: " + startLabel(); v.tabs = {{'l', "Back", 'B'}, {'r', "Next", 'X'}}; }
        else if (id == "files") { v.top = View::Files; v.icon = "load"; v.title = "Your System Files"; v.label = "Add your files"; v.rows = rows(); v.tabs = {{'l', "Back", 'B'}}; if (!files_.storage) noStorage(v); }
        else if (id == "setup") { v.icon = "clock"; v.title = "Setting Up"; v.body = "Preparing your system files…"; v.body2 = "This takes a few minutes the first time.\nKeep the system on."; v.label = label_.empty() ? "Installing 3DS system files" : label_; v.pct = pct_; }
        else if (id == "done") { v.top = View::Hero; v.title = "You're all set"; v.body = doneBody(); }
        else if (id == "missing") { v.top = View::Warn; v.title = "System files missing"; v.body = "No system has its files on the card.\nAdd the files for any one system (3DS, DS or DSi). The card may have been swapped."; if (!files_.storage) noStorage(v); }
        if (modal_.open) {
            v.msg = modal_.top ? "Press OK to go back." : modal_.text; v.btns.clear(); v.tabs = modal_.cancel ? std::vector<Tab>{{'l', "Cancel", 'B'}, {'r', "OK", 'A'}} : std::vector<Tab>{{'r', "OK", 'A'}};
            if (modal_.top) { v.top = View::How; v.icon = modal_.top == 1 ? "usb" : "card"; v.title = modal_.text; v.how = howto(modal_.top); }
        }
        return v;
    }
    /// The ETERNALOS volume isn't mounted (new card not grown yet, or unformatted): say so instead of listing files that can't be there.
    static void noStorage(View& v) { v.top = View::Warn; v.rows.clear(); v.title = "Card storage not ready"; v.body = "The ETERNALOS storage on the card can't be used yet.\nA new card finishes preparing on its first start.\nIf this stays, check or re-flash the card."; }
    /// The summary: which homes are off, and how to turn them on.
    std::string startLabel() const { for (auto& h : files_.start) if (h.id == start_) return h.label; return ""; }
    std::string doneBody() const {
        const std::string st = startLabel().empty() ? "" : "Starts in " + startLabel() + ".\n";
        if (files_.off.empty()) return st + "Every system is ready";
        std::string o; for (size_t k = 0; k < files_.off.size(); ++k) o += (k ? (k + 1 == files_.off.size() ? " and " : ", ") : "") + files_.off[k];
        return st + o + (files_.off.size() > 1 ? " are off." : " is off.") + "\nAdd the files from EternalOS Connect to turn them on.";
    }
    std::vector<Row> rows() const {
        std::vector<Row> r; std::string last;
        for (auto& it : files_.items) {
            if (it.mode != last) { last = it.mode; std::string m = last == "3ds" ? "3DS" : last == "ds" ? "DS" : "DSi"; r.push_back({true, m, "", 0}); }
            r.push_back({false, it.label, it.found ? "Found" : "Not added (optional)", it.found ? 0 : 2});
        }
        return r;
    }
    static std::vector<std::string> howto(int which) {
        if (which == 1) return {"Connect over USB", "1. Plug the system into a computer.", "2. In Chrome or Edge open eternal.mu/os/connect", "3. Pick your system files folder.", "Files copy straight onto the card. Nothing leaves your computer."};
        return {"Copy to the card", "1. Power off and take out the card.", "2. On a computer open the ETERNALOS drive, then the system folder.", "3. Copy your files into 3ds, ds or dsi, put the card back and power on.", "3DS: system/3ds · DS: system/ds · DSi: system/dsi"};
    }
};

}  // namespace Fb

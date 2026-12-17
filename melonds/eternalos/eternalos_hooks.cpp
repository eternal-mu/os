// ds-os melonDS patch: see eternalos_hooks.h and docs/melonds-patch.md.
#include "eternalos_hooks.h"

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <filesystem>
#include <future>
#include <fstream>
#include <functional>
#include <mutex>
#include <set>
#include <type_traits>
#include <optional>
#include <ctime>
#include <sstream>
#include <thread>
#include <unistd.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>

#include <QApplication>
#include <QDateTime>
#include <QFileInfo>
#include <QImage>
#include <QPainter>
#include <QPixmap>
#include <QWidget>

#include "DSi.h"
#include "dsi_launch.h"
#include "DSi_I2C.h"
#include "EmuInstance.h"
#include "EmuThread.h"
#include "Config.h"
#include "LAN.h"
#include "MPInterface.h"
#include "NDS.h"
#include "SPI.h"
#include "Window.h"

#include "core/eternalos/overlay_json.h"
#include "core/eternalos/sb_client.h"
#include "core/eternalos/sb_guest.h"
#include "ctl.h"
#include "hw_map.h"
#include "mailbox.h"
#include "mailbox_gate.h"
#include "overlay_qt.h"
#include "wifi_gate.h"
#include "ra_hooks.h"

namespace EternalOS {

namespace {

using Clock = std::chrono::steady_clock;
double Secs() { return std::chrono::duration<double>(Clock::now().time_since_epoch()).count(); }
long long EpochMs() { return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::system_clock::now().time_since_epoch()).count(); }

std::string EnvOr(const char* k, const char* def) {
    const char* v = std::getenv(k);
    return v && *v ? v : def;
}
std::string RunDir() { return EnvOr("ETERNALOS_RUN", "/run/eternalos"); }

std::string Esc(const std::string& s) {
    std::string o;
    for (char c : s) {
        if (c == '"' || c == '\\') o += '\\', o += c;
        else if (static_cast<unsigned char>(c) < 0x20) o += ' ';
        else o += c;
    }
    return o;
}

/// A thread that runs posted jobs in order (sysbridge lines, mailbox round trips).
class Jobs {
public:
    Jobs() : th_([this] { Loop(); }) {}
    ~Jobs() {
        {
            std::scoped_lock l{m_};
            stop_ = true;
        }
        cv_.notify_all();
        th_.join();
    }
    void Post(std::function<void()> f) {
        {
            std::scoped_lock l{m_};
            if (q_.size() < 64) q_.push_back(std::move(f));
        }
        cv_.notify_one();
    }

private:
    void Loop() {
        for (;;) {
            std::function<void()> f;
            {
                std::unique_lock l{m_};
                cv_.wait(l, [&] { return stop_ || !q_.empty(); });
                if (stop_) return;
                f = std::move(q_.front());
                q_.pop_front();
            }
            f();
        }
    }
    std::mutex m_;
    std::condition_variable cv_;
    std::deque<std::function<void()>> q_;
    bool stop_ = false;
    std::thread th_;
};

std::optional<JVal> Call(const std::string& line, int timeout_ms = 800) {
    auto r = ParseJson(SbRoundTrip(line, timeout_ms));
    if (!r || !r->Bool("ok")) return std::nullopt;
    return r;
}

} // namespace

struct Hooks::Impl {
    EmuInstance* ei;
    EmuThread* et;
    const std::string session = std::to_string(::getpid()) + "-" + std::to_string(std::time(nullptr));
    const int state_slot = std::atoi(EnvOr("ETERNALOS_STATE_SLOT", "8").c_str());
    const bool test_hooks = EnvOr("ETERNALOS_TEST_HOOKS", "0") == "1";
    std::atomic<bool> stop{false};

    // ---- values the other threads learned, applied by the emulation thread
    std::atomic<int> pw_percent{-1}, pw_level{-1}, pw_charging{-1}, pw_lid{-1}; ///< -1 = sysbridge has not said
    std::atomic<int> store_brightness{-1};
    std::atomic<int> lid_want{-1};
    std::atomic<bool> lid_setting{true}; ///< overlay.lid.close (default on): the handheld's lid closes the game's lid; off = the game never sees it
    // ---- what the guest has now (written by the emulation thread, shown in the status)
    std::atomic<int> g_console{-1}, g_batt_okay{-1}, g_batt_level{-1}, g_batt_charging{-1}, g_lid{-1}, g_pb{0}, g_step{-1};
    std::atomic<long long> ticks{0}, beats{0}, beats_queued{0}, last_beat_ms{0}, mbx_requests{0}, mbx_served{0}, mbx_rejected{0}, opens{0},
        saved{0}, loaded{0}, pb_presses{0}, shots{0};
    std::atomic<bool> mbx_bound{false}, running{false}, active{false}, overlay_open{false};
    std::atomic<size_t> mbx_off{0};
    std::mutex last_m;
    std::string last_state, last_shot;

    // ---- emulation-thread plumbing
    std::mutex emu_m;
    std::deque<std::function<void()>> emu_q;
    std::deque<std::pair<double, std::function<void()>>> emu_timed;
    std::mutex reply_m;
    std::deque<std::string> replies;
    Mailbox::Port port;
    double next_beat = 0, next_apply = 0;
    int brightness_applied_step = -1;
    double guest_hold = 0; ///< after the guest moved brightness, ignore the (stale) store value until sysbridge has taken ours

    Jobs jobs; // beat + mailbox round trips: never behind a slow poll
    std::thread poller, ctl;
    std::unique_ptr<RaHooks> ra;          // RetroAchievements (docs/retroachievements.md)
    DsiLaunch dsi_launch;                 // DSi Menu tiles of EternalOS titles direct-boot their .nds (dsi_launch.h)
    // ---- local play (docs/local-play.md): melonDS LAN without the Qt dialogs. The interface is swapped only on the emulation thread
    // (MPInterface::Get().Process() runs there every pass); lan_mode / lan_players are what the other threads may read.
    std::atomic<int> lan_mode{0}; ///< 0 off, 1 host, 2 client, 3 joining (StartClient blocks up to 5 s: it runs on the control thread)
    std::atomic<int> lan_players{0}, lan_max{0};
    double next_lan = 0;
    std::atomic<bool> resume_load{false}; ///< the next state load is the sleep keeper's resume, not the player's: hardcore ends instead of refusing

    explicit Impl(EmuInstance* e) : ei(e), et(e->getEmuThread()), ra(std::make_unique<RaHooks>(e, e->getEmuThread())), dsi_launch(e) {
        poller = std::thread([this] { PollLoop(); });
        ctl = std::thread([this] { CtlLoop(); });
    }
    ~Impl() {
        stop = true;
        poller.join();
        ctl.join();
    }

    void RunOnEmu(std::function<void()> f) {
        std::scoped_lock l{emu_m};
        emu_q.push_back(std::move(f));
    }
    void RunAfter(double sec, std::function<void()> f) {
        std::scoped_lock l{emu_m};
        emu_timed.emplace_back(Secs() + sec, std::move(f));
    }
    void OnGui(std::function<void()> f) { QMetaObject::invokeMethod(qApp, std::move(f), Qt::QueuedConnection); }

    // ================================================================================== emulation thread
    void Tick() {
        const double now = Secs();
        ++ticks;
        dsi_launch.Tick();
        if (now >= next_beat) { // a hung loop stops queueing beats: that is the whole point
            next_beat = now + 3.0;
            ++beats_queued;
            jobs.Post([this] {
                if (Call(R"({"cmd":"app.beat"})")) {
                    ++beats;
                    last_beat_ms = EpochMs();
                }
            });
        }
        std::deque<std::function<void()>> todo;
        {
            std::scoped_lock l{emu_m};
            todo.swap(emu_q);
            while (!emu_timed.empty() && emu_timed.front().first <= now) {
                todo.push_back(std::move(emu_timed.front().second));
                emu_timed.pop_front();
            }
        }
        for (auto& f : todo) f();
        if (lan_mode.load() == 1 || lan_mode.load() == 2) RefreshLan(now);

        melonDS::NDS* nds = ei->getNDS();
        running = et->emuIsRunning();
        active = et->emuIsActive();
        if (!nds) {
            g_console = -1;
            return;
        }
        g_console = nds->ConsoleType;
        if (now >= next_apply) {
            next_apply = now + 0.1;
            ApplyHardware(nds);
            PumpCheats(nds);
        }
        PumpMailbox(nds);
        ra->Tick(nds, et->emuIsRunning());
    }

    // ================================================================================== local play (melonDS LAN)
    static melonDS::LAN& Lan() { return static_cast<melonDS::LAN&>(melonDS::MPInterface::Get()); }

    /// Same two steps as main.cpp's setMPInterface, minus its window updates (those are Qt: OnGui below).
    void UseInterface(melonDS::MPInterfaceType type) {
        melonDS::MPInterface::Set(type);
        melonDS::MPInterface::Get().SetRecvTimeout(Config::GetGlobalTable().GetInt("MP.RecvTimeout"));
        OnGui([type, e = ei] {
            if (MainWindow* w = e->getMainWindow()) w->updateMPInterface(type);
        });
    }

    /// Emulation thread, every 250 ms while a session is on: who is in (Host or Client entries only: connecting and gone players do not count).
    void RefreshLan(double now) {
        if (now < next_lan) return;
        next_lan = now + 0.25;
        int n = 0;
        for (const auto& p : Lan().GetPlayerList())
            if (p.Status == melonDS::LAN::Player_Host || p.Status == melonDS::LAN::Player_Client) ++n;
        lan_players = n;
    }

    /// Runs `f` on the emulation thread and waits for its answer (a reply line); the emulation loop must tick for this to answer.
    std::string OnEmuWait(std::function<std::string()> f, int ms = 4000) {
        auto p = std::make_shared<std::promise<std::string>>();
        auto fut = p->get_future();
        RunOnEmu([p, f = std::move(f)] { p->set_value(f()); });
        if (fut.wait_for(std::chrono::milliseconds(ms)) != std::future_status::ready) return Reply(false, R"(,"error":"timeout")");
        return fut.get();
    }

    std::string LanEnd() { // emulation thread: idempotent
        if (lan_mode.load() == 0) return Reply(true);
        Lan().EndSession();
        UseInterface(melonDS::MPInterface_Local);
        lan_mode = 0, lan_players = 0, lan_max = 0;
        return Reply(true);
    }

    std::string LanHost(const std::string& name, int n) {
        return OnEmuWait([this, name, n] {
            if (lan_mode.load() != 0) return Reply(false, R"(,"error":"busy")");
            UseInterface(melonDS::MPInterface_LAN);
            if (!Lan().StartHost(name.c_str(), n)) {
                UseInterface(melonDS::MPInterface_Local);
                return Reply(false, R"(,"error":"start_failed")");
            }
            lan_mode = 1, lan_max = n, lan_players = 1;
            return Reply(true);
        });
    }

    std::string LanJoin(const std::string& addr, const std::string& name) {
        const std::string r = OnEmuWait([this] {
            if (lan_mode.load() != 0) return Reply(false, R"(,"error":"busy")");
            UseInterface(melonDS::MPInterface_LAN); // Process() ignores an interface that is not Active yet, so the connect can run off this thread
            lan_mode = 3;
            return Reply(true);
        });
        if (r.find(R"("ok":true)") == std::string::npos) return r;
        const bool ok = Lan().StartClient(name.c_str(), addr.c_str()); // blocks up to 5 s: not on the emulation thread
        return OnEmuWait([this, ok] {
            if (!ok) {
                UseInterface(melonDS::MPInterface_Local);
                lan_mode = 0;
                return Reply(false, R"(,"error":"start_failed")");
            }
            lan_mode = 2, lan_max = Lan().GetMaxPlayers(), lan_players = 2;
            return Reply(true);
        });
    }

    std::string LanJson() const {
        const int m = lan_mode.load();
        return LanStatusJson(m == 1 ? "host" : m == 2 || m == 3 ? "client" : "off", lan_players.load(), lan_max.load());
    }

    bool Allow(Gate g) {
        if (g == Gate::StateLoad && resume_load.exchange(false)) return ra->ResumedFromState(), true; // the keeper's wake-up load
        using F = Ra::Feature;
        return ra->Allow(g == Gate::StateLoad ? F::StateLoad : g == Gate::UndoStateLoad ? F::UndoStateLoad : g == Gate::SlowMo ? F::SlowMo
                                                                                                         : g == Gate::FrameStep ? F::FrameStep : F::Cheats);
    }

    void ApplyHardware(melonDS::NDS* nds) {
        const bool dsi = nds->ConsoleType == 1;
        const int pct = pw_percent, lvl = pw_level, chg = pw_charging;
        if (pw_percent >= 0 || pw_level >= 0) { // battery: only once sysbridge has told us (static config values stay until then)
            if (dsi) {
                auto* b = static_cast<melonDS::DSi*>(nds)->I2C.GetBPTWL();
                if (lvl >= 0 && b->GetBatteryLevel() != DsiBatteryLevel(lvl)) b->SetBatteryLevel(DsiBatteryLevel(lvl));
                if (chg >= 0 && b->GetBatteryCharging() != (chg != 0)) b->SetBatteryCharging(chg != 0);
                g_batt_level = b->GetBatteryLevel(), g_batt_charging = b->GetBatteryCharging();
            } else if (pct >= 0) {
                auto* p = nds->SPI.GetPowerMan();
                if (p->GetBatteryLevelOkay() != DsBatteryOkay(pct)) p->SetBatteryLevelOkay(DsBatteryOkay(pct));
                g_batt_okay = p->GetBatteryLevelOkay();
            }
        }
        // lid: the sysbridge report or the control line; the same value for the guest either way
        int want = lid_want;
        if (want < 0 && pw_lid >= 0 && lid_setting) want = pw_lid;
        if (want >= 0 && nds->IsLidClosed() != (want != 0)) nds->SetLidClosed(want != 0);
        g_lid = nds->IsLidClosed();
        // brightness (DSi): one value. The guest's own setting moved -> the store follows; the store moved -> the guest follows.
        if (dsi) {
            auto* b = static_cast<melonDS::DSi*>(nds)->I2C.GetBPTWL();
            const int guest = b->GetBacklightLevel(), store = store_brightness;
            if (brightness_applied_step < 0) brightness_applied_step = guest;
            if (guest != brightness_applied_step) { // the user changed it in the DSi's own settings
                brightness_applied_step = guest;
                const int pctv = StepToBrightness(guest);
                store_brightness = pctv;
                guest_hold = Secs() + 4.0;
                jobs.Post([pctv] { Call(R"({"cmd":"settings.set","key":"display.brightness","value":)" + std::to_string(pctv) + "}"); });
            } else if (store > 0 && Secs() >= guest_hold && BrightnessToStep(store) != guest) {
                b->SetBacklightLevel(static_cast<uint8_t>(BrightnessToStep(store)));
                brightness_applied_step = b->GetBacklightLevel();
            }
            g_step = b->GetBacklightLevel();
        } else {
            g_step = -1;
        }
    }

    void PowerButton(bool held) {
        melonDS::NDS* nds = ei->getNDS();
        if (!nds || nds->ConsoleType != 1) return;
        auto* b = static_cast<melonDS::DSi*>(nds)->I2C.GetBPTWL();
        if (held) b->SetPowerButtonHeld(Secs()), ++pb_presses;
        else b->SetPowerButtonReleased(Secs());
        g_pb = held;
    }

    /// The mailbox serves only our own applets (mailbox_gate.h): the ROM launch.json names (the launcher writes it, the guest cannot), or the one the DSi Menu tile booted.
    bool MailboxAllowed(melonDS::NDS* nds) {
        return RomMayUseSysbridge(LaunchField("game"), EnvOr("ETERNALOS_APPLETS_DIR", "/usr/share/eternalos/applets")) || dsi_launch.BootedOwnTitle(nds);
    }

    void PumpMailbox(melonDS::NDS* nds) {
        {
            std::string line;
            for (;;) { // replies first, so a guest that polls once per frame gets its answer on the next
                {
                    std::scoped_lock l{reply_m};
                    if (replies.empty()) break;
                    line = std::move(replies.front());
                    replies.pop_front();
                }
                port.Reply(nds->MainRAM, nds->MainRAMMask + 1, line);
                ++mbx_served;
            }
        }
        std::string req;
        if (port.Poll(nds->MainRAM, nds->MainRAMMask + 1, req)) {
            ++mbx_requests;
            if (!MailboxAllowed(nds)) { // SR-05: not one of our applets (docs/security-review.md): answered, never forwarded, not even ra.*
                std::fill(req.begin(), req.end(), '\0');
                port.Reply(nds->MainRAM, nds->MainRAMMask + 1, R"({"v":1,"ok":false,"error":"refused"})");
                ++mbx_served;
                mbx_bound = port.Bound(), mbx_off = port.Offset(), mbx_rejected = port.Rejected();
                return;
            }
            std::string ra_reply;
            if (ra->Mailbox(req, ra_reply)) { // `ra.*`: answered here (the password must not reach sysbridge)
                std::fill(req.begin(), req.end(), '\0');
                port.Reply(nds->MainRAM, nds->MainRAMMask + 1, ra_reply);
                ++mbx_served;
                mbx_bound = port.Bound(), mbx_off = port.Offset(), mbx_rejected = port.Rejected();
                return;
            }
            // only the request line crosses to the worker; the guest's RAM is never touched off this thread
            jobs.Post([this, req = std::move(req)] {
                std::string reply = SbRoundTrip(GuestEnvelope("ds", req), 5000); // wrapped: sysbridge refuses a guest the password and remote access
                std::scoped_lock l{reply_m};
                replies.push_back(std::move(reply));
            });
        }
        mbx_bound = port.Bound(), mbx_off = port.Offset(), mbx_rejected = port.Rejected();
    }

    // ================================================================================== cheats (Action Replay file of the game, our own toggles)
    std::mutex cheat_m;
    std::vector<CheatItem> cheat_items;
    std::vector<std::vector<uint32_t>> cheat_words;
    bool cheats_init = false, cheats_dirty = false, cheats_live = false;

    /// The game code from the launched ROM's header (file `launch.json` "game"); "" for the firmware menu or an unreadable file.
    std::string GameCode() {
        const std::string game = LaunchField("game");
        std::ifstream f(game, std::ios::binary);
        std::string hdr(0x10, '\0');
        if (game.empty() || !f.read(hdr.data(), 0x10)) return {};
        return GameCodeFromHeader(hdr);
    }
    /// Reads the cheat file and the saved toggles from the card. Needs cheat_m.
    void ReadCheats() {
        cheat_items.clear(), cheat_words.clear();
        const std::string code = GameCode(), file = CheatFilePath(Root(), System(), code);
        if (file.empty()) return;
        std::ifstream f(file, std::ios::binary);
        std::string text(1 << 20, '\0'); // a cheat file is a few KB; the cap keeps a wrong file from filling memory
        text.resize(static_cast<size_t>(f.read(text.data(), static_cast<std::streamsize>(text.size())).gcount()));
        cheat_items = ParseActionReplay(text, &cheat_words);
        std::ifstream sf(EnabledPath(Root(), System(), code), std::ios::binary);
        if (sf) {
            std::stringstream ss;
            ss << sf.rdbuf();
            const std::set<std::string> saved = ParseEnabled(ss.str());
            ApplyEnabled(cheat_items, &saved);
        }
    }
    std::vector<CheatItem> ListCheats() {
        std::scoped_lock l{cheat_m};
        ReadCheats();
        cheats_init = cheats_dirty = true;
        return cheat_items;
    }
    void SetCheat(int i, bool on) {
        std::scoped_lock l{cheat_m};
        ReadCheats();
        if (i < 0 || i >= static_cast<int>(cheat_items.size())) return;
        cheat_items[i].on = on;
        const std::string p = EnabledPath(Root(), System(), GameCode());
        if (p.empty()) return;
        std::error_code ec;
        std::filesystem::create_directories(std::filesystem::path(p).parent_path(), ec);
        std::ofstream(p, std::ios::binary | std::ios::trunc) << FormatEnabled(cheat_items);
        cheats_dirty = true;
    }
    std::string CheatsBlocked() { return CheatsBlockedReason(!ra->Summary().empty(), !ra->Permits(Ra::Feature::Cheats)); }
    /// Emulation thread, about ten times a second: keeps the engine's list equal to the switched-on cheats, and empty while RetroAchievements is on.
    void PumpCheats(melonDS::NDS* nds) {
        const bool blocked = !CheatsBlocked().empty();
        std::scoped_lock l{cheat_m};
        if (!cheats_init) { // first pass: the toggles saved last time apply from the start of the game
            ReadCheats();
            cheats_init = cheats_dirty = true;
        }
        if (blocked) {
            if (cheats_live) nds->AREngine.Cheats.clear(), cheats_live = false, cheats_dirty = true;
            return;
        }
        if (!cheats_dirty) return;
        std::decay_t<decltype(nds->AREngine.Cheats)> list;
        for (size_t k = 0; k < cheat_items.size() && k < cheat_words.size(); ++k) {
            if (!cheat_items[k].on) continue;
            typename decltype(list)::value_type c;
            c.Name = cheat_items[k].name;
            c.Enabled = true;
            c.Code.assign(cheat_words[k].begin(), cheat_words[k].end());
            list.push_back(std::move(c));
        }
        nds->AREngine.Cheats = std::move(list);
        cheats_live = true, cheats_dirty = false;
    }

    // ================================================================================== sysbridge poller
    std::string LaunchField(const char* key) {
        std::ifstream f(RunDir() + "/launch.json");
        std::stringstream ss;
        ss << f.rdbuf();
        auto j = ParseJson(ss.str());
        return j ? j->Str(key) : std::string();
    }

    // ---- per-game state folder and cheat files (core/eternalos/states_cheats.h; docs/overlay.md "States and cheats")
    static std::string Root() { return EnvOr("ETERNALOS_STORAGE_DIR", "/storage/eternalos"); }
    std::string System() {
        const std::string s = LaunchField("mode");
        return ValidSystem(s) ? s : ei->getGlobalConfig().GetInt("Emu.ConsoleType") == 1 ? "dsi" : "ds";
    }
    /// states/<system>/<games-index id>/, or "" when the launcher gave no id (the firmware menu, a file outside the index): then the emulator's own folder is used.
    std::string StatesDirNow() { return StatesDir(Root(), System(), LaunchField("game_id")); }

    std::string StatePath(int slot) {
        if (const std::string dir = StatesDirNow(); !dir.empty())
            if (const std::string p = SlotPath(dir, FolderSlot(slot, state_slot)); !p.empty()) return p;
        return ei->eternalosStatePath(slot);
    }
    int SlotFor(int want) const { return want >= 0 && want <= 9 ? want : state_slot; }

    bool SaveState(int slot, std::string& path) {
        path = StatePath(slot);
        std::error_code ec;
        std::filesystem::create_directories(std::filesystem::path(path).parent_path(), ec);
        const bool ok = et->saveState(QString::fromStdString(path)) != 0 && std::filesystem::exists(path, ec);
        if (ok) {
            ++saved;
            std::scoped_lock l{last_m};
            last_state = path;
        }
        return ok;
    }
    bool LoadState(int slot, std::string& err) {
        const std::string path = StatePath(slot);
        std::error_code ec;
        if (!std::filesystem::exists(path, ec)) return err = "state_missing", false;
        // the emu thread applies the load later (and EmuInstance::loadState gates it again), so answer honestly here; the keeper's wake-up load passes
        if (!resume_load.load() && !ra->Allow(Ra::Feature::StateLoad)) return err = "hardcore_blocked", false;
        if (et->loadState(QString::fromStdString(path)) == 0) return err = "load_failed", false;
        ++loaded;
        return true;
    }

    void AnswerPoll(const JVal& want) {
        const std::string op = want.Str("op");
        const int seq = want.Int("seq"), slot = SlotFor(want.Int("slot", -1));
        std::string ack = R"({"cmd":"app.ack","seq":)" + std::to_string(seq), err, path;
        bool ok = false;
        if (op == "save") ok = SaveState(slot, path), err = ok ? "" : "save_timeout";
        else if (op == "load") resume_load = true, ok = LoadState(slot, err), resume_load = false;
        else err = "unknown_op";
        ack += R"(,"title_id":")" + Esc(LaunchField("title_id")) + R"(","boot_file":")" + Esc(LaunchField("game")) + R"(","state":")" + Esc(path) +
               R"(","ok":)" + (ok ? "true" : "false");
        if (!err.empty()) ack += R"(,"error":")" + err + "\"";
        Call(ack + "}", 3000);
    }

    void PollLoop() {
        double next_power = 0, next_poll = 0, next_status = 0;
        bool poll_ok = true;
        while (!stop) {
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
            const double now = Secs();
            // the emulated access point answers only while the handheld's link is up (wifi_gate.h; melonds/patches/0008). One round trip per 2 s at most.
            WifiLinkGate().Poll([] { return SbRoundTrip(R"({"id":3,"cmd":"wifi.status"})", 800); }, MonoSecs());
            if (now >= next_power) {
                next_power = now + 2.0;
                if (auto r = Call(R"({"cmd":"power.status"})"))
                    if (const JVal* p = r->Get("result")) {
                        pw_percent = p->Bool("present", true) ? p->Int("percent", -1) : -1;
                        pw_level = p->Int("level", -1);
                        pw_charging = p->Get("charging") ? int(p->Bool("charging")) : -1;
                        if (p->Get("lid")) pw_lid = p->Bool("lid") ? 1 : 0;
                        else if (const JVal* lc = p->Get("lid_closed")) pw_lid = lc->b ? 1 : 0;
                    }
                if (auto r = Call(R"({"cmd":"settings.get","key":"overlay.lid.close"})"))
                    if (const JVal* p = r->Get("result"))
                        if (const JVal* v = p->Get("value"); v && v->t == JVal::T::Bool) lid_setting = v->b;
                if (auto r = Call(R"({"cmd":"settings.get","key":"display.brightness"})"))
                    if (const JVal* p = r->Get("result"))
                        if (const JVal* v = p->Get("value"); v && v->t == JVal::T::Num) store_brightness = static_cast<int>(v->n);
            }
            if (now >= next_poll && active) {
                next_poll = now + (poll_ok ? 0.5 : 10.0);
                auto r = ParseJson(SbRoundTrip(R"({"cmd":"app.poll","session":")" + session + R"(","title_id":")" + Esc(LaunchField("title_id")) +
                                                   R"(","boot_file":")" + Esc(LaunchField("game")) + "\"}",
                                               1500));
                poll_ok = r && r->Bool("ok");
                if (poll_ok)
                    if (const JVal* res = r->Get("result"))
                        if (const JVal* want = res->Get("want")) AnswerPoll(*want);
            }
            if (now >= next_status) {
                next_status = now + 1.0;
                WriteStatus();
            }
        }
    }

    // ================================================================================== status + control line
    std::string StatusJson() {
        std::string last, shot;
        {
            std::scoped_lock l{last_m};
            last = last_state, shot = last_shot;
        }
        std::ostringstream o;
        const int con = g_console;
        o << R"({"v":1,"pid":)" << ::getpid() << R"(,"ts":)" << EpochMs() << R"(,"ticks":)" << ticks << R"(,"beats":)" << beats << R"(,"beats_queued":)"
          << beats_queued << R"(,"last_beat_ms":)" << last_beat_ms << R"(,"console":")" << (con < 0 ? "none" : con == 1 ? "dsi" : "ds")
          << R"(","running":)" << (running ? "true" : "false") << R"(,"active":)" << (active ? "true" : "false") << R"(,"battery":{"percent":)"
          << pw_percent << R"(,"level":)" << pw_level << R"(,"charging":)" << pw_charging << R"(,"guest_okay":)" << g_batt_okay << R"(,"guest_level":)"
          << g_batt_level << R"(,"guest_charging":)" << g_batt_charging << R"(},"lid":{"want":)" << lid_want << R"(,"guest_closed":)" << g_lid
          << R"(},"power_button":{"held":)" << g_pb << R"(,"presses":)" << pb_presses << R"(},"brightness":{"store":)" << store_brightness
          << R"(,"guest_step":)" << g_step << R"(},"mailbox":{"bound":)" << (mbx_bound ? "true" : "false") << R"(,"offset":)" << mbx_off
          << R"(,"requests":)" << mbx_requests << R"(,"served":)" << mbx_served << R"(,"rejected":)" << mbx_rejected << R"(},"overlay":{"open":)"
          << (overlay_open ? "true" : "false") << R"(,"opens":)" << opens << R"(},"states":{"saved":)" << saved << R"(,"loaded":)" << loaded
          << R"(,"last":")" << Esc(last) << R"("},"screenshots":{"count":)" << shots << R"(,"last":")" << Esc(shot) << R"("},"ff":)"
          << (ei->fastForwardToggled ? "true" : "false") << R"(,"lan":)" << LanJson() << R"(,"ra":)" << ra->StatusJson() << "}";
        return o.str();
    }

    void WriteStatus() {
        const std::string dir = RunDir(), path = dir + "/melonds-status.json", tmp = path + ".tmp";
        ::mkdir(dir.c_str(), 0755);
        {
            std::ofstream f(tmp, std::ios::trunc);
            if (!f) return;
            f << StatusJson() << "\n";
        }
        std::error_code ec;
        std::filesystem::rename(tmp, path, ec);
    }

    std::string Reply(bool ok, const std::string& extra = {}) { return std::string(R"({"ok":)") + (ok ? "true" : "false") + extra + "}"; }

    std::string Run(const std::string& line) {
        const CtlCmd c = ParseCtl(line);
        switch (c.t) {
        case CtlCmd::T::Lid: {
            const bool closed = c.arg == "closed";
            lid_want = closed ? 1 : 0;
            if (closed) jobs.Post([] { Call(R"({"cmd":"power.sleep"})", 5000); }); // closing the lid takes the sleep path (docs/sleep.md)
            return Reply(true);
        }
        case CtlCmd::T::Power:
            if (c.arg == "hold") RunOnEmu([this] { PowerButton(true); });
            else if (c.arg == "release") RunOnEmu([this] { PowerButton(false); });
            else if (c.arg == "tap") RunOnEmu([this] { PowerButton(true); RunAfter(0.15, [this] { PowerButton(false); }); });
            else /* off: hold past the guest's 0.5 s so it shuts down cleanly; the DS has no button, so it just stops */
                RunOnEmu([this] {
                    melonDS::NDS* n = ei->getNDS();
                    if (n && n->ConsoleType == 1) PowerButton(true), RunAfter(0.8, [this] { PowerButton(false); });
                    else OnGui([this] { et->emuStop(false); });
                });
            return Reply(true);
        case CtlCmd::T::Overlay:
            OnGui([m = c.arg == "toggle" ? 0 : c.arg == "open" ? 1 : -1] { OverlayToggle(m); });
            return Reply(true);
        case CtlCmd::T::Pause: et->emuPause(false); return Reply(true);
        case CtlCmd::T::Resume: et->emuUnpause(false); return Reply(true);
        case CtlCmd::T::StateSave: {
            std::string path;
            const bool ok = SaveState(c.n, path);
            return Reply(ok, R"(,"state":")" + Esc(path) + "\"");
        }
        case CtlCmd::T::StateLoad: {
            std::string err;
            const bool ok = LoadState(c.n, err);
            return Reply(ok, ok ? "" : R"(,"error":")" + err + "\"");
        }
        case CtlCmd::T::Ff: ei->fastForwardToggled = c.arg == "on"; return Reply(true);
        case CtlCmd::T::RaHardcore: RunOnEmu([this, on = c.arg == "on"] { ra->SetHardcore(on); }); return Reply(true);
        case CtlCmd::T::RaFake:
            if (!test_hooks) return Reply(false, R"(,"error":"test_hooks_off")");
            RunOnEmu([this] { ra->TestUnlock(); });
            return Reply(true);
        case CtlCmd::T::LanHost: return LanHost(c.arg, c.n);
        case CtlCmd::T::LanJoin: return LanJoin(c.arg, c.arg2);
        case CtlCmd::T::LanLeave: return lan_mode.load() == 3 ? Reply(false, R"(,"error":"busy")") : OnEmuWait([this] { return LanEnd(); });
        case CtlCmd::T::LanStatus: return Reply(true, R"(,"lan":)" + LanJson());
        case CtlCmd::T::Screenshot: OnGui([this] { Screenshot(); }); return Reply(true);
        case CtlCmd::T::Status: return StatusJson();
        case CtlCmd::T::Hang:
            if (!test_hooks) return Reply(false, R"(,"error":"test_hooks_off")");
            RunOnEmu([n = c.n] { std::this_thread::sleep_for(std::chrono::seconds(n)); });
            return Reply(true);
        case CtlCmd::T::GuestBright:
            if (!test_hooks) return Reply(false, R"(,"error":"test_hooks_off")");
            RunOnEmu([n = c.n, this] { // what the guest does when the user sets the DSi's own brightness
                melonDS::NDS* nds = ei->getNDS();
                if (nds && nds->ConsoleType == 1) static_cast<melonDS::DSi*>(nds)->I2C.GetBPTWL()->SetBacklightLevel(static_cast<uint8_t>(n));
            });
            return Reply(true);
        case CtlCmd::T::Bad: break;
        }
        return Reply(false, R"(,"error":"bad_command")");
    }

    void CtlLoop() {
        const std::string path = EnvOr("ETERNALOS_CTL", (RunDir() + "/melonds.sock").c_str());
        ::mkdir(RunDir().c_str(), 0755);
        ::unlink(path.c_str());
        sockaddr_un a{};
        a.sun_family = AF_UNIX;
        std::snprintf(a.sun_path, sizeof(a.sun_path), "%s", path.c_str());
        const int srv = ::socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
        if (srv < 0 || ::bind(srv, reinterpret_cast<sockaddr*>(&a), sizeof(a)) != 0 || ::listen(srv, 4) != 0) {
            std::fprintf(stderr, "EternalOS: control socket %s unavailable\n", path.c_str());
            if (srv >= 0) ::close(srv);
            return;
        }
        ::chmod(path.c_str(), 0660);
        while (!stop) {
            timeval tv{0, 200000};
            fd_set fds;
            FD_ZERO(&fds);
            FD_SET(srv, &fds);
            if (::select(srv + 1, &fds, nullptr, nullptr, &tv) <= 0) continue;
            const int c = ::accept4(srv, nullptr, nullptr, SOCK_CLOEXEC);
            if (c < 0) continue;
            timeval rt{3, 0};
            ::setsockopt(c, SOL_SOCKET, SO_RCVTIMEO, &rt, sizeof(rt));
            std::string in;
            char ch;
            while (in.size() < 256 && ::recv(c, &ch, 1, 0) == 1 && ch != '\n') in += ch;
            const std::string out = Run(in) + "\n";
            (void)!::write(c, out.data(), out.size());
            ::close(c);
        }
        ::close(srv);
        ::unlink(path.c_str());
    }

    // ================================================================================== GUI thread: screenshot, overlay host
    QImage GrabBoth() {
        std::vector<QPixmap> parts;
        for (int i = 0; i < 4; ++i)
            if (MainWindow* w = ei->getWindow(i); w && w->isVisible()) parts.push_back(w->grab());
        if (parts.empty()) return {};
        int W = 0, H = 0;
        for (auto& p : parts) W = std::max(W, p.width()), H += p.height();
        QImage img(W, H, QImage::Format_RGB32);
        img.fill(Qt::black);
        QPainter pt(&img);
        int y = 0;
        for (auto& p : parts) pt.drawPixmap((W - p.width()) / 2, y, p), y += p.height();
        pt.end();
        return img;
    }
    /// A small picture of both screens next to the state just saved (the slot list shows it).
    void SaveThumb(int slot) {
        const std::string p = ThumbPath(StatesDirNow(), slot);
        const QImage img = GrabBoth();
        if (p.empty() || img.isNull()) return;
        std::error_code ec;
        std::filesystem::create_directories(std::filesystem::path(p).parent_path(), ec);
        img.scaledToWidth(320, Qt::SmoothTransformation).save(QString::fromStdString(p));
    }
    void Screenshot() {
        const QImage img = GrabBoth();
        if (img.isNull()) return;
        std::string dir = EnvOr("ETERNALOS_SHOT_DIR", "/storage/eternalos/screenshots");
        std::error_code ec;
        std::filesystem::create_directories(dir, ec);
        if (ec) dir = EnvOr("HOME", "/tmp");
        const std::string file = dir + "/" + QDateTime::currentDateTime().toString("yyyyMMdd-HHmmss-zzz").toStdString() + ".png";
        if (img.save(QString::fromStdString(file))) {
            ++shots;
            std::scoped_lock l{last_m};
            last_shot = file;
        }
    }

    void InstallOverlay() {
        OverlayHost h;
        h.dsi = ei->getGlobalConfig().GetInt("Emu.ConsoleType") == 1;
        h.game_running = [this] { return et->emuIsActive(); };
        h.pause = [this](bool on) {
            if (on) ++opens, overlay_open = true, et->emuPause(false);
            else overlay_open = false, et->emuUnpause(false);
        };
        h.list_states = [this] {
            std::vector<Slot> out(static_cast<size_t>(OverlayModel::kSlots));
            for (int s = 1; s <= OverlayModel::kSlots; ++s)
                if (ei->eternalosStateExists(s)) {
                    const QDateTime t = QFileInfo(QString::fromStdString(StatePath(s))).lastModified();
                    out[s - 1].used = true;
                    out[s - 1].when = (t.date() == QDate::currentDate() ? "Today " + t.toString("HH:mm") : t.toString("d MMM HH:mm")).toStdString();
                }
            return out;
        };
        h.states_dir = [this] { return StatesDirNow(); };
        h.delete_state = [this](int s) { DeleteSlot(RealFs(), Root(), System(), LaunchField("game_id"), s); };
        h.save_thumb = [this](int s) { SaveThumb(s); };
        h.load_blocked = [this] { return ra->Permits(Ra::Feature::StateLoad) ? std::string() : std::string("Loading states is off in hardcore."); };
        h.list_cheats = [this] { return ListCheats(); };
        h.cheats_blocked = [this] { return CheatsBlocked(); };
        h.set_cheat = [this](int i, bool on) { SetCheat(i, on); };
        h.save_state = [this](int s) { std::string p; SaveState(s, p); };
        h.save_for_switch = [this] { std::string p; return SaveState(SlotFor(99), p); }; // the sleep keeper's slot (docs/sleep.md): TWiLight cannot tell menu from game
        h.load_state = [this](int s) { std::string e; LoadState(s, e); };
        h.fast_forward = [this](bool on) { ei->fastForwardToggled = on; };
        h.ra_summary = [this] { return ra->Summary(); };
        h.screenshot = [this] { Screenshot(); };
        h.restart_game = [this] { et->emuReset(); }; // EmuThread::emuReset (melonDS pin 068ef39): same game, power-on state; the overlay has already resumed the core. Not built here
        h.has_lid = [this] { return pw_lid >= 0; }; // sysbridge power.status reports the lid only on a handheld that has one

        h.return_plan = [] {
            std::ifstream f(RunDir() + "/home.json");
            std::stringstream ss;
            ss << f.rdbuf();
            return ss.str();
        };
        h.return_home = [this] {
            melonDS::NDS* n = ei->getNDS();
            if (n && n->ConsoleType == 1) RunOnEmu([this] { PowerButton(true); RunAfter(0.15, [this] { PowerButton(false); }); }); // tap: the DSi Menu
            else { QString err; et->bootFirmware(err); }
        };
        h.pad_mask = [this] { return static_cast<uint32_t>(ei->eternalosInputMask()); };
        h.key_bit = [this](int key) { return static_cast<uint32_t>(ei->eternalosKeyBit(key)); };
        h.top_window = [this]() -> QWidget* { return ei->getWindow(0); };
        h.bottom_window = [this]() -> QWidget* {
            MainWindow* w = ei->getWindow(1);
            return w && w->isVisible() ? w : nullptr;
        };
        InstallQuickOverlay(std::move(h));
    }
};

Hooks::Hooks(EmuInstance* ei) : d(std::make_unique<Impl>(ei)) { d->InstallOverlay(); }
Hooks::~Hooks() = default;
void Hooks::Tick() { d->Tick(); }
bool Hooks::Allow(Gate g) { return d->Allow(g); }
void Hooks::OnReset() { d->ra->OnReset(); }

} // namespace EternalOS

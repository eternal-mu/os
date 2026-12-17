// EternalOS control, liveness and overlay for PPSSPP (docs/spikes/psp-home.md, ppsspp/patches). Three helper threads (control socket, status file, sysbridge round
// trips) never touch emulation or UI state: they set atomics the main thread reads in Tick(). The overlay is a normal PPSSPP popup screen; any screen over the
// EmuScreen pauses the emulation, so Resume is just closing it.
#include "eternalos.h"
#include "ctl.h"
#include "net.h"

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include "Common/File/Path.h"
#include "Common/Input/InputState.h"
#include "Common/Input/KeyCodes.h"
#include "Common/System/NativeApp.h"
#include "Common/System/Request.h"
#include "Core/System.h"
#include "Core/HLE/sceKernelModule.h"
#include "UI/MiscScreens.h"
#include "Core/Config.h"
#include "Common/System/System.h"
#include "Common/UI/PopupScreens.h"
#include "Common/UI/ScreenManager.h"
#include "Common/UI/View.h"
#include "Common/UI/ViewGroup.h"
#include "ext/gason/gason.h"

namespace EternalOS {
namespace {

struct Home { std::string id, label; bool enabled = true; };

std::atomic<bool> g_run{false}, g_quit{false}, g_overlayOpen{false};
std::atomic<int> g_wlanReq{0}; // 0 none, 1 on, 2 off (applied on the main thread)
std::atomic<int> g_overlayReq{0}; // 0 none, 1 toggle, 2 open, 3 close
std::atomic<int64_t> g_frames{0}, g_beats{0}, g_lastBeatMs{0};
std::string g_runDir, g_sock;
std::vector<std::thread> g_threads;
int g_srv = -1;

std::mutex g_mu; // guards g_homes and the job queue
std::vector<Home> g_homes;
struct Job { std::string line; int timeoutMs; bool closeOnRefuse; };
std::deque<Job> g_jobs;
std::deque<std::string> g_keys; // key names tapped by the lower screen, applied by the main thread (guarded by g_mu)
std::atomic<bool> g_inXmb{false}, g_rescanReq{false}, g_homesNow{false}, g_closeGameReq{false}; // the XMB (vshmain) is what runs; a rescan was asked; read the home list now
std::condition_variable g_cv;

int64_t EpochMs() { return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::system_clock::now().time_since_epoch()).count(); }
std::string EnvOr(const char *k, const char *d) { const char *v = std::getenv(k); return v && *v ? v : d; }

/// One JSON line to the sysbridge socket and the line back ("" on any failure). Always on the jobs thread.
std::string SbRoundTrip(const std::string &line, int timeoutMs) {
	const std::string path = EnvOr("ETERNALOS_SYSBRIDGE", "/run/sysbridge.sock");
	int s = ::socket(AF_UNIX, SOCK_STREAM, 0);
	if (s < 0) return {};
	timeval tv{timeoutMs / 1000, (timeoutMs % 1000) * 1000};
	setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
	setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
	sockaddr_un a{};
	a.sun_family = AF_UNIX;
	std::snprintf(a.sun_path, sizeof(a.sun_path), "%s", path.c_str());
	std::string out;
	if (::connect(s, reinterpret_cast<sockaddr *>(&a), sizeof(a)) == 0) {
		const std::string msg = line + "\n";
		if (::send(s, msg.data(), msg.size(), MSG_NOSIGNAL) == (ssize_t)msg.size()) {
			char buf[4096];
			ssize_t n;
			while (out.size() < 65536 && (n = ::recv(s, buf, sizeof(buf), 0)) > 0) {
				out.append(buf, n);
				if (out.find('\n') != std::string::npos) break;
			}
		}
	}
	::close(s);
	return out;
}

void Post(const std::string &line, int timeoutMs = 3000, bool closeOnRefuse = false) {
	std::lock_guard<std::mutex> l(g_mu);
	if (g_jobs.size() < 8) g_jobs.push_back({line, timeoutMs, closeOnRefuse}); // a stuck sysbridge never builds a backlog
	g_cv.notify_one();
}

/// homes.status -> {id,label,enabled} of every home except this one (a home without its files is listed, greyed). gason parses in place, so work on a copy.
void RefreshHomes() {
	std::string r = SbRoundTrip(R"({"id":1,"cmd":"homes.status"})", 800);
	if (r.empty()) return;
	JsonAllocator alloc;
	JsonValue root;
	char *end = nullptr;
	if (jsonParse(&r[0], &end, &root, alloc) != JSON_OK || root.getTag() != JSON_OBJECT) return;
	std::vector<Home> homes;
	for (auto *n : root) {
		if (strcmp(n->key, "result") != 0 || n->value.getTag() != JSON_OBJECT) continue;
		for (auto *m : n->value) {
			if (strcmp(m->key, "homes") != 0 || m->value.getTag() != JSON_ARRAY) continue;
			for (auto *h : m->value) {
				if (h->value.getTag() != JSON_OBJECT) continue;
				std::string id, label;
				bool enabled = false;
				for (auto *f : h->value) {
					if (!strcmp(f->key, "id") && f->value.getTag() == JSON_STRING) id = f->value.toString();
					else if (!strcmp(f->key, "label") && f->value.getTag() == JSON_STRING) label = f->value.toString();
					else if (!strcmp(f->key, "enabled")) enabled = f->value.getTag() == JSON_TRUE;
				}
				if (id != "psp" && ValidMode(id)) homes.push_back({id, label.empty() ? id : label, enabled});
			}
		}
	}
	std::lock_guard<std::mutex> l(g_mu);
	g_homes = homes;
}

std::vector<Home> HomesCopy() { std::lock_guard<std::mutex> l(g_mu); return g_homes; }

Status Snapshot() {
	Status s;
	s.pid = (int)::getpid();
	s.ts_ms = EpochMs();
	s.frames = g_frames;
	s.beats = g_beats;
	s.last_beat_ms = g_lastBeatMs;
	s.overlay_open = g_overlayOpen;
	s.quit_requested = g_quit;
	s.in_xmb = g_inXmb;
	return s;
}

std::string Handle(const CtlCmd &c) {
	switch (c.t) {
	case CtlCmd::T::Status: return StatusJson(Snapshot());
	case CtlCmd::T::Ping: return Reply(true);
	case CtlCmd::T::Quit: g_quit = true; return Reply(true);
	case CtlCmd::T::NetTake: return GlobalNet().Take(EpochMs());
	case CtlCmd::T::Wlan: g_wlanReq = c.wlan ? 1 : 2; return Reply(true);
	case CtlCmd::T::Key: { std::lock_guard<std::mutex> l(g_mu); if (g_keys.size() < 16) g_keys.push_back(c.key); return Reply(true); }
	case CtlCmd::T::Rescan:
		if (!g_inXmb) return Reply(true, R"(,"rescanning":false,"why":"game")");   // a title runs: the XMB lists the folder when the title exits
		g_rescanReq = true; return Reply(true, R"(,"rescanning":true)");
	case CtlCmd::T::CloseGame:
		if (g_inXmb) return CloseGameReply(false);
		g_closeGameReq = true; return CloseGameReply(true);
	case CtlCmd::T::Overlay: g_overlayReq = c.overlay > 0 ? 2 : c.overlay < 0 ? 3 : 1; return Reply(true);
	default: return BadCommand();
	}
}

void ControlThread() {
	while (g_run) {
		int c = ::accept(g_srv, nullptr, nullptr);
		if (c < 0) { if (!g_run) break; continue; }
		timeval tv{1, 0};
		setsockopt(c, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
		std::string line;
		char ch;
		while (line.size() < 512 && ::recv(c, &ch, 1, 0) == 1 && ch != '\n') line += ch;
		std::string out = Handle(ParseCtl(line)) + "\n";
		::send(c, out.data(), out.size(), MSG_NOSIGNAL);
		::close(c);
	}
}

void StatusThread() {
	const std::string path = g_runDir + "/ppsspp-status.json", tmp = path + ".tmp";
	while (g_run) {
		{
			std::ofstream f(tmp, std::ios::trunc);
			f << StatusJson(Snapshot()) << "\n";
		}
		std::error_code ec;
		std::filesystem::rename(tmp, path, ec);
		for (int i = 0; i < 10 && g_run; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(100));
	}
}

/// Beats every 3 s while frames are still being drawn (a hung emulator stops them, so the supervisor restarts it), and polls overlay.state every 150 ms.
void JobsThread() {
	int64_t seenToggles = -1, lastFrames = -1;
	auto nextBeat = std::chrono::steady_clock::now(), nextPoll = nextBeat, nextHomes = nextBeat;
	while (g_run) {
		Job job;
		{
			std::unique_lock<std::mutex> l(g_mu);
			g_cv.wait_for(l, std::chrono::milliseconds(75), [] { return !g_jobs.empty() || !g_run; });
			if (!g_jobs.empty()) { job = g_jobs.front(); g_jobs.pop_front(); }
		}
		if (!job.line.empty()) {
			const std::string r = SbRoundTrip(job.line, job.timeoutMs);
			if (job.closeOnRefuse && SwitchRefused(r)) g_overlayReq = 3;   // refused: back to what was running
			continue;
		}
		const auto now = std::chrono::steady_clock::now();
		if (now >= nextBeat) {
			nextBeat = now + std::chrono::seconds(3);
			const int64_t f = g_frames;
			if (f != lastFrames) { // moving
				lastFrames = f;
				if (!SbRoundTrip(R"({"id":1,"cmd":"app.beat"})", 800).empty()) { ++g_beats; g_lastBeatMs = EpochMs(); }
			}
		}
		if (now >= nextPoll) {
			nextPoll = now + std::chrono::milliseconds(150);
			int64_t t = 0;
			if (ParseToggles(SbRoundTrip(R"({"id":1,"cmd":"overlay.state"})", 300), t) && ToggleRose(seenToggles, t)) g_overlayReq = 1;
		}
		if (now >= nextHomes || g_homesNow.exchange(false)) { nextHomes = now + std::chrono::seconds(10); RefreshHomes(); }
	}
}

// ---- the overlay: Resume, Close (the home at the XMB, the title while one runs), and one row per other enabled home. Never over a running game decision here: a PSP title is run 2's.
class OverlayScreen;
OverlayScreen *g_overlay = nullptr;

class OverlayScreen : public UI::PopupScreen {
public:
	OverlayScreen() : PopupScreen("EternalOS") { g_overlay = this; g_overlayOpen = true; }
	~OverlayScreen() override { if (g_overlay == this) g_overlay = nullptr; g_overlayOpen = false; }
	const char *tag() const override { return "EternalOSOverlay"; }
	void Close() { TriggerFinish(DR_CANCEL); }

protected:
	bool ShowButtons() const override { return false; }
	UI::Size PopupWidth() const override { return 420; }
	void CreatePopupContents(UI::ViewGroup *parent) override {
		using namespace UI;
		LinearLayout *col = parent->Add(new LinearLayout(ORIENT_VERTICAL));
		col->SetSpacing(8.0f);
		Choice *resume = col->Add(new Choice("Resume"));
		resume->OnClick.Add([this](EventParams &) { Close(); });
		resume->SetFocus(FocusFlags::CAUSE_FORCED);
		// Close: at the XMB it leaves the home; while a title runs it ends the title and the XMB comes back (the title's save stays). Switch rows leave from a title.
		col->Add(new Choice("Close"))->OnClick.Add([this](EventParams &) {
			if (g_inXmb) Post(ReturnRequest());
			else { g_closeGameReq = true; Close(); }
		});
		for (const Home &h : HomesCopy()) {
			const std::string mode = h.id, label = h.label;
			Choice *row = col->Add(new Choice("Switch to " + label));
			if (!h.enabled) {   // its files are missing: greyed, with the way to add them (the other overlays do the same)
				row->SetEnabled(false);
				col->Add(new TextView(kMissingHomeHelp, ALIGN_LEFT, true, new LinearLayoutParams(Margins(8, 0, 0, 4))));
				continue;
			}
			// "Switch to X?" first, like the other overlays; Yes asks sysbridge (5 s) and a refusal closes the overlay
			row->OnClick.Add([this, mode, label](EventParams &) {
				screenManager()->push(new PromptScreen(Path(), SwitchConfirmTitle(label) + "\n" + kSwitchConfirmBody, "Switch", "Cancel", [mode](bool yes) {
					if (yes) Post(SwitchRequest(mode), kSwitchTimeoutMs, true);
				}));
			});
		}
	}
};

// ---- the lower screen's touch zones (modes/common/pspbottom.py): a tapped pad button goes to the same input path a keyboard key takes (PPSSPP's default
// map: Z cross, X circle, A square, S triangle, Q/W the shoulders, Space start, Enter select, arrows), 100 ms down, on the main thread.
int KeyCodeOf(const std::string &k) {
	static const struct { const char *n; int c; } t[] = {{"cross", NKCODE_Z}, {"circle", NKCODE_X}, {"square", NKCODE_A}, {"triangle", NKCODE_S}, {"l", NKCODE_Q}, {"r", NKCODE_W},
		{"enter", NKCODE_ENTER}, {"escape", NKCODE_ESCAPE}, {"select", NKCODE_ENTER}, {"start", NKCODE_SPACE}, {"up", NKCODE_DPAD_UP}, {"down", NKCODE_DPAD_DOWN}, {"left", NKCODE_DPAD_LEFT}, {"right", NKCODE_DPAD_RIGHT}};
	for (const auto &e : t) if (k == e.n) return e.c;
	return 0;
}
std::vector<std::pair<int, int64_t>> g_release; // key code, frame to let go

void TickKeys() {
	const int64_t f = g_frames;
	for (size_t i = 0; i < g_release.size();) {
		if (f >= g_release[i].second) { NativeKey(KeyInput(DEVICE_ID_KEYBOARD, (InputKeyCode)g_release[i].first, KeyInputFlags::UP)); g_release.erase(g_release.begin() + i); }
		else ++i;
	}
	std::deque<std::string> keys;
	{ std::lock_guard<std::mutex> l(g_mu); keys.swap(g_keys); }
	for (const std::string &name : keys)
		if (const int c = KeyCodeOf(UiKeyName(name, g_overlayOpen))) { NativeKey(KeyInput(DEVICE_ID_KEYBOARD, (InputKeyCode)c, KeyInputFlags::DOWN)); g_release.push_back({c, f + 6}); }
}

} // namespace

bool Active() { return g_run.load(); }

void Init() {
	g_runDir = EnvOr("ETERNALOS_RUN", "");
	if (g_runDir.empty()) return;
	g_sock = EnvOr("ETERNALOS_CTL", (g_runDir + "/ppsspp.sock").c_str());
	std::error_code ec;
	std::filesystem::create_directories(g_runDir, ec);
	std::filesystem::remove(g_sock, ec);
	g_srv = ::socket(AF_UNIX, SOCK_STREAM, 0);
	sockaddr_un a{};
	a.sun_family = AF_UNIX;
	std::snprintf(a.sun_path, sizeof(a.sun_path), "%s", g_sock.c_str());
	if (g_srv < 0 || ::bind(g_srv, reinterpret_cast<sockaddr *>(&a), sizeof(a)) != 0 || ::listen(g_srv, 4) != 0) {
		std::fprintf(stderr, "eternalos: no control socket (%s)\n", std::strerror(errno));
		if (g_srv >= 0) ::close(g_srv);
		g_srv = -1;
	}
	g_run = true;
	if (g_srv >= 0) g_threads.emplace_back(ControlThread);
	g_threads.emplace_back(StatusThread);
	g_threads.emplace_back(JobsThread);
}

void Tick(ScreenManager *sm) {
	if (!g_run) return;
	++g_frames;
	if (g_quit.exchange(false)) { System_ExitApp(); return; }
	if (const int w = g_wlanReq.exchange(0)) g_Config.bEnableWlan = (w == 1);   // PPSSPP's own Wi-Fi follows the device's link
	g_inXmb = PSP_CoreParameter().fileToStart.GetFilename() == "vshmain.prx";
	TickKeys();
	if (g_closeGameReq.exchange(false) && !g_inXmb) __KernelRequestExitToVSH();   // the core stops and the XMB boots again, like a title that quits itself
	if (g_rescanReq.exchange(false) && g_inXmb && !g_overlay) System_PostUIMessage(UIMessage::REQUEST_GAME_RESET);   // the XMB boots again and lists the Games tiles that changed
	const int req = g_overlayReq.exchange(0);
	if (!req || !sm) return;
	if (g_overlay) {
		if (req != 2) g_overlay->Close();
	} else if (req != 3) {
		g_homesNow = true;   // the Switch rows show the homes as they are now
		sm->push(new OverlayScreen());
	}
}

void Shutdown() {
	if (!g_run.exchange(false)) return;
	g_cv.notify_all();
	if (g_srv >= 0) { ::shutdown(g_srv, SHUT_RDWR); ::close(g_srv); g_srv = -1; }
	// accept() returns once the listening socket is shut down; the other threads wake within 100 ms (a sysbridge round trip is bounded at 3 s)
	for (auto &t : g_threads) t.join();
	g_threads.clear();
	std::error_code ec;
	std::filesystem::remove(g_sock, ec);
	std::filesystem::remove(g_runDir + "/ppsspp-status.json", ec);
}

} // namespace EternalOS

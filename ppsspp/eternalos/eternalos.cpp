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

#include "Common/System/Request.h"
#include "Core/Config.h"
#include "Common/System/System.h"
#include "Common/UI/PopupScreens.h"
#include "Common/UI/ScreenManager.h"
#include "Common/UI/View.h"
#include "Common/UI/ViewGroup.h"
#include "ext/gason/gason.h"

namespace EternalOS {
namespace {

struct Home { std::string id, label; };

std::atomic<bool> g_run{false}, g_quit{false}, g_overlayOpen{false};
std::atomic<int> g_wlanReq{0}; // 0 none, 1 on, 2 off (applied on the main thread)
std::atomic<int> g_overlayReq{0}; // 0 none, 1 toggle, 2 open, 3 close
std::atomic<int64_t> g_frames{0}, g_beats{0}, g_lastBeatMs{0};
std::string g_runDir, g_sock;
std::vector<std::thread> g_threads;
int g_srv = -1;

std::mutex g_mu; // guards g_homes and the job queue
std::vector<Home> g_homes;
std::deque<std::string> g_jobs;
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

void Post(const std::string &line) {
	std::lock_guard<std::mutex> l(g_mu);
	if (g_jobs.size() < 8) g_jobs.push_back(line); // a stuck sysbridge never builds a backlog
	g_cv.notify_one();
}

/// homes.status -> {id,label} of every enabled home except this one. gason parses in place, so work on a copy.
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
				if (enabled && id != "psp" && ValidMode(id)) homes.push_back({id, label.empty() ? id : label});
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
	return s;
}

std::string Handle(const CtlCmd &c) {
	switch (c.t) {
	case CtlCmd::T::Status: return StatusJson(Snapshot());
	case CtlCmd::T::Ping: return Reply(true);
	case CtlCmd::T::Quit: g_quit = true; return Reply(true);
	case CtlCmd::T::NetTake: return GlobalNet().Take(EpochMs());
	case CtlCmd::T::Wlan: g_wlanReq = c.wlan ? 1 : 2; return Reply(true);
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
		std::string job;
		{
			std::unique_lock<std::mutex> l(g_mu);
			g_cv.wait_for(l, std::chrono::milliseconds(75), [] { return !g_jobs.empty() || !g_run; });
			if (!g_jobs.empty()) { job = g_jobs.front(); g_jobs.pop_front(); }
		}
		if (!job.empty()) { SbRoundTrip(job, 3000); continue; }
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
		if (now >= nextHomes) { nextHomes = now + std::chrono::seconds(10); RefreshHomes(); }
	}
}

// ---- the overlay: Resume, Close, and one row per other enabled home. Never over a running game decision here: a PSP title is run 2's.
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
		col->Add(new Choice("Close"))->OnClick.Add([](EventParams &) { Post(ReturnRequest()); });
		for (const Home &h : HomesCopy()) {
			const std::string mode = h.id;
			col->Add(new Choice("Switch to " + h.label))->OnClick.Add([mode](EventParams &) { Post(SwitchRequest(mode)); });
		}
	}
};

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
	const int req = g_overlayReq.exchange(0);
	if (!req || !sm) return;
	if (g_overlay) {
		if (req != 2) g_overlay->Close();
	} else if (req != 3) {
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

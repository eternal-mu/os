// EternalOS PPSSPP patch: the local control line (Unix socket $ETERNALOS_CTL, default $ETERNALOS_RUN/ppsspp.sock): one text line in, one JSON line out, the same
// protocol as the melonDS patch (docs/melonds-patch.md). Pure functions, no PPSSPP dependency, host-tested (tests/ppsspp/ctl_test.cpp).
//   status    the same object as ppsspp-status.json      ping    {"ok":true}      quit    close the window (the main thread does it)
//   overlay toggle|open|close    the Resume / Close / switch-home popup over the screen
//   net.take    a connection saved in the XMB's Network Settings, once (net.h)      wlan on|off    PPSSPP's own Wi-Fi follows the device's link
// Anything else is {"ok":false,"error":"bad_command"}. `caps` lists only what this build does.
#pragma once
#include <cstdint>
#include <sstream>
#include <string>

namespace EternalOS {

constexpr const char* kCaps = R"(["status","ping","quit","overlay","net.take","wlan"])";

struct CtlCmd {
	enum class T { Bad, Status, Ping, Quit, Overlay, NetTake, Wlan } t = T::Bad;
	int overlay = 0; ///< 0 toggle, 1 open, -1 close
	bool wlan = false; ///< Wlan: on
};

inline CtlCmd ParseCtl(const std::string &line) {
	std::istringstream in(line);
	std::string verb, a, extra;
	in >> verb >> a >> extra;
	CtlCmd c;
	if (!extra.empty() || line.size() > 256)
		return c;
	if (verb == "status" && a.empty()) c.t = CtlCmd::T::Status;
	else if (verb == "ping" && a.empty()) c.t = CtlCmd::T::Ping;
	else if (verb == "quit" && a.empty()) c.t = CtlCmd::T::Quit;
	else if (verb == "net.take" && a.empty()) c.t = CtlCmd::T::NetTake;
	else if (verb == "wlan" && (a == "on" || a == "off")) { c.t = CtlCmd::T::Wlan; c.wlan = a == "on"; }
	else if (verb == "overlay" && (a == "toggle" || a == "open" || a == "close")) {
		c.t = CtlCmd::T::Overlay;
		c.overlay = a == "open" ? 1 : a == "close" ? -1 : 0;
	}
	return c;
}

inline std::string Reply(bool ok, const std::string &extra = {}) { return std::string(R"({"ok":)") + (ok ? "true" : "false") + extra + "}"; }
inline std::string BadCommand() { return Reply(false, R"(,"error":"bad_command")"); }

struct Status {
	int pid = 0;
	int64_t ts_ms = 0;
	int64_t frames = 0, beats = 0, last_beat_ms = 0;
	bool overlay_open = false, quit_requested = false;
};

/// The one object `status` answers and ppsspp-status.json holds. `ts` is the host epoch in ms: a reader treats the file as stale after 5 s.
inline std::string StatusJson(const Status &s) {
	std::ostringstream o;
	o << R"({"ok":true,"v":1,"pid":)" << s.pid << R"(,"ts":)" << s.ts_ms << R"(,"frames":)" << s.frames << R"(,"beats":)" << s.beats << R"(,"last_beat_ms":)"
	  << s.last_beat_ms << R"(,"caps":)" << kCaps << R"(,"overlay_open":)" << (s.overlay_open ? "true" : "false") << R"(,"quit_requested":)"
	  << (s.quit_requested ? "true" : "false") << "}";
	return o.str();
}

/// A sysbridge request for a mode switch. The mode id comes from sysbridge's own home list but is still checked: lower-case letters and digits only.
inline bool ValidMode(const std::string &m) {
	if (m.empty() || m.size() > 16) return false;
	for (char ch : m)
		if (!((ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9'))) return false;
	return true;
}
inline std::string SwitchRequest(const std::string &mode) { return R"({"id":1,"cmd":"mode.switch","mode":")" + mode + R"("})"; }
inline const char *ReturnRequest() { return R"({"id":1,"cmd":"mode.return"})"; }

/// `"toggles":N` of an `overlay.state` reply; false when absent or not a plain number.
inline bool ParseToggles(const std::string &reply, int64_t &out) {
	const size_t k = reply.find(R"("toggles":)");
	if (k == std::string::npos) return false;
	size_t i = k + 10;
	int64_t v = 0;
	size_t digits = 0;
	for (; i < reply.size() && reply[i] >= '0' && reply[i] <= '9' && digits < 15; ++i, ++digits) v = v * 10 + (reply[i] - '0');
	if (!digits) return false;
	out = v;
	return true;
}

/// The overlay's baseline rule (docs/overlay.md "Trigger"): the first reading is a baseline, a counter that goes backwards (sysbridge restart) re-baselines,
/// a rise is a toggle. `seen` < 0 means no baseline yet.
inline bool ToggleRose(int64_t &seen, int64_t now) {
	const bool rose = seen >= 0 && now > seen;
	seen = now;
	return rose;
}

} // namespace EternalOS

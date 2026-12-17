// EternalOS PPSSPP patch: a connection saved in the XMB's Network Settings. PPSSPP's registry (Core/HLE/sceReg.cpp) takes the XMB's writes to
// /CONFIG/NETWORK/INFRASTRUCTURE/<n>/{ssid,auth_proto,wep_key,wpa_key_type,wpa_key}; NetNotes remembers the latest of each in memory only. Once a connection has been
// quiet for a moment (the XMB writes its keys one after another) `net.take` hands it to the home (modes/common/psphome.py network_tick) exactly once per change and
// forgets it. Free text goes out hex-encoded, so no escaping is needed and nothing is logged. The key lives only in this process's memory and the reply on the
// local control socket (0600 run dir). Pure functions, header-only (Core links without UI/), host-tested (tests/ppsspp/net_test.cpp).
#pragma once
#include <chrono>
#include <cstdint>
#include <map>
#include <mutex>
#include <string>
#include <string_view>

namespace EternalOS {

constexpr int64_t kNetQuietMs = 1500;
inline int64_t NetNowMs() { return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::system_clock::now().time_since_epoch()).count(); }

/// `CONFIG/NETWORK/INFRASTRUCTURE/<n>` (with or without a leading slash) -> n, else -1.
inline int NetConnIndex(std::string_view path) {
	if (!path.empty() && path.front() == '/') path.remove_prefix(1);
	constexpr std::string_view pre = "CONFIG/NETWORK/INFRASTRUCTURE/";
	if (path.substr(0, pre.size()) != pre) return -1;
	path.remove_prefix(pre.size());
	if (path.empty() || path.size() > 3) return -1;
	int n = 0;
	for (char c : path) { if (c < '0' || c > '9') return -1; n = n * 10 + (c - '0'); }
	return n;
}

inline std::string HexOf(const std::string &s) {
	static const char *d = "0123456789abcdef";
	std::string o;
	for (unsigned char c : s) { o += d[c >> 4]; o += d[c & 15]; }
	return o;
}

class NetNotes {
public:
	/// SR-17: writes are taken only while the XMB runs (its Network Settings is the one place a person saves a connection). A game that writes the same
	/// registry keys is ignored, and leaving the XMB drops what was half written, so a title cannot finish a connection the XMB started.
	void SetAccepting(bool on) {
		std::lock_guard<std::mutex> l(mu_);
		if (on == accepting_) return;
		accepting_ = on;
		if (!on) conns_.clear();
	}
	/// A registry write. `str`: the raw bytes of a STR/BIN value, `num`: an INT value.
	void Set(std::string_view path, std::string_view name, int num, const std::string &str, int64_t nowMs) {
		const int n = NetConnIndex(path);
		if (n < 0) return;
		std::lock_guard<std::mutex> l(mu_);
		if (!accepting_) return;
		Conn &c = conns_[n];
		auto upTo = [&](size_t max) { std::string v = str.substr(0, max); const size_t z = v.find('\0'); return z == std::string::npos ? v : v.substr(0, z); };
		if (name == "ssid") c.ssid = upTo(64);
		else if (name == "auth_proto") c.auth = num;
		else if (name == "wpa_key_type") c.wpaType = num;
		else if (name == "wpa_key") c.wpa = upTo(128);
		else if (name == "wep_key") c.wep = str.substr(0, 26);
		else return;
		c.dirty = true;
		c.lastMs = nowMs;
	}

	/// The reply to `net.take`: the oldest connection that has an SSID and has been quiet for kNetQuietMs, once (it is marked taken); `"net":null` otherwise.
	std::string Take(int64_t nowMs) {
		std::lock_guard<std::mutex> l(mu_);
		for (auto &kv : conns_) {
			Conn &c = kv.second;
			if (!c.dirty || c.ssid.empty() || nowMs - c.lastMs < kNetQuietMs) continue;
			c.dirty = false;
			return R"({"ok":true,"net":{"n":)" + std::to_string(kv.first) + R"(,"ssid":")" + HexOf(c.ssid) + R"(","auth":)" + std::to_string(c.auth) +
				R"(,"wpa_type":)" + std::to_string(c.wpaType) + R"(,"wpa":")" + HexOf(c.wpa) + R"(","wep":")" + HexOf(c.wep) + R"("}})";
		}
		return R"({"ok":true,"net":null})";
	}

private:
	struct Conn { std::string ssid, wpa, wep; int auth = 0, wpaType = 0; int64_t lastMs = 0; bool dirty = false; };
	std::mutex mu_;
	bool accepting_ = false;
	std::map<int, Conn> conns_;
};

inline NetNotes &GlobalNet() { static NetNotes n; return n; }

} // namespace EternalOS

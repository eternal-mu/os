// EternalOS RetroAchievements for PPSSPP: the pure parts (no PPSSPP, no rcheevos, no network). Host-tested: tests/ppsspp/ra_test.cpp.
// The PSP home signs in with the same account as the DS and DSi homes: PPSSPP reads <ETERNALOS_RA_DIR>/token.json (user and token, never a password, mode 0600) at
// launch, honors ra.enabled / ra.hardcore from the launch environment, and a sign-in or sign-out done inside PPSSPP is written back to that one file.
// The glue that touches PPSSPP is ra.cpp. docs/retroachievements.md has the PSP section.
#pragma once
#include <cctype>
#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <functional>
#include <string>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

namespace EternalOS::Ra {

// ---- what the launch asked for (modes/common/psphome.py ra_env)
struct Settings {
	std::string dir;        // ETERNALOS_RA_DIR; empty = not an EternalOS launch, PPSSPP keeps its own sign-in
	bool enabled = true;    // ETERNALOS_RA_ENABLED != "0"   (ra.enabled)
	bool hardcore = false;  // ETERNALOS_RA_HARDCORE == "1"  (ra.hardcore, already checked against RA_HARDCORE_ALLOWED and the sign-in by the launcher)
	bool active() const { return !dir.empty(); }
};

inline Settings ReadSettings(const std::function<const char *(const char *)> &get) {
	Settings s;
	if (const char *d = get("ETERNALOS_RA_DIR")) s.dir = d;
	if (const char *e = get("ETERNALOS_RA_ENABLED")) s.enabled = std::strcmp(e, "0") != 0;
	const char *h = get("ETERNALOS_RA_HARDCORE");
	s.hardcore = s.enabled && h && std::strcmp(h, "1") == 0;   // achievements off means no hardcore either
	return s;
}

// ---- the shared sign-in file: {"user":"...","token":"..."}, the bytes sysbridge/ra.py and melonDS write
struct Login {
	std::string user, token;
	bool ok() const { return !user.empty() && !token.empty(); }
};

class TokenStore {
public:
	explicit TokenStore(std::string dir) : path_(dir.empty() ? std::string() : dir + "/token.json") {}

	/// Same character rules as modes/common/retro.py (USER_RE, TOKEN_RE): anything else is not ours to write into JSON or a config.
	static bool GoodUser(const std::string &s) { return Good(s, 64, "_.-"); }
	static bool GoodToken(const std::string &s) { return Good(s, 128, "_.~=+/-"); }

	bool Exists() const { struct stat st; return !path_.empty() && ::stat(path_.c_str(), &st) == 0; }
	/// 0600 from the first byte, through a temp file and a rename. A refused write leaves the old file alone.
	bool Save(const Login &l) const {
		if (path_.empty() || !GoodUser(l.user) || !GoodToken(l.token)) return false;
		const std::string tmp = path_ + ".tmp";
		::unlink(tmp.c_str());
		const int fd = ::open(tmp.c_str(), O_WRONLY | O_CREAT | O_EXCL, 0600);
		if (fd < 0) return false;
		const std::string body = "{\"user\":\"" + l.user + "\",\"token\":\"" + l.token + "\"}\n";
		const bool ok = ::write(fd, body.data(), body.size()) == static_cast<ssize_t>(body.size());
		::close(fd);
		if (!ok || ::rename(tmp.c_str(), path_.c_str()) != 0) return ::unlink(tmp.c_str()), false;
		return true;
	}
	Login Load() const {
		Login l;
		if (path_.empty()) return l;
		FILE *f = std::fopen(path_.c_str(), "r");
		if (!f) return l;
		char buf[1024];
		const size_t n = std::fread(buf, 1, sizeof buf - 1, f);
		std::fclose(f);
		buf[n] = 0;
		const std::string s(buf);
		l.user = Field(s, "user"), l.token = Field(s, "token");
		return GoodUser(l.user) && GoodToken(l.token) ? l : Login{};
	}
	/// Deletes the file. True when no token file remains.
	bool Clear() const {
		if (path_.empty()) return true;
		::unlink((path_ + ".tmp").c_str());
		return ::unlink(path_.c_str()) == 0 || errno == ENOENT;
	}

private:
	static bool Good(const std::string &s, size_t max, const char *extra) {
		if (s.empty() || s.size() > max) return false;
		for (unsigned char c : s)
			if (!(std::isalnum(c) && c < 0x80) && !std::strchr(extra, c)) return false;
		return true;
	}
	// "key" then optional blanks, a colon, optional blanks, a quoted value (sysbridge/ra.py writes json.dumps, melonDS no blanks)
	static std::string Field(const std::string &s, const char *key) {
		const std::string k = std::string("\"") + key + "\"";
		size_t a = s.find(k);
		if (a == std::string::npos) return {};
		a += k.size();
		while (a < s.size() && (s[a] == ' ' || s[a] == '\t')) ++a;
		if (a >= s.size() || s[a] != ':') return {};
		++a;
		while (a < s.size() && (s[a] == ' ' || s[a] == '\t')) ++a;
		if (a >= s.size() || s[a] != '"') return {};
		const size_t b = s.find('"', a + 1);
		return b == std::string::npos ? std::string() : s.substr(a + 1, b - a - 1);
	}
	std::string path_;
};

/// The sign-in the PPSSPP side shows is the shared file's: signed in while the file is gone means the user signed out elsewhere (Settings), so sign out here too.
inline bool SignOutNeeded(bool signedIn, bool fileExists) { return signedIn && !fileExists; }
/// True once `intervalMs` has passed since `lastMs` (or the clock went backwards).
inline bool PollDue(int64_t lastMs, int64_t nowMs, int64_t intervalMs) { return nowMs < lastMs || nowMs - lastMs >= intervalMs; }

// ---- the hardcore rule table (RA: docs.retroachievements.org/general/hardcore-compliance-requirements); same rows as melonds/eternalos/ra_rules.h
enum class Feature { SaveState, LoadState, FastForward, SlowMotion, FrameAdvance, Rewind, Cheats, Pause };

inline bool AllowedInHardcore(Feature f) {
	switch (f) {
	case Feature::SaveState: case Feature::FastForward: case Feature::Pause: return true;
	case Feature::LoadState: case Feature::SlowMotion: case Feature::FrameAdvance: case Feature::Rewind: case Feature::Cheats: return false;
	}
	return false;
}
inline const char *FeatureName(Feature f) {
	switch (f) {
	case Feature::SaveState: return "saving a state";
	case Feature::LoadState: return "loading a state";
	case Feature::FastForward: return "fast forward";
	case Feature::SlowMotion: return "slow motion";
	case Feature::FrameAdvance: return "frame advance";
	case Feature::Rewind: return "rewind";
	case Feature::Cheats: return "cheats";
	case Feature::Pause: return "pausing";
	}
	return "this";
}
inline std::string BlockedText(Feature f) { return std::string("Hardcore is on: ") + FeatureName(f) + " is off."; }

/// Whether the running session is hardcore. A sleep-resume state load drops it to softcore (the load is allowed, no hardcore points are earned from
/// there); the next reset or boot restores what the settings asked for, like melonDS's `resume_load`.
class Session {
public:
	explicit Session(bool wanted) : wanted_(wanted) {}
	bool Hardcore() const { return wanted_ && !soft_; }
	bool SoftForResume() const { return soft_; }
	void ResumeLoad() { soft_ = true; }
	void Reset() { soft_ = false; }
private:
	bool wanted_, soft_ = false;
};

// ---- log redaction: nothing of a token, user name or password reaches a log line
inline std::string Redact(std::string line, const std::vector<std::string> &secrets = {}) {
	for (const auto &s : secrets) {
		if (s.size() < 4) continue;   // shorter would match everywhere
		for (size_t at = line.find(s); at != std::string::npos; at = line.find(s, at + 3)) line.replace(at, s.size(), "***");
	}
	// form and query parameters u= p= t= (RA's API) that start at a boundary: "output=1" is not one
	auto word = [](unsigned char c) { return std::isalnum(c) || c == '_'; };
	for (size_t i = 0; i + 1 < line.size(); ++i) {
		const char c = line[i];
		if ((c != 'u' && c != 'p' && c != 't') || line[i + 1] != '=' || (i > 0 && word(static_cast<unsigned char>(line[i - 1])))) continue;
		size_t e = i + 2;
		while (e < line.size() && line[e] != '&' && line[e] != '#' && line[e] != ' ' && line[e] != '"' && line[e] != '\n') ++e;
		line.replace(i + 2, e - (i + 2), "***");
		i += 4;
	}
	// JSON fields "token", "user", "username", "password" (any case)
	for (const char *key : {"token", "username", "user", "password"}) {
		const size_t kl = std::strlen(key);
		for (size_t i = 0; i + kl + 2 < line.size(); ++i) {
			if (line[i] != '"' || line[i + 1 + kl] != '"') continue;
			bool same = true;
			for (size_t j = 0; j < kl && same; ++j) same = std::tolower(static_cast<unsigned char>(line[i + 1 + j])) == key[j];
			if (!same) continue;
			size_t a = i + kl + 2;
			while (a < line.size() && line[a] == ' ') ++a;
			if (a >= line.size() || line[a] != ':') continue;
			++a;
			while (a < line.size() && line[a] == ' ') ++a;
			if (a >= line.size() || line[a] != '"') continue;
			const size_t b = line.find('"', a + 1);
			if (b == std::string::npos) continue;
			line.replace(a + 1, b - a - 1, "***");
			i = a + 4;
		}
	}
	return line;
}

}  // namespace EternalOS::Ra

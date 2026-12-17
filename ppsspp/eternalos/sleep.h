// EternalOS PPSSPP patch: deep sleep (docs/sleep.md, sysbridge/sleep.py). Pure functions, no PPSSPP dependency, host-tested (tests/ppsspp/sleep_test.cpp).
// The same protocol melonDS and Azahar answer: `app.poll` every 500 ms reports what runs and may return {"want":{seq,op,slot,title_id,boot_file}}; `app.ack` answers.
//   save  slot 99 only: write the running title's state, ack ok once the file is whole (temp name, fsync, rename), with title_id, boot_file and the state path.
//   load  slot 99 only: boot boot_file, load the state, ack ok once the title is running again. Every refusal comes before anything is booted, read or written.
// sysbridge owns the resume-pending marker (and clears it on an ok ack); this side only ever removes its own temp file, never a state.
#pragma once
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>

#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <string>
#include <string_view>

#include "tile.h"

namespace EternalOS {

constexpr int kResumeSlot = 99;                    ///< sysbridge's RESUME_SLOT: outside the UI's slots
constexpr int64_t kXmbPollWindowMs = 90000;        ///< at the XMB the boot-time load is asked for in this long after the home starts
constexpr int kPollIntervalMs = 500;
constexpr int kSaveTimeoutMs = 20000;
constexpr int kLoadBootTimeoutMs = 25000;          ///< from the boot request until the title runs
constexpr int kLoadAliveTimeoutMs = 8000;          ///< after the load: the title must draw frames again
constexpr uintmax_t kMinStateBytes = 64;           ///< shorter than any state header: a file that was never written

inline std::string JsonEscape(std::string_view s) {
	std::string o;
	for (unsigned char c : s) {
		if (c == '"') o += "\\\"";
		else if (c == '\\') o += "\\\\";
		else if (c == '\n') o += "\\n";
		else if (c < 0x20) { char b[8]; std::snprintf(b, sizeof(b), "\\u%04x", c); o += b; }
		else o += (char)c;
	}
	return o;
}

inline std::string PollLine(const std::string &session, const std::string &titleId, const std::string &bootFile) {
	return R"({"id":1,"cmd":"app.poll","session":")" + JsonEscape(session) + R"(","title_id":")" + JsonEscape(titleId) + R"(","boot_file":")" + JsonEscape(bootFile) + R"("})";
}

struct Want {
	int64_t seq = -1;
	std::string op, titleId, bootFile;
	int slot = -1;
};

inline bool JsonNumber(const std::string &json, const std::string &key, int64_t &out) {
	const std::string k = "\"" + key + "\"";
	size_t p = json.find(k);
	if (p == std::string::npos) return false;
	p = json.find(':', p + k.size());
	if (p == std::string::npos) return false;
	p = json.find_first_not_of(" \t", p + 1);
	size_t digits = 0;
	int64_t v = 0;
	for (; p < json.size() && json[p] >= '0' && json[p] <= '9' && digits < 15; ++p, ++digits) v = v * 10 + (json[p] - '0');
	if (!digits) return false;
	out = v;
	return true;
}

/// The `want` object of an app.poll reply; false when there is none (or no op).
inline bool ParseWant(const std::string &reply, Want &w) {
	const size_t k = reply.find(R"("want")");
	if (k == std::string::npos) return false;
	const std::string body = reply.substr(k);
	Want r;
	r.op = TileField(body, "op");
	if (r.op.empty()) return false;
	r.titleId = TileField(body, "title_id");
	r.bootFile = TileField(body, "boot_file");
	int64_t v = 0;
	if (JsonNumber(body, "seq", v)) r.seq = v;
	if (JsonNumber(body, "slot", v)) r.slot = (int)v;
	w = r;
	return true;
}

inline std::string AckLine(int64_t seq, bool ok, const std::string &titleId, const std::string &bootFile, const std::string &state, const std::string &error, bool dirty) {
	std::string o = R"({"id":1,"cmd":"app.ack","seq":)" + std::to_string(seq) + R"(,"ok":)" + (ok ? "true" : "false");
	if (!titleId.empty()) o += R"(,"title_id":")" + JsonEscape(titleId) + "\"";
	if (!bootFile.empty()) o += R"(,"boot_file":")" + JsonEscape(bootFile) + "\"";
	if (!state.empty()) o += R"(,"state":")" + JsonEscape(state) + "\"";
	if (!error.empty()) o += R"(,"error":")" + JsonEscape(error) + "\"";
	if (dirty) o += R"(,"dirty":true)";
	return o + "}";
}

/// Polling makes sysbridge treat this process as an emulator it can save. A resumable title: always. The XMB: only for the first minute and a half, so the
/// boot-time load finds us, and never after: an idle XMB has no place to save, and sysbridge powers off without a marker when nothing polls.
inline bool ShouldPoll(bool inXmb, bool resumableTitle, int64_t sinceStartMs) { return inXmb ? sinceStartMs < kXmbPollWindowMs : resumableTitle; }

/// A title id from our own save ack (disc id and version): safe as a file name part.
inline bool ValidTitleId(std::string_view t) {
	if (t.empty() || t.size() > 64 || t[0] == '.') return false;
	for (char c : t)
		if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '.' || c == '-')) return false;
	return t.find("..") == std::string_view::npos;
}
inline std::string StateName(const std::string &titleId) { return titleId + "_" + std::to_string(kResumeSlot) + ".ppst"; }   // PPSSPP's own slot file name
inline std::string TmpPath(const std::string &finalPath) { return finalPath + ".eos-tmp"; }

/// Drops the half-written temp file of `finalPath` (ours by name), and nothing else: not a state, a folder or a link's target.
inline void DropTmp(const std::filesystem::path &finalPath) {
	namespace fs = std::filesystem;
	if (finalPath.empty()) return;
	std::error_code ec;
	const fs::path tmp = TmpPath(finalPath.string());
	if (fs::is_symlink(tmp, ec)) { fs::remove(tmp, ec); return; }   // the link itself, never what it points at
	if (fs::is_regular_file(tmp, ec)) fs::remove(tmp, ec);
}

inline bool SyncPath(const std::filesystem::path &p, bool dir) {
	const int fd = ::open(p.c_str(), (dir ? O_RDONLY | O_DIRECTORY : O_RDONLY) | O_CLOEXEC | O_NOFOLLOW);
	if (fd < 0) return false;
	const bool ok = ::fsync(fd) == 0;
	::close(fd);
	return ok;
}

/// The save wrote `tmp`: make it the state. A whole file (not a link, at least a header long) is flushed and renamed over `dst` in one step, so `dst` is the old
/// state or the new one, never half of either. Anything else drops `tmp` and leaves `dst` as it was. "" or "save_failed".
inline std::string CommitState(const std::filesystem::path &tmp, const std::filesystem::path &dst) {
	namespace fs = std::filesystem;
	std::error_code ec;
	if (tmp.empty() || dst.empty() || tmp.string() != TmpPath(dst.string())) return "save_failed";
	if (fs::is_symlink(tmp, ec)) { fs::remove(tmp, ec); return "save_failed"; }
	if (!fs::is_regular_file(tmp, ec)) return "save_failed";
	if (fs::file_size(tmp, ec) < kMinStateBytes || ec || !SyncPath(tmp, false)) { fs::remove(tmp, ec); return "save_failed"; }
	if (fs::is_directory(dst, ec)) { fs::remove(tmp, ec); return "save_failed"; }
	fs::rename(tmp, dst, ec);
	if (ec) { fs::remove(tmp, ec); return "save_failed"; }
	SyncPath(dst.parent_path(), true);
	return "";
}

/// Why a save request is refused before anything is written ("" = go ahead).
inline std::string SaveRefusal(const Want &w, bool titleRunning, bool resumable) {
	if (w.slot != kResumeSlot) return "bad_slot";
	if (!titleRunning) return "xmb";
	return resumable ? "" : "not_resumable";
}

/// Why a load request is refused before anything is booted or read ("" = go ahead). The state must be a plain file in `stateDir` named for the title.
inline std::string LoadRefusal(const Want &w, const std::filesystem::path &stateDir) {
	namespace fs = std::filesystem;
	if (w.slot != kResumeSlot) return "bad_slot";
	if (!InsideGames(w.bootFile)) return "bad_boot_file";
	if (!ValidTitleId(w.titleId)) return "wrong_title";
	std::error_code ec;
	const fs::path st = stateDir / StateName(w.titleId);
	if (fs::is_symlink(st, ec) || !fs::is_regular_file(st, ec) || fs::file_size(st, ec) < kMinStateBytes || ec) return "state_missing";
	return "";
}

} // namespace EternalOS

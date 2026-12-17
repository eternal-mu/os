// EternalOS PPSSPP patch: game tiles and the no-disc toast. Pure functions, no PPSSPP dependency, host-tested (tests/ppsspp/tile_test.cpp).
// A tile is PSP/GAME/EOS<id>/ with a stub EBOOT.PBP and .eternalos-tile.json {"id","path","v"} (modes/common/psptiles.py). When the XMB launches the tile's
// EBOOT.PBP, the patched PPSSPP boots the game at $ETERNALOS_GAMES/<path> instead. The marker is the user's data folder, so everything in it is checked here too.
#pragma once
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>
#include <string_view>

namespace EternalOS {

constexpr const char *kTileMarker = ".eternalos-tile.json";

/// The 16 hex digits of a tile directory named EOS<id>, else "".
inline std::string TileDirId(std::string_view name) {
	if (name.size() != 19 || name.substr(0, 3) != "EOS") return {};
	for (char c : name.substr(3)) if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return {};
	return std::string(name.substr(3));
}

/// `"key": "value"` in the marker's one-line JSON; "" when absent, unterminated or the value has an escape (our writer never makes one).
inline std::string TileField(const std::string &json, const std::string &key) {
	const std::string k = "\"" + key + "\"";
	size_t p = json.find(k);
	if (p == std::string::npos) return {};
	p = json.find(':', p + k.size());
	if (p == std::string::npos) return {};
	p = json.find_first_not_of(" \t", p + 1);
	if (p == std::string::npos || json[p] != '"') return {};
	const size_t e = json.find('"', p + 1);
	if (e == std::string::npos) return {};
	std::string v = json.substr(p + 1, e - p - 1);
	if (v.find('\\') != std::string::npos) return {};
	return v;
}

/// The game's path under the games folder from a marker, for the tile directory `dirName`: "" unless the id matches the directory and the path is plain
/// (relative, no ".", ".." or empty part, no control character, at most 512 bytes).
inline std::string TileGameRel(const std::string &json, std::string_view dirName) {
	const std::string id = TileDirId(dirName);
	if (id.empty() || json.size() > 4096 || TileField(json, "id") != id) return {};
	const std::string rel = TileField(json, "path");
	if (rel.empty() || rel.size() > 512 || rel[0] == '/') return {};
	for (unsigned char c : rel) if (c < 0x20 || c == 0x7f) return {};
	size_t s = 0;
	while (s <= rel.size()) {
		size_t e = rel.find('/', s);
		if (e == std::string::npos) e = rel.size();
		const std::string part = rel.substr(s, e - s);
		if (part.empty() || part == "." || part == "..") return {};
		s = e + 1;
	}
	return rel;
}

/// The XMB's own "no disc in the drive" read error, and only that: the XMB is the thing booted (vshmain.prx, no game running), the failing block device is the
/// empty drive (no file, the stand-in name "nul" PPSSPP gives the empty drive, or the shell itself) and it failed on the volume descriptor. A game's own read error (other reason, or a real image) shows.
inline bool IsNoDiscAtXmbStart(std::string_view reason, std::string_view loaderFilename, bool xmbBooted) {
	return xmbBooted && reason == "Volume descriptor read failed" && (loaderFilename.empty() || loaderFilename == "nul" || loaderFilename == "vshmain.prx");
}

/// True for a plain file inside $ETERNALOS_GAMES (the EternalOS home only): an absolute path with no ".", ".." or empty part, below the games folder
/// itself (not a sibling that shares its prefix), no link on the way and no link as the file. The one test for "a title we may boot": tiles and deep-sleep resume.
inline bool InsideGames(const std::string &abs) {
	namespace fs = std::filesystem;
	const char *games = std::getenv("ETERNALOS_GAMES");
	if (!games || !*games || abs.empty() || abs[0] != '/') return false;
	std::error_code ec;
	const fs::path root = fs::path(games).lexically_normal(), p(abs);
	if (p.lexically_normal() != p) return false;
	auto r = root.begin(), pi = p.begin();
	for (; r != root.end(); ++r, ++pi) {
		if (r->empty()) continue;   // the trailing slash of the folder
		if (pi == p.end() || *pi != *r) return false;
	}
	fs::path walk = root;
	size_t below = 0;
	for (; pi != p.end(); ++pi) {
		if (pi->empty() || *pi == "." || *pi == "..") return false;
		walk /= *pi;
		if (fs::is_symlink(walk, ec)) return false;
		++below;
	}
	return below > 0 && fs::is_regular_file(walk, ec);
}

/// The game a tile names: the absolute path under $ETERNALOS_GAMES from the marker in `tileDir` (PSP/GAME/EOS<id>), "" when this is not the EternalOS home ($ETERNALOS_RUN
/// unset), `tileDir` is not a tile of ours, the marker is off, or what it names is not a plain file inside the games folder with no link on the way.
inline std::string TileTarget(const std::string &tileDir) {
	namespace fs = std::filesystem;
	const char *run = std::getenv("ETERNALOS_RUN"), *games = std::getenv("ETERNALOS_GAMES");
	if (!run || !*run || !games || !*games) return {};
	std::error_code ec;
	const fs::path dir = fs::path(tileDir).lexically_normal();
	const fs::path marker = dir / kTileMarker;
	if (fs::is_symlink(marker, ec) || !fs::is_regular_file(marker, ec) || fs::file_size(marker, ec) > 4096) return {};
	std::ifstream in(marker, std::ios::binary);
	const std::string json((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
	const std::string name = dir.filename().empty() ? dir.parent_path().filename().string() : dir.filename().string();
	const std::string rel = TileGameRel(json, name);
	if (rel.empty()) return {};
	const std::string target = (fs::path(games) / rel).string();
	return InsideGames(target) ? target : std::string();
}

} // namespace EternalOS

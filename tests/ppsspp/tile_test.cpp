// Host test of ppsspp/eternalos/tile.h (no PPSSPP needed):  g++ -std=c++17 -Wall -I ppsspp/eternalos tests/ppsspp/tile_test.cpp -o /tmp/ppsspp_tile_test && /tmp/ppsspp_tile_test
#include "tile.h"
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <unistd.h>
using namespace EternalOS;
static int fails = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL line %d: %s\n", __LINE__, #c); ++fails; } } while (0)
int main() {
	const std::string id = "0123456789abcdef", dir = "EOS" + id;
	auto marker = [&](const std::string &path) { return "{\"id\": \"" + id + "\", \"path\": \"" + path + "\", \"v\": 1}"; };
	CHECK(TileDirId(dir) == id);
	for (const char *bad : {"", "EOS", "EOS0123", "eos0123456789abcdef", "EOS0123456789ABCDEF", "EOS0123456789abcdeg", "EOS0123456789abcdef0", "MYHOMEBREW", "PSP"}) CHECK(TileDirId(bad).empty());
	CHECK(TileGameRel(marker("PSP/cube.iso"), dir) == "PSP/cube.iso");
	CHECK(TileGameRel(marker("PSP/sub dir/Cube (Demo).cso"), dir) == "PSP/sub dir/Cube (Demo).cso");
	CHECK(TileGameRel("{\"path\":\"a/b.iso\",\"id\":\"" + id + "\"}", dir) == "a/b.iso");     // key order and spacing do not matter
	CHECK(TileGameRel(marker("PSP/cube.iso"), "EOSfedcba9876543210").empty());               // a marker copied into another tile's folder
	CHECK(TileGameRel(marker("PSP/cube.iso"), "MYHOMEBREW").empty());
	for (const char *bad : {"", "/etc/passwd", "../x.iso", "PSP/../../x.iso", "PSP/./x.iso", "PSP//x.iso", "PSP/x.iso/", ".", "..", "PSP\\\\x.iso", "PSP/a\\\"b.iso"}) CHECK(TileGameRel(marker(bad), dir).empty());
	CHECK(TileGameRel(marker(std::string(600, 'a')), dir).empty());
	CHECK(TileGameRel(marker("PSP/a\tb.iso"), dir).empty());
	CHECK(TileGameRel("", dir).empty()); CHECK(TileGameRel("{", dir).empty()); CHECK(TileGameRel("{\"id\": \"" + id + "\"}", dir).empty());
	CHECK(TileGameRel("{\"id\": \"" + id + "\", \"path\": \"unterminated", dir).empty());
	CHECK(TileGameRel(std::string(5000, ' ') + marker("PSP/x.iso"), dir).empty());
	// the toast: only the XMB's own empty drive
	CHECK(IsNoDiscAtXmbStart("Volume descriptor read failed", "", true));
	CHECK(IsNoDiscAtXmbStart("Volume descriptor read failed", "vshmain.prx", true));
	CHECK(IsNoDiscAtXmbStart("Volume descriptor read failed", "nul", true));                 // what the Deck run showed for the empty drive
	CHECK(!IsNoDiscAtXmbStart("Volume descriptor read failed", "game.iso", true));          // a real image failing
	CHECK(!IsNoDiscAtXmbStart("Volume descriptor read failed", "", false));                 // a game is running
	CHECK(!IsNoDiscAtXmbStart("CSO decompression failed", "", true));
	CHECK(!IsNoDiscAtXmbStart("Directory read failed", "vshmain.prx", true));
	// TileTarget on disk: a real tile, then every way it must refuse
	namespace fs = std::filesystem;
	const fs::path root = fs::temp_directory_path() / ("tile_test_" + std::to_string(getpid()));
	fs::remove_all(root); fs::create_directories(root / "games" / "PSP"); fs::create_directories(root / "ms" / dir);
	auto put = [](const fs::path &p, const std::string &t) { std::ofstream(p, std::ios::binary) << t; };
	put(root / "games" / "PSP" / "cube.iso", "x"); put(root / "ms" / dir / kTileMarker, marker("PSP/cube.iso"));
	setenv("ETERNALOS_GAMES", (root / "games").c_str(), 1); unsetenv("ETERNALOS_RUN");
	const std::string tile = (root / "ms" / dir).string();
	CHECK(TileTarget(tile).empty());                                                       // not the EternalOS home: stock behavior
	setenv("ETERNALOS_RUN", "/tmp", 1);
	CHECK(TileTarget(tile) == (root / "games" / "PSP" / "cube.iso").string());
	CHECK(TileTarget(tile + "/") == (root / "games" / "PSP" / "cube.iso").string());      // the folder as the XMB path code hands it, with or without a slash
	CHECK(TileTarget((root / "ms" / "EOSfedcba9876543210").string()).empty());            // no such tile
	put(root / "ms" / dir / kTileMarker, marker("PSP/gone.iso")); CHECK(TileTarget(tile).empty());
	fs::create_directories(root / "outside"); put(root / "outside" / "evil.iso", "x");
	fs::create_directory_symlink(root / "outside", root / "games" / "link");
	put(root / "ms" / dir / kTileMarker, marker("link/evil.iso")); CHECK(TileTarget(tile).empty());      // a linked folder on the way
	fs::create_symlink(root / "outside" / "evil.iso", root / "games" / "PSP" / "l.iso");
	put(root / "ms" / dir / kTileMarker, marker("PSP/l.iso")); CHECK(TileTarget(tile).empty());           // a linked game file
	put(root / "ms" / dir / kTileMarker, marker("PSP")); CHECK(TileTarget(tile).empty());                  // a folder, not a file
	put(root / "ms" / dir / kTileMarker, std::string(5000, ' ') + marker("PSP/cube.iso")); CHECK(TileTarget(tile).empty());
	fs::remove(root / "ms" / dir / kTileMarker); CHECK(TileTarget(tile).empty());
	fs::create_symlink(root / "outside" / "evil.iso", root / "ms" / dir / kTileMarker); CHECK(TileTarget(tile).empty());   // a linked marker
	unsetenv("ETERNALOS_GAMES"); put(root / "ms" / dir / "x", ""); CHECK(TileTarget(tile).empty());
	fs::remove_all(root);
	std::printf(fails ? "FAILED %d\n" : "ok\n", fails);
	return fails ? 1 : 0;
}

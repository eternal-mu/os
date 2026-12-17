// Host test of ppsspp/eternalos/sleep.h (no PPSSPP needed):  g++ -std=c++17 -Wall -I ppsspp/eternalos tests/ppsspp/sleep_test.cpp -o /tmp/ppsspp_sleep_test && /tmp/ppsspp_sleep_test
// The deep-sleep contract of sysbridge/sleep.py (docs/sleep.md): app.poll / app.ack, slot 99, a state that is whole or absent.
#include "sleep.h"
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <unistd.h>
using namespace EternalOS;
namespace fs = std::filesystem;
static int fails = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL line %d: %s\n", __LINE__, #c); ++fails; } } while (0)
static void put(const fs::path &p, const std::string &t) { std::ofstream(p, std::ios::binary) << t; }
static std::string get(const fs::path &p) { std::ifstream f(p, std::ios::binary); return std::string((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>()); }

int main() {
	// ---- wire format: poll line, want, ack line
	CHECK(PollLine("s1", "ULUS10041_1.00", "/g/PSP/a.pbp") == R"({"id":1,"cmd":"app.poll","session":"s1","title_id":"ULUS10041_1.00","boot_file":"/g/PSP/a.pbp"})");
	CHECK(PollLine("s1", "", "") == R"({"id":1,"cmd":"app.poll","session":"s1","title_id":"","boot_file":""})");
	CHECK(PollLine("s\"1", "t", "/a\\b\n") == R"({"id":1,"cmd":"app.poll","session":"s\"1","title_id":"t","boot_file":"/a\\b\n"})");   // quote, backslash, newline escaped
	CHECK(JsonEscape(std::string("a\x01" "b")) == "a\\u0001b");
	Want w;
	CHECK(!ParseWant(R"({"id":1,"ok":true,"result":{}})", w));                                  // nothing wanted
	CHECK(!ParseWant("", w)); CHECK(!ParseWant("garbage", w));
	CHECK(!ParseWant(R"({"id":1,"ok":false,"error":"unknown_cmd"})", w));                      // an older sysbridge
	CHECK(ParseWant(R"({"id":1,"ok":true,"result":{"want":{"seq":7,"op":"save","slot":99}}})", w));
	CHECK(w.seq == 7 && w.op == "save" && w.slot == 99 && w.titleId.empty() && w.bootFile.empty());
	Want l;
	CHECK(ParseWant(R"({"id":1,"ok":true,"result":{"want":{"seq":12,"op":"load","slot":99,"title_id":"EOSHB0001_1.00","boot_file":"/g/PSP/hb.pbp"}}})", l));
	CHECK(l.seq == 12 && l.op == "load" && l.slot == 99 && l.titleId == "EOSHB0001_1.00" && l.bootFile == "/g/PSP/hb.pbp");
	Want n;
	CHECK(ParseWant(R"({"result":{"want":{"op":"save","seq":3}}})", n) && n.slot == -1 && n.seq == 3);   // no slot: not 99
	CHECK(!ParseWant(R"({"result":{"want":{"seq":3}}})", n));                                   // no op
	CHECK(AckLine(7, true, "T_1.00", "/g/a.pbp", "/s/T_1.00_99.ppst", "", false) ==
	      R"({"id":1,"cmd":"app.ack","seq":7,"ok":true,"title_id":"T_1.00","boot_file":"/g/a.pbp","state":"/s/T_1.00_99.ppst"})");
	CHECK(AckLine(8, false, "", "", "", "state_missing", false) == R"({"id":1,"cmd":"app.ack","seq":8,"ok":false,"error":"state_missing"})");
	CHECK(AckLine(9, false, "T", "", "", "load_dead", true) == R"({"id":1,"cmd":"app.ack","seq":9,"ok":false,"title_id":"T","error":"load_dead","dirty":true})");

	// ---- when to poll: the whole time a resumable title runs; at the XMB only in the first minute and a half (the boot-time load), never otherwise
	CHECK(ShouldPoll(false, true, 1000000));                                                     // a resumable title
	CHECK(!ShouldPoll(false, false, 1000000));                                                   // a title outside the games folder: nothing to resume, so sleep.py sees no emulator
	CHECK(ShouldPoll(true, false, 0)); CHECK(ShouldPoll(true, false, kXmbPollWindowMs - 1));
	CHECK(!ShouldPoll(true, false, kXmbPollWindowMs)); CHECK(!ShouldPoll(true, false, 10 * 60 * 1000));   // an idle XMB must not look like a saveable emulator

	// ---- the id and the file names
	CHECK(ValidTitleId("ULUS10041_1.00")); CHECK(ValidTitleId("EOSHB0001_1.00")); CHECK(ValidTitleId("NPUZ00001_1.01"));
	for (const char *bad : {"", ".", "..", "../x", "a/b", "a\\b", "a b", "a\n", "a\"b", "..hidden"}) CHECK(!ValidTitleId(bad));
	CHECK(!ValidTitleId(std::string(65, 'A')));
	CHECK(StateName("EOSHB0001_1.00") == "EOSHB0001_1.00_99.ppst");
	CHECK(TmpPath("/s/EOSHB0001_1.00_99.ppst") == "/s/EOSHB0001_1.00_99.ppst.eos-tmp");

	// ---- the games folder: the one place a title may be resumed from
	const fs::path root = fs::temp_directory_path() / ("sleep_test_" + std::to_string(getpid()));
	fs::remove_all(root);
	fs::create_directories(root / "games" / "PSP"); fs::create_directories(root / "out"); fs::create_directories(root / "state");
	put(root / "games" / "PSP" / "hb.pbp", "title"); put(root / "out" / "evil.pbp", "x");
	setenv("ETERNALOS_GAMES", (root / "games").c_str(), 1);
	const std::string hb = (root / "games" / "PSP" / "hb.pbp").string();
	CHECK(InsideGames(hb));
	CHECK(!InsideGames((root / "out" / "evil.pbp").string()));                                   // outside the games folder
	CHECK(!InsideGames((root / "games" / "PSP" / ".." / ".." / "out" / "evil.pbp").string()));   // dot-dot out of it
	CHECK(!InsideGames((root / "games" / "PSP" / "gone.pbp").string()));                         // not there
	CHECK(!InsideGames((root / "games" / "PSP").string()));                                      // a folder
	CHECK(!InsideGames("")); CHECK(!InsideGames("hb.pbp")); CHECK(!InsideGames((root / "games").string()));
	fs::create_symlink(root / "out", root / "games" / "link"); CHECK(!InsideGames((root / "games" / "link" / "evil.pbp").string()));
	fs::create_symlink(root / "out" / "evil.pbp", root / "games" / "PSP" / "l.pbp"); CHECK(!InsideGames((root / "games" / "PSP" / "l.pbp").string()));
	fs::create_directories(root / "games2"); put(root / "games2" / "x.pbp", "x");
	CHECK(!InsideGames((root / "games2" / "x.pbp").string()));                                   // a sibling that shares the prefix "games"
	unsetenv("ETERNALOS_GAMES"); CHECK(!InsideGames(hb));                                         // no games folder known: refuse
	setenv("ETERNALOS_GAMES", (root / "games").c_str(), 1);

	// ---- a save: written to a temp name, then committed; the old state is replaced whole or not at all
	const fs::path st = root / "state", dst = st / StateName("EOSHB0001_1.00"), tmp = TmpPath(dst.string());
	const std::string good(4096, 'S'), old(4096, 'O');
	put(tmp, good);
	CHECK(CommitState(tmp, dst) == "");
	CHECK(get(dst) == good && !fs::exists(tmp));                                                 // renamed over, no temp left
	put(dst, old); put(tmp, good); CHECK(CommitState(tmp, dst) == "" && get(dst) == good);       // replaces an older state in one rename
	CHECK(CommitState(tmp, dst) == "save_failed" && get(dst) == good);                           // no temp file (the save never wrote): the state stays
	put(tmp, ""); CHECK(CommitState(tmp, dst) == "save_failed"); CHECK(get(dst) == good); CHECK(!fs::exists(tmp));   // half-written (empty): refused, temp dropped, old state kept
	put(tmp, "tiny"); CHECK(CommitState(tmp, dst) == "save_failed"); CHECK(get(dst) == good); CHECK(!fs::exists(tmp));   // shorter than any state header
	fs::create_symlink(root / "out" / "evil.pbp", tmp); CHECK(CommitState(tmp, dst) == "save_failed"); CHECK(get(dst) == good);   // a linked temp is not ours
	fs::remove(tmp);
	CHECK(fs::exists(root / "out" / "evil.pbp"));                                                // the link's target is never touched
	// a temp name in a folder that is not there: nothing created, nothing deleted
	CHECK(CommitState(st / "nodir" / "a.eos-tmp", st / "nodir" / "a") == "save_failed");
	// DropTmp removes only our own temp name
	put(tmp, "half"); DropTmp(dst); CHECK(!fs::exists(tmp)); CHECK(get(dst) == good);            // the half file goes, the state stays
	put(st / "other.ppst", "keep"); put(st / "other.ppst.eos-tmp", "x");
	DropTmp(st / "other.ppst"); CHECK(get(st / "other.ppst") == "keep" && !fs::exists(st / "other.ppst.eos-tmp"));
	DropTmp(st / "none.ppst");                                                                   // no such temp: no error, no effect
	fs::create_directories(TmpPath((st / "dirtmp.ppst").string())); DropTmp(st / "dirtmp.ppst"); CHECK(fs::is_directory(TmpPath((st / "dirtmp.ppst").string())));   // a folder of that name is not ours to remove
	DropTmp(fs::path());                                                                         // empty path: nothing
	CHECK(fs::exists(st / "other.ppst"));

	// ---- what a save request may be answered with (before anything is written)
	Want sv; sv.seq = 5; sv.op = "save"; sv.slot = 99;
	CHECK(SaveRefusal(sv, true, true) == "");
	CHECK(SaveRefusal(sv, false, false) == "xmb");                                               // at the XMB there is nothing to save
	CHECK(SaveRefusal(sv, true, false) == "not_resumable");                                      // a title that could not be booted again from its place
	sv.slot = 3; CHECK(SaveRefusal(sv, true, true) == "bad_slot");                               // only the reserved slot: the UI's slots are never touched
	sv.slot = -1; CHECK(SaveRefusal(sv, true, true) == "bad_slot");

	// ---- what a load request may do: every refusal happens before anything is booted or read
	put(dst, good);
	Want ld; ld.seq = 6; ld.op = "load"; ld.slot = 99; ld.titleId = "EOSHB0001_1.00"; ld.bootFile = hb;
	CHECK(LoadRefusal(ld, st) == "");
	Want x = ld; x.slot = 8; CHECK(LoadRefusal(x, st) == "bad_slot");
	x = ld; x.bootFile = (root / "out" / "evil.pbp").string(); CHECK(LoadRefusal(x, st) == "bad_boot_file");   // a marker that names a file outside the games folder
	x = ld; x.bootFile = ""; CHECK(LoadRefusal(x, st) == "bad_boot_file");
	x = ld; x.titleId = "../../etc/passwd"; CHECK(LoadRefusal(x, st) == "wrong_title");
	x = ld; x.titleId = ""; CHECK(LoadRefusal(x, st) == "wrong_title");
	x = ld; x.titleId = "ULUS10041_1.00"; CHECK(LoadRefusal(x, st) == "state_missing");            // a title with no state in the slot
	fs::remove(dst); CHECK(LoadRefusal(ld, st) == "state_missing");
	put(dst, ""); CHECK(LoadRefusal(ld, st) == "state_missing");                                 // an empty file is no state
	fs::remove(dst); fs::create_directories(dst); CHECK(LoadRefusal(ld, st) == "state_missing"); fs::remove(dst);
	put(root / "out" / "s.ppst", good); fs::create_symlink(root / "out" / "s.ppst", dst); CHECK(LoadRefusal(ld, st) == "state_missing");   // a linked state is not ours
	fs::remove(dst);
	CHECK(fs::exists(root / "out" / "s.ppst") && fs::exists(hb));                                // no refusal deleted anything

	fs::remove_all(root);
	if (fails) { std::printf("%d failed\n", fails); return 1; }
	std::printf("ok\n");
	return 0;
}

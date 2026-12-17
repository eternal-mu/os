// Host test of ppsspp/eternalos/ra.h (no PPSSPP, no network, no RetroAchievements server):
//   g++ -std=c++17 -Wall -I ppsspp/eternalos tests/ppsspp/ra_test.cpp -o /tmp/ppsspp_ra_test && /tmp/ppsspp_ra_test
#include "ra.h"
#include <cstdio>
#include <cstdlib>
#include <map>
#include <sys/stat.h>
#include <unistd.h>
using namespace EternalOS::Ra;
static int fails = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL line %d: %s\n", __LINE__, #c); ++fails; } } while (0)

static Settings Env(std::map<std::string, std::string> m) {
	return ReadSettings([&](const char *k) -> const char * { auto it = m.find(k); return it == m.end() ? nullptr : it->second.c_str(); });
}
static std::string Slurp(const std::string &p) {
	std::string s; if (FILE *f = std::fopen(p.c_str(), "r")) { char b[512]; size_t n; while ((n = std::fread(b, 1, sizeof b, f)) > 0) s.append(b, n); std::fclose(f); } return s;
}
static void Put(const std::string &p, const std::string &s) { if (FILE *f = std::fopen(p.c_str(), "w")) { std::fwrite(s.data(), 1, s.size(), f); std::fclose(f); } }

int main() {
	// settings from the launch environment (modes/common/psphome.py ra_env)
	CHECK(!Env({}).active());                                                      // no ETERNALOS_RA_DIR: a stock run, nothing of ours touches PPSSPP's own sign-in
	CHECK(Env({{"ETERNALOS_RA_DIR", "/x"}}).active() && Env({{"ETERNALOS_RA_DIR", "/x"}}).enabled);   // enabled unless "0"
	CHECK(!Env({{"ETERNALOS_RA_DIR", "/x"}, {"ETERNALOS_RA_ENABLED", "0"}}).enabled);
	CHECK(Env({{"ETERNALOS_RA_DIR", "/x"}, {"ETERNALOS_RA_HARDCORE", "1"}}).hardcore);
	CHECK(!Env({{"ETERNALOS_RA_DIR", "/x"}, {"ETERNALOS_RA_HARDCORE", "true"}}).hardcore && !Env({{"ETERNALOS_RA_DIR", "/x"}}).hardcore);   // only a literal "1"
	CHECK(!Env({{"ETERNALOS_RA_DIR", "/x"}, {"ETERNALOS_RA_ENABLED", "0"}, {"ETERNALOS_RA_HARDCORE", "1"}}).hardcore);   // achievements off: no hardcore either

	// token store: user and token from the shared file, 0600, temp file and rename, never a password
	char tpl[] = "/tmp/ppsspp-ra-XXXXXX";
	const std::string dir = mkdtemp(tpl), path = dir + "/token.json";
	TokenStore ts(dir);
	CHECK(!ts.Load().ok() && !ts.Exists());
	CHECK(ts.Save({"Player_1", "AbCd1234+/=~.-xyz"}));
	CHECK(ts.Exists() && ts.Load().user == "Player_1" && ts.Load().token == "AbCd1234+/=~.-xyz");
	struct stat st{}; CHECK(::stat(path.c_str(), &st) == 0 && (st.st_mode & 0777) == 0600);
	CHECK(::access((path + ".tmp").c_str(), F_OK) != 0);                           // no temp left behind
	CHECK(Slurp(path) == "{\"user\":\"Player_1\",\"token\":\"AbCd1234+/=~.-xyz\"}\n");   // the same bytes sysbridge/ra.py and melonDS write
	CHECK(!Slurp(path).empty() && Slurp(path).find("password") == std::string::npos);
	// a file written by sysbridge/ra.py (own spacing) reads too
	Put(path, "{\"user\": \"Zed\", \"token\": \"tok12345\"}\n");
	CHECK(ts.Load().user == "Zed" && ts.Load().token == "tok12345");
	// refuses odd characters on read and write (same rule as modes/common/retro.py ra_account)
	for (const char *bad : {"a\"b", "a\\b", "a b", "a\nb", "a;b", "\xc3\xa9", ""}) {
		CHECK(!ts.Save({bad, "tok12345"}) && !ts.Save({"user", bad}));
	}
	CHECK(!ts.Save({std::string(65, 'u'), "tok12345"}) && !ts.Save({"u", std::string(129, 't')}));
	Put(path, "{\"user\":\"a b\",\"token\":\"tok12345\"}\n"); CHECK(!ts.Load().ok());
	Put(path, "{\"user\":\"u\"}\n"); CHECK(!ts.Load().ok());
	Put(path, "garbage"); CHECK(!ts.Load().ok());
	// a refused write keeps the old sign-in
	CHECK(ts.Save({"keep", "tok12345"}) && !ts.Save({"keep", "bad token"}) && ts.Load().user == "keep");
	// sign-out deletes the file (PPSSPP-side sign-out is a sign-out everywhere)
	CHECK(ts.Clear() && !ts.Exists() && !ts.Load().ok() && ts.Clear());
	CHECK(!TokenStore("").Save({"u", "tok12345"}) && !TokenStore("").Load().ok() && TokenStore("").Clear());

	// the sign-in the PPSSPP side shows is the file's: gone or changed behind PPSSPP's back means signed out or switched
	CHECK(SignOutNeeded(true, false) && !SignOutNeeded(true, true) && !SignOutNeeded(false, false) && !SignOutNeeded(false, true));
	CHECK(PollDue(0, 2000, 2000) && !PollDue(1000, 2500, 2000) && PollDue(1000, 3000, 2000) && PollDue(5000, 100, 2000));   // clock stepping back polls once

	// hardcore rules for PSP (docs/retroachievements.md): same table as DS/DSi
	CHECK(AllowedInHardcore(Feature::SaveState));
	CHECK(AllowedInHardcore(Feature::FastForward) && AllowedInHardcore(Feature::Pause));
	for (Feature f : {Feature::LoadState, Feature::Cheats, Feature::Rewind, Feature::SlowMotion, Feature::FrameAdvance}) CHECK(!AllowedInHardcore(f));
	CHECK(BlockedText(Feature::FrameAdvance) == "Hardcore is on: frame advance is off.");
	CHECK(BlockedText(Feature::LoadState) == "Hardcore is on: loading a state is off.");

	// the session: wanted hardcore, dropped to softcore by a sleep-resume state load, restored by the next reset
	Session s(true);
	CHECK(s.Hardcore() && !s.SoftForResume());
	s.ResumeLoad();                                       // the deep-sleep resume loads its state: the session is softcore from here
	CHECK(!s.Hardcore() && s.SoftForResume());
	s.ResumeLoad(); CHECK(!s.Hardcore());                 // idempotent
	s.Reset();                                            // a reset (or the next boot) restores hardcore
	CHECK(s.Hardcore() && !s.SoftForResume());
	Session off(false);
	off.ResumeLoad(); CHECK(!off.Hardcore()); off.Reset(); CHECK(!off.Hardcore());   // never turned on by a reset

	// log redaction: no token, user parameter or password in any line
	CHECK(Redact("login with abcdef123456 ok", {"abcdef123456"}) == "login with *** ok");
	CHECK(Redact("a tok tok", {"tok"}) == "a tok tok");                                         // under 4 characters would match everywhere
	CHECK(Redact("x abcd1234 y abcd1234", {"abcd1234"}) == "x *** y ***");
	CHECK(Redact("POST r=login2&u=Player&p=hunter2&t=SECRETTOKEN&x=1", {}) == "POST r=login2&u=***&p=***&t=***&x=1");
	CHECK(Redact("?r=gameid&m=abc&t=TOK#frag", {}) == "?r=gameid&m=abc&t=***#frag");
	CHECK(Redact("{\"Token\":\"SECRET\",\"User\":\"Player\"}", {}) == "{\"Token\":\"***\",\"User\":\"***\"}");
	CHECK(Redact("{\"password\":\"hunter2\"}", {}) == "{\"password\":\"***\"}");
	CHECK(Redact("nothing to hide: output=1 test=2 at=3", {}) == "nothing to hide: output=1 test=2 at=3");   // t= inside another word is not a parameter
	CHECK(Redact("secret abcdef123456", {"abcdef123456", "", "xy"}) == "secret ***");

	::unlink(path.c_str()); ::rmdir(dir.c_str());
	if (fails) { std::printf("%d failed\n", fails); return 1; }
	std::printf("ra_test ok\n");
	return 0;
}

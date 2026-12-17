// Host test of other/patches/0006's pure control header (src/eternalos/ctl.h): the parser and the status object. Prints the status JSON for the Python side.
#include <cstdio>
#include <cstdlib>
#include <string>
#include "ctl.h"

using namespace EternalOS;
static int fails = 0;
#define CHECK(c) do { if (!(c)) { std::fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #c); ++fails; } } while (0)

int main(int argc, char** argv)
{
	CHECK(ParseCtl("status").t == CtlCmd::T::Status);
	CHECK(ParseCtl("ping").t == CtlCmd::T::Ping);
	CHECK(ParseCtl("quit").t == CtlCmd::T::Quit);
	CHECK(ParseCtl("status\r").t == CtlCmd::T::Status);   // a client that sends CRLF
	CHECK(ParseCtl("  quit  ").t == CtlCmd::T::Quit);
	CHECK(ParseCtl("").t == CtlCmd::T::Bad);
	CHECK(ParseCtl("status now").t == CtlCmd::T::Bad);   // extra words are not ignored
	CHECK(ParseCtl("STATUS").t == CtlCmd::T::Bad);
	CHECK(ParseCtl("lid closed").t == CtlCmd::T::Bad);   // melonDS verbs this build does not support are refused, not guessed
	CHECK(ParseCtl("power off").t == CtlCmd::T::Bad);
	CHECK(ParseCtl("pause").t == CtlCmd::T::Bad);
	CHECK(ParseCtl("close").t == CtlCmd::T::Bad);        // Close (the guest's own) is a later slice
	CHECK(ParseCtl(std::string(300, 'a')).t == CtlCmd::T::Bad);
	CHECK(ParseCtl("status;reboot").t == CtlCmd::T::Bad);
	CHECK(BadCommand() == R"({"ok":false,"error":"bad_command"})");
	CHECK(Reply(true) == R"({"ok":true})");
	CHECK(TitleHex(0x0005001010040100ull) == "0005001010040100");
	CHECK(TitleHex(0) == "0000000000000000");
	Status s;
	s.pid = 42, s.ts_ms = 1700000000123, s.ticks = 7, s.beats = 2, s.beats_queued = 3, s.last_beat_ms = 1700000000000, s.title_id = 0x0005001010040100ull;
	s.title_running = true, s.flips = 1234;
	const std::string j = StatusJson(s);
	CHECK(j.find(R"("caps":["status","ping","quit"])") != std::string::npos);
	CHECK(j.find(R"("title_id":"0005001010040100")") != std::string::npos);
	CHECK(j.front() == '{' && j.back() == '}' && j.find('\n') == std::string::npos);
	if (argc > 1 && std::string(argv[1]) == "print") std::printf("%s\n", j.c_str());
	if (!fails) std::fprintf(stderr, "ok\n");
	return fails ? 1 : 0;
}

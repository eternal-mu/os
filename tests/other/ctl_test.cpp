// Host test of other/patches/0006's pure control header (src/eternalos/ctl.h): the parser and the status object. Prints the status JSON for the Python side.
#include <cstdio>
#include <cstdlib>
#include <string>
#include <thread>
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
	CHECK(ParseCtl("close").t == CtlCmd::T::Bad);        // Close is the File menu's and the guest's own, not a verb of this line
	CHECK(ParseCtl("refresh").t == CtlCmd::T::Refresh);  // rescan the title list: a title installed while the menu runs
	CHECK(ParseCtl("refresh\r").t == CtlCmd::T::Refresh);
	CHECK(ParseCtl("refresh now").t == CtlCmd::T::Bad);
	CHECK(ParseCtl("Refresh").t == CtlCmd::T::Bad);
	// the HOME overlay (patch 0008): open/close/toggle and a key for the open overlay; anything else is still refused
	CHECK(ParseCtl("overlay toggle").t == CtlCmd::T::Overlay && ParseCtl("overlay toggle").overlay == 0);
	CHECK(ParseCtl("overlay open").overlay == 1 && ParseCtl("overlay close").overlay == -1 && ParseCtl("overlay close\r").t == CtlCmd::T::Overlay);
	CHECK(ParseCtl("overlay").t == CtlCmd::T::Bad && ParseCtl("overlay now").t == CtlCmd::T::Bad && ParseCtl("overlay open now").t == CtlCmd::T::Bad);
	CHECK(ParseCtl("key cross").t == CtlCmd::T::Key && ParseCtl("key cross").key == "cross" && ParseCtl("key up").key == "up" && ParseCtl("key escape").key == "escape");
	CHECK(ParseCtl("key").t == CtlCmd::T::Bad && ParseCtl("key l").t == CtlCmd::T::Bad && ParseCtl("key up up").t == CtlCmd::T::Bad && ParseCtl("key CROSS").t == CtlCmd::T::Bad);
	CHECK(ParseCtl("status overlay").t == CtlCmd::T::Bad && ParseCtl("quit now").t == CtlCmd::T::Bad && ParseCtl("ping 1").t == CtlCmd::T::Bad);
	CHECK(ParseCtl("menu").t == CtlCmd::T::Bad);         // melonDS-style verbs this build does not have are still refused
	CHECK(ParseCtl(std::string(300, 'a')).t == CtlCmd::T::Bad);
	CHECK(ParseCtl("status;reboot").t == CtlCmd::T::Bad);
	CHECK(LaunchError(0x00050000dc0dc8a0ull) == "launch_failed:00050000dc0dc8a0");
	CHECK(MenuError() == "menu_unavailable");
	// the title switch gate: stop and prepare are one step at a time; a second request while one runs is refused, not queued
	{
		SwitchGate gate;
		SwitchGate::Guard a(gate);
		CHECK(a);
		SwitchGate::Guard b(gate);
		CHECK(!b);
		bool otherThread = true;
		std::thread t([&] { SwitchGate::Guard c(gate); otherThread = static_cast<bool>(c); });
		t.join();
		CHECK(!otherThread);
	}
	{
		SwitchGate gate;
		{ SwitchGate::Guard a(gate); CHECK(a); }
		SwitchGate::Guard again(gate);
		CHECK(again);                                    // released with the guard
	}
	CHECK(BadCommand() == R"({"ok":false,"error":"bad_command"})");
	CHECK(Reply(true) == R"({"ok":true})");
	CHECK(TitleHex(0x0005001010040100ull) == "0005001010040100");
	CHECK(TitleHex(0) == "0000000000000000");
	Status s;
	s.pid = 42, s.ts_ms = 1700000000123, s.ticks = 7, s.beats = 2, s.beats_queued = 3, s.last_beat_ms = 1700000000000, s.title_id = 0x0005001010040100ull;
	s.title_running = true, s.flips = 1234;
	const std::string j = StatusJson(s);
	CHECK(j.find(R"("caps":["status","ping","quit","refresh","overlay","key"])") != std::string::npos);
	CHECK(j.find(R"("in_menu":false)") != std::string::npos && j.find(R"("refreshes":0)") != std::string::npos && j.find(R"("last_error":"")") != std::string::npos);
	s.in_menu = true, s.refreshes = 3, s.last_error = LaunchError(0x00050000dc0dc8a0ull);
	const std::string j2 = StatusJson(s);
	CHECK(j2.find(R"("in_menu":true)") != std::string::npos && j2.find(R"("refreshes":3)") != std::string::npos);
	CHECK(j2.find(R"("last_error":"launch_failed:00050000dc0dc8a0")") != std::string::npos);
	s.last_error = std::string("a\"b\\c\n\x01") + "d";                  // quotes and backslashes are escaped, control characters dropped: the line stays one valid line
	const std::string j3 = StatusJson(s);
	CHECK(j3.find(R"("last_error":"a\"b\\cd")") != std::string::npos && j3.find('\n') == std::string::npos);
	s.in_menu = false, s.refreshes = 0, s.last_error.clear();
	CHECK(j.find(R"("overlay_open":false,"suspended":false,"overlay_focus":-1,"overlay_confirm":"","overlay_rows":[])") != std::string::npos);
	s.overlay_open = true, s.suspended = true, s.overlay_focus = 1, s.overlay_rows = {"Resume", "Close game", "Switch to 3DS"};
	const std::string j4 = StatusJson(s);
	CHECK(j4.find(R"("overlay_open":true,"suspended":true,"overlay_focus":1,"overlay_confirm":"","overlay_rows":["Resume","Close game","Switch to 3DS"]})") != std::string::npos);
	s.overlay_open = false, s.suspended = false, s.overlay_focus = -1, s.overlay_rows.clear();
	CHECK(j.find(R"("title_id":"0005001010040100")") != std::string::npos);
	CHECK(j.front() == '{' && j.back() == '}' && j.find('\n') == std::string::npos);
	if (argc > 1 && std::string(argv[1]) == "print") std::printf("%s\n", j.c_str());
	if (!fails) std::fprintf(stderr, "ok\n");
	return fails ? 1 : 0;
}

// Host test of other/patches/0006's pure control header (src/eternalos/ctl.h): the parser and the status object. Prints the status JSON for the Python side.
#include <cstdio>
#include <unistd.h>
#include <filesystem>
#include <fstream>
#include <cstdlib>
#include <string>
#include <thread>
#include "ctl.h"
#include "padinput.h"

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
	// patch 0009: input injection verbs. `press` holds GamePad buttons, `tap` touches the GamePad screen (0..1 of its width and height), for a short time
	{
		auto c = ParseCtl("press a");
		CHECK(c.t == CtlCmd::T::Press && c.buttons == 0x8000u && c.ms == 150);
		c = ParseCtl("press down,a 300");
		CHECK(c.t == CtlCmd::T::Press && c.buttons == (0x0100u | 0x8000u) && c.ms == 300);
		c = ParseCtl("press plus,minus,up,left,right,b,x,y,l,r,zl,zr");
		CHECK(c.t == CtlCmd::T::Press && c.buttons == (0x0008u | 0x0004u | 0x0200u | 0x0800u | 0x0400u | 0x4000u | 0x2000u | 0x1000u | 0x0020u | 0x0010u | 0x0080u | 0x0040u));
		CHECK(ParseCtl("press").t == CtlCmd::T::Bad);
		CHECK(ParseCtl("press home").t == CtlCmd::T::Bad);      // HOME belongs to the overlay slice, not this line
		CHECK(ParseCtl("press a,").t == CtlCmd::T::Bad);
		CHECK(ParseCtl("press a,nope").t == CtlCmd::T::Bad);
		CHECK(ParseCtl("press A").t == CtlCmd::T::Bad);
		CHECK(ParseCtl("press a 5").t == CtlCmd::T::Bad);       // too short for the guest to sample
		CHECK(ParseCtl("press a 5000").t == CtlCmd::T::Bad);    // a stuck button is not asked for
		CHECK(ParseCtl("press a 100 extra").t == CtlCmd::T::Bad);
		CHECK(ParseCtl("press a -1").t == CtlCmd::T::Bad);
		c = ParseCtl("tap 0.25 0.75");
		CHECK(c.t == CtlCmd::T::Tap && c.x == 0.25f && c.y == 0.75f && c.ms == 150);
		c = ParseCtl("tap 0 1 400");
		CHECK(c.t == CtlCmd::T::Tap && c.x == 0.0f && c.y == 1.0f && c.ms == 400);
		CHECK(ParseCtl("tap 0.5").t == CtlCmd::T::Bad);
		CHECK(ParseCtl("tap 1.5 0.5").t == CtlCmd::T::Bad);
		CHECK(ParseCtl("tap -0.1 0.5").t == CtlCmd::T::Bad);
		CHECK(ParseCtl("tap nan 0.5").t == CtlCmd::T::Bad);
		CHECK(ParseCtl("tap inf 0.5").t == CtlCmd::T::Bad);
		CHECK(ParseCtl("tap a b").t == CtlCmd::T::Bad);
		CHECK(ParseCtl("tap 0.5 0.5 150 x").t == CtlCmd::T::Bad);
		CHECK(ParseCtl("tap 0.5 0.5 1").t == CtlCmd::T::Bad);
		CHECK(PadButton("a") == 0x8000u && PadButton("zr") == 0x0040u && PadButton("home") == 0 && PadButton("") == 0);
	}
	// the injector: held for `ms`, edges (trig/release) once, expired by the clock it is given
	{
		PadInject pad;
		auto s = pad.Read(1000);
		CHECK(s.hold == 0 && s.trig == 0 && s.release == 0 && !s.touch);
		CHECK(pad.Injected() == 0);
		pad.Press(0x8000u, 1000, 150);
		s = pad.Read(1010);
		CHECK(s.hold == 0x8000u && s.trig == 0x8000u && s.release == 0);
		s = pad.Read(1060);
		CHECK(s.hold == 0x8000u && s.trig == 0 && s.release == 0);       // held, no new edge
		s = pad.Read(1200);
		CHECK(s.hold == 0 && s.trig == 0 && s.release == 0x8000u);       // expired: released once
		s = pad.Read(1300);
		CHECK(s.hold == 0 && s.release == 0);
		CHECK(pad.Injected() == 1);
		// a second press while the first is live joins it and lives to the later end
		pad.Press(0x0100u, 2000, 100);
		pad.Press(0x8000u, 2050, 200);
		s = pad.Read(2060);
		CHECK(s.hold == (0x0100u | 0x8000u));
		s = pad.Read(2240);
		CHECK(s.hold == (0x0100u | 0x8000u));
		s = pad.Read(2260);
		CHECK(s.hold == 0 && s.release == (0x0100u | 0x8000u));
		// a tap: raw GamePad coordinates the way a mouse would give them; the last position stays after release
		pad.Tap(0.5f, 0.5f, 3000, 150);
		s = pad.Read(3010);
		CHECK(s.touch && s.x == (uint16_t)(0.5f * 3883.0f + 92.0f) && s.y == (uint16_t)(4095.0f - 0.5f * 3694.0f - 254.0f));
		s = pad.Read(3200);
		CHECK(!s.touch && s.x == (uint16_t)(0.5f * 3883.0f + 92.0f));
		pad.Tap(0.0f, 0.0f, 4000, 100);
		s = pad.Read(4001);
		CHECK(s.touch && s.x == 92 && s.y == (uint16_t)(4095.0f - 254.0f));
		pad.Tap(1.0f, 1.0f, 5000, 100);
		s = pad.Read(5001);
		CHECK(s.touch && s.x == (uint16_t)(3883.0f + 92.0f) && s.y == (uint16_t)(4095.0f - 3694.0f - 254.0f));
		// an empty mask or a clock that goes back injects nothing
		PadInject q;
		q.Press(0, 100, 100);
		CHECK(q.Read(110).hold == 0 && q.Injected() == 0);
		q.Press(0x8000u, 1000, 100);
		CHECK(q.Read(500).hold == 0);                                    // a read earlier than the press is before it
	}
	// the first-run dialog (Other Menu, error code 199-0410) is dismissed by the home itself; every other code stays on screen
	CHECK(AutoDismissErrEula(1990410u));
	CHECK(!AutoDismissErrEula(0u));
	CHECK(!AutoDismissErrEula(1579999u));     // 157-9999: the menu could not start, a person has to see it
	CHECK(!AutoDismissErrEula(1990411u));
	CHECK(!AutoDismissErrEula(1990400u));
	CHECK(!AutoDismissErrEula(0xFFFFFFFFu));
	{
		Status d;
		CHECK(StatusJson(d).find(R"("first_run_dismissed":0)") != std::string::npos);
		d.first_run_dismissed = 1;
		CHECK(StatusJson(d).find(R"("first_run_dismissed":1)") != std::string::npos);
	}
	CHECK(BadCommand() == R"({"ok":false,"error":"bad_command"})");
	CHECK(Reply(true) == R"({"ok":true})");
	CHECK(TitleHex(0x0005001010040100ull) == "0005001010040100");
	CHECK(TitleHex(0) == "0000000000000000");
	Status s;
	s.pid = 42, s.ts_ms = 1700000000123, s.ticks = 7, s.beats = 2, s.beats_queued = 3, s.last_beat_ms = 1700000000000, s.title_id = 0x0005001010040100ull;
	s.title_running = true, s.flips = 1234;
	const std::string j = StatusJson(s);
	CHECK(j.find(R"("caps":["status","ping","quit","refresh","overlay","key","press","tap"])") != std::string::npos);
	CHECK(j.find(R"("in_menu":false)") != std::string::npos && j.find(R"("refreshes":0)") != std::string::npos && j.find(R"("last_error":"")") != std::string::npos);
	CHECK(j.find(R"("pad_events":0)") != std::string::npos);
	s.pad_events = 5;
	CHECK(StatusJson(s).find(R"("pad_events":5)") != std::string::npos);
	s.pad_events = 0;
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
	{ // SeedMenuAccounts (patch 0010): the menu's launch counter is set to 3 in the right file only
		namespace fs = std::filesystem;
		const fs::path root = fs::temp_directory_path() / ("ctl_test_seed_" + std::to_string(::getpid()));
		fs::remove_all(root);
		auto put = [&](const fs::path& f, size_t size, int counter) {
			fs::create_directories(f.parent_path());
			std::string b(size, '\x5a');
			if (size > kBaristaCounter) b[kBaristaCounter] = static_cast<char>(counter);
			std::ofstream(f, std::ios::binary).write(b.data(), static_cast<std::streamsize>(b.size()));
		};
		auto counter = [&](const fs::path& f) { std::ifstream i(f, std::ios::binary); i.seekg(static_cast<std::streamoff>(kBaristaCounter)); char c = 0; i.read(&c, 1); return static_cast<int>(static_cast<unsigned char>(c)); };
		const fs::path u = root / "usr/save/00050010/10040100/user";
		put(u / "80000001" / "BaristaAccountSaveFile.dat", kBaristaSize, 1);
		put(u / "80000002" / "BaristaAccountSaveFile.dat", kBaristaSize, 3);              // already asked: untouched
		put(u / "80000003" / "BaristaAccountSaveFile.dat", kBaristaSize, 0xFE);           // beyond 3: untouched
		put(u / "80000004" / "BaristaAccountSaveFile.dat", kBaristaSize - 1, 1);          // another firmware's layout: untouched
		put(u / "common" / "BaristaAccountSaveFile.dat", kBaristaSize, 0);                // not an account directory
		put(root / "usr/save/00050010/10040200/user/80000001/BaristaAccountSaveFile.dat", kBaristaSize, 0);   // another region's menu
		CHECK(SeedMenuAccounts(root, 0x0005001010040100ull) == 1);
		CHECK(counter(u / "80000001" / "BaristaAccountSaveFile.dat") == 3);
		CHECK(counter(u / "80000002" / "BaristaAccountSaveFile.dat") == 3);
		CHECK(counter(u / "80000003" / "BaristaAccountSaveFile.dat") == 0xFE);
		CHECK(counter(u / "80000004" / "BaristaAccountSaveFile.dat") == 1 && fs::file_size(u / "80000004" / "BaristaAccountSaveFile.dat") == kBaristaSize - 1);
		CHECK(counter(u / "common" / "BaristaAccountSaveFile.dat") == 0);
		CHECK(counter(root / "usr/save/00050010/10040200/user/80000001/BaristaAccountSaveFile.dat") == 0);
		CHECK(SeedMenuAccounts(root, 0x0005001010040100ull) == 0);                          // idempotent
		{   // only that byte changes
			std::ifstream i(u / "80000001" / "BaristaAccountSaveFile.dat", std::ios::binary); std::string b((std::istreambuf_iterator<char>(i)), {});
			size_t other = 0; for (size_t k = 0; k < b.size(); ++k) if (k != kBaristaCounter && b[k] != '\x5a') ++other;
			CHECK(other == 0);
		}
		fs::create_symlink(u / "80000002", u / "80000009");                                // a symlinked account directory is not followed
		put(root / "elsewhere" / "BaristaAccountSaveFile.dat", kBaristaSize, 0);
		fs::remove_all(u / "80000009"); fs::create_directory_symlink(root / "elsewhere", u / "80000009");
		CHECK(SeedMenuAccounts(root, 0x0005001010040100ull) == 0 && counter(root / "elsewhere" / "BaristaAccountSaveFile.dat") == 0);
		CHECK(SeedMenuAccounts(root / "missing", 0x0005001010040100ull) == 0);              // no store: nothing, no throw
		fs::remove_all(root);
		Status d2; CHECK(StatusJson(d2).find(R"("first_run_dismissed":0,"menu_seeded":0)") != std::string::npos);
	}
	if (argc > 1 && std::string(argv[1]) == "print") std::printf("%s\n", j.c_str());
	if (!fails) std::fprintf(stderr, "ok\n");
	return fails ? 1 : 0;
}

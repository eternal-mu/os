// Host test of ppsspp/eternalos/ctl.h (no PPSSPP needed):  g++ -std=c++17 -Wall -I ppsspp/eternalos tests/ppsspp/ctl_test.cpp -o /tmp/ppsspp_ctl_test && /tmp/ppsspp_ctl_test
#include "ctl.h"
#include <cstdio>
#include <cstdlib>
using namespace EternalOS;
static int fails = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL line %d: %s\n", __LINE__, #c); ++fails; } } while (0)
int main() {
	CHECK(ParseCtl("status").t == CtlCmd::T::Status);
	CHECK(ParseCtl("ping").t == CtlCmd::T::Ping);
	CHECK(ParseCtl("quit").t == CtlCmd::T::Quit);
	CHECK(ParseCtl("overlay open").overlay == 1 && ParseCtl("overlay open").t == CtlCmd::T::Overlay);
	CHECK(ParseCtl("overlay close").overlay == -1);
	CHECK(ParseCtl("overlay toggle").overlay == 0 && ParseCtl("overlay toggle").t == CtlCmd::T::Overlay);
	CHECK(ParseCtl("rescan").t == CtlCmd::T::Rescan);
	for (const char *bad : {"rescan now", "rescan all", "RESCAN"}) CHECK(ParseCtl(bad).t == CtlCmd::T::Bad);
	// key <name>: a touch on the lower screen taps a pad button (the keeper's zones, modes/common/pspbottom.py)
	for (const char *k : {"cross", "circle", "square", "triangle", "l", "r", "select", "start", "up", "down", "left", "right"}) {
		CHECK(ParseCtl(std::string("key ") + k).t == CtlCmd::T::Key && ParseCtl(std::string("key ") + k).key == k);
		CHECK(ValidKey(k));
	}
	for (const char *bad : {"key", "key x", "key CROSS", "key cross now", "key ../cross", "key home", "keys cross"}) CHECK(ParseCtl(bad).t == CtlCmd::T::Bad);
	CHECK(!ValidKey("") && !ValidKey("analog"));
	// over a PPSSPP popup (the overlay, its confirm) the letter keys are not confirm and cancel: cross and circle become Enter and Escape there
	CHECK(UiKeyName("cross", true) == "enter" && UiKeyName("circle", true) == "escape");
	CHECK(UiKeyName("cross", false) == "cross" && UiKeyName("circle", false) == "circle" && UiKeyName("up", true) == "up" && UiKeyName("start", true) == "start");
	CHECK(ParseCtl("net.take").t == CtlCmd::T::NetTake);
	CHECK(ParseCtl("wlan on").t == CtlCmd::T::Wlan && ParseCtl("wlan on").wlan);
	CHECK(ParseCtl("wlan off").t == CtlCmd::T::Wlan && !ParseCtl("wlan off").wlan);
	for (const char *bad : {"net.take now", "net", "wlan", "wlan maybe", "wlan on now", "net.take all"}) CHECK(ParseCtl(bad).t == CtlCmd::T::Bad);
	for (const char *bad : {"", "stat", "status now", "quit now", "overlay", "overlay maybe", "overlay open now", "reboot", "STATUS", "pause", "lid open"})
		CHECK(ParseCtl(bad).t == CtlCmd::T::Bad);
	CHECK(ParseCtl(std::string(300, 'a')).t == CtlCmd::T::Bad);
	CHECK(BadCommand() == R"({"ok":false,"error":"bad_command"})");
	Status s; s.pid = 42; s.ts_ms = 1000; s.frames = 7; s.overlay_open = true;
	const std::string j = StatusJson(s);
	CHECK(j.find(R"("pid":42)") != std::string::npos && j.find(R"("overlay_open":true)") != std::string::npos);
	CHECK(j.find(R"("caps":["status","ping","quit","overlay","net.take","wlan","key","rescan"])") != std::string::npos);
	CHECK(j.front() == '{' && j.back() == '}' && j.find('\n') == std::string::npos);
	CHECK(ValidMode("ds") && ValidMode("psp") && ValidMode("twilight"));
	for (const char *bad : {"", "DS", "a b", "x\"y", "../ds", "a\nb", "abcdefghijklmnopq"}) CHECK(!ValidMode(bad));
	CHECK(SwitchRequest("ds") == R"({"id":1,"cmd":"mode.switch","mode":"ds"})");
	// the Switch rows: the confirm text, and a refusal (or no answer) closes the overlay like the melonDS and Azahar overlays
	CHECK(SwitchConfirmTitle("DS") == "Switch to DS?");
	CHECK(std::string(kSwitchConfirmBody) == "Your games and saves stay where they are.");
	CHECK(std::string(kMissingHomeHelp) == "Add its files in EternalOS Connect");
	CHECK(kSwitchTimeoutMs == 5000);
	CHECK(!SwitchRefused(R"({"id":1,"ok":true})") && !SwitchRefused(R"({"ok":true,"result":{}})"));
	CHECK(SwitchRefused(R"({"ok":false,"error":"confirm_pending"})") && SwitchRefused("") && SwitchRefused("garbage"));
	int64_t t = 0;
	CHECK(ParseToggles(R"({"id":1,"ok":true,"result":{"toggles":12}})", t) && t == 12);
	CHECK(!ParseToggles(R"({"ok":false})", t) && !ParseToggles(R"({"toggles":x})", t));
	int64_t seen = -1;
	CHECK(!ToggleRose(seen, 5));   // baseline
	CHECK(!ToggleRose(seen, 5));
	CHECK(ToggleRose(seen, 6));
	CHECK(!ToggleRose(seen, 2));   // sysbridge restarted: re-baseline, not a toggle
	CHECK(ToggleRose(seen, 3));
	if (fails) { std::printf("%d failed\n", fails); return 1; }
	std::puts("ok");
	return 0;
}

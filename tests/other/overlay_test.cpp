// Host test of other/patches/0008's pure overlay header (src/eternalos/overlay.h): rows, keys, the "Switch to X?" confirm, greyed homes, the homes.status reader
// and the sysbridge helpers it shares with the PSP overlay (ppsspp/eternalos/ctl.h).
#include <cstdio>
#include <string>
#include "overlay.h"

using namespace EternalOS;
static int fails = 0;
#define CHECK(c) do { if (!(c)) { std::fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #c); ++fails; } } while (0)

static const char* kHomes = R"({"id":1,"ok":true,"result":{"current":"other","homes":[{"id":"3ds","label":"3DS","enabled":true,"x":{"a":[1,2,{"b":"}"}]}},)"
                            R"({"id":"other","label":"Other","enabled":true},{"id":"psp","label":"PSP","enabled":false},{"id":"BAD ID","label":"x","enabled":true}]}})";

int main()
{
	// the reader: this home's own entry and ids that are not plain mode ids are left out; nested values are skipped; a missing flag is "not enabled"
	const std::string reply = kHomes;
	const auto homes = HomesReader(reply).Read("other");
	CHECK(homes.size() == 2);
	CHECK(homes.size() == 2 && homes[0].id == "3ds" && homes[0].label == "3DS" && homes[0].enabled);
	CHECK(homes.size() == 2 && homes[1].id == "psp" && !homes[1].enabled);
	CHECK(HomesReader("").Read("other").empty());
	CHECK(HomesReader("not json").Read("other").empty());
	CHECK(HomesReader(R"({"result":{"homes":[{"id":"3ds")").Read("other").empty());   // cut off: no half list
	CHECK(HomesReader(R"({"result":{"homes":{"id":"3ds"}}})").Read("other").empty());
	{
		std::string big = R"({"result":{"homes":[)";
		for (int i = 0; i < 40; ++i) big += std::string(i ? "," : "") + R"({"id":"h)" + std::to_string(i) + R"(","label":"H","enabled":true})";
		big += "]}}";
		CHECK(HomesReader(big).Read("").size() == 16);   // capped
	}

	// rows in a title: Resume, Close game, then one Switch row per other home, the one without files greyed with its help
	OverlayModel m;
	m.Open(false, homes);
	CHECK(m.open && m.rows.size() == 4 && m.focus == 0);
	CHECK(m.rows[0].text == "Resume" && m.rows[1].text == "Close game" && m.rows[1].act == Act::CloseGame);
	CHECK(m.rows[2].text == "Switch to 3DS" && m.rows[2].enabled && m.rows[2].mode == "3ds");
	CHECK(m.rows[3].text == "Switch to PSP" && !m.rows[3].enabled && m.rows[3].help == "Add its files in EternalOS Connect");
	// in the menu the second row leaves the home through sysbridge instead
	OverlayModel mm;
	mm.Open(true, homes);
	CHECK(mm.rows[1].text == "Close" && mm.rows[1].act == Act::CloseHome);

	// moving skips the greyed row and wraps
	m.Press(Key::Down); CHECK(m.focus == 1);
	m.Press(Key::Down); CHECK(m.focus == 2);
	m.Press(Key::Down); CHECK(m.focus == 0);   // PSP row is greyed: wraps to Resume
	m.Press(Key::Up); CHECK(m.focus == 2);

	// a Switch row asks first; Cancel (the second button, or Back) does nothing
	Outcome o = m.Press(Key::Accept);
	CHECK(o.act == Act::None && m.confirming && m.ConfirmTitle() == "Switch to 3DS?" && m.confirmMode == "3ds" && m.confirmFocus == 0);
	m.Press(Key::Right); CHECK(m.confirmFocus == 1);
	o = m.Press(Key::Accept); CHECK(o.act == Act::None && !m.confirming && m.open);
	m.Press(Key::Accept); m.Press(Key::Back); CHECK(!m.confirming && m.open);
	// Yes returns the switch and leaves the overlay up until sysbridge answers
	m.Press(Key::Accept);
	o = m.Press(Key::Accept);
	CHECK(o.act == Act::Switch && o.mode == "3ds" && o.label == "3DS" && m.open && !m.confirming);
	// a point (touch) on a row focuses it and acts as Accept; on a greyed row it does nothing
	m.Open(false, homes);
	o = m.Press(Key::Point, 3); CHECK(o.act == Act::None && !m.confirming);
	o = m.Press(Key::Point, 2); CHECK(m.confirming && m.confirmMode == "3ds");
	o = m.Press(Key::Point, 1); CHECK(o.act == Act::None && !m.confirming);   // Cancel button
	// Resume, Back and Close game each close it
	m.Open(false, homes); o = m.Press(Key::Accept); CHECK(o.act == Act::Resume && !m.open);
	m.Open(false, homes); o = m.Press(Key::Back); CHECK(o.act == Act::Resume && !m.open);
	m.Open(false, homes); m.Press(Key::Down); o = m.Press(Key::Accept); CHECK(o.act == Act::CloseGame && !m.open);
	mm.Open(true, homes); mm.Press(Key::Down); o = mm.Press(Key::Accept); CHECK(o.act == Act::CloseHome && !mm.open);
	CHECK(m.Press(Key::Accept).act == Act::None);   // closed: keys do nothing
	// a new home list while open keeps the focus when its row is still usable
	m.Open(false, homes); m.Press(Key::Down); m.Press(Key::Down); m.Rebuild({{"3ds", "3DS", true}}); CHECK(m.focus == 2 && m.rows.size() == 3);
	m.Rebuild({}); CHECK(m.focus == 0 && m.rows.size() == 2);

	// key names
	CHECK(ParseKey("cross") == Key::Accept && ParseKey("enter") == Key::Accept && ParseKey("circle") == Key::Back && ParseKey("escape") == Key::Back);
	CHECK(ParseKey("up") == Key::Up && ParseKey("left") == Key::Left && ParseKey("l") == Key::None && ParseKey("") == Key::None);

	// the sysbridge helpers (same as the PSP overlay's)
	int64_t t = 0, seen = -1;
	CHECK(ParseToggles(R"({"ok":true,"toggles":7})", t) && t == 7 && !ParseToggles(R"({"ok":true})", t) && !ParseToggles(R"("toggles":x)", t));
	CHECK(!ToggleRose(seen, 5) && !ToggleRose(seen, 5) && ToggleRose(seen, 6) && !ToggleRose(seen, 2) && ToggleRose(seen, 3));
	CHECK(SwitchRequest("3ds") == R"({"id":1,"cmd":"mode.switch","mode":"3ds"})" && ValidMode("3ds") && !ValidMode("3DS") && !ValidMode("a\"b") && !ValidMode(""));
	CHECK(SwitchRefused("") && SwitchRefused(R"({"ok":false})") && !SwitchRefused(R"({"id":1,"ok":true})"));
	std::printf("{\"fails\":%d}\n", fails);
	return fails ? 1 : 0;
}

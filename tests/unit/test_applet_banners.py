"""The DS/DSi banner text of our own applets (what the DSi Menu and the DS home show under the icon).

An NDS banner is three lines: name, what it does, author. BlocksDS fills the third with its own URL and the second with the build
variant ("ds"/"dsi") when a Makefile does not say otherwise, which put "blocksds.skylyrac.net" on the home. Each applet's Makefile now sets all
three, and this pins the text for every variant. When a build left .nds files in settings-app/nds/out or gamescart/out, their real banners are
checked as well."""
import pathlib, re, struct, unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]

# (Makefile, variant) -> the banner lines as the home shows them (the third line is empty on purpose: no author line)
EXPECTED = {
    ("settings-app/nds/Makefile", "ds"): ["EternalOS Settings", "Screen, sound, updates", ""],
    ("settings-app/nds/Makefile", "dsi"): ["EternalOS Settings", "Screen, sound, updates", ""],
    ("gamescart/Makefile", "ds"): ["EternalOS Games", "Your DS games", ""],
    ("gamescart/Makefile", "dsi"): ["EternalOS Games", "Your DS and DSi games", ""],
}
LINE_MAX = 24   # characters that fit on one line of the DSi Menu's banner box


def makefile_vars(path, variant):
    """GAME_* assignments of a Makefile (`NAME := value` or `NAME ?= value`), $(VARIANT) expanded. `ifeq/ifneq ($(VARIANT)|$(SELFTEST),x)` blocks
    are followed (SELFTEST is unset, as in the release build); anything else conditional is not supported."""
    env, out, stack = {"VARIANT": variant, "SELFTEST": ""}, {}, []
    for ln in (ROOT / path).read_text().splitlines():
        c = re.match(r"\s*(ifeq|ifneq)\s*\(\$\((\w+)\),\s*(\w*)\)", ln)
        if c: stack.append((env[c[2]] == c[3]) == (c[1] == "ifeq")); continue
        if re.match(r"\s*endif", ln): stack.pop(); continue
        m = re.match(r"(GAME_[A-Z]+)\s*[:?]?=\s*(.*?)\s*$", ln)
        if m and all(stack): out[m[1]] = m[2].replace("$(VARIANT)", variant)
    return out


def banner_lines(path, variant):
    """The three lines BlocksDS's rom_arm9 Makefile builds: `title;subtitle;author` (author defaults to its own URL when unset)."""
    v = makefile_vars(path, variant)
    author = v.get("GAME_AUTHOR", "blocksds.skylyrac.net")
    return [v["GAME_TITLE"], v.get("GAME_SUBTITLE", ""), author]


def nds_banner_en(data):
    off = struct.unpack_from("<I", data, 0x68)[0]
    return data[off + 0x240 + 0x100: off + 0x240 + 0x200].decode("utf-16le").split("\0")[0].split("\n")


class Banners(unittest.TestCase):
    def test_every_applet_variant_pins_its_three_lines(self):
        for (mk, variant), want in EXPECTED.items():
            with self.subTest(mk=mk, variant=variant):
                self.assertEqual(banner_lines(mk, variant), want)

    def test_the_third_line_is_set_so_no_default_author_url_slips_in(self):
        for (mk, variant) in EXPECTED:
            with self.subTest(mk=mk, variant=variant):
                self.assertIn("GAME_AUTHOR", makefile_vars(mk, variant))
                self.assertNotIn("blocksds", " ".join(banner_lines(mk, variant)).lower())

    def test_lines_are_short_plain_and_not_the_variant_name(self):
        for (mk, variant) in EXPECTED:
            name, what, _ = banner_lines(mk, variant)
            with self.subTest(mk=mk, variant=variant):
                self.assertTrue(name.startswith("EternalOS "))
                self.assertLessEqual(len(what), LINE_MAX)
                self.assertNotIn(what.lower(), ("ds", "dsi", ""))
                self.assertNotRegex(what, r"(?i)template|built with|lorem|todo")

    def test_built_nds_banners_match_when_a_build_left_them(self):
        seen = 0
        for (mk, variant), want in EXPECTED.items():
            d = (ROOT / mk).parent
            n = "eternalos-settings" if mk.startswith("settings-app") else "eternalos-games"
            f = d / "out" / f"{n}-{variant}.nds"
            if not f.exists(): continue
            seen += 1
            with self.subTest(f=str(f)):
                got = nds_banner_en(f.read_bytes())
                self.assertEqual([l for l in got if l] + [""] * (3 - len([l for l in got if l])), want)
        if not seen: self.skipTest("no built .nds in settings-app/nds/out or gamescart/out")


if __name__ == "__main__":
    unittest.main()

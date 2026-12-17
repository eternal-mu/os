"""One screen at a time for the DS family homes on a one-screen device (modes/common/swapview.py): flip, touch routing, the screen shown at start, the gate that keeps
the RG DS as it is, and the emulator settings. Run: python3 -B -m unittest discover -s modes/tests"""
import json, os, sys, tomllib, unittest
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, '..', 'common'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools'))
import modelib as ml
import swapview as sv
import screens_conf

ROOT = os.path.join(HERE, '..', '..')
MODES = ml.load_modes()
ONE = {"top": {"output": "DSI-1", "mode": "1920x1080"}, "touch": {"bottom": "t"}, "one_screen": True}
TWO = {"top": {"output": "DSI-2", "mode": "640x480"}, "bottom": {"output": "DSI-1", "mode": "640x480"}, "touch": {"bottom": "t"}, "one_screen": False}
RP5 = {"swap_one_screen": True}


def mel(view, settings=None):
    text, _ = ml.build_config("ds", MODES, settings or {}, storage="/storage", dual=False, view=view)
    return tomllib.loads(text)["Instance0"]


class Flip(unittest.TestCase):
    def test_flip_swaps_top_and_bottom_and_back(self):
        self.assertEqual(sv.flip(sv.TOP), sv.BOTTOM); self.assertEqual(sv.flip(sv.BOTTOM), sv.TOP)
        self.assertEqual(sv.flip(sv.flip(sv.TOP)), sv.TOP)

    def test_the_stored_swap_value_follows_the_flip(self):
        s = {"screen.swap": False}
        self.assertEqual(sv.shown_from(s), sv.TOP)
        s["screen.swap"] = sv.flip_swap_value(s); self.assertEqual(sv.shown_from(s), sv.BOTTOM)
        s["screen.swap"] = sv.flip_swap_value(s); self.assertEqual(sv.shown_from(s), sv.TOP)
        self.assertEqual(sv.shown_from({}), sv.TOP); self.assertEqual(sv.shown_from(None), sv.TOP)


class Start(unittest.TestCase):
    def test_the_top_screen_shows_at_start_whatever_was_shown_last(self):
        self.assertEqual(sv.start_view(), sv.TOP)
        self.assertIs(sv.reset_swap_value(), False)       # screen.swap goes back to "top" when a home starts
        self.assertEqual(sv.shown_from({"screen.swap": sv.reset_swap_value()}), sv.TOP)

    def test_melonds_starts_on_the_top_screen_only_and_flips_to_the_bottom_only(self):
        self.assertEqual(mel(sv.start_view())["Window0"]["ScreenSizing"], 4)      # TopOnly
        self.assertEqual(mel(sv.BOTTOM)["Window0"]["ScreenSizing"], 5)            # BotOnly

    def test_azahar_starts_on_the_top_screen(self):
        ini = sv.azahar_ini(sv.start_view())
        self.assertIn("swap_screen=false", ini); self.assertIn("layout_option=@Variant(", ini); self.assertTrue(ini.rstrip().endswith("false"))
        self.assertIn("swap_screen=true", sv.azahar_ini(sv.BOTTOM))


class Picture(unittest.TestCase):
    def test_4_3_is_centered_with_pillarbox_on_a_16_9_panel(self):
        self.assertEqual(sv.fit_rect(1920, 1080), (240, 0, 1440, 1080))

    def test_a_portrait_panel_letterboxes(self):
        self.assertEqual(sv.fit_rect(1080, 1920), (0, 555, 1080, 810))

    def test_a_4_3_panel_fills(self):
        self.assertEqual(sv.fit_rect(640, 480), (0, 0, 640, 480))


class Touch(unittest.TestCase):
    def test_no_touch_reaches_the_game_while_the_top_screen_shows(self):
        for x, y in ((960, 540), (0, 0), (1919, 1079)): self.assertIsNone(sv.route_touch(sv.TOP, x, y, 1920, 1080))

    def test_touch_maps_to_the_bottom_screen_while_it_shows(self):
        self.assertEqual(sv.route_touch(sv.BOTTOM, 960, 540, 1920, 1080), (160, 120))
        self.assertEqual(sv.route_touch(sv.BOTTOM, 240, 0, 1920, 1080), (0, 0))
        self.assertEqual(sv.route_touch(sv.BOTTOM, 1679, 1079, 1920, 1080), (319, 239))

    def test_the_pillarbox_bars_are_not_touches(self):
        for x in (0, 239, 1680, 1919): self.assertIsNone(sv.route_touch(sv.BOTTOM, x, 540, 1920, 1080))

    def test_ds_sized_bottom_screen(self):
        self.assertEqual(sv.route_touch(sv.BOTTOM, 960, 540, 1920, 1080, size=sv.DS_TOP), (128, 96))

    def test_touch_follows_the_flip(self):
        shown = sv.start_view(); self.assertIsNone(sv.route_touch(shown, 960, 540, 1920, 1080))
        shown = sv.flip(shown); self.assertEqual(sv.route_touch(shown, 960, 540, 1920, 1080), (160, 120))
        shown = sv.flip(shown); self.assertIsNone(sv.route_touch(shown, 960, 540, 1920, 1080))


class Gate(unittest.TestCase):
    def test_on_only_for_a_one_screen_map_with_the_profile_flag_and_one_output(self):
        self.assertTrue(sv.active(ONE, 1, RP5)); self.assertTrue(sv.active(ONE, 0, RP5))

    def test_off_on_the_rg_ds(self):
        rgds = screens_conf.load(os.path.join(ROOT, "devices/rgds.screens.toml"))
        prof = json.load(open(os.path.join(ROOT, "devices/rgds/device.json")))
        for n in (0, 1, 2): self.assertFalse(sv.active(rgds, n, prof), n)       # even if the compositor only reports one output
        self.assertFalse(sv.active(rgds, 1)); self.assertFalse(sv.active(TWO, 2, RP5))

    def test_on_for_the_shipped_rp5_files(self):
        scr = screens_conf.load(os.path.join(ROOT, "devices/rp5.screens.toml"))
        prof = json.load(open(os.path.join(ROOT, "devices/rp5/device.json")))
        self.assertTrue(sv.active(scr, 1, prof))

    def test_off_when_anything_is_unknown_or_wrong(self):
        self.assertFalse(sv.active({}, 1, RP5)); self.assertFalse(sv.active(None, 1, RP5)); self.assertFalse(sv.active("x", 1, RP5))
        self.assertFalse(sv.active(ONE, 2, RP5))                  # a second output: two panels
        self.assertFalse(sv.active(ONE, 1, {}))                   # profile without the flag
        self.assertFalse(sv.active(ONE, 1, []))                  # a profile that is not a dict
        self.assertFalse(sv.active(dict(ONE, one_screen=False), 1, RP5))
        self.assertFalse(sv.active({"touch": {}, "one_screen": True}, 1, RP5))   # no top panel

    def test_azahar_gets_the_view_only_on_a_gated_device(self):
        self.assertIn("swap_screen=false", ml.azahar_view_ini(ONE, 1, RP5))
        self.assertEqual(ml.azahar_view_ini(TWO, 2, {}), "")
        self.assertEqual(ml.azahar_view_ini(TWO, 1, {"swap_one_screen": True}), "")

    def test_melonds_config_is_unchanged_without_a_view(self):
        i = mel(None)
        self.assertEqual(i["Window0"]["ScreenSizing"], 0)          # the old single-output path: both screens in one window
        self.assertNotIn("HK_SwapScreens", i.get("Keyboard", {}))
        text, _ = ml.build_config("ds", MODES, {}, storage="/storage", dual=True)
        j = tomllib.loads(text)["Instance0"]
        self.assertEqual((j["Window0"]["ScreenSizing"], j["Window1"]["ScreenSizing"], j["Window1"]["Enabled"]), (4, 5, True))   # two panels as before


class MelonDsView(unittest.TestCase):
    def test_one_window_one_screen_native_aspect_and_the_swap_key(self):
        i = mel(sv.TOP)
        self.assertFalse(i["Window1"]["Enabled"]); self.assertTrue(i["Window0"]["Enabled"])
        self.assertEqual((i["Window0"]["ScreenAspectTop"], i["Window0"]["ScreenAspectBot"], i["Window0"]["ScreenSwap"]), (0, 0, False))
        self.assertEqual(i["Keyboard"]["HK_SwapScreens"], sv.SWAP_QT_KEY)

    def test_fit_stays_the_users_choice_on_the_one_window(self):
        self.assertEqual(mel(sv.TOP, {"screen.top.mode": "fill"})["Window0"]["ScreenAspectTop"], 0)   # the view forces native 4:3 (pillarbox); Fill is a two-panel setting

    def test_a_persisted_bottom_swap_does_not_decide_the_start(self):
        self.assertEqual(mel(sv.start_view(), {"screen.swap": True})["Window0"]["ScreenSizing"], 4)


if __name__ == "__main__":
    unittest.main()

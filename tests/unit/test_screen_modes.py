"""Screen modes Fit / Fill / Matched + Integer scale: schema, saved-settings migration, Matched coupling, the scale math (sysbridge/screenfit.py)."""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
import screenfit as sf  # noqa: E402
sys.path.insert(0, os.path.dirname(__file__))
import schema  # noqa: E402
from store import Store  # noqa: E402

DS, N3_TOP, N3_BOT = (256, 192), (400, 240), (320, 240)
RGDS = {"top": {"w_px": 640, "h_px": 480, "w_mm": 81.28, "h_mm": 60.96}, "bottom": {"w_px": 640, "h_px": 480, "w_mm": 81.28, "h_mm": 60.96}}
# Thor-like pair: 6" 1920x1080 above a 3.9" 1240x1080 (sizes from the diagonals)
THOR = {"top": {"w_px": 1920, "h_px": 1080, "w_mm": 132.8, "h_mm": 74.7}, "bottom": {"w_px": 1240, "h_px": 1080, "w_mm": 74.7, "h_mm": 65.06}}


def pair(p, n1, n2, integer=False):
    return sf.matched_pair_px(p["top"], p["bottom"], n1, n2, integer)


class Schema(unittest.TestCase):
    def test_modes_and_defaults(self):
        self.assertEqual(schema.SCREEN_MODES, ["fit", "fill", "matched"])
        self.assertEqual((schema.KEYS["screen.top.mode"][3], schema.KEYS["screen.bottom.mode"][3]), ("fit", "fit"))
        self.assertEqual(schema.KEYS["screen.integer"], (bool, None, None, False))

    def test_user_strings(self):
        self.assertEqual(schema.META["screen.integer"]["label"], "Integer scale")
        self.assertEqual(schema.CHOICE_LABELS["fit"], "Fit")
        self.assertEqual(schema.CHOICE_LABELS["matched"], "Matched")
        self.assertEqual(schema.META["screen.integer"]["gate"]["text"], "Not with Fill")
        self.assertNotIn("Sharp", json.dumps(schema.META))

    def test_ds_display_page_has_the_rows(self):
        rows = [r.get("key") for r in next(p for p in schema.DS_PAGES if p["id"] == "display")["rows"]]
        self.assertEqual(rows[:3], ["screen.top.mode", "screen.bottom.mode", "screen.integer"])
        self.assertIn("screen.integer", [r.get("key") for r in next(p for p in schema.PAGES if p["id"] == "screen")["rows"]])


class Migration(unittest.TestCase):
    def load(self, values, schema_v=1):
        p = tempfile.mkdtemp() + "/s.json"
        json.dump({"schema": schema_v, "values": values}, open(p, "w"))
        return Store(p).values

    def test_original_becomes_fit(self):
        v = self.load({"screen.top.mode": "original", "screen.bottom.mode": "fill"})
        self.assertEqual((v["screen.top.mode"], v["screen.bottom.mode"], v["screen.integer"]), ("fit", "fill", False))

    def test_integer_becomes_fit_and_integer_scale_on(self):
        v = self.load({"screen.top.mode": "fill", "screen.bottom.mode": "integer"})
        self.assertEqual((v["screen.top.mode"], v["screen.bottom.mode"], v["screen.integer"]), ("fill", "fit", True))

    def test_bare_pre_schema_file_migrates_too(self):
        p = tempfile.mkdtemp() + "/s.json"
        json.dump({"screen.top.mode": "integer"}, open(p, "w"))
        v = Store(p).values
        self.assertEqual((v["screen.top.mode"], v["screen.integer"]), ("fit", True))

    def test_migrated_file_is_rewritten_current_and_stable(self):
        p = tempfile.mkdtemp() + "/s.json"
        json.dump({"schema": 1, "values": {"screen.top.mode": "integer"}}, open(p, "w"))
        s = Store(p); s.set("audio.volume", 10)
        doc = json.load(open(p)); self.assertEqual(doc["schema"], 2)
        self.assertEqual(Store(p).values["screen.integer"], True)
        self.assertEqual(Store(p).values["screen.top.mode"], "fit")

    def test_current_file_untouched(self):
        v = self.load({"screen.top.mode": "matched", "screen.bottom.mode": "matched", "screen.integer": True}, 2)
        self.assertEqual((v["screen.top.mode"], v["screen.integer"]), ("matched", True))

    def test_garbage_falls_back_to_default(self):
        v = self.load({"screen.top.mode": 7})
        self.assertEqual(v["screen.top.mode"], "fit")


class Coupling(unittest.TestCase):
    def setUp(self):
        self.s = Store(tempfile.mkdtemp() + "/s.json")

    def modes(self): return (self.s.get("screen.top.mode"), self.s.get("screen.bottom.mode"))

    def test_matched_on_either_row_sets_both(self):
        self.s.set("screen.bottom.mode", "matched"); self.assertEqual(self.modes(), ("matched", "matched"))
        self.s.set("screen.top.mode", "fit"); self.s.set("screen.top.mode", "matched"); self.assertEqual(self.modes(), ("matched", "matched"))

    def test_leaving_matched_sets_the_other_to_fit(self):
        self.s.set("screen.top.mode", "matched")
        self.s.set("screen.bottom.mode", "fill"); self.assertEqual(self.modes(), ("fit", "fill"))
        self.s.set("screen.top.mode", "matched"); self.s.set("screen.top.mode", "fill"); self.assertEqual(self.modes(), ("fill", "fit"))

    def test_other_changes_leave_the_pair_alone(self):
        self.s.set("screen.top.mode", "fill"); self.s.set("screen.bottom.mode", "fit"); self.assertEqual(self.modes(), ("fill", "fit"))

    def test_integer_scale_is_independent(self):
        self.s.set("screen.top.mode", "matched"); self.s.set("screen.integer", True)
        self.assertEqual((self.modes(), self.s.get("screen.integer")), (("matched", "matched"), True))

    def test_old_names_are_rejected_now(self):
        for v in ("original", "integer"):
            with self.assertRaises(ValueError): self.s.set("screen.top.mode", v)


class Panels(unittest.TestCase):
    def test_from_screens_json(self):
        d = {"top": {"mode": "640x480", "transform": "normal", "size_mm": [81.28, 60.96]},
             "bottom": {"mode": "480x640", "transform": "90", "size_mm": [60.96, 81.28]}}
        p = sf.panels_from_screens(d)
        self.assertEqual(p["top"], {"w_px": 640, "h_px": 480, "w_mm": 81.28, "h_mm": 60.96})
        self.assertEqual((p["bottom"]["w_px"], p["bottom"]["h_px"]), (640, 480))   # a 90 degree transform swaps the mode's axes

    def test_missing_or_bad_size_means_unknown(self):
        self.assertEqual(sf.panels_from_screens({"top": {"mode": "640x480"}, "bottom": {"mode": "640x480", "size_mm": [1, 1]}}), {})
        self.assertEqual(sf.panels_from_screens({"top": {"mode": "x", "size_mm": [1, 1]}, "bottom": {"mode": "1x1", "size_mm": [1, 1]}}), {})
        self.assertEqual(sf.panels_from_screens({}), {})
        self.assertEqual(sf.panels_from_screens(None), {})


class PanelsCommand(unittest.TestCase):
    def ask(self, screens):
        from backends import FakeWifi
        from sysbridge import Bridge
        return Bridge(FakeWifi({}), store=Store(tempfile.mkdtemp() + "/s.json"), screens=screens).handle({"id": 1, "cmd": "display.panels"})

    def test_reports_panels_or_empty(self):
        r = self.ask({"top": {"mode": "640x480", "size_mm": [81.28, 60.96]}, "bottom": {"mode": "640x480", "size_mm": [81.28, 60.96]}})
        self.assertEqual(r["panels"]["bottom"], {"w_px": 640, "h_px": 480, "w_mm": 81.28, "h_mm": 60.96})
        self.assertEqual(self.ask(None)["panels"], {})


# Retroid Pocket Duo, published specs (from spec, unmeasured): top 5.5" 16:9 1920x1080 (~4.79 x 2.70 in), bottom 4.5" 4:3 1280x960 (3.6 x 2.7 in)
DUO = {"top": {"w_px": 1920, "h_px": 1080, "w_mm": 121.7, "h_mm": 68.6}, "bottom": {"w_px": 1280, "h_px": 960, "w_mm": 91.44, "h_mm": 68.58}}
DUO_LITE = {"top": DUO["top"], "bottom": {"w_px": 1280, "h_px": 960, "w_mm": 85.34, "h_mm": 64.01}}   # 4.2" bottom (3.36 x 2.52 in)


class DuoPanels(unittest.TestCase):
    def test_ds_fit_and_integer(self):
        self.assertEqual((sf.fit_px(1920, 1080, DS), sf.fit_px(1280, 960, DS)), ((1440, 1080), (1280, 960)))
        self.assertEqual(sf.fit_px(1920, 1080, DS, True), (1280, 960))

    def test_3ds_fit_and_integer(self):
        self.assertEqual((sf.fit_px(1920, 1080, N3_TOP), sf.fit_px(1280, 960, N3_BOT)), ((1800, 1080), (1280, 960)))
        self.assertEqual(sf.fit_px(1920, 1080, N3_TOP, True), (1600, 960))

    def test_ds_matched_is_within_a_pixel_or_two_of_fit(self):
        t, b = pair(DUO, DS, DS)                       # the panels are the same height, so both match what Fit gives
        self.assertEqual(b, (1280, 960)); self.assertLessEqual(abs(t[0] - 1440) + abs(t[1] - 1080), 4)

    def test_duo_lite_bottom_is_smaller_and_limits(self):
        t, b = pair(DUO_LITE, DS, DS)
        self.assertEqual(b, (1280, 960)); self.assertLess(t[1], 1080)      # the top picture shrinks to the smaller bottom screen's size


class MatchedMath(unittest.TestCase):
    def test_rgds_ds_both_identical_full_panel(self):
        t, b = pair(RGDS, DS, DS)
        self.assertEqual((t, b), ((640, 480), (640, 480)))

    def test_rgds_ds_integer_rounds_down_both_alike(self):
        t, b = pair(RGDS, DS, DS, True)
        self.assertEqual((t, b), ((512, 384), (512, 384)))

    def test_rgds_3ds_keeps_the_console_ratio(self):
        t, b = pair(RGDS, N3_TOP, N3_BOT)
        self.assertEqual((t, b), ((640, 384), (512, 384)))          # 400:320 as on the console, one pixel size

    def test_thor_ds_bottom_limits_top_follows_physical_size(self):
        t, b = pair(THOR, DS, DS)
        self.assertAlmostEqual(b[0] / 256, 4.84, delta=0.01); self.assertEqual(b[0], 1240)
        self.assertAlmostEqual(t[0], 1085, delta=8); self.assertAlmostEqual(t[1], 814, delta=8)
        self.assertAlmostEqual(t[0] / t[1], 256 / 192, delta=0.002)

    def test_thor_ds_integer_limiting_screen_whole_other_matches_mm(self):
        t, b = pair(THOR, DS, DS, True)
        self.assertEqual(b, (1024, 768))                              # floor(4.84) = 4 whole px per DS px on the limiting (bottom) panel
        self.assertAlmostEqual(t[0], 1024 * (74.7 / 1240) / (132.8 / 1920), delta=1)   # same physical width as the bottom picture

    def test_thor_3ds_top_about_1357_wide(self):
        t, b = pair(THOR, N3_TOP, N3_BOT)
        self.assertAlmostEqual(t[0], 1357, delta=12); self.assertAlmostEqual(t[1], 814, delta=12)
        self.assertAlmostEqual(b[0] / t[0], 320 / 400 * (132.8 / 1920) / (74.7 / 1240), delta=0.01)

    def test_below_one_whole_pixel_integer_falls_back_to_exact(self):
        tiny = {"top": {"w_px": 100, "h_px": 100, "w_mm": 10, "h_mm": 10}, "bottom": {"w_px": 100, "h_px": 100, "w_mm": 10, "h_mm": 10}}
        self.assertEqual(pair(tiny, DS, DS, True)[0], pair(tiny, DS, DS, False)[0])

    def test_scale_value(self):
        self.assertAlmostEqual(sf.matched_scale(RGDS["top"], DS, RGDS["bottom"], DS), 81.28 / 256)

    def test_one_panel_stacked(self):
        # 1280x800 window, 3DS: both screens share one scale k = min(1280/400, 800/480) = 1.667
        k = sf.stacked_scale(1280, 800, N3_TOP, N3_BOT)
        self.assertAlmostEqual(k, 800 / 480)
        self.assertEqual(sf.stacked_scale(1280, 800, N3_TOP, N3_BOT, True), 1)
        self.assertEqual(sf.stacked_scale(1920, 1080, N3_TOP, N3_BOT, True), 2)     # min(4.8, 2.25) -> 2
        self.assertAlmostEqual(sf.stacked_scale(1280, 800, DS, DS), 800 / 384)


if __name__ == "__main__":
    unittest.main()

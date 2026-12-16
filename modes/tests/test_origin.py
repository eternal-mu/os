"""Return to the origin home (homes design D5): the origin table, labels, crash/sleep keep the origin, bad origins.
Run: python3 -m unittest discover -s modes/tests"""
import json, os, sys, tempfile, tomllib, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'common'))
import modelib as ml, runtime

MODES = ml.load_modes()
APPLETS = "/usr/share/eternalos/applets"
CART = {"dscart": f"{APPLETS}/eternalos-games-ds.nds", "dsicart": f"{APPLETS}/eternalos-games-dsi.nds"}
HAVE = lambda p: True
NONE = lambda p: False


def plan(origin, mode, exists=HAVE): return ml.return_plan(origin, mode, MODES, exists=exists)


class OriginTable(unittest.TestCase):
    def test_3ds_origin_returns_to_3ds_home_from_either_melonds_mode(self):
        for cur in ("ds", "dsi"):
            p = plan("3ds", cur)
            self.assertEqual((p["mode"], p["game"], p["label"], p["native"]), ("3ds", None, "Return to HOME Menu", False))

    def test_dsimenu_origin_is_the_power_button_in_dsi_and_a_switch_elsewhere(self):
        p = plan("dsimenu", "dsi")
        self.assertEqual((p["mode"], p["game"], p["label"], p["native"]), ("dsi", None, "Return to DSi Menu", True))
        p = plan("dsimenu", "ds")
        self.assertEqual((p["mode"], p["native"]), ("dsi", False))

    def test_cart_origins_return_to_the_games_cart_of_their_mode(self):
        for origin, mode in (("dscart", "ds"), ("dsicart", "dsi")):
            for cur in ("ds", "dsi"):
                p = plan(origin, cur)
                self.assertEqual((p["mode"], p["game"], p["label"], p["native"]), (mode, CART[origin], "Return to Games", False))

    def test_a_missing_games_cart_falls_back_to_the_menu_of_that_mode_with_the_default_label(self):
        p = plan("dscart", "ds", NONE)
        self.assertEqual((p["mode"], p["game"], p["label"], p["native"]), ("ds", None, None, True))

    def test_no_origin_is_todays_behaviour(self):
        for o in (None, "", "home:ds", "gba", "x" * 64, "_note"):
            for cur in ("ds", "dsi"):
                p = plan(o, cur)
                self.assertEqual((p["mode"], p["game"], p["label"], p["native"]), (cur, None, None, True), o)

    def test_bad_origins_are_invalid_and_plan_as_none(self):
        for o in ("", "a b", "a;b", "../x", "x" * 65, "ü", "a\nb", None, 3, ["3ds"]):
            self.assertFalse(ml.valid_origin(o), repr(o))
            self.assertEqual((plan(o, "ds")["mode"], plan(o, "ds")["native"]), ("ds", True))
        for o in ("3ds", "dsimenu", "dscart", "dsicart", "home:ds", "a.b-c_d:1"):
            self.assertTrue(ml.valid_origin(o), o)

    def test_every_table_row_points_at_a_real_mode_with_a_label(self):
        for name, o in MODES["origins"].items():
            if name.startswith("_"): continue
            self.assertIn(o["mode"], MODES["modes"], name); self.assertTrue(o["label"], name)
            if o.get("cart"): self.assertEqual(MODES["modes"][o["mode"]]["emulator"], "melonds", name)


class Resolve(unittest.TestCase):
    def go(self, mode, game=None, origin=None, persisted=None, cur="ds", boot=False, exists=HAVE):
        return ml.next_switch(mode, game, origin, persisted, cur, MODES, boot=boot, exists=exists)

    def test_return_follows_the_recorded_origin_and_clears_it(self):
        self.assertEqual(self.go("return", persisted="3ds"), ("3ds", None, None))
        self.assertEqual(self.go("return", persisted="dsimenu", cur="dsi"), ("dsi", None, None))
        self.assertEqual(self.go("return", persisted="dscart"), ("ds", CART["dscart"], None))

    def test_return_without_an_origin_is_the_running_systems_own_menu(self):
        self.assertEqual(self.go("return", cur="dsi"), ("dsi", None, None))
        self.assertEqual(self.go("return", persisted="gba", cur="ds"), ("ds", None, None))

    def test_a_launch_records_its_origin_and_a_plain_switch_clears_a_stale_one(self):
        self.assertEqual(self.go("ds", "/g/a.nds", origin="3ds"), ("ds", "/g/a.nds", "3ds"))
        self.assertEqual(self.go("ds", None, origin=None, persisted="3ds"), ("ds", None, None))
        self.assertEqual(self.go("3ds", persisted="dscart"), ("3ds", None, None))
        self.assertEqual(self.go("ds", "/g/a.nds", origin="dsimenu", persisted="3ds"), ("ds", "/g/a.nds", "dsimenu"))

    def test_the_settings_applet_keeps_the_origin_so_its_close_goes_home(self):
        for m in ("ds", "dsi"):
            g = f"{APPLETS}/eternalos-settings-{m}.nds"
            self.assertTrue(ml.is_applet(g))
            self.assertEqual(self.go(m, g, persisted="3ds", cur=m), (m, g, "3ds"))
            self.assertEqual(self.go(m, g, persisted=None, cur=m), (m, g, None))
        self.assertFalse(ml.is_applet("/g/other.nds")); self.assertFalse(ml.is_applet(None))

    def test_a_crashed_melonds_game_boots_to_its_origin_not_to_a_blank_mode(self):
        self.assertEqual(self.go("ds", persisted="3ds", boot=True), ("3ds", None, None))
        self.assertEqual(self.go("dsi", persisted="dscart", boot=True), ("ds", CART["dscart"], None))
        self.assertEqual(self.go("dsi", persisted="dsimenu", boot=True), ("dsi", None, None))

    def test_boot_without_an_origin_or_into_3ds_is_unchanged(self):
        self.assertEqual(self.go("ds", boot=True), ("ds", None, None))
        self.assertEqual(self.go("3ds", persisted="3ds", boot=True), ("3ds", None, None))

    def test_bad_origin_is_refused(self):
        for o in ("a b", "x" * 65, "../x", 5):
            with self.assertRaises(ml.SwitchError): self.go("ds", "/g/a.nds", origin=o)


class State(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.run = self.d + "/run"; self.st = self.d + "/storage"
        runtime.RUN = self.run

    def test_write_records_origin_plan_and_a_copy_that_survives_a_reboot(self):
        runtime.write_origin(self.st, "3ds", plan("3ds", "ds"))
        self.assertEqual(open(self.run + "/origin").read(), "3ds\n")
        j = json.load(open(self.run + "/home.json"))
        self.assertEqual((j["origin"], j["label"], j["native"], j["mode"]), ("3ds", "Return to HOME Menu", False, "3ds"))
        self.assertEqual(runtime.read_origin(self.st), "3ds")
        for n in os.listdir(self.run): os.remove(os.path.join(self.run, n))      # sleep to power-off, a reboot: /run is gone
        self.assertEqual(runtime.read_origin(self.st), "3ds")

    def test_clear_removes_everything_and_is_safe_twice(self):
        runtime.write_origin(self.st, "3ds", plan("3ds", "ds"))
        runtime.clear_origin(self.st); runtime.clear_origin(self.st)
        self.assertIsNone(runtime.read_origin(self.st))
        self.assertEqual([n for n in (os.listdir(self.run) if os.path.isdir(self.run) else [])], [])

    def test_an_unreadable_or_junk_origin_file_reads_as_none(self):
        os.makedirs(self.st + "/eternalos")
        for junk in ("", "a b\n", "x" * 200 + "\n", "\x00\n"):
            open(self.st + "/eternalos/origin", "w").write(junk)
            self.assertIsNone(runtime.read_origin(self.st), repr(junk))
        self.assertIsNone(runtime.read_origin(self.d + "/nowhere"))

    def test_write_refuses_a_bad_origin_and_writes_nothing(self):
        runtime.write_origin(self.st, "a b", plan("a b", "ds"))
        self.assertIsNone(runtime.read_origin(self.st)); self.assertFalse(os.path.exists(self.run + "/origin"))

    def test_no_label_means_no_home_json_row_override(self):
        runtime.write_origin(self.st, "home:ds", plan("home:ds", "ds"))
        self.assertIsNone(json.load(open(self.run + "/home.json"))["label"])


class HomeKey(unittest.TestCase):
    def test_the_agent_handles_the_home_key_for_ds_always_and_for_dsi_only_when_leaving(self):
        self.assertTrue(ml.agent_handles_home("ds", MODES, plan(None, "ds")))
        self.assertFalse(ml.agent_handles_home("dsi", MODES, plan(None, "dsi")))
        self.assertFalse(ml.agent_handles_home("dsi", MODES, plan("dsimenu", "dsi")))
        self.assertTrue(ml.agent_handles_home("dsi", MODES, plan("3ds", "dsi")))
        self.assertTrue(ml.agent_handles_home("dsi", MODES, plan("dsicart", "dsi")))

    def test_the_dsi_power_button_hotkey_is_only_bound_when_home_stays_in_the_dsi_menu(self):
        def hk(**kw): return tomllib.loads(ml.build_config("dsi", MODES, {}, storage="/storage", **kw)[0])["Instance0"]["Keyboard"]
        self.assertIn("HK_PowerButton", hk()); self.assertIn("HK_PowerButton", hk(home_native=True))
        self.assertNotIn("HK_PowerButton", hk(home_native=False))
        self.assertIn("HK_FullscreenToggle", hk(home_native=False))


if __name__ == "__main__": unittest.main()

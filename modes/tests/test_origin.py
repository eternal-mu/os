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

    def test_no_origin_is_the_systems_own_home(self):
        for o in (None, "", "home:ds", "gba", "x" * 64, "_note"):
            p = plan(o, "dsi")                                                      # DSi: its menu, the power button
            self.assertEqual((p["mode"], p["game"], p["label"], p["native"]), ("dsi", None, None, True), o)
            p = plan(o, "ds", NONE)                                                 # DS without the Games cart: the firmware menu
            self.assertEqual((p["mode"], p["game"], p["label"], p["native"]), ("ds", None, None, True), o)
            p = plan(o, "ds")                                                       # DS with the cart installed: its home is the cart
            self.assertEqual((p["mode"], p["game"], p["label"], p["native"]), ("ds", CART["dscart"], "Return to Games", False), o)

    def test_bad_origins_are_invalid_and_plan_as_none(self):
        for o in ("", "a b", "a;b", "../x", "x" * 65, "ü", "a\nb", None, 3, ["3ds"]):
            self.assertFalse(ml.valid_origin(o), repr(o))
            self.assertEqual((plan(o, "dsi")["mode"], plan(o, "dsi")["native"]), ("dsi", True))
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
        self.assertEqual(self.go("return", persisted="gba", cur="ds"), ("ds", CART["dscart"], None))   # DS home = the Games cart
        self.assertEqual(self.go("return", persisted="gba", cur="ds", exists=NONE), ("ds", None, None))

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
        runtime.write_origin(self.st, "home:ds", plan("home:ds", "dsi"))
        self.assertIsNone(json.load(open(self.run + "/home.json"))["label"])


class HomeKey(unittest.TestCase):
    def test_ds_home_is_the_cart_so_the_agent_always_handles_the_key(self):
        self.assertTrue(ml.agent_handles_home("ds", MODES, plan(None, "ds", NONE)))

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


class Script(unittest.TestCase):
    """eternalos-mode's main() with a fake system: the whole path from the command line to the recorded state."""
    def setUp(self):
        import importlib.machinery, importlib.util, io, contextlib
        self.d = tempfile.mkdtemp(); self.st = self.d + "/storage"; runtime.RUN = self.d + "/run"
        os.makedirs(self.st + "/eternalos")
        for m, ex in (("ds", ("ds/bios9.bin", "ds/bios7.bin", "ds/firmware.bin")), ("dsi", ("ds/bios9.bin", "ds/bios7.bin", "dsi/bios9i.bin", "dsi/bios7i.bin", "dsi/firmware.bin", "dsi/nand.bin"))):
            for f in ex:
                os.makedirs(os.path.dirname(f"{self.st}/eternalos/system/{f}"), exist_ok=True); open(f"{self.st}/eternalos/system/{f}", "w").close()
        ldr = importlib.machinery.SourceFileLoader("eternalos_mode", os.path.join(os.path.dirname(__file__), "..", "eternalos-mode"))
        self.dm = importlib.util.module_from_spec(importlib.util.spec_from_loader("eternalos_mode", ldr)); ldr.exec_module(self.dm)
        self.log = []; test = self
        class Fake(runtime.Real):
            native_home = True
            def __init__(s, modes, storage=None, log=print): s.modes, s.storage = modes, storage
            def current_running(s): return None
            def stop(s, kind): return True
            def write_config(s, mode, game): test.log.append(("config", mode, game, s.native_home))
            def start(s, mode, game): test.log.append(("start", mode, game))
            def set_mode(s, mode): open(f"{test.st}/eternalos/mode", "w").write(mode + "\n"); test.log.append(("mode", mode))
            def agent(s, on): pass
            def prepare(s, mode): pass     # the NAND working copy: modes/tests/test_workcopy.py
            def arrange(s, wait=20): pass
        self.saved = {(m, n): getattr(m, n) for m, n in ((self.dm.modelib, "load_modes"), (self.dm.modelib, "home_missing"), (self.dm.modelib, "first_enabled"),
                                                       (self.dm.runtime, "Real"), (self.dm.sbclient, "settings"), (self.dm, "switch_with_transition"))}
        self.dm.runtime.Real = Fake
        self.off = set()                                                 # homes that are off (their files are missing)
        self.dm.modelib.home_missing = lambda m, modes, storage: ["bios9"] if m in test.off else []
        self.dm.modelib.first_enabled = lambda modes, storage: next((m for m in ("3ds", "ds", "dsi") if m not in test.off), None)
        self.dm.sbclient.settings = lambda: {}
        self.dm.switch_with_transition = lambda mode, game, modes, real, storage, missing, origin=None: (
            ml.switch(mode, modes, real, game=game, missing=missing), 0)[1]
        self.io, self.contextlib = io, contextlib

    def tearDown(self):
        for k, v in self.saved.items(): setattr(*k, v)

    def run_dm(self, *argv):
        err = self.io.StringIO()
        with self.contextlib.redirect_stderr(err), self.contextlib.redirect_stdout(self.io.StringIO()):
            rc = self.dm.main(list(argv) + ["--storage", self.st])
        return rc, err.getvalue()

    def starts(self): return [e[1:] for e in self.log if e[0] == "start"]

    def test_launch_from_3ds_then_return_lands_on_3ds_home_and_spends_the_origin(self):
        g = self.d + "/g.nds"; open(g, "w").close()
        self.assertEqual(self.run_dm("ds", "--game", g, "--origin", "3ds")[0], 0)
        self.assertEqual(self.starts(), [("ds", g)]); self.assertEqual(runtime.read_origin(self.st), "3ds")
        self.assertEqual(json.load(open(runtime.RUN + "/home.json"))["native"], False)
        self.assertIn(("config", "ds", g, False), self.log)                      # HOME leaves: the DSi power-button hotkey stays unbound
        self.assertEqual(self.run_dm("return")[0], 0)
        self.assertEqual(self.starts()[-1], ("3ds", None)); self.assertIsNone(runtime.read_origin(self.st))
        self.assertFalse(os.path.exists(runtime.RUN + "/home.json"))

    def test_return_without_an_origin_restarts_the_systems_own_menu(self):
        self.run_dm("dsi"); self.assertEqual(self.run_dm("return")[0], 0)
        self.assertEqual(self.starts(), [("dsi", None), ("dsi", None)])

    def test_ds_home_is_the_games_cart_and_the_overlay_plan_says_so(self):
        cart = self.d + "/eternalos-games-ds.nds"; open(cart, "w").close()
        self.dm.modelib.load_modes = lambda path=None: dict(MODES, applets=self.d)
        self.run_dm("ds"); self.assertEqual(self.starts()[-1], ("ds", cart))
        j = json.load(open(runtime.RUN + "/home.json")); self.assertEqual((j["label"], j["native"], j["origin"]), ("Return to Games", False, None))
        self.assertIsNone(runtime.read_origin(self.st))
        self.run_dm("return"); self.assertEqual(self.starts()[-1], ("ds", cart))
        self.run_dm("ds", "--no-cart"); self.assertEqual(self.starts()[-1], ("ds", None))
        self.run_dm("dsi"); self.assertFalse(os.path.exists(runtime.RUN + "/home.json"))          # DSi: the power button, no plan to read

    def test_dsimenu_origin_keeps_the_power_button_in_dsi_mode(self):
        g = self.d + "/g.dsi"; open(g, "w").close()
        self.run_dm("dsi", "--game", g, "--origin", "dsimenu"); self.assertIn(("config", "dsi", g, True), self.log)

    def test_applet_open_and_close_keep_the_origin_until_close(self):
        g = self.d + "/g.nds"; open(g, "w").close(); ap = self.d + "/eternalos-settings-ds.nds"; open(ap, "w").close()
        self.run_dm("ds", "--game", g, "--origin", "3ds"); self.run_dm("ds", "--game", ap)
        self.assertEqual(runtime.read_origin(self.st), "3ds"); self.assertEqual(self.starts()[-1], ("ds", ap))
        self.run_dm("return"); self.assertEqual(self.starts()[-1], ("3ds", None))

    def test_a_crashed_game_session_boots_to_its_origin(self):
        g = self.d + "/g.nds"; open(g, "w").close()
        self.run_dm("ds", "--game", g, "--origin", "3ds")                         # the session dies here; the supervisor restarts it
        self.assertEqual(self.run_dm("--boot")[0], 0)
        self.assertEqual(self.starts()[-1], ("3ds", None)); self.assertIsNone(runtime.read_origin(self.st))

    def test_the_origin_survives_losing_run_like_a_sleep_to_power_off(self):
        g = self.d + "/g.nds"; open(g, "w").close()
        self.run_dm("ds", "--game", g, "--origin", "3ds")
        for n in os.listdir(runtime.RUN): os.remove(os.path.join(runtime.RUN, n))
        self.assertEqual(self.run_dm("return")[0], 0); self.assertEqual(self.starts()[-1], ("3ds", None))

    def test_a_bad_origin_is_refused_before_anything_is_stopped_or_recorded(self):
        g = self.d + "/g.nds"; open(g, "w").close()
        rc, err = self.run_dm("ds", "--game", g, "--origin", "a b; rm")
        self.assertEqual(rc, 2); self.assertIn("bad origin", err); self.assertEqual(self.log, []); self.assertIsNone(runtime.read_origin(self.st))

    def test_a_home_that_is_off_is_never_started_by_return_launch_or_cart(self):
        g = self.d + "/g.nds"; open(g, "w").close()
        self.run_dm("ds", "--game", g, "--origin", "3ds"); n = len(self.log)
        self.off = {"ds"}
        rc, err = self.run_dm("ds", "--game", g, "--origin", "dscart"); self.assertEqual((rc, len(self.log)), (2, n))
        rc, err = self.run_dm("ds"); self.assertEqual((rc, len(self.log)), (2, n))             # the cart / firmware menu of an off home

    def test_return_to_an_origin_that_is_off_falls_back_to_the_first_enabled_home(self):
        g = self.d + "/g.nds"; open(g, "w").close()
        self.run_dm("ds", "--game", g, "--origin", "3ds")
        self.off = {"3ds"}                                                       # the origin's files went away
        self.assertEqual(self.run_dm("return")[0], 0); self.assertEqual(self.starts()[-1], ("ds", None)); self.assertIsNone(runtime.read_origin(self.st))
        self.run_dm("ds", "--game", g, "--origin", "3ds"); self.off = {"3ds", "ds", "dsi"}; n = len(self.log)
        rc, err = self.run_dm("return"); self.assertEqual((rc, len(self.log)), (4, n))     # nothing is on: nothing starts
        self.assertEqual(runtime.read_origin(self.st), "3ds")

    def test_a_crash_whose_origin_home_is_off_boots_the_first_enabled_home(self):
        g = self.d + "/g.nds"; open(g, "w").close()
        self.run_dm("ds", "--game", g, "--origin", "3ds")
        self.off = {"3ds"}
        self.assertEqual(self.run_dm("--boot")[0], 0); self.assertEqual(self.starts()[-1], ("ds", None))
        self.off = {"3ds", "ds", "dsi"}; n = len(self.log)
        rc, err = self.run_dm("--boot"); self.assertEqual((rc, len(self.log)), (4, n))

    def test_a_refused_switch_leaves_the_recorded_origin_alone(self):
        g = self.d + "/g.nds"; open(g, "w").close(); self.run_dm("ds", "--game", g, "--origin", "3ds")
        self.assertEqual(self.run_dm("psp")[0], 2); self.assertEqual(runtime.read_origin(self.st), "3ds")

    def test_a_cart_origin_returns_to_the_cart_when_installed(self):
        cart = self.d + "/eternalos-games-ds.nds"; open(cart, "w").close()
        self.dm.modelib.load_modes = lambda path=None: dict(MODES, applets=self.d)
        g = self.d + "/g.nds"; open(g, "w").close()
        self.run_dm("ds", "--game", g, "--origin", "dscart"); self.run_dm("return")
        self.assertEqual(self.starts()[-1], ("ds", cart))


if __name__ == "__main__": unittest.main()

"""The Homebrew Launcher as the fourth home, "3DS apps" (id hb): modes.json entry, homes.status, first-enabled order, switching, origin, bridge.
The launcher ships in the image (factory root) and an updated copy under <storage>/eternalos/system/hbmenu/ shadows it (sysbridge/hbmenu.py)."""
import json, os, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "modes", "common")); sys.path.insert(0, os.path.join(ROOT, "sysbridge")); sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
import homes, modelib  # noqa: E402
import firstboot as fb  # noqa: E402
from test_firstboot import put_3ds, put_ds, blob  # noqa: E402

MODES = homes.load_modes()
MODE_BIN = os.path.join(ROOT, "modes", "eternalos-mode")


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="hb-"); self.sys = self.t + "/eternalos/system"; os.makedirs(self.sys)
        self.factory = self.t + "/image/system"; os.makedirs(self.factory + "/hbmenu")
        self.modes = json.loads(json.dumps(MODES)); self.modes["modes"]["hb"]["factory_root"] = self.factory

    def st(self, roots=None):
        r = fb.scan([self.sys] if roots is None else roots, self.modes)
        return {h["id"]: h for h in r["homes"]}, r

    def factory_launcher(self, n=300 * 1024): blob(self.factory + "/hbmenu/boot.3dsx", n)


class Entry(unittest.TestCase):
    def test_modes_json_has_the_hb_home_last_and_standalone(self):
        self.assertEqual([m for m in MODES["modes"] if not MODES["modes"][m].get("game_only")], ["3ds", "ds", "dsi", "hb", "twilight", "psp", "other"])   # retro is a game-only mode, not a home; psp and other are capability-gated (homes.status)
        m = MODES["modes"]["hb"]
        self.assertEqual((m["label"], m["emulator"], m["process"]), ("3DS apps", "azahar", "azahar"))
        self.assertEqual(m["launch"][-1], "hb"); self.assertTrue(m["standalone"]); self.assertEqual(m["files"], {"launcher": "hbmenu/boot.3dsx"})

    def test_hb_takes_no_game_argument(self):
        with self.assertRaises(modelib.SwitchError): modelib.validate("hb", MODES, "/x/y.nds", lambda m: [])
        modelib.validate("hb", MODES, None, lambda m: [])

    def test_origin_table_returns_to_3ds_apps(self):
        p = modelib.return_plan("hb", "hb", MODES)
        self.assertEqual((p["mode"], p["game"], p["label"], p["native"]), ("hb", None, "Return to 3DS apps", True))
        p = modelib.return_plan("hb", "ds", MODES)
        self.assertEqual((p["mode"], p["native"]), ("hb", False))


class Status(Base):
    def test_enabled_when_the_factory_launcher_is_there(self):
        self.factory_launcher(); h, r = self.st()
        self.assertEqual([x["id"] for x in r["homes"]], ["3ds", "ds", "dsi", "hb", "twilight", "psp"])
        self.assertEqual((h["hb"]["label"], h["hb"]["enabled"], h["hb"]["missing"]), ("3DS apps", True, []))

    def test_off_without_a_launcher_and_names_the_role(self):
        h, r = self.st(); self.assertEqual((h["hb"]["enabled"], h["hb"]["missing"]), (False, ["launcher"]))

    def test_user_copy_counts_without_the_factory_one(self):
        blob(self.sys + "/hbmenu/boot.3dsx", 300 * 1024); h, _ = self.st(); self.assertTrue(h["hb"]["enabled"])

    def test_implausible_sizes_are_missing(self):
        for n in (0, 100, 40 * 1024 * 1024):
            blob(self.factory + "/hbmenu/boot.3dsx", n); self.assertFalse(self.st()[0]["hb"]["enabled"], n)

    def test_symlinked_launcher_does_not_count(self):
        blob(self.t + "/x.3dsx", 300 * 1024); os.symlink(self.t + "/x.3dsx", self.factory + "/hbmenu/boot.3dsx")
        self.assertFalse(self.st()[0]["hb"]["enabled"])

    def test_hb_alone_is_not_ready_the_user_still_needs_one_real_home(self):
        self.factory_launcher(); h, r = self.st()
        self.assertTrue(h["hb"]["enabled"]); self.assertFalse(r["ready"])
        self.assertEqual(fb.phase(True, False, r["ready"], r["modes"]["3ds"]["ok"]), "missing")
        put_ds(self.sys); self.assertTrue(self.st()[1]["ready"])

    def test_summary_ready_ignores_hb(self):
        self.factory_launcher()
        self.assertFalse(homes.summary(self.modes, [self.sys], ["home", "keys"])["ready"])

    def test_scan_modes_map_has_hb(self):
        self.factory_launcher(); self.assertTrue(self.st()[1]["modes"]["hb"]["ok"])

    def test_no_factory_root_key_is_just_the_card_roots(self):
        del self.modes["modes"]["hb"]["factory_root"]; self.factory_launcher()
        self.assertFalse(self.st()[0]["hb"]["enabled"])


class Order(Base):
    def first(self): return modelib.first_enabled(self.modes, self.t)

    def test_order_is_3ds_ds_dsi_then_3ds_apps(self):
        self.factory_launcher(); self.assertEqual(self.first(), "hb")          # nothing else on: the launcher is the one home that works
        put_ds(self.sys); self.assertEqual(self.first(), "ds")
        put_3ds(self.sys); self.assertEqual(self.first(), "3ds")

    def test_none_when_even_the_launcher_is_gone(self):
        self.assertIsNone(self.first())


class Cli(Base):
    def run_mode(self, *a):
        env = dict(os.environ, ETERNALOS_NO_TRANSITION="1", PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, MODE_BIN, *a, "--storage", self.t], capture_output=True, text=True, env=env, timeout=30)

    def test_disabled_hb_refuses_and_names_the_role(self):
        r = self.run_mode("hb")
        self.assertNotEqual(r.returncode, 0); self.assertIn("off", r.stderr); self.assertIn("launcher", r.stderr)

    def test_status_lists_hb(self):                 # what `eternalos-mode status` prints under "homes"
        self.assertEqual([h["id"] for h in modelib.homes_status(self.modes, self.t)], ["3ds", "ds", "dsi", "hb", "twilight", "psp"])


class Bridge(unittest.TestCase):
    def test_schema_and_report_know_the_mode(self):
        import schema, report
        self.assertEqual(schema.MODES, ["3ds", "ds", "dsi", "hb", "twilight", "other"]); self.assertIn("hb", report.MODES)

    def test_azahar_launcher_script_picks_the_launcher_for_hb(self):
        s = open(os.path.join(ROOT, "stage/overlay/usr/local/bin/eternalos-azahar")).read()
        self.assertIn('"$2" = hb', s); self.assertIn("hbmenu/boot.3dsx", s)


if __name__ == "__main__":
    unittest.main()

"""The sysbridge half of the DS and DSi settings applets (docs/ds-dsi-applets.md section 2): new keys, applet.open, report.last,
about.get `files`, the melonDS report log path, and the DS page table generated from the schema."""
import os, sys, tempfile, threading, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tools"))
sys.path.insert(0, os.path.dirname(__file__))
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from store import Store  # noqa: E402
from test_sysbridge import Client  # noqa: E402
import extras, schema  # noqa: E402


class DsKeys(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.ran, self.mf = [], self.d + "/mode"
        os.makedirs(self.d + "/applets"); os.makedirs(self.d + "/reports")
        self.store = Store(self.d + "/st.json")
        self.files = "yours"
        self.srv = make_server(self.d + "/s", Bridge(
            FakeWifi({}), store=self.store, mode_file=self.mf, mode_runner=lambda m, game=None, origin=None: self.ran.append((m, game) if origin is None else (m, game, origin)),
            applet_dir=self.d + "/applets", files_probe=lambda: self.files, report={"dir": self.d + "/reports", "units": [], "files": []},
            profile={"name": "t", "reserved_keys": ["select+r", "select+l", "start+select"]}))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.d + "/s")

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()

    def call(self, cmd, **kw):
        return self.c.call(id=1, cmd=cmd, **kw)

    def val(self, key):
        return self.call("settings.get", key=key)["result"]["value"]

    def test_new_keys_default_and_validate(self):
        self.assertEqual([self.val(k) for k in ("gfx.filter", "audio.interp", "audio.mic.input", "ff.speed")], ["nearest", "cubic", "device", "2x"])
        for k, good, bad in (("gfx.filter", "smooth", "bilinear"), ("audio.interp", "linear", "spline"),
                             ("audio.mic.input", "blow", "line"), ("ff.speed", "unlimited", "9x")):
            self.assertTrue(self.call("settings.set", key=k, value=good)["ok"], k)
            self.assertEqual(self.call("settings.set", key=k, value=bad)["error"], "bad_value", k)
            self.assertEqual(self.val(k), good)

    def test_audio_mic_stays_a_bool(self):
        self.assertIs(self.val("audio.mic"), True)
        self.assertEqual(self.call("settings.set", key="audio.mic", value="blow")["error"], "bad_value")

    def test_ff_key_is_a_reserved_key_and_never_the_overlay_hotkey(self):
        self.assertEqual(self.val("ff.key"), "default")
        self.assertTrue(self.call("settings.set", key="ff.key", value="select+l")["ok"])
        self.assertEqual(self.call("settings.set", key="ff.key", value="a")["error"], "bad_value")
        self.assertTrue(self.call("settings.set", key="overlay.hotkey", value="select+r")["ok"])
        self.assertEqual(self.call("settings.set", key="ff.key", value="select+r")["error"], "bad_value")   # taken by the overlay
        self.assertEqual(self.call("settings.set", key="overlay.hotkey", value="select+l")["error"], "bad_value")  # taken by fast forward
        self.assertTrue(self.call("settings.set", key="ff.key", value="default")["ok"])

    def test_schema_lists_the_new_keys(self):
        k = {e["key"]: e for e in self.call("settings.schema")["result"]["keys"]}
        self.assertEqual(k["audio.interp"]["choices"], ["none", "linear", "cosine", "cubic"])
        self.assertEqual(k["ff.key"]["choices"], ["default", "select+r", "select+l", "start+select"])
        self.assertEqual(k["audio.mic.input"]["choices"], ["device", "blow", "off"])

    def test_applet_open_boots_the_applet_for_the_running_mode(self):
        self.assertEqual(self.call("applet.open")["error"], "bad_value")   # 3ds (stored mode) has no applet here
        open(self.d + "/applets/eternalos-settings-ds.nds", "w").close()
        open(self.mf, "w").write("ds\n")
        self.assertTrue(self.call("applet.open")["ok"])
        self.assertEqual(self.ran, [("ds", self.d + "/applets/eternalos-settings-ds.nds")])
        open(self.mf, "w").write("dsi\n")
        self.assertEqual(self.call("applet.open")["error"], "bad_value")   # the DSi applet file is not installed
        open(self.d + "/applets/eternalos-settings-dsi.nds", "w").close()
        self.assertTrue(self.call("applet.open")["ok"])
        self.assertEqual(self.ran[-1], ("dsi", self.d + "/applets/eternalos-settings-dsi.nds"))

    def test_twilight_mode_uses_the_dsi_applet_and_is_a_switch_target(self):
        open(self.mf, "w").write("twilight\n")
        self.assertEqual(self.call("applet.open")["error"], "bad_value")   # no DSi applet installed yet
        open(self.d + "/applets/eternalos-settings-dsi.nds", "w").close()
        self.assertTrue(self.call("applet.open")["ok"])
        self.assertEqual(self.ran[-1], ("twilight", self.d + "/applets/eternalos-settings-dsi.nds"))
        self.assertEqual(self.call("mode.current")["result"]["mode"], "twilight")
        self.assertIn("twilight", self.call("mode.current")["result"]["modes"])
        self.assertTrue(self.call("mode.switch", mode="twilight", origin="twilight")["ok"]); self.assertEqual(self.ran[-1], ("twilight", None, "twilight"))
        self.assertEqual(self.call("about.get")["result"]["system"], "TWiLight Menu++")

    def test_applet_close_is_a_switch_to_the_same_mode(self):
        open(self.mf, "w").write("ds\n")
        self.assertTrue(self.call("mode.switch", mode="ds")["ok"])
        self.assertEqual(self.ran, [("ds", None)])   # no game: the firmware menu comes back

    def test_switch_carries_an_origin_for_the_homes_return_logic(self):
        self.assertTrue(self.call("mode.switch", mode="dsi", origin="home:ds")["ok"])
        self.assertEqual(self.ran, [("dsi", None, "home:ds")])
        self.assertFalse(self.call("mode.switch", mode="dsi", origin="a b; rm")["ok"])   # a bad origin is refused, nothing started
        self.assertEqual(len(self.ran), 1)

    def test_switch_refuses_a_raw_path_or_a_bad_origin_and_starts_nothing(self):  # a game is an index id (tests/unit/test_games_cart.py), never a path
        g = self.d + "/g.nds"; open(g, "w").close()
        for bad in ({"mode": "3ds", "game": g}, {"mode": "ds", "game": self.d + "/missing.nds"}, {"mode": "ds", "game": "g.nds"},
                    {"mode": "ds", "game": 5}, {"mode": "ds", "game": g + "\n"}, {"mode": "ds", "game": self.d}, {"mode": "ds", "origin": 5},
                    {"mode": "ds", "origin": "x" * 65}, {"mode": "ds", "game": g, "origin": "../x"}):
            self.assertEqual(self.call("mode.switch", **bad).get("error"), "bad_value", bad)
        self.assertEqual(self.ran, [])

    def test_mode_return_asks_the_switcher_to_go_to_the_origin_home(self):
        self.assertTrue(self.call("mode.return")["ok"])
        self.assertEqual(self.ran, [("return", None)])

    def test_report_last(self):
        self.assertEqual(self.call("report.last")["result"], {"path": ""})
        for n in ("eternalos-report-20261215-100000.tar.gz", "eternalos-report-20261215-104200.tar.gz", "other.txt"):
            open(self.d + "/reports/" + n, "w").close()
        self.assertEqual(self.call("report.last")["result"]["path"], self.d + "/reports/eternalos-report-20261215-104200.tar.gz")

    def test_about_files_role(self):
        self.assertEqual(self.call("about.get")["result"]["files"], "yours")
        self.files = "built-in"
        self.assertEqual(self.call("about.get")["result"]["files"], "built-in")
        open(self.mf, "w").write("dsi\n")
        self.assertEqual(self.call("about.get")["result"]["system"], "DSi")

    def test_licence_table_names_melonds_and_blocksds(self):
        import tomllib
        with open(os.path.join(os.path.dirname(__file__), "..", "..", "licences", "components.toml"), "rb") as f:
            ids = [c["id"] for c in tomllib.load(f)["component"]]
        self.assertTrue("melonds" in ids and "blocksds" in ids)


class Report(unittest.TestCase):
    def test_melonds_log_is_where_melonds_writes_it(self):
        files = dict(extras.report_files("/home/kiosk/.local/share/azahar-emu"))
        self.assertEqual(files["/storage/eternalos/log/melonds.log"], "melonds_log.txt")
        self.assertFalse(any("melonDS.log" in p for p in files))
        self.assertIn("/storage/eternalos/log/melonds.log", [p for p, _ in extras.report_files("/x")])


class DsPages(unittest.TestCase):
    def test_pages_cover_section_2_and_use_real_keys_and_commands(self):
        ids = [p["id"] for p in schema.DS_PAGES]
        self.assertEqual(ids, ["display", "audio", "controls", "updates", "report", "developer", "about", "crashes", "connect", "classic"])   # Switch System is native UI; Crash reports (About), Connect over Wi-Fi (Developer) and Classic consoles (Controls) are sub-pages
        for p in schema.DS_PAGES:
            for r in p["rows"]:
                if r["kind"] == "setting":
                    self.assertIn(r["key"], schema.KEYS)
        keys = [r["key"] for p in schema.DS_PAGES for r in p["rows"] if r["kind"] == "setting"]
        for k in ("screen.top.mode", "screen.bottom.mode", "gfx.resolution", "gfx.filter", "ui.appearance", "audio.interp", "audio.mic.input",
                  "overlay.enabled", "overlay.hotkey", "ra.enabled", "ff.key", "ff.speed", "dev.ssh.usb", "dev.ssh.wifi", "dev.adb.usb"):
            self.assertIn(k, keys)
        self.assertNotIn("ra.hardcore", keys)   # softcore only: no hardcore row (schema.RA_HARDCORE_ALLOWED is False)
        self.assertNotIn("ra.hardcore", [r.get("key") for p in schema.PAGES for r in p["rows"]])
        self.assertEqual([p["id"] for p in schema.PAGES + schema.DS_PAGES if p["id"] == "saves"], [])   # Saves is rows of About, not a home page
        for pages in (schema.PAGES, schema.DS_PAGES):
            about = next(p for p in pages if p["id"] == "about")
            self.assertEqual([r["cmd"] for r in about["rows"] if r.get("cmd", "").startswith("saves.")],
                             ["saves.list", "saves.backup", "saves.restore", "saves.export", "saves.import"])

    def test_generated_ds_table_is_current(self):
        import subprocess
        here = os.path.dirname(os.path.abspath(__file__))
        r = subprocess.run([sys.executable, os.path.join(here, "..", "..", "tools", "gen-pages.py"), "--check"])
        self.assertEqual(r.returncode, 0, "run tools/gen-pages.py")


if __name__ == "__main__":
    unittest.main()

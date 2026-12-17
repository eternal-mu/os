"""Switch System from every home: the 3DS applet's page is schema rows (sysbridge/schema.py -> pages_gen.c), and sysbridge's mode.switch works from
the 3DS apps (hb) home the same as from any other. An unknown home is refused, never half-started."""
import os, shutil, sys, tempfile, threading, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
for p in ("../../sysbridge", "."):
    sys.path.insert(0, os.path.join(HERE, p))
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from store import Store  # noqa: E402
from test_sysbridge import Client  # noqa: E402
import schema  # noqa: E402


class Page(unittest.TestCase):
    def page(self, pid): return next(p for p in schema.PAGES if p["id"] == pid)

    def test_about_links_to_the_switch_page_after_crash_reports(self):
        rows = self.page("about")["rows"]
        self.assertEqual([(r["cmd"], r.get("arg")) for r in rows[-2:]], [("@page", "crashes"), ("@page", "switch")])
        self.assertEqual(rows[-1]["label"], "Switch System")

    def test_one_row_per_home_each_a_mode_switch(self):
        rows = self.page("switch")["rows"]
        self.assertEqual([r["val"] for r in rows], schema.MODES)
        self.assertTrue(all(r["kind"] == "action" and r["cmd"] == "mode.switch" and r["arg"] == "mode" and r["confirm"] for r in rows))
        self.assertEqual([r["label"] for r in rows], ["3DS", "DS", "DSi", "3DS apps", "TWiLight Menu++", "PSP", "Other"])

    def test_no_new_home_tile(self):   # the approved 3DS home stays at seven tiles: Switch System is reached from About
        self.assertEqual(len(schema.PAGES) - 4, 7)   # + the Crash Reports, Switch System, Connect over Wi-Fi and Classic consoles sub-pages


class Switch(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.ran = []
        self.bridge = Bridge(FakeWifi({}), store=Store(self.d + "/st.json"), mode_file=self.d + "/mode", applet_dir=self.d + "/ap",
                             mode_runner=lambda m, game=None, origin=None: self.ran.append(m), files_probe=lambda: "x",
                             report={"dir": self.d, "units": [], "files": []}, profile={"name": "t"})
        self.srv = make_server(self.d + "/s", self.bridge)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.d + "/s")

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); shutil.rmtree(self.d)

    def call(self, cmd, **kw): return self.c.call(id=1, cmd=cmd, **kw)

    def in_home(self, mode):
        with open(self.d + "/mode", "w") as f: f.write(mode)

    def test_from_the_3ds_apps_home_every_other_home_is_reachable(self):
        self.in_home("hb")
        self.assertEqual(self.call("mode.current")["result"]["mode"], "hb")
        for m in ("3ds", "ds", "dsi"):
            self.assertTrue(self.call("mode.switch", mode=m)["ok"], m)
        self.assertEqual(self.ran, ["3ds", "ds", "dsi"])

    def test_a_home_without_its_files_is_refused(self):
        class Fb:
            def homes(self): return {"homes": [{"id": m, "enabled": m != "dsi"} for m in schema.MODES]}
        self.bridge.fb = Fb(); self.in_home("hb")
        r = self.call("mode.switch", mode="dsi")
        self.assertEqual((r["ok"], r["error"]), (False, "home_off")); self.assertEqual(self.ran, [])
        self.assertTrue(self.call("mode.switch", mode="ds")["ok"])

    def test_from_twilight_every_other_home_is_reachable(self):
        self.in_home("twilight")
        self.assertEqual(self.call("mode.current")["result"]["mode"], "twilight")
        for m in ("3ds", "ds", "dsi", "hb"):
            self.assertTrue(self.call("mode.switch", mode=m)["ok"], m)
        self.assertEqual(self.ran, ["3ds", "ds", "dsi", "hb"])

    def test_an_unknown_home_is_refused(self):
        self.in_home("bogus")                          # a stale value falls back to the stored system
        self.assertIn(self.call("mode.current")["result"]["mode"], schema.MODES)
        r = self.call("mode.switch", mode="bogus")
        self.assertEqual((r["ok"], r["error"]), (False, "bad_value")); self.assertEqual(self.ran, [])

if __name__ == "__main__":
    unittest.main()

"""Schema keys, overlay hotkey, RA token handling, report bundle, about: the sysbridge half of the settings app."""
import json, os, stat, sys, tarfile, tempfile, threading, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
sys.path.insert(0, os.path.dirname(__file__))
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from store import Store  # noqa: E402
from test_sysbridge import Client  # noqa: E402


class SettingsKeys(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(self.d + "/logs")
        open(self.d + "/logs/azahar_log.txt", "w").write("azahar line\n")
        self.store = Store(self.d + "/st.json")
        self.path = self.d + "/s.sock"
        report = {"dir": self.d + "/reports", "units": [], "files": [(self.d + "/logs/azahar_log.txt", "azahar_log.txt"),
                                                                   (self.d + "/logs/missing.txt", "missing.txt")]}
        from extras import RA
        self.ra = RA(self.d + "/ra.json")
        self.srv = make_server(self.path, Bridge(FakeWifi({}), store=self.store, ra=self.ra, report=report,
                                                 profile={"name": "t", "reserved_keys": ["f12", "guide"]},
                                                 release={"version": "0.3.0", "build": 7}))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.path)

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()

    def call(self, cmd, **kw):
        return self.c.call(id=1, cmd=cmd, **kw)

    def test_defaults(self):
        v = self.call("settings.all")["result"]["values"]
        self.assertEqual((v["overlay.enabled"], v["overlay.hotkey"], v["screen.top.mode"], v["screen.bottom.mode"], v["gfx.resolution"],
                          v["ra.hardcore"]), (False, "default", "original", "original", "auto", False))

    def test_appearance(self):
        self.assertEqual(self.call("settings.all")["result"]["values"]["ui.appearance"], "dark")
        self.assertTrue(self.call("settings.set", key="ui.appearance", value="light")["ok"])
        self.assertEqual(self.call("settings.set", key="ui.appearance", value="other")["error"], "bad_value")
        self.assertEqual(self.call("settings.get", key="ui.appearance")["result"]["value"], "light")

    def test_enum_validation(self):
        self.assertTrue(self.call("settings.set", key="screen.top.mode", value="fill")["ok"])
        self.assertEqual(self.call("settings.set", key="screen.top.mode", value="stretch")["error"], "bad_value")
        self.assertTrue(self.call("settings.set", key="gfx.resolution", value="3x")["ok"])
        self.assertEqual(self.call("settings.set", key="gfx.resolution", value="5x")["error"], "bad_value")
        self.assertEqual(Store(self.d + "/st.json").get("gfx.resolution"), "3x")  # persisted

    def test_hotkey_must_be_a_reserved_key(self):
        self.assertTrue(self.call("settings.set", key="overlay.hotkey", value="guide")["ok"])
        self.assertEqual(self.call("settings.set", key="overlay.hotkey", value="a")["error"], "bad_value")
        self.assertTrue(self.call("settings.set", key="overlay.hotkey", value="default")["ok"])

    def test_schema_command(self):
        r = self.call("settings.schema")["result"]
        k = {e["key"]: e for e in r["keys"]}
        self.assertEqual(k["overlay.hotkey"]["choices"], ["default", "f12", "guide"])
        self.assertEqual(k["gfx.resolution"]["choices"], ["auto", "1x", "2x", "3x", "4x"])
        self.assertEqual(k["display.brightness"]["max"], 100)
        self.assertTrue(k["display.brightness"]["quick"] and k["audio.volume"]["quick"] and k["screen.swap"]["quick"])
        self.assertFalse(k["overlay.enabled"]["quick"])
        self.assertEqual([p["id"] for p in r["pages"]], ["updates", "overlay", "ra", "screen", "resolution", "report", "about"])
        for p in r["pages"]:  # every setting row names a real key
            for row in p["rows"]:
                if row["kind"] == "setting":
                    self.assertIn(row["key"], k)
        self.assertIn("wifi.enable", [a["id"] for a in r["actions"]])

    def test_reserved_keys_command(self):
        self.assertEqual(self.call("profile.reserved_keys")["result"]["keys"], ["default", "f12", "guide"])

    def test_ra_stores_token_not_password(self):
        self.assertFalse(self.call("ra.status")["result"]["signed_in"])
        r = self.call("ra.login", user="kyle", password="hunter2-secret")["result"]
        self.assertEqual((r["signed_in"], r["user"], r["backend"]), (True, "kyle", "stub"))
        self.assertNotIn("token", json.dumps(r))
        raw = open(self.d + "/ra.json").read()
        self.assertNotIn("hunter2", raw); self.assertIn("token", raw)
        self.assertEqual(stat.S_IMODE(os.stat(self.d + "/ra.json").st_mode), 0o600)
        self.assertNotIn("hunter2", open(self.d + "/st.json").read() if os.path.exists(self.d + "/st.json") else "")
        self.assertTrue(self.call("ra.status")["result"]["signed_in"])
        self.assertFalse(self.call("ra.logout")["result"]["signed_in"])
        self.assertEqual(json.load(open(self.d + "/ra.json")), {})
        self.assertEqual(self.call("ra.login", user="", password="x")["error"], "bad_value")

    def test_report_bundle(self):
        r = self.call("report.collect")["result"]
        self.assertTrue(os.path.isfile(r["path"]))
        names = tarfile.open(r["path"]).getnames()
        self.assertEqual(sorted(names), ["azahar_log.txt", "device-profile.json", "settings.json", "version.json"])
        self.assertEqual(sorted(r["files"]), sorted(names))
        self.assertNotIn("token", tarfile.open(r["path"]).extractfile("settings.json").read().decode())

    def test_about(self):
        r = self.call("about.get")["result"]
        self.assertEqual((r["version"], r["device"]), ("0.3.0", "t"))
        self.assertIn("GPL", self.call("about.licences")["result"]["text"])


if __name__ == "__main__":
    unittest.main()

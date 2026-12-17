"""Schema keys, overlay hotkey, report bundle, about: the sysbridge half of the settings app."""
import json, os, sys, tarfile, tempfile, threading, unittest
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
        os.makedirs(self.d + "/lic")
        open(self.d + "/lic/index.json", "w").write(json.dumps([
            {"id": "azahar", "name": "Azahar", "version": "2127.1.1", "licence": "GPL-2.0-or-later", "source": "s", "dir": "azahar"},
            {"id": "inter", "name": "Inter", "version": "4.0", "licence": "SIL OFL-1.1", "source": "s", "dir": "inter"}]))
        open(self.d + "/lic/index.txt", "w").write("Azahar 2127.1.1 - GPL-2.0-or-later\nInter 4.0 - SIL OFL-1.1\n")
        self.srv = make_server(self.path, Bridge(FakeWifi({}), store=self.store, report=report, licences_dir=self.d + "/lic",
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
        self.assertEqual((v["overlay.enabled"], v["overlay.hotkey"], v["screen.top.mode"], v["screen.bottom.mode"], v["gfx.resolution"]), (True, "default", "fit", "fit", "auto"))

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
        self.assertEqual([p["id"] for p in r["pages"]], ["updates", "overlay", "screen", "resolution", "report", "developer", "about", "crashes", "switch", "connect", "classic"])
        inp = [r.get("key") for p in r["pages"] if p["id"] == "overlay" for r in p["rows"] if r.get("key") in ("audio.mic.input", "input.motion")]
        self.assertEqual(inp, ["audio.mic.input", "input.motion"])
        self.assertEqual(k["input.motion"]["type"], "bool")
        self.assertEqual(k["audio.mic.input"]["choices"], ["device", "blow", "off"])
        for p in r["pages"]:  # every setting row names a real key
            for row in p["rows"]:
                if row["kind"] == "setting":
                    self.assertIn(row["key"], k)
        self.assertIn("wifi.enable", [a["id"] for a in r["actions"]])

    def test_motion_status_follows_the_profile(self):
        b = Bridge(FakeWifi({}), store=Store(self.d + "/m.json"), profile={"name": "t", "motion": {"iio": "icm42607p", "rotate": 0}})
        self.assertEqual(b.handle({"cmd": "motion.status"}), {"available": True, "enabled": True, "port": 26760, "rotate": 0})
        b.handle({"cmd": "settings.set", "key": "input.motion", "value": False})
        self.assertFalse(b.handle({"cmd": "motion.status"})["enabled"])
        self.assertEqual(self.call("motion.status")["result"], {"available": False, "enabled": False, "port": 26760, "rotate": 0})

    def test_reserved_keys_command(self):
        self.assertEqual(self.call("profile.reserved_keys")["result"]["keys"], ["default", "f12", "guide"])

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
        r = self.call("about.licences")["result"]
        self.assertEqual(r["text"], "Azahar 2127.1.1 - GPL-2.0-or-later\nInter 4.0 - SIL OFL-1.1")
        self.assertEqual([e["id"] for e in r["licences"]], ["azahar", "inter"])

    def test_about_uses_the_rgds_profile_display_name(self):
        from pathlib import Path
        from hw import load_profile
        profile = load_profile(Path(__file__).resolve().parents[2] / "devices/rgds/device.json")
        bridge = Bridge(FakeWifi({}), profile=profile, files_probe=lambda: "built-in")
        self.assertEqual(bridge.handle({"cmd": "about.get"})["device"], "RG DS")
        self.assertEqual(bridge.handle({"cmd": "hello"})["device"], "rgds")

    def test_about_licences_without_the_folder(self):
        os.remove(self.d + "/lic/index.json"); os.remove(self.d + "/lic/index.txt")
        r = self.call("about.licences")["result"]
        self.assertEqual(r["licences"], []); self.assertIn("not installed", r["text"])


if __name__ == "__main__":
    unittest.main()



class ModeKeys(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.ran = []
        self.store = Store(self.d + "/st.json"); self.mf = self.d + "/mode"
        self.srv = make_server(self.d + "/s", Bridge(FakeWifi({}), store=self.store, mode_runner=self.ran.append, mode_file=self.mf))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.d + "/s")

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()

    def call(self, cmd, **kw):
        return self.c.call(id=1, cmd=cmd, **kw)

    def test_defaults_and_choices(self):
        v = self.call("settings.all")["result"]["values"]
        self.assertEqual((v["session.mode"], v["user.language"]), ("3ds", "en"))
        k = {e["key"]: e for e in self.call("settings.schema")["result"]["keys"]}
        self.assertEqual(k["session.mode"]["choices"], ["3ds", "ds", "dsi", "hb", "twilight"])
        self.assertEqual(k["user.language"]["choices"], ["ja", "en", "fr", "de", "it", "es"])

    def test_user_keys_validate(self):
        for key, ok, bad in (("user.nickname", "Ada", "x" * 11), ("user.birthday", "7-4", "13-45"), ("user.language", "fr", "klingon"),
                             ("session.mode", "dsi", "psp")):
            self.assertTrue(self.call("settings.set", key=key, value=ok)["ok"], key)
            self.assertFalse(self.call("settings.set", key=key, value=bad)["ok"], key)
        self.assertEqual(self.call("settings.get", key="user.nickname")["result"]["value"], "Ada")

    def test_mode_current_prefers_the_running_mode_file(self):
        r = self.call("mode.current")["result"]; self.assertEqual((r["mode"], r["modes"]), ("3ds", ["3ds", "ds", "dsi", "hb", "twilight"]))
        self.store.set("session.mode", "ds"); self.assertEqual(self.call("mode.current")["result"]["mode"], "ds")
        open(self.mf, "w").write("dsi\n"); self.assertEqual(self.call("mode.current")["result"]["mode"], "dsi")
        open(self.mf, "w").write("junk\n"); self.assertEqual(self.call("mode.current")["result"]["mode"], "ds")

    def test_mode_switch_runs_the_switcher_and_stores_the_choice(self):
        self.assertTrue(self.call("mode.switch", mode="ds")["ok"])
        self.assertEqual(self.ran, ["ds"]); self.assertEqual(self.store.get("session.mode"), "ds")
        self.assertFalse(self.call("mode.switch", mode="psp")["ok"]); self.assertFalse(self.call("mode.switch")["ok"])
        self.assertEqual(self.ran, ["ds"])

"""The Other home in sysbridge: `other` is a session.mode and a mode.switch target, and the Settings applet's Switch System row for it is there only on
a device whose profile has the `other-home` capability (the Deck), never on the RG DS."""
import json, os, sys, tempfile, threading, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, HERE)
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from store import Store  # noqa: E402
from test_sysbridge import Client  # noqa: E402
import schema  # noqa: E402

ROOT = os.path.join(HERE, "..", "..")


class Base(unittest.TestCase):
    caps = None

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.store = Store(self.d + "/st.json")
        self.path = self.d + "/s.sock"
        prof = {"name": "t", "reserved_keys": ["f12"]}
        if self.caps is not None: prof["capabilities"] = self.caps
        self.srv = make_server(self.path, Bridge(FakeWifi({}), store=self.store, profile=prof, release={"version": "0.3.0", "build": 7}))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.path)

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()

    def call(self, cmd, **kw): return self.c.call(id=1, cmd=cmd, **kw)


class Schema(unittest.TestCase):
    def test_other_is_a_mode_and_a_switch_row_and_its_requirement_matches_modes_json(self):
        self.assertEqual(schema.MODES[-2:], ["psp", "other"])
        page = next(p for p in schema.PAGES if p["id"] == "switch")
        self.assertEqual([r["val"] for r in page["rows"]], ["3ds", "ds", "dsi", "hb", "twilight", "psp", "other"])
        self.assertEqual(next(r["label"] for r in page["rows"] if r["val"] == "other"), "Other")
        with open(os.path.join(ROOT, "modes", "modes.json")) as f: m = json.load(f)["modes"]
        self.assertEqual(schema.MODE_REQUIRES, {k: v["requires"] for k, v in m.items() if v.get("requires")})


class WithoutTheCapability(Base):
    caps = ["x86_64"]

    def test_no_other_in_the_lists(self):
        self.assertEqual(self.call("mode.current")["result"]["modes"], ["3ds", "ds", "dsi", "hb", "twilight"])
        k = {e["key"]: e for e in self.call("settings.schema")["result"]["keys"]}
        self.assertEqual(k["session.mode"]["choices"], ["3ds", "ds", "dsi", "hb", "twilight"])

    def test_switching_to_it_is_refused_and_it_cannot_be_the_stored_system(self):
        r = self.call("mode.switch", mode="other")
        self.assertFalse(r["ok"])
        self.assertFalse(self.call("settings.set", key="session.mode", value="other")["ok"])


class NoProfileCapabilities(WithoutTheCapability):
    caps = None


class WithTheCapability(Base):
    caps = ["x86_64", "other-home"]

    def test_other_is_listed_and_storable(self):
        self.assertEqual(self.call("mode.current")["result"]["modes"], ["3ds", "ds", "dsi", "hb", "twilight", "other"])
        k = {e["key"]: e for e in self.call("settings.schema")["result"]["keys"]}
        self.assertEqual(k["session.mode"]["choices"], ["3ds", "ds", "dsi", "hb", "twilight", "other"])
        self.assertTrue(self.call("settings.set", key="session.mode", value="other")["ok"])

    def test_about_names_the_running_system(self):
        self.store.set("session.mode", "other")
        self.assertEqual(self.call("about.get")["result"]["system"], "Other")


if __name__ == "__main__":
    unittest.main()

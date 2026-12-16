import os, struct, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import buttons as B  # noqa: E402
from hw import Screenshot, shutter_wav  # noqa: E402
from sysbridge import Bridge  # noqa: E402
from backends import FakeWifi  # noqa: E402

DEVICES = os.path.join(os.path.dirname(__file__), "..", "..", "devices")
C = B.CODES


def toml_profile(text):
    d = tempfile.mkdtemp(); os.makedirs(os.path.join(d, "x"))
    open(os.path.join(d, "x", "buttons.toml"), "w").write(text)
    return B.load_profiles(d)["x"]


class ProfileTest(unittest.TestCase):
    def test_all_shipped_profiles_parse(self):
        ps = B.load_profiles(DEVICES)
        self.assertTrue({"qemu", "qemu-arm64", "rgds", "duo", "thor", "dds"} <= set(ps))
        for pid, p in ps.items():
            self.assertTrue(p["inputs"], pid)
            for need in ("home", "power"):
                self.assertIn(need, p["keys"].values(), pid)

    def test_verified_flags(self):
        ps = B.load_profiles(DEVICES)
        self.assertTrue(ps["qemu"]["verified"])
        for pid in ("rgds", "duo", "thor", "dds"):
            self.assertFalse(ps[pid]["verified"], pid)

    def test_inherit(self):
        ps = B.load_profiles(DEVICES)
        self.assertEqual(ps["qemu-arm64"]["keys"], ps["qemu"]["keys"])
        self.assertIn("arm64", ps["qemu-arm64"]["name"])

    def test_bad_profiles_rejected(self):
        with self.assertRaises(ValueError):
            toml_profile('[keys]\nhome = "KEY_NOPE"\n')
        with self.assertRaises(ValueError):
            toml_profile('[keys]\nfly = "KEY_F1"\n')
        with self.assertRaises(ValueError):
            toml_profile('[keys]\nhome = "KEY_F1"\npower = "KEY_F1"\n')
        with self.assertRaises(ValueError):
            toml_profile('[keys]\nhome = "BTN_MODE"\n[[chord]]\nkeys = ["BTN_MODE", "BTN_TL"]\naction = "overlay"\n')

    def test_game_buttons_never_single_system_keys(self):
        for pid, p in B.load_profiles(DEVICES).items():
            for c in (C["BTN_START"], C["BTN_SELECT"], C["BTN_SOUTH"], C["BTN_EAST"], C["BTN_NORTH"], C["BTN_WEST"]):
                self.assertNotIn(c, p["keys"], pid)

    def test_choose(self):
        ps, logs = B.load_profiles(DEVICES), []
        self.assertEqual(B.choose(ps, set(), "rgds", logs.append)["id"], "rgds")
        self.assertEqual(B.choose(ps, {"qemu virtio keyboard"}, None, logs.append)["id"], "qemu")
        self.assertEqual(logs, [])
        self.assertEqual(B.choose(ps, {"sony interactive entertainment dualsense wireless controller"}, None, logs.append)["id"], "rgds")
        self.assertEqual(B.choose(ps, {"some usb mouse"}, None, logs.append)["id"], "qemu")
        self.assertIn("falling back", logs[-1])
        self.assertEqual(B.choose(ps, {"x"}, "nonexistent", logs.append)["id"], "qemu")


def mapper(text=None):
    return B.Mapper(toml_profile(text) if text else B.load_profiles(DEVICES)["qemu"])


class MapperTest(unittest.TestCase):
    def test_single_keys_fire_on_press_and_swallow(self):
        m = mapper()
        for key, act in (("KEY_F9", "home"), ("KEY_F11", "screenshot"), ("KEY_F12", "overlay")):
            self.assertEqual(m.feed(C[key], 1, 0), ([("action", act)], False))
            self.assertEqual(m.feed(C[key], 2, 0.5), ([], False))
            self.assertEqual(m.feed(C[key], 0, 1), ([], False))
        self.assertEqual(m.feed(30, 1, 0), ([], True))  # a game key passes

    def test_volume_repeats(self):
        m = mapper()
        self.assertEqual(m.feed(C["KEY_VOLUMEUP"], 1, 0)[0], [("action", "volume_up")])
        self.assertEqual(m.feed(C["KEY_VOLUMEUP"], 2, 0.3)[0], [("action", "volume_up")])
        self.assertEqual(m.feed(C["KEY_VOLUMEUP"], 0, 0.6)[0], [])

    def test_power_short(self):
        m = mapper()
        self.assertEqual(m.feed(C["KEY_F10"], 1, 0), ([], False))
        self.assertEqual(m.deadline(), 1.0)
        self.assertEqual(m.tick(0.5), [])
        self.assertEqual(m.feed(C["KEY_F10"], 0, 0.5), ([("action", "power_short")], False))
        self.assertIsNone(m.deadline())

    def test_power_long_fires_while_held_and_release_is_silent(self):
        m = mapper()
        m.feed(C["KEY_F10"], 1, 0)
        self.assertEqual(m.tick(0.99), [])
        self.assertEqual(m.tick(1.0), [("action", "power_long")])
        self.assertEqual(m.feed(C["KEY_F10"], 0, 1.4), ([], False))
        self.assertEqual(m.tick(5), [])

    def test_power_long_timing_configurable(self):
        m = mapper('[keys]\npower = "KEY_POWER"\n[timing]\npower_long_ms = 2000\n')
        m.feed(C["KEY_POWER"], 1, 0)
        self.assertEqual(m.tick(1.5), [])
        self.assertEqual(m.tick(2.0), [("action", "power_long")])

    CH = '[keys]\npower = "KEY_POWER"\n[[chord]]\nkeys = ["BTN_TL", "BTN_TR", "BTN_SELECT"]\naction = "overlay"\nhold_ms = 1000\n'

    def test_chord_fires_releases_and_swallows(self):
        m = mapper(self.CH)
        for k in ("BTN_TL", "BTN_TR", "BTN_SELECT"):
            self.assertEqual(m.feed(C[k], 1, 0), ([], True))
        self.assertEqual(m.deadline(), 1.0)
        out = m.tick(1.0)
        self.assertEqual(out[-1], ("action", "overlay"))
        self.assertEqual({c for k, c in out if k == "release"}, {C["BTN_TL"], C["BTN_TR"], C["BTN_SELECT"]})
        self.assertEqual(m.feed(C["BTN_TL"], 0, 1.2), ([], False))
        self.assertEqual(m.feed(C["BTN_TL"], 1, 1.3), ([], True))

    def test_chord_broken_early_does_nothing(self):
        m = mapper(self.CH)
        for k in ("BTN_TL", "BTN_TR", "BTN_SELECT"):
            m.feed(C[k], 1, 0)
        self.assertEqual(m.feed(C["BTN_SELECT"], 0, 0.5), ([], True))
        self.assertIsNone(m.deadline())
        self.assertEqual(m.tick(2), [])

    def test_partial_chord_never_fires(self):
        m = mapper(self.CH)
        m.feed(C["BTN_TL"], 1, 0); m.feed(C["BTN_TR"], 1, 0)
        self.assertIsNone(m.deadline())


class ActionsTest(unittest.TestCase):
    def setUp(self):
        self.calls, self.taps, self.vol = [], [], {"audio.volume": 50, "audio.mute": True}

    def call(self, r):
        self.calls.append(r)
        if r["cmd"] == "settings.get":
            return {"ok": True, "result": {"value": self.vol[r["key"]]}}
        if r["cmd"] == "settings.set":
            self.vol[r["key"]] = r["value"]
        return {"ok": True, "result": {}}

    def acts(self):
        return B.Actions(self.call, lambda c, h: self.taps.append((c, h)), 5, lambda m: None)

    def test_routes(self):
        a = self.acts()
        for n in ("home", "power_long", "power_short", "screenshot", "overlay"):
            a.run(n)
        self.assertEqual(self.taps, [(B.KEY_B, 0.1), (B.KEY_V, 0.3)])
        self.assertEqual([c["cmd"] for c in self.calls], ["power.sleep", "screenshot.take", "overlay.toggle"])

    def test_volume_steps_clamp_and_unmute(self):
        a = self.acts()
        a.run("volume_up")
        self.assertEqual((self.vol["audio.volume"], self.vol["audio.mute"]), (55, False))
        self.vol["audio.volume"] = 2
        a.run("volume_down")
        self.assertEqual(self.vol["audio.volume"], 0)
        a.run("mute")
        self.assertTrue(self.vol["audio.mute"])

    def test_failure_does_not_raise(self):
        B.Actions(lambda r: 1 / 0, lambda *a: None, 5, lambda m: None).run("power_short")


class BridgeTest(unittest.TestCase):
    def test_overlay_and_screenshot(self):
        d = tempfile.mkdtemp()

        def runner(cmd, **kw):
            class R:
                returncode, stdout = 0, "1000"
            if cmd[0] == "runuser":
                open(cmd[-1], "wb").write(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 1280, 800) + b"\x08\x02\0\0\0")
            return R
        ss = Screenshot(d, runner=runner, now=lambda: 1_800_000_000, player=["no-such-player"], cue_path=os.path.join(d, "c.wav"))
        b = Bridge(FakeWifi(), screenshot=ss)
        self.assertEqual(b.handle({"cmd": "overlay.toggle"}), {"toggles": 1})
        self.assertEqual(b.handle({"cmd": "overlay.state"}), {"toggles": 1})
        r = b.handle({"cmd": "screenshot.take"})
        self.assertEqual((r["width"], r["height"]), (1280, 800))
        self.assertTrue(r["path"].startswith(d) and os.path.exists(r["path"]))
        self.assertNotEqual(r["path"], b.handle({"cmd": "screenshot.take"})["path"])

    def test_shutter_is_a_wav(self):
        w = shutter_wav()
        self.assertEqual(w[:4], b"RIFF")
        self.assertGreater(len(w), 2000)


if __name__ == "__main__":
    unittest.main()

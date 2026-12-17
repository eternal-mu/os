import os, struct, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import buttons as B  # noqa: E402
from hw import Screenshot, SCREENSHOT_DIR, shutter_wav  # noqa: E402
from sysbridge import Bridge  # noqa: E402
from backends import FakeWifi  # noqa: E402

DEVICES = os.path.join(os.path.dirname(__file__), "..", "..", "devices")
C = B.CODES


def toml_profile(text):
    d = tempfile.mkdtemp(); os.makedirs(os.path.join(d, "x"))
    open(os.path.join(d, "x", "buttons.toml"), "w").write(text)
    return B.load_profiles(d)["x"]


class ScreenshotDefaultDir(unittest.TestCase):
    def test_default_is_games_volume(self):
        self.assertEqual(SCREENSHOT_DIR, "/storage/eternalos/screenshots")
        self.assertEqual(Screenshot().dir, "/storage/eternalos/screenshots")

    def test_sysbridge_uses_it(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "sysbridge.py")).read()
        self.assertNotIn("/storage/screenshots", src)


class ProfileTest(unittest.TestCase):
    def test_all_shipped_profiles_parse(self):
        ps = B.load_profiles(DEVICES)
        self.assertTrue({"qemu", "qemu-arm64", "rgds", "duo", "thor", "dds", "rp5"} <= set(ps))
        for pid, p in ps.items():
            self.assertTrue(p["inputs"], pid)
            for need in ("home", "power"):
                self.assertIn(need, p["keys"].values(), pid)

    def test_verified_flags(self):
        ps = B.load_profiles(DEVICES)
        self.assertTrue(ps["qemu"]["verified"])
        self.assertEqual(ps["rgds"]["verified"], "names")  # names read from the device, keys not pressed
        for pid in ("duo", "thor", "dds", "rp5"):
            self.assertFalse(ps[pid]["verified"], pid)

    def test_rp5_flips_the_screen_on_home_plus_l_and_the_rgds_does_not(self):
        ps = B.load_profiles(DEVICES)
        self.assertEqual(ps["rp5"]["home"]["with"][C["BTN_TL"]], "swap_screens")
        self.assertNotIn("swap_screens", ps["rgds"]["home"]["with"].values())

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
            toml_profile('[keys]\nhome = "BTN_MODE"\n[home.with]\nBTN_MODE = "screenshot"\n')
        with self.assertRaises(ValueError):
            toml_profile('[keys]\nhome = "BTN_MODE"\n[home]\nhold = "fly"\n')
        with self.assertRaises(ValueError):
            toml_profile('[keys]\npower = "KEY_POWER"\n[home]\nhold = "overlay"\n')  # [home] needs a home key
        with self.assertRaises(ValueError):
            toml_profile('[keys]\nhome = "BTN_MODE"\nscreenshot = "KEY_F11"\n[home.with]\nBTN_TR = "screenshot"\n[[chord]]\nkeys = ["BTN_TL","BTN_TR"]\naction = "overlay"\n')  # L+R style chords are gone

    def test_no_game_button_chords_anywhere(self):
        """System actions never need a key the game sees: the only game button in a profile is the one that follows HOME."""
        for pid, p in B.load_profiles(DEVICES).items():
            self.assertNotIn("chords", p, pid)
            for c in (p["home"]["with"] if p["home"] and not pid.startswith("qemu") else ()):
                # R = screenshot everywhere; the one-screen device (rp5) adds L = flip the DS screen shown (docs/rp5.md)
                self.assertIn(c, (C["BTN_TR"],) + ((C["BTN_TL"],) if pid == "rp5" else ()), pid)

    def test_home_scheme_on_devices_without_dedicated_keys(self):
        ps = B.load_profiles(DEVICES)
        for pid in ("rgds", "thor", "dds"):
            h = ps[pid]["home"]
            self.assertEqual(h["hold"], "overlay", pid)
            self.assertEqual(h["with"], {C["BTN_TR"]: "screenshot"}, pid)
            self.assertEqual(h["hold_ms"], 1000, pid)
        self.assertIn("screenshot", ps["duo"]["keys"].values())   # dedicated key instead of HOME+R
        self.assertEqual(ps["duo"]["home"]["hold"], "overlay")
        self.assertFalse(ps["duo"]["home"]["with"])

    def test_game_buttons_never_single_system_keys(self):
        for pid, p in B.load_profiles(DEVICES).items():
            for c in (C["BTN_START"], C["BTN_SELECT"], C["BTN_SOUTH"], C["BTN_EAST"], C["BTN_NORTH"], C["BTN_WEST"]):
                self.assertNotIn(c, p["keys"], pid)

    def test_rgds_inputs_match_only_the_real_nodes(self):
        """Names read on the device under our own image (no InputPlumber, 2026-12-16): the pad node gpio-keys-control is grabbed;
        HOME, volume and power are read but not grabbed; touchscreens, the lid switch, the stick and the headphone jack never match."""
        inputs = B.load_profiles(DEVICES)["rgds"]["inputs"]
        hit = lambda n: [i["grab"] for i in inputs if B.input_matches(i, n)]
        self.assertEqual(hit("gpio-keys-control"), [True])
        for n in ("adc-keys-home", "gpio-keys-volume", "rk805 pwrkey"):
            self.assertEqual(hit(n), [False], n)
        for n in ("gpio-keys-hall", "Goodix Capacitive TouchScreen", "adc-joystick", "adc-keys-play", "rk817_ext Headphones",
                  "pwm-vibrator", "InputPlumber Keyboard", "Sony Interactive Entertainment DualSense Wireless Controller"):
            self.assertEqual(hit(n), [], n)

    def test_choose(self):
        ps, logs = B.load_profiles(DEVICES), []
        real = {"gpio-keys-control", "adc-keys-home", "gpio-keys-volume", "rk805 pwrkey", "gpio-keys-hall", "goodix capacitive touchscreen"}
        self.assertEqual(B.choose(ps, set(), "rgds", logs.append)["id"], "rgds")
        self.assertEqual(B.choose(ps, {"qemu virtio keyboard"}, None, logs.append)["id"], "qemu")
        self.assertEqual(logs, [])
        self.assertEqual(B.choose(ps, real, None, logs.append)["id"], "rgds")
        self.assertEqual(logs, [])
        self.assertEqual(B.choose(ps, {"some usb mouse"}, None, logs.append)["id"], "qemu")
        self.assertIn("falling back", logs[-1])
        self.assertEqual(B.choose(ps, {"x"}, "nonexistent", logs.append)["id"], "qemu")


def mapper(text=None):
    return B.Mapper(toml_profile(text) if text else B.load_profiles(DEVICES)["qemu"])


class MapperTest(unittest.TestCase):
    def test_single_keys_fire_on_press_and_swallow(self):
        m = mapper()
        for key, act in (("KEY_F11", "screenshot"), ("KEY_F12", "overlay")):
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

    HM = ('[keys]\nhome = "BTN_MODE"\npower = "KEY_POWER"\n[home]\nhold = "overlay"\nhold_ms = 1000\n'
          '[home.with]\nBTN_TR = "screenshot"\n')

    def test_home_tap_fires_on_release(self):
        m = mapper(self.HM)
        self.assertEqual(m.feed(C["BTN_MODE"], 1, 0), ([], False))
        self.assertEqual(m.deadline(), 1.0)
        self.assertEqual(m.feed(C["BTN_MODE"], 0, 0.3), ([("action", "home")], False))
        self.assertIsNone(m.deadline())

    def test_home_hold_is_overlay_not_home(self):
        m = mapper(self.HM)
        m.feed(C["BTN_MODE"], 1, 0)
        self.assertEqual(m.tick(0.99), [])
        self.assertEqual(m.tick(1.0), [("action", "overlay")])
        self.assertEqual(m.feed(C["BTN_MODE"], 0, 1.5), ([], False))
        self.assertEqual(m.tick(9), [])

    def test_home_hold_seen_late_by_a_starved_daemon_is_still_a_hold(self):
        m = mapper(self.HM)
        m.feed(C["BTN_MODE"], 1, 0)
        self.assertEqual(m.feed(C["BTN_MODE"], 0, 4.0), ([("action", "overlay")], False))
        self.assertEqual(m.tick(9), [])

    def test_home_plus_r_screenshot_swallows_r(self):
        m = mapper(self.HM)
        m.feed(C["BTN_MODE"], 1, 0)
        self.assertEqual(m.feed(C["BTN_TR"], 1, 0.2), ([("action", "screenshot")], False))
        self.assertEqual(m.feed(C["BTN_TR"], 2, 0.3), ([], False))
        self.assertEqual(m.feed(C["BTN_TR"], 0, 0.4), ([], False))
        # HOME released after a chord: no HOME menu, and no overlay later
        self.assertEqual(m.feed(C["BTN_MODE"], 0, 0.5), ([], False))
        self.assertEqual(m.tick(5), [])
        self.assertIsNone(m.deadline())

    def test_chord_blocks_hold(self):
        m = mapper(self.HM)
        m.feed(C["BTN_MODE"], 1, 0); m.feed(C["BTN_TR"], 1, 0.2); m.feed(C["BTN_TR"], 0, 0.3)
        self.assertEqual(m.tick(1.5), [])

    def test_r_without_home_reaches_game(self):
        m = mapper(self.HM)
        self.assertEqual(m.feed(C["BTN_TR"], 1, 0), ([], True))
        self.assertEqual(m.feed(C["BTN_TR"], 0, 0.1), ([], True))

    def test_r_held_before_home_stays_with_game(self):
        m = mapper(self.HM)
        m.feed(C["BTN_TR"], 1, 0)
        m.feed(C["BTN_MODE"], 1, 0.1)
        self.assertEqual(m.feed(C["BTN_TR"], 0, 0.2), ([], True))     # the game saw the press, so it must see the release
        self.assertEqual(m.feed(C["BTN_MODE"], 0, 0.3), ([("action", "home")], False))

    def test_r_after_home_released_reaches_game(self):
        m = mapper(self.HM)
        m.feed(C["BTN_MODE"], 1, 0); m.feed(C["BTN_MODE"], 0, 0.1)
        self.assertEqual(m.feed(C["BTN_TR"], 1, 0.2), ([], True))

    def test_second_chord_press_fires_again(self):
        m = mapper(self.HM)
        m.feed(C["BTN_MODE"], 1, 0)
        m.feed(C["BTN_TR"], 1, 0.1); m.feed(C["BTN_TR"], 0, 0.2)
        self.assertEqual(m.feed(C["BTN_TR"], 1, 0.3), ([("action", "screenshot")], False))

    def test_volume_still_works_with_home_held(self):
        m = mapper('[keys]\nhome = "BTN_MODE"\nvolume_up = "KEY_VOLUMEUP"\n[home]\nhold = "overlay"\n')
        m.feed(C["BTN_MODE"], 1, 0)
        self.assertEqual(m.feed(C["KEY_VOLUMEUP"], 1, 0.1)[0], [("action", "volume_up")])
        self.assertEqual(m.feed(C["BTN_MODE"], 0, 0.2)[0], [("action", "home")])

    def test_no_home_table_home_fires_on_press(self):
        m = mapper('[keys]\nhome = "KEY_F9"\n')
        self.assertEqual(m.feed(C["KEY_F9"], 1, 0), ([("action", "home")], False))
        self.assertEqual(m.feed(C["KEY_F9"], 0, 0.1), ([], False))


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
        return B.Actions(self.call, lambda c, h: self.taps.append((c, h)), lambda m: None)

    def test_routes(self):
        a = self.acts()
        for n in ("home", "power_long", "power_short", "screenshot", "overlay"):
            a.run(n)
        self.assertEqual(self.taps, [(B.KEY_B, 0.1), (B.KEY_V, 0.3)])
        self.assertEqual([c["cmd"] for c in self.calls], ["power.sleep", "screenshot.take", "overlay.toggle"])

    def test_swap_screens_flips_the_setting_and_taps_the_melonds_key(self):
        self.vol["screen.swap"] = False
        a = self.acts()
        a.run("swap_screens"); self.assertIs(self.vol["screen.swap"], True)
        a.run("swap_screens"); self.assertIs(self.vol["screen.swap"], False)
        self.assertEqual(self.taps, [(B.KEY_N, 0.1), (B.KEY_N, 0.1)])
        self.assertIn("swap_screens", B.HOME_ACTIONS)

    def press(self, up_at, tick_at=()):
        """Hold the power key down at t=0, release at `up_at`, ticking at `tick_at` on the way; run what the mapper decided."""
        m, a = mapper(), self.acts()
        done = list(m.feed(C["KEY_F10"], 1, 0)[0])
        for t in tick_at:
            done += m.tick(t)
        done += m.feed(C["KEY_F10"], 0, up_at)[0]
        done += m.tick(up_at + 10)
        for kind, name in done:
            a.run(name)
        return [n for _, n in done]

    def test_short_press_sleeps_and_never_opens_the_power_menu(self):
        self.assertEqual(self.press(0.2, [0.1]), ["power_short"])
        self.assertEqual((self.taps, [c["cmd"] for c in self.calls]), ([], ["power.sleep"]))

    def test_long_press_opens_the_power_menu_and_never_sleeps(self):
        self.assertEqual(self.press(1.6, [1.0]), ["power_long"])
        self.assertEqual((self.taps, [c["cmd"] for c in self.calls]), ([(B.KEY_V, 0.3)], []))

    def test_long_press_seen_late_by_a_starved_daemon_is_still_long(self):
        # a loaded guest wakes the daemon only at release: the key was held past the limit, so it is a long press, not a short one
        self.assertEqual(self.press(5.0, []), ["power_long"])
        self.assertEqual((self.taps, [c["cmd"] for c in self.calls]), ([(B.KEY_V, 0.3)], []))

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
        B.Actions(lambda r: 1 / 0, lambda *a: None, lambda m: None).run("power_short")


class CloneLifetimeTest(unittest.TestCase):
    def test_disconnect_releases_the_source_and_destroys_its_clone(self):
        from contextlib import ExitStack
        from unittest.mock import patch

        path = "/dev/input/event1"
        for result, grab_fails in ((b"", False), (OSError("disconnected"), False), (b"", True)):
            with self.subTest(result=result, grab_fails=grab_fails), ExitStack() as stack:
                def mock(target, **kwargs):
                    return stack.enter_context(patch(target, **kwargs))

                clone = object.__new__(B.Uinput)
                clone.fd = 11
                mock("sys.argv", new=["buttons.py", "--device", "rgds", "--devices", DEVICES])
                mock("buttons.scan_inputs", return_value={path: "gpio-keys-control"})
                mock("buttons.Uinput", return_value=object.__new__(B.Uinput))
                mock("buttons.clone_of", return_value=clone)
                mock("buttons.time.monotonic", return_value=10)
                mock("buttons.os.open", return_value=10)
                close = mock("buttons.os.close")
                ioctl = mock("buttons.fcntl.ioctl", side_effect=[OSError("grab failed"), None] if grab_fails else None)
                mock("buttons.os.read", side_effect=[result])
                ready = mock("buttons.select.select", side_effect=[([10], [], []), StopIteration()])
                mock("buttons.time.sleep", side_effect=StopIteration)
                mock("builtins.print")
                with self.assertRaises(StopIteration):
                    B.main()
                self.assertCountEqual([args[0] for args, _ in close.call_args_list], [10, 11])
                ioctl.assert_any_call(11, B.UI_DEV_DESTROY)
                self.assertLessEqual(ready.call_count, 1)

class BridgeTest(unittest.TestCase):
    def test_overlay_and_screenshot(self):
        d = tempfile.mkdtemp()
        calls = []

        def runner(cmd, **kw):
            calls.append(cmd)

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
        # the dir is created by root (sysbridge): grim runs as kiosk, so it must be handed over first (found in the VM)
        self.assertIn(["chown", "kiosk", d], calls)
        self.assertLess(calls.index(["chown", "kiosk", d]), next(i for i, c in enumerate(calls) if c[0] == "runuser"))
        self.assertNotEqual(r["path"], b.handle({"cmd": "screenshot.take"})["path"])

    def test_shutter_is_a_wav(self):
        w = shutter_wav()
        self.assertEqual(w[:4], b"RIFF")
        self.assertGreater(len(w), 2000)


if __name__ == "__main__":
    unittest.main()

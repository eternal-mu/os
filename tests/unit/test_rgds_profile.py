"""The RG DS runs its own device profile, system-key profile and backlight pair (2026-12-16 device check 2).

On the device the image's qemu profile was in force: About said "Device: qemu-vm", power.status was a fake 100 %, the mixer card was
'Intel' ("Invalid card number"), no motion, and the system-key daemon (buttons.service) was disabled with no /opt/eternalos/devices, so HOME,
volume and power keys did nothing. Facts below were read on the device (/proc/bus/input/devices, /sys/class/*, /proc/asound/cards)."""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sysbridge"))
import buttons  # noqa: E402
from hw import SysfsBacklight  # noqa: E402


def profile():
    return json.loads((ROOT / "devices/rgds/device.json").read_text())


class RgdsProfile(unittest.TestCase):
    def test_names_the_device_and_its_key_profile(self):
        p = profile()
        self.assertEqual(p["name"], "rgds")
        self.assertEqual(p["buttons"], "rgds")
        self.assertIn("rgds", buttons.load_profiles(str(ROOT / "devices")))

    def test_hardware_paths_are_the_rk817_pmic_and_both_panels(self):
        p = profile()
        self.assertEqual(p["battery"]["path"], "/sys/class/power_supply/battery")
        self.assertEqual(p["backlight"]["path"], ["/sys/class/backlight/backlight0", "/sys/class/backlight/backlight1"])
        self.assertEqual(p["audio"]["mixer"], {"card": "rk817ext", "control": "Master"})
        self.assertEqual(p["audio"]["jack"], {"name": "rk817_ext Headphones"})
        for cmds in p["audio"]["route"].values():
            for argv in cmds:
                self.assertIn("rk817ext", argv)
                self.assertNotIn("Intel", argv)

    def test_no_qemu_leftovers(self):
        text = (ROOT / "devices/rgds/device.json").read_text()
        for bad in ("Intel", "qemu", "QEMU", "test_battery", "eternalos-test-jack"):
            self.assertNotIn(bad, text)

    def test_imu_block_matches_docs_input(self):
        m = profile()["motion"]
        self.assertEqual(m["iio"], "icm42607p")
        self.assertEqual(m["mount_matrix"], [[-1, 0, 0], [0, 1, 0], [0, 0, -1]])

    def test_wifi_and_usb_interfaces(self):
        p = profile()
        self.assertEqual(p["dev"]["usb"]["iface"], "usb0")
        self.assertEqual(p["dev"]["wifi"]["iface"], "wlan0")


class RgdsButtons(unittest.TestCase):
    def setUp(self):
        self.p = buttons.load_profiles(str(ROOT / "devices"))["rgds"]

    def test_listens_to_the_real_input_devices_not_a_dualsense(self):
        names = [n for i in self.p["inputs"] for n in i["names"]]
        for want in ("adc-keys-home", "gpio-keys-volume", "rk805 pwrkey", "gpio-keys-control"):
            self.assertIn(want, names)
        self.assertFalse(any("dualsense" in n for n in names), "our OS has no InputPlumber")

    def test_home_volume_power_codes(self):
        k = self.p["keys"]
        self.assertEqual(k[278], "home")            # adc-keys-home: KEY=400000 in word 4 = code 278
        self.assertEqual(k[buttons.CODES["KEY_VOLUMEUP"]], "volume_up")
        self.assertEqual(k[buttons.CODES["KEY_VOLUMEDOWN"]], "volume_down")
        self.assertEqual(k[buttons.CODES["KEY_POWER"]], "power")

    def test_pad_is_grabbed_so_home_plus_r_never_reaches_the_game(self):
        pad = [i for i in self.p["inputs"] if "gpio-keys-control" in i["names"]][0]
        self.assertTrue(pad["grab"])
        self.assertEqual(self.p["home"]["with"][buttons.CODES["BTN_TR"]], "screenshot")


class DevpackWiring(unittest.TestCase):
    def setUp(self):
        # the RG DS layer is ONE script for the card and the bench build (devices/rgds/layer/install.sh + its static files)
        self.build = (ROOT / "devices/rgds/layer/install.sh").read_text()

    def test_splash_conf_names_the_panels_firstframe_probes(self):
        # firstframe greps the first word of splash.conf as the grim output: the image default (Virtual-1) is the qemu head, the RG DS top panel is DSI-2.
        # Without it no home-frame is ever written and the OTA boot health never marks a slot good.
        lines = (ROOT / "devices/rgds/layer/etc/eternalos/splash.conf").read_text().splitlines()
        self.assertEqual(lines[0].split()[0], "DSI-2")
        self.assertEqual(lines[1].split()[0], "DSI-1")

    def test_build_installs_the_profile(self):
        self.assertIn("devices/rgds/device.json", self.build.replace("$HERE/", ""))
        self.assertRegex(self.build, r"etc/eternalos/device\.json")
        self.assertIn("layer/install.sh", (ROOT / "devices/rgds/boot/build.sh").read_text())

    def test_system_keys_are_not_a_devpack_special_case(self):
        # shared image owns them for every device (tests/unit/test_image_buttons.py)
        self.assertNotIn("buttons.service", self.build)
        self.assertNotIn("HandlePowerKey", self.build)


class BacklightPair(unittest.TestCase):
    def mk(self, d, mx=1666, cur=833):
        os.makedirs(d)
        open(d + "/max_brightness", "w").write(str(mx))
        open(d + "/brightness", "w").write(str(cur))
        open(d + "/bl_power", "w").write("0")
        return d

    def test_set_writes_every_panel_and_get_reads_the_first(self):
        with tempfile.TemporaryDirectory() as t:
            a, b = self.mk(t + "/a"), self.mk(t + "/b", cur=100)
            bl = SysfsBacklight([a, b])
            self.assertEqual(bl.get(), 50)
            bl.set(25)
            self.assertEqual(open(a + "/brightness").read(), open(b + "/brightness").read())
            self.assertEqual(open(a + "/brightness").read(), str(round(1666 * 25 / 100)))

    def test_panel_power_goes_to_every_panel(self):
        with tempfile.TemporaryDirectory() as t:
            a, b = self.mk(t + "/a"), self.mk(t + "/b")
            bl = SysfsBacklight([a, b]); bl.panel(False)
            self.assertEqual([open(x + "/bl_power").read() for x in (a, b)], ["4", "4"])
            bl.panel(True)
            self.assertEqual([open(x + "/bl_power").read() for x in (a, b)], ["0", "0"])

    def test_missing_panel_node_never_raises(self):
        """qemu preflight R1/R2 2026-12-16: the profile names backlight nodes the guest lacks (or a panel not probed yet at boot);
        sysbridge's start-up set() raised FileNotFoundError and crash-looped. A missing node is remembered, like no backlight."""
        with tempfile.TemporaryDirectory() as t:
            gone = t + "/gone"
            bl = SysfsBacklight([gone])
            bl.set(40)
            self.assertEqual(bl.get(), 40)
            bl.panel(False)
            a = self.mk(t + "/a")
            half = SysfsBacklight([gone, a]); half.set(25)
            self.assertEqual(open(a + "/brightness").read(), str(round(1666 * 25 / 100)))  # the present panel still follows

    def test_one_path_and_none_still_work(self):
        with tempfile.TemporaryDirectory() as t:
            a = self.mk(t + "/a")
            bl = SysfsBacklight(a); bl.set(100)
            self.assertEqual(open(a + "/brightness").read(), "1666")
        self.assertEqual(SysfsBacklight(None).get(), 100)
        self.assertEqual(SysfsBacklight([]).get(), 100)


class RgdsDataRoots(unittest.TestCase):
    """E2E 2026-12-16: every Connect write (music, games, BIOS, theme) failed with "root directory missing": the card's data dirs were never
    created, the games root pointed at /home/kiosk/games (the game scan and eternalos-azahar use /storage/eternalos/games) and there was no themes block."""

    def test_games_and_screenshots_roots_match_what_the_device_uses(self):
        roots = profile()["usb_bridge"]["roots"]
        self.assertEqual(roots["games"]["path"], "/storage/eternalos/games")   # sysbridge GamesView(storage=/storage/eternalos) scans <storage>/games
        self.assertEqual(roots["screenshots"]["path"], "/storage/eternalos/screenshots")   # where screenshot.take writes

    def test_themes_block_makes_the_themes_api(self):
        from themes.api import from_profile
        p = profile()
        self.assertIsNotNone(from_profile(p))
        self.assertTrue(p["themes"]["library_dir"].startswith("/storage/eternalos/"))
        self.assertEqual(p["themes"]["azahar"], p["saves"]["roots"]["azahar"]["path"])

    def test_boot_roots_script_creates_every_root_that_lives_on_the_data_partition(self):
        import subprocess
        out = subprocess.run([sys.executable, "-I", str(ROOT / "devices/rgds/boot/roots-tmpfiles.py"), str(ROOT / "devices/rgds/device.json")],
                             capture_output=True, text=True, check=True).stdout.splitlines()
        want = {"/storage/eternalos/games", "/storage/eternalos/music", "/storage/eternalos/transfer", "/storage/eternalos/system",
                "/storage/eternalos/art", "/storage/eternalos/themes", "/storage/eternalos/screenshots", "/storage/eternalos/state", "/storage/eternalos"}
        self.assertEqual({l.split()[1] for l in out if l.startswith("d ")}, want)
        shots = [l for l in out if l.split()[1] == "/storage/eternalos/screenshots"][0].split()
        self.assertEqual(shots[3:5], ["kiosk", "kiosk"])   # grim runs as the kiosk user
        for need in ("/storage/eternalos", "/storage/eternalos/state"):
            st = [l for l in out if l.split()[1] == need][0].split()
            self.assertEqual(st[3:5], ["kiosk", "kiosk"], need)   # modelib/runtime make state/, run/, log/, saves/ under it as the session user   # e2e 2026-12-16: `eternalos-mode ds` runs as kiosk (run_mode_switch) and makes /storage/eternalos/{state,run,log,saves}/..; root-owned = PermissionError, no DS/DSi mode
        self.assertTrue(all(l.split()[2] == "0755" for l in out))

    def test_state_script_makes_the_states_root_after_the_bind(self):
        text = (ROOT / "devices/rgds/boot/eternalos-state.sh").read_text()
        self.assertRegex(text, r'mkdir -p "\$U/states"')
        self.assertLess(text.index('mount --bind "$D" "$U"'), text.index('mkdir -p "$U/states"'))

    def test_build_installs_the_roots_tmpfiles(self):
        self.assertIn("roots-tmpfiles.py", (ROOT / "devices/rgds/layer/install.sh").read_text())


if __name__ == "__main__":
    unittest.main()

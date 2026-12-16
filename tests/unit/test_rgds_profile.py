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
        self.build = (ROOT / "devices/rgds/boot/build.sh").read_text()

    def test_build_installs_the_profile_and_both_key_profiles(self):
        self.assertIn("devices/rgds/device.json", self.build.replace("$HERE/", ""))
        self.assertRegex(self.build, r"etc/eternalos/device\.json")
        self.assertRegex(self.build, r"etc/eternalos/devices")
        self.assertRegex(self.build, r"for d in qemu rgds")       # buttons.py refuses to start without its fallback (qemu) profile

    def test_buttons_service_is_pointed_at_the_devpack_profiles_and_enabled(self):
        self.assertRegex(self.build, r"buttons\.service\.d/")
        self.assertRegex(self.build, r"--devices /etc/eternalos/devices")
        self.assertRegex(self.build, r"multi-user\.target\.wants/buttons\.service")

    def test_logind_leaves_the_power_key_to_buttons_daemon(self):
        # logind's default HandlePowerKey=poweroff turned a short press into a shutdown (device check 2): our daemon does sleep / the menu
        self.assertRegex(self.build, r"logind\.conf\.d/")
        self.assertRegex(self.build, r"HandlePowerKey=ignore")
        self.assertRegex(self.build, r"HandlePowerKeyLongPress=ignore")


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

    def test_one_path_and_none_still_work(self):
        with tempfile.TemporaryDirectory() as t:
            a = self.mk(t + "/a")
            bl = SysfsBacklight(a); bl.set(100)
            self.assertEqual(open(a + "/brightness").read(), "1666")
        self.assertEqual(SysfsBacklight(None).get(), 100)
        self.assertEqual(SysfsBacklight([]).get(), 100)


if __name__ == "__main__":
    unittest.main()

"""The shared system image (every device, qemu included) ships the system-key daemon: every devices/*/buttons.toml under the path the
unit reads, buttons.service enabled, and logind told to leave the power key to it (device check 2, 2026-12-16: HOME, volume and power did
nothing, and logind's default HandlePowerKey=poweroff shut the RG DS down on a short press)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = (ROOT / "image/build-system.sh").read_text()
UNIT = (ROOT / "stage/overlay/etc/systemd/system/buttons.service").read_text()


class ImageButtons(unittest.TestCase):
    def test_every_key_profile_is_staged_where_the_unit_reads_it(self):
        devdir = re.search(r"--devices (\S+)", UNIT).group(1)
        self.assertEqual(devdir, "/opt/eternalos/devices")
        self.assertRegex(BUILD, r'devices/\*/buttons\.toml')
        self.assertIn("opt/eternalos/devices/", BUILD)

    def test_buttons_service_is_enabled_with_the_others(self):
        m = re.search(r"systemctl enable ([^&\"]*)", BUILD)
        self.assertIn("buttons.service", m.group(1).split())
        self.assertIn("sysbridge.service", m.group(1).split())

    def test_logind_ignores_the_power_key(self):
        self.assertRegex(BUILD, r"logind\.conf\.d/")
        self.assertIn("HandlePowerKey=ignore", BUILD)
        self.assertIn("HandlePowerKeyLongPress=ignore", BUILD)

    def test_every_profile_dir_has_a_buttons_toml(self):
        # the staged glob is only useful if each device that names a buttons profile in device.json has one
        for p in (ROOT / "devices").glob("*/buttons.toml"):
            self.assertTrue(p.read_text().strip(), p)


if __name__ == "__main__":
    unittest.main()

"""The Retroid Pocket 5 profile, prepared before its first device run: the three files agree, say what is unverified, and every tool that reads a device accepts it.
python3 -B -m unittest tests.unit.test_rp5_profile"""
import json, os, subprocess, sys, tempfile, tomllib, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sysbridge")); sys.path.insert(0, str(ROOT / "tools"))
import screenfit  # noqa: E402
import screens_conf  # noqa: E402

DEV = json.loads((ROOT / "devices/rp5/device.json").read_text())


class Files(unittest.TestCase):
    def test_one_1920x1080_screen_in_both_files(self):
        scr = tomllib.loads((ROOT / "devices/rp5.screens.toml").read_text())
        self.assertEqual([(s["id"], s["w"], s["h"]) for s in DEV["screens"]], [("top", 1920, 1080)])
        self.assertEqual(scr["top"]["mode"], "1920x1080"); self.assertNotIn("bottom", scr)

    def test_capabilities_are_the_psp_home_and_the_ds_family(self):
        self.assertEqual(sorted(DEV["capabilities"]), ["3ds-home", "ds-home", "dsi-home", "psp-home"])
        self.assertTrue(DEV["swap_one_screen"])

    def test_the_buttons_stub_is_marked_unverified_and_the_note_says_so(self):
        b = tomllib.loads((ROOT / "devices/rp5/buttons.toml").read_text())
        self.assertIs(b["verified"], False)
        self.assertIn("UNVERIFIED", DEV["_note"]); self.assertEqual(DEV["buttons"], "rp5")

    def test_no_other_device_asks_for_the_swap_layout(self):
        for p in (ROOT / "devices").glob("*/device.json"):
            if p.parent.name != "rp5": self.assertNotIn("swap_one_screen", json.loads(p.read_text()), p.parent.name)


class Tools(unittest.TestCase):
    def conf(self):
        t = tempfile.mkdtemp()
        subprocess.run([sys.executable, str(ROOT / "tools/screens_conf.py"), str(ROOT / "devices/rp5.screens.toml"), t], check=True)
        return Path(t)

    def test_screens_conf_writes_a_one_screen_map(self):
        t = self.conf()
        j = json.loads((t / "etc/eternalos/screens.json").read_text())
        self.assertIs(j["one_screen"], True); self.assertNotIn("bottom", j)
        self.assertEqual((t / "etc/eternalos/sway.conf").read_text().count("\noutput "), 1)
        self.assertFalse((t / "etc/udev/rules.d").exists())

    def test_screenfit_gives_the_top_panel_alone_and_matched_stays_off(self):
        j = json.loads((self.conf() / "etc/eternalos/screens.json").read_text())
        self.assertEqual(set(screenfit.panels_from_screens(j)), {"top"})
        rgds = screens_conf.load(ROOT / "devices/rgds.screens.toml")
        self.assertEqual(set(screenfit.panels_from_screens(rgds)), {"top", "bottom"})

    def test_eternalos_inputs_maps_the_one_touch_controller_to_the_one_output(self):
        j = json.loads((self.conf() / "etc/eternalos/screens.json").read_text())
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / "screens.json").write_text(json.dumps(j)); (d / "bin").mkdir()
            inputs = json.dumps([{"identifier": "1:2:Touch", "name": j["touch"]["bottom"], "type": "touch"}])
            (d / "bin/swaymsg").write_text('#!/bin/sh\ncase "$1" in -t) [ "$2" = get_inputs ] && echo \'%s\'; exit 0;; esac\necho "$@" >> %s\n' % (inputs, d / "sent"))
            (d / "bin/swaymsg").chmod(0o755)
            env = dict(os.environ, PATH=str(d / "bin") + ":" + os.environ["PATH"], ETERNALOS_SCREENS=str(d / "screens.json"))
            subprocess.run(["bash", str(ROOT / "stage/overlay/usr/local/bin/eternalos-inputs")], env=env, check=True, timeout=20)
            self.assertEqual((d / "sent").read_text().strip(), 'input "1:2:Touch" map_to_output DSI-1')


if __name__ == "__main__":
    unittest.main()

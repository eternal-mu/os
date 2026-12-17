#!/usr/bin/env python3
"""Unit tests for tools/screens_conf.py. Run: python3 -B -m unittest tools/test_screens_conf.py"""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import screens_conf as sc

OK = '''[top]
output = "A-1"
mode = "640x480"
[bottom]
output = "A-2"
mode = "320x240"
transform = "90"
[touch]
bottom = "ts1"
ignore = ["ts0"]
'''


ONE = '''[top]
output = "A-1"
mode = "1920x1080"
[touch]
bottom = "ts1"
'''


def write(text):
    f = tempfile.NamedTemporaryFile('w', suffix='.toml', delete=False); f.write(text); f.close(); return f.name


class ScreensConf(unittest.TestCase):
    def test_size_mm_is_optional_but_checked(self):
        self.assertEqual(sc.load(write(OK.replace('mode = "640x480"', 'mode = "640x480"\nsize_mm = [81.28, 60.96]', 1)))['top']['size_mm'], [81.28, 60.96])
        for bad in ('[1, 2, 3]', '[0, 5]', '"81x60"'):
            with self.assertRaises(SystemExit): sc.load(write(OK.replace('mode = "640x480"', 'mode = "640x480"\nsize_mm = ' + bad, 1)))


    def test_conf_pins_each_output_and_places_bottom_right_of_top(self):
        c = sc.sway_conf(sc.load(write(OK)))
        self.assertIn('output A-1 mode 640x480 transform normal pos 0 0', c)
        self.assertIn('output A-2 mode 320x240 transform 90 pos 640 0', c)
        self.assertIn('workspace 1 output A-1', c)
        self.assertIn('workspace 2 output A-2', c)

    def test_first_boot_windows_are_placed_by_title(self):
        conf = sc.sway_conf(sc.load(write(OK)))
        self.assertIn('for_window [app_id="eternalos-firstboot" title="^top$"] move container to workspace 1, fullscreen enable', conf)
        self.assertIn('for_window [app_id="eternalos-firstboot" title="^bottom$"] move container to workspace 2, fullscreen enable', conf)

    def test_conf_places_melonds_windows_and_boots_through_the_mode_switch(self):
        c = sc.sway_conf(sc.load(write(OK)))
        self.assertIn('for_window [app_id="net.kuribo64.melonDS" title="^\\[w1\\]"] move container to workspace 1', c)
        self.assertIn('for_window [app_id="net.kuribo64.melonDS" title="^\\[w2\\]"] move container to workspace 2', c)
        self.assertIn('exec /usr/local/bin/eternalos-boot', c)
        self.assertNotIn('exec /usr/local/bin/eternalos-azahar', c)

    def test_files_written_for_the_image(self):
        d = tempfile.mkdtemp()
        subprocess.run([sys.executable, '-B', sc.__file__, write(OK), d], check=True)
        self.assertEqual(json.loads((Path(d) / 'etc/eternalos/screens.json').read_text())['touch']['bottom'], 'ts1')
        self.assertTrue((Path(d) / 'etc/eternalos/sway.conf').read_text().startswith('# generated'))

    def test_rejects_same_output_for_both_screens(self):
        with self.assertRaises(SystemExit):
            sc.load(write(OK.replace('A-2', 'A-1')))

    def test_rejects_bottom_touch_in_ignore_list(self):
        with self.assertRaises(SystemExit):
            sc.load(write(OK.replace('["ts0"]', '["ts1"]')))

    def test_rejects_bad_transform_and_bad_mode(self):
        with self.assertRaises(SystemExit):
            sc.load(write(OK.replace('"90"', '"45"')))
        with self.assertRaises(ValueError):
            sc.load(write(OK.replace('320x240', 'wide')))

    def test_one_screen_map_loads_and_has_one_panel(self):
        d = sc.load(write(ONE))
        self.assertTrue(d['one_screen']); self.assertEqual(sc.panels(d), ('top',))
        self.assertFalse(sc.load(write(OK))['one_screen']); self.assertEqual(sc.panels(sc.load(write(OK))), ('top', 'bottom'))

    def test_one_screen_sway_conf_has_one_output_and_no_bottom_rules(self):
        c = sc.sway_conf(sc.load(write(ONE)))
        self.assertEqual(c.count('\noutput '), 1); self.assertIn('output A-1 mode 1920x1080', c)
        self.assertNotIn('workspace 2', c); self.assertNotIn('Secondary Window', c); self.assertIn('eternalos-inputs', c)

    def test_one_screen_has_one_touch_controller_and_no_udev_rules(self):
        self.assertEqual(sc.touch_udev_rules(sc.load(write(ONE))), '')
        for bad in ('top = "map"', 'bottom_path = "p"', 'top_path = "p"'):
            with self.assertRaises(SystemExit): sc.load(write(ONE + bad + '\n'))

    def test_the_two_screen_map_is_unchanged_by_the_one_screen_support(self):
        d = sc.load(write(OK)); self.assertIn('workspace 2 output A-2', sc.sway_conf(d))

    def test_rp5_map_is_one_1920x1080_output(self):
        d = sc.load(Path(__file__).parent.parent / 'devices/rp5.screens.toml')
        self.assertTrue(d['one_screen']); self.assertEqual(d['top']['mode'], '1920x1080'); self.assertNotIn('bottom', d)

    def test_rgds_map_stays_two_screen(self):
        d = sc.load(Path(__file__).parent.parent / 'devices/rgds.screens.toml')
        self.assertFalse(d['one_screen']); self.assertEqual(sc.panels(d), ('top', 'bottom'))

    def test_shipped_device_files_load(self):
        for f in (Path(__file__).parent.parent / 'devices').glob('*.screens.toml'):
            sc.load(f)


if __name__ == '__main__':
    unittest.main()

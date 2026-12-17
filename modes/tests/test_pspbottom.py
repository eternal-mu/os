"""The PSP home's lower screen (modes/common/pspbottom.py): the layout, the hit test, the touch reader that turns a tap in a zone into a control line for the patched
PPSSPP (`key cross`, `overlay toggle`).   python3 -m unittest modes.tests.test_pspbottom"""
import os, struct, sys, threading, time, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "common"))
import pspbottom as pb  # noqa: E402

SYN, KEY, ABS = 0, 1, 3
BTN_TOUCH, AX, AY, SLOT, MX, MY, TID = 0x14a, 0, 1, 0x2f, 0x35, 0x36, 0x39


def ev(t, c, v): return struct.pack("llHHi", 0, 0, t, c, v)


def tap(x, y, mt=True):
    """One finger down at (x, y) in device units, then up."""
    down = [ev(ABS, SLOT, 0), ev(ABS, TID, 1)] + ([ev(ABS, MX, x), ev(ABS, MY, y)] if mt else []) + [ev(ABS, AX, x), ev(ABS, AY, y), ev(KEY, BTN_TOUCH, 1), ev(SYN, 0, 0)]
    up = [ev(ABS, SLOT, 0), ev(ABS, TID, -1), ev(KEY, BTN_TOUCH, 0), ev(SYN, 0, 0)]
    return b"".join(down + up)


class Layout(unittest.TestCase):
    def test_every_button_the_xmb_needs_is_a_zone(self):
        acts = {z.action for z in pb.ZONES}
        for a in ("overlay", "key cross", "key circle", "key triangle", "key square", "key l", "key r", "key select", "key start"): self.assertIn(a, acts)

    def test_zones_are_inside_the_screen_do_not_overlap_and_are_finger_sized(self):
        for z in pb.ZONES:
            self.assertTrue(0 <= z.x0 < z.x1 <= 1 and 0 <= z.y0 < z.y1 <= 1, z.id)
            self.assertGreaterEqual(z.x1 - z.x0, 0.2, z.id); self.assertGreaterEqual(z.y1 - z.y0, 0.15, z.id)
        for i, a in enumerate(pb.ZONES):
            for b in pb.ZONES[i + 1:]: self.assertTrue(a.x1 <= b.x0 or b.x1 <= a.x0 or a.y1 <= b.y0 or b.y1 <= a.y0, (a.id, b.id))

    def test_ids_and_labels_are_unique_and_short(self):
        self.assertEqual(len({z.id for z in pb.ZONES}), len(pb.ZONES))
        for z in pb.ZONES: self.assertLessEqual(len(z.label), 8, z.label); self.assertEqual(z.label, z.label.upper())

    def test_labels_fit_their_zone_at_the_sizes_the_panel_draws(self):
        for w, h in ((640, 480), (320, 240), (800, 480)):
            for z, (x0, y0, x1, y1), scale, tx, ty in pb.label_layout(w, h):
                from games import pixfont
                self.assertLessEqual(tx + pixfont.text_width(z.label, scale), x1, (z.id, w, h)); self.assertGreaterEqual(tx, x0, (z.id, w, h))
                self.assertTrue(y0 <= ty and ty + 5 * scale <= y1, (z.id, w, h))

    def test_zone_at_finds_a_zone_and_nothing_in_a_gap(self):
        home = next(z for z in pb.ZONES if z.action == "overlay")
        self.assertIs(pb.zone_at((home.x0 + home.x1) / 2, (home.y0 + home.y1) / 2), home)
        self.assertIsNone(pb.zone_at(0.0, 0.0)); self.assertIsNone(pb.zone_at(1.0, 1.0)); self.assertIsNone(pb.zone_at(-0.1, 0.5)); self.assertIsNone(pb.zone_at(0.5, 1.5))

    def test_the_panel_is_a_png_of_the_screen_size(self):
        p = pb.panel_png(640, 480)
        self.assertEqual(p[:8], b"\x89PNG\r\n\x1a\n"); self.assertEqual(struct.unpack(">II", p[16:24]), (640, 480)); self.assertEqual(p, pb.panel_png(640, 480))

    def test_lines_are_the_control_verbs(self):
        z = {z.id: z for z in pb.ZONES}
        self.assertEqual(pb.line_for(z["home"]), "overlay toggle"); self.assertEqual(pb.line_for(z["ok"]), "key cross")


class Region(unittest.TestCase):
    OUT = [{"name": "DSI-1", "active": True, "rect": {"x": 640, "y": 0, "width": 640, "height": 480}}, {"name": "DSI-2", "active": True, "rect": {"x": 0, "y": 0, "width": 640, "height": 480}}]

    def test_the_second_output_by_x_is_the_lower_screen_like_the_classic_consoles_panel(self):
        r = pb.bottom_region(self.OUT)
        self.assertEqual((r["name"], r["fx0"], r["fx1"], r["fy0"], r["fy1"]), ("DSI-1", 0.5, 1.0, 0.0, 1.0)); self.assertEqual((r["w"], r["h"]), (640, 480))

    def test_one_screen_or_none_means_no_lower_screen(self):
        self.assertIsNone(pb.bottom_region(self.OUT[:1])); self.assertIsNone(pb.bottom_region([])); self.assertIsNone(pb.bottom_region([{"name": "x", "active": False}] * 2))

    def test_stacked_outputs_use_the_lower_one(self):
        r = pb.bottom_region([{"name": "A", "active": True, "rect": {"x": 0, "y": 0, "width": 640, "height": 480}}, {"name": "B", "active": True, "rect": {"x": 0, "y": 480, "width": 640, "height": 480}}])
        self.assertEqual((r["name"], r["fx0"], r["fx1"], r["fy0"], r["fy1"]), ("B", 0.0, 1.0, 0.5, 1.0))


class Reader(unittest.TestCase):
    RG = {"fx0": 0.5, "fx1": 1.0, "fy0": 0.0, "fy1": 1.0}

    def touch(self, region=None): return pb.Touch((0, 1279), (0, 479), region or self.RG)

    def feed(self, t, data):
        out = []
        for _, typ, code, val in pb.parse_events(data): out += t.feed(typ, code, val)
        return out

    def test_parse_events_reads_whole_records_only(self):
        d = ev(ABS, MX, 5) + ev(SYN, 0, 0)
        self.assertEqual([e[1:] for e in pb.parse_events(d)], [(ABS, MX, 5), (SYN, 0, 0)]); self.assertEqual(len(pb.parse_events(d + b"\x01\x02")), 2)

    def test_a_tap_on_the_home_zone_of_the_lower_screen_toggles_the_overlay(self):
        home = next(z for z in pb.ZONES if z.action == "overlay"); fx = (home.x0 + home.x1) / 2; fy = (home.y0 + home.y1) / 2
        x, y = int(640 + fx * 640), int(fy * 479)
        self.assertEqual(self.feed(self.touch(), tap(x, y)), ["overlay toggle"])

    def test_every_zone_taps_its_own_line_and_a_plain_single_touch_screen_works_too(self):
        t = self.touch()
        for z in pb.ZONES:
            x, y = int(640 + (z.x0 + z.x1) / 2 * 640), int((z.y0 + z.y1) / 2 * 479)
            for mt in (True, False): self.assertEqual(self.feed(t, tap(x, y, mt)), [pb.line_for(z)], z.id)

    def test_a_tap_on_the_other_screen_does_nothing(self):
        self.assertEqual(self.feed(self.touch(), tap(320, 240)), []); self.assertEqual(self.feed(self.touch(), tap(100, 20)), [])

    def test_a_tap_in_a_gap_does_nothing(self):
        self.assertEqual(self.feed(self.touch(), tap(640, 0)), [])

    def test_a_held_finger_fires_once_and_a_drag_does_not_fire_again(self):
        ok = next(z for z in pb.ZONES if z.id == "ok"); x, y = int(640 + (ok.x0 + ok.x1) / 2 * 640), int((ok.y0 + ok.y1) / 2 * 479)
        t = self.touch()
        d = b"".join([ev(ABS, SLOT, 0), ev(ABS, TID, 1), ev(ABS, MX, x), ev(ABS, MY, y), ev(KEY, BTN_TOUCH, 1), ev(SYN, 0, 0), ev(ABS, MX, x + 3), ev(SYN, 0, 0), ev(ABS, MX, x + 6), ev(SYN, 0, 0)])
        self.assertEqual(self.feed(t, d), ["key cross"])
        self.assertEqual(self.feed(t, ev(ABS, TID, -1) + ev(KEY, BTN_TOUCH, 0) + ev(SYN, 0, 0)), [])
        self.assertEqual(self.feed(t, tap(x, y)), ["key cross"])       # a second tap fires again

    def test_junk_events_and_wild_values_never_raise(self):
        t = self.touch()
        self.assertEqual(self.feed(t, ev(ABS, MX, -5) + ev(ABS, MY, 10**6) + ev(KEY, BTN_TOUCH, 1) + ev(SYN, 0, 0) + ev(9, 9, 9)), [])

    def test_a_region_needs_both_fractions(self):
        t = pb.Touch((0, 639), (0, 479), {"fx0": 0.0, "fx1": 1.0, "fy0": 0.5, "fy1": 1.0})    # stacked: the lower half
        ok = next(z for z in pb.ZONES if z.id == "ok")
        self.assertEqual(self.feed(t, tap(int((ok.x0 + ok.x1) / 2 * 639), int(240 + (ok.y0 + ok.y1) / 2 * 239))), ["key cross"]); self.assertEqual(self.feed(t, tap(int((ok.x0 + ok.x1) / 2 * 639), 100)), [])


class Devices(unittest.TestCase):
    PROC = ("I: Bus=0018 Vendor=0416 Product=038f Version=0100\nN: Name=\"Goodix Capacitive TouchScreen x2\"\nH: Handlers=mouse0 event7\n\n"
            "I: Bus=0019 Vendor=0001 Product=0001 Version=0100\nN: Name=\"gpio-keys-control\"\nH: Handlers=kbd event3\n\n")

    def test_the_device_is_found_by_the_profile_name(self):
        self.assertEqual(pb.find_device(self.PROC, "Goodix Capacitive TouchScreen x2"), "/dev/input/event7")
        self.assertIsNone(pb.find_device(self.PROC, "Nope")); self.assertIsNone(pb.find_device("", "x")); self.assertIsNone(pb.find_device(self.PROC, ""))


class TwoControllers(unittest.TestCase):
    """The RG DS has two controllers with the same name; tools/screens_conf.py tells them apart by I2C path (touch.bottom_path)."""
    PROC = ("I: Bus=0018\nN: Name=\"Goodix Capacitive TouchScreen\"\nS: Sysfs=/devices/platform/fe5c0000.i2c/i2c-3/3-0014/input/input4\nH: Handlers=mouse0 event4\n\n"
            "I: Bus=0018\nN: Name=\"Goodix Capacitive TouchScreen\"\nS: Sysfs=/devices/platform/fe5e0000.i2c/i2c-5/5-0014/input/input5\nH: Handlers=mouse1 event5\n\n")

    def test_the_path_picks_the_bottom_controller(self):
        self.assertEqual(pb.find_device(self.PROC, "Goodix Capacitive TouchScreen", "platform-fe5e0000.i2c"), "/dev/input/event5")
        self.assertEqual(pb.find_device(self.PROC, "Goodix Capacitive TouchScreen", "platform-fe5c0000.i2c"), "/dev/input/event4")
        self.assertIsNone(pb.find_device(self.PROC, "Goodix Capacitive TouchScreen", "platform-deadbeef.i2c"))      # a path that matches none: never guess

    def test_the_output_name_picks_the_lower_screen(self):
        out = [{"name": "DSI-2", "active": True, "rect": {"x": 0, "y": 0, "width": 640, "height": 480}}, {"name": "DSI-1", "active": True, "rect": {"x": 640, "y": 0, "width": 640, "height": 480}}]
        self.assertEqual(pb.bottom_region(out, "DSI-1")["name"], "DSI-1"); self.assertEqual(pb.bottom_region(out, "DSI-2")["fx1"], 0.5)
        self.assertEqual(pb.bottom_region(out, "nope")["name"], "DSI-1")      # an unknown name falls back to the second screen

    def test_a_controller_of_its_own_covers_only_its_screen(self):
        self.assertEqual(pb.own_region(), {"fx0": 0.0, "fx1": 1.0, "fy0": 0.0, "fy1": 1.0})


class Plan(unittest.TestCase):
    OUT = [{"name": "DSI-2", "active": True, "rect": {"x": 0, "y": 0, "width": 640, "height": 480}}, {"name": "DSI-1", "active": True, "rect": {"x": 640, "y": 0, "width": 640, "height": 480}}]
    SCR = {"bottom": {"output": "DSI-1"}, "top": {"output": "DSI-2"}, "touch": {"bottom": "Goodix Capacitive TouchScreen", "bottom_path": "platform-fe5e0000.i2c", "top_path": "platform-fe5c0000.i2c"}}

    def test_two_controllers_each_covers_its_own_screen(self):
        p = pb.plan(self.SCR, self.OUT)
        self.assertEqual((p["name"], p["path"], p["output"], p["region"]), ("Goodix Capacitive TouchScreen", "platform-fe5e0000.i2c", "DSI-1", pb.own_region()))

    def test_one_controller_for_both_screens_uses_the_lower_screens_share(self):
        scr = {"bottom": {"output": "DSI-1"}, "touch": {"bottom": "ts"}}
        p = pb.plan(scr, self.OUT); self.assertIsNone(p["path"]); self.assertEqual((p["region"]["fx0"], p["region"]["fx1"]), (0.5, 1.0))

    def test_nothing_to_do_without_a_lower_screen_or_a_touch_name(self):
        self.assertIsNone(pb.plan(self.SCR, self.OUT[:1])); self.assertIsNone(pb.plan({}, self.OUT)); self.assertIsNone(pb.plan(None, None))
        self.assertIsNone(pb.plan({"touch": {}}, self.OUT))


class Runner(unittest.TestCase):
    def test_taps_on_a_pipe_become_control_lines_and_stopping_ends_the_thread(self):
        r, w = os.pipe(); sent = []
        b = pb.Bottom(r, pb.Touch((0, 1279), (0, 479), {"fx0": 0.5, "fx1": 1.0, "fy0": 0.0, "fy1": 1.0}), sent.append)
        b.start()
        ok = next(z for z in pb.ZONES if z.id == "ok")
        os.write(w, tap(int(640 + (ok.x0 + ok.x1) / 2 * 640), int((ok.y0 + ok.y1) / 2 * 479)))
        t = time.time() + 3
        while not sent and time.time() < t: time.sleep(0.02)
        b.stop(); os.close(w)
        self.assertEqual(sent, ["key cross"]); self.assertFalse(b.thread.is_alive())

    def test_a_send_that_fails_does_not_end_the_reader(self):
        r, w = os.pipe(); n = []
        def boom(line): n.append(line); raise OSError("no socket")
        b = pb.Bottom(r, pb.Touch((0, 1279), (0, 479), {"fx0": 0.5, "fx1": 1.0, "fy0": 0.0, "fy1": 1.0}), boom); b.start()
        ok = next(z for z in pb.ZONES if z.id == "ok"); d = tap(int(640 + (ok.x0 + ok.x1) / 2 * 640), int((ok.y0 + ok.y1) / 2 * 479))
        os.write(w, d); os.write(w, d)
        t = time.time() + 3
        while len(n) < 2 and time.time() < t: time.sleep(0.02)
        b.stop(); os.close(w); self.assertEqual(len(n), 2)


if __name__ == "__main__":
    unittest.main()

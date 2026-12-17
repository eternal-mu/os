"""sysbridge lid: found by the SW_LID capability (not by name), read from a fake evdev stream, reported in power.status."""
import os, struct, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
import lid  # noqa: E402


def ev(typ, code, val):
    return struct.pack(lid.EVFMT, 0, 0, typ, code, val)


class Cap(unittest.TestCase):
    def test_words(self):
        self.assertTrue(lid.has_lid_cap("1\n"))
        self.assertTrue(lid.has_lid_cap("0 3\n"))        # two words: the last is the low one
        self.assertFalse(lid.has_lid_cap("1 0\n"))
        self.assertFalse(lid.has_lid_cap("0\n"))
        self.assertFalse(lid.has_lid_cap(""))
        self.assertFalse(lid.has_lid_cap("zz"))

    def test_find_by_capability_not_name(self):
        with tempfile.TemporaryDirectory() as d:
            for n, sw in (("event0", "0"), ("event3", "1"), ("event7", "1")):
                os.makedirs(f"{d}/class/input/{n}/device/capabilities")
                open(f"{d}/class/input/{n}/device/capabilities/sw", "w").write(sw + "\n")
                open(f"{d}/class/input/{n}/device/name", "w").write("gpio-keys-hall" if n == "event0" else "other")
            self.assertEqual(lid.find_lid_node(d, "/dev/input"), "/dev/input/event3")
        self.assertIsNone(lid.find_lid_node("/nonexistent"))


class Stream(unittest.TestCase):
    def mk(self, initial=False, path="/dev/input/event3"):
        r, w = os.pipe()
        os.set_blocking(r, False)
        self.addCleanup(os.close, w)
        sw = lid.LidSwitch(finder=lambda: path, opener=lambda p: r, initial=lambda fd: initial)
        self.addCleanup(lambda: os.close(r) if sw.fd is not None else None)
        return sw, w

    def test_events(self):
        sw, w = self.mk()
        self.assertEqual(sw.status(), {"lid": False})
        os.write(w, ev(0, 0, 0) + ev(lid.EV_SW, lid.SW_LID, 1) + ev(0, 0, 0))
        self.assertEqual(sw.status(), {"lid": True})
        os.write(w, ev(1, 30, 1) + ev(lid.EV_SW, 4, 1))   # other key / other switch: ignored
        self.assertEqual(sw.status(), {"lid": True})
        os.write(w, ev(lid.EV_SW, lid.SW_LID, 0))
        self.assertEqual(sw.status(), {"lid": False})
        os.write(w, ev(lid.EV_SW, lid.SW_LID, 1) + ev(lid.EV_SW, lid.SW_LID, 0) + ev(lid.EV_SW, lid.SW_LID, 1))
        self.assertEqual(sw.status(), {"lid": True})     # the last event wins

    def test_closed_at_start_and_partial_record(self):
        sw, w = self.mk(initial=True)
        self.assertEqual(sw.status(), {"lid": True})
        self.assertEqual(len(lid.parse_events(ev(lid.EV_SW, 0, 0) + b"\0\0\0")), 1)

    def test_no_switch(self):
        self.assertEqual(lid.LidSwitch(finder=lambda: None).status(), {})

    def test_power_status(self):
        import sysbridge as sb
        from hw import FakeBattery
        sw, w = self.mk()
        b = sb.Bridge.__new__(sb.Bridge)
        b.battery, b.lid = FakeBattery(80), sw
        os.write(w, ev(lid.EV_SW, lid.SW_LID, 1))
        st = {**b.battery.status(), **b.lid.status()}
        self.assertTrue(st["lid"] and st["percent"] == 80)


if __name__ == "__main__":
    unittest.main()

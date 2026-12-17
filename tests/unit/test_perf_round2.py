"""docs/performance.md round 2 (proposals 5.2, 5.3, 5.5-5.8): the cheaper polling paths. One class per item."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "sysbridge"))
from backends import FakeWifi  # noqa: E402
from store import Store  # noqa: E402
from sysbridge import Bridge  # noqa: E402


class SettingsRev(unittest.TestCase):
    """5.2: Azahar's NetBridge polls `settings.rev` (an in-memory read) and fetches `settings.all` only when it moved."""

    def bridge(self):
        return Bridge(FakeWifi({}), store=Store(None))

    def test_rev_starts_at_a_number_and_every_set_bumps_it(self):
        b = self.bridge()
        r0 = b.handle({"cmd": "settings.rev"})["rev"]
        self.assertIsInstance(r0, int)
        b.handle({"cmd": "settings.set", "key": "audio.volume", "value": 33})
        r1 = b.handle({"cmd": "settings.rev"})["rev"]
        self.assertGreater(r1, r0)
        b.handle({"cmd": "settings.set", "key": "audio.volume", "value": 34})
        self.assertGreater(b.handle({"cmd": "settings.rev"})["rev"], r1)

    def test_a_rejected_set_does_not_bump_it(self):
        b = self.bridge()
        r0 = b.handle({"cmd": "settings.rev"})["rev"]
        with self.assertRaises(ValueError):
            b.handle({"cmd": "settings.set", "key": "audio.volume", "value": 9999})
        self.assertEqual(b.handle({"cmd": "settings.rev"})["rev"], r0)

    def test_reads_do_not_bump_it(self):
        b = self.bridge()
        r0 = b.handle({"cmd": "settings.rev"})["rev"]
        b.handle({"cmd": "settings.all"}); b.handle({"cmd": "settings.get", "key": "audio.volume"})
        self.assertEqual(b.handle({"cmd": "settings.rev"})["rev"], r0)

    def test_settings_all_carries_the_rev_it_was_read_at(self):
        b = self.bridge()
        b.handle({"cmd": "settings.set", "key": "audio.volume", "value": 21})
        res = b.handle({"cmd": "settings.all"})
        self.assertEqual(res["rev"], b.handle({"cmd": "settings.rev"})["rev"])
        self.assertEqual(res["values"]["audio.volume"], 21)


import struct  # noqa: E402
import time  # noqa: E402
from unittest import mock  # noqa: E402

import audio  # noqa: E402
import localplay  # noqa: E402
import motion  # noqa: E402

EV_SYN, EV_KEY, EV_SW = 0, 1, 5


def ev(t, code, value):
    return struct.pack("llHHi", 0, 0, t, code, value)


class JackEvents(unittest.TestCase):
    """5.5: the audio thread blocks on the evdev fd for EV_SW (a plug or unplug) instead of reading the switch every 0.3 s."""

    def jack(self):
        r, w = os.pipe()
        os.set_blocking(r, False)
        j = audio.EvdevJack(path="/dev/null")
        j._fd = r
        self.addCleanup(os.close, r); self.addCleanup(os.close, w)
        return j, w

    def test_an_sw_event_wakes_the_wait_at_once(self):
        j, w = self.jack()
        os.write(w, ev(EV_SW, 2, 1) + ev(EV_SYN, 0, 0))
        t0 = time.monotonic()
        self.assertTrue(j.wait(0.3, 5.0))
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_the_events_are_drained(self):
        j, w = self.jack()
        os.write(w, ev(EV_SW, 2, 1) + ev(EV_SYN, 0, 0))
        j.wait(0.3, 5.0)
        self.assertFalse(j.wait(0.3, 0.05))      # nothing left to read: waits out its (short) event timeout

    def test_other_events_do_not_wake_the_caller(self):
        j, w = self.jack()
        os.write(w, ev(EV_KEY, 30, 1) + ev(EV_SYN, 0, 0))
        self.assertFalse(j.wait(0.3, 0.05))

    def test_the_wait_is_the_event_timeout_not_the_poll_interval_when_the_node_is_open(self):
        j, _ = self.jack()
        t0 = time.monotonic()
        j.wait(5.0, 0.1)
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_a_missing_node_falls_back_to_the_poll_sleep(self):
        slept = []
        j = audio.EvdevJack(path="/nonexistent/event9", sleep=slept.append)
        self.assertIsNone(j.read())
        self.assertFalse(j.wait(0.3, 30.0))
        self.assertEqual(slept, [0.3])

    def test_a_dead_descriptor_is_closed_and_falls_back(self):
        slept = []
        r, w = os.pipe()
        os.close(w)                                # EOF: read returns b"" (a node that went away)
        j = audio.EvdevJack(path="/dev/null", sleep=slept.append)
        j._fd = r
        j.wait(0.3, 30.0)
        self.assertIsNone(j._fd)

    def test_audio_loop_waits_on_the_jack_and_falls_back_for_jacks_without_wait(self):
        class Fake:
            def __init__(self): self.calls = []
            def read(self): return False
            def wait(self, poll, event): self.calls.append((poll, event))
        a = audio.Audio.__new__(audio.Audio)
        a.jack = Fake()
        a.wait_change(0.3, 30.0)
        self.assertEqual(a.jack.calls, [(0.3, 30.0)])
        a.jack = audio.FakeJack()
        with mock.patch.object(audio.time, "sleep") as sl:
            a.wait_change(0.3, 30.0)
        sl.assert_called_once_with(0.3)


class IdleWaits(unittest.TestCase):
    """5.5: localplay and motion wake four times a second for nothing while their setting is off; once a second is enough (a UDP packet still wakes them)."""

    def test_localplay_idle_wait_is_a_second_while_the_setting_is_off(self):
        waits = []

        class Ev:
            def __init__(self): self.n = 0
            def is_set(self): return self.n > 0
            def wait(self, t): waits.append(t); self.n += 1
            def set(self): self.n = 1

        class Lp:
            def tick(self): pass
            def enabled(self): return False
        s = localplay.Service(Lp(), bind=("127.0.0.1", 0), targets=[])
        s._stop_ev = Ev()
        s._run()
        self.assertEqual(waits, [1.0])
        self.assertEqual(s.poll, 0.25)             # the active cadence is unchanged

    def test_localplay_active_poll_is_unchanged(self):
        s = localplay.Service(object(), poll=0.02)
        self.assertEqual(s.poll, 0.02)
        self.assertEqual(s.idle_poll, 0.08)         # four times the active poll: 0.25 -> 1 s by default

    def test_motion_idle_select_is_a_second(self):
        waits = []
        svc = motion.MotionService(imu=None, enabled=lambda: False, port=0, host="127.0.0.1")
        svc.sock = mock.Mock()

        def sel(r, w, x, t):
            waits.append(t); svc.stop_flag.set(); return ([], [], [])
        with mock.patch.object(motion.select, "select", side_effect=sel):
            svc._loop()
        self.assertEqual(waits, [1.0])


if __name__ == "__main__":
    unittest.main()

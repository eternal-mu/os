"""docs/performance.md: the idle cost of sysbridge's polling. Measured on the RG DS (HOME idle): nmcli costs ~78 ms of CPU per call and sysbridge forked
~2.5 of them a second (the emulator asks wifi.status every second, a background scan ran every 6 s with --rescan yes, driving the SDIO radio ~85% of
the time); EvdevJack.read opened the evdev node on every poll (~6 ms CPU each). These tests pin the cheaper behaviour."""
import os
import socket
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
import audio  # noqa: E402
import dev  # noqa: E402
from backends import FakeWifi, NMWifi  # noqa: E402
from sysbridge import Bridge  # noqa: E402
from test_sysbridge import FakeNmcli  # noqa: E402


def nm_cmds(f, *prefix):
    return [c for c in f.cmds if c[0] == "nmcli" and c[1:1 + len(prefix)] == list(prefix)]


class Clk:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t


class NmcliForks(unittest.TestCase):
    def test_the_wifi_interface_is_looked_up_once(self):
        f = FakeNmcli(); w = NMWifi(f)
        for _ in range(3):
            w.scan()
        self.assertEqual(len(nm_cmds(f, "-t", "-f", "DEVICE,TYPE")), 1)

    def test_a_failed_interface_lookup_is_retried(self):
        calls = []
        def run(cmd, timeout=60):
            calls.append(cmd)
            return (0, "eth0:ethernet\n", "") if cmd[:4] == ["nmcli", "-t", "-f", "DEVICE,TYPE"] else (0, "", "")
        w = NMWifi(run)
        for _ in range(2):
            with self.assertRaises(Exception):
                w._if()
        self.assertEqual(len([c for c in calls if c[:4] == ["nmcli", "-t", "-f", "DEVICE,TYPE"]]), 2)

    def test_status_is_answered_from_a_short_cache(self):
        f = FakeNmcli(); clk = Clk(); w = NMWifi(f, clock=clk)
        w.status(); n = len(f.cmds)
        clk.t += 1.0
        w.status()
        self.assertEqual(len(f.cmds), n)          # a second poll inside the TTL forks nothing
        clk.t += NMWifi.STATUS_TTL
        w.status()
        self.assertGreater(len(f.cmds), n)        # past the TTL it asks again

    def test_status_cache_is_dropped_by_anything_that_changes_the_link(self):
        for act in (lambda w: w.connect(1), lambda w: w.disconnect(), lambda w: w.set_enabled(False), lambda w: w.slot_set(1, "x", "open", ""),
                    lambda w: w.slot_delete(1)):
            f = FakeNmcli(); clk = Clk(); w = NMWifi(f, clock=clk)
            w.status(); act(w); n = len(f.cmds)
            w.status()
            self.assertGreater(len(f.cmds), n)

    def test_status_cache_returns_a_copy(self):
        w = NMWifi(FakeNmcli(), clock=Clk())
        w.status()["ssid"] = "mutated"
        self.assertNotEqual(w.status().get("ssid"), "mutated")


class BackgroundScan(unittest.TestCase):
    def make(self, **kw):
        clk = Clk()
        b = Bridge(FakeWifi({"A": {"security": "open", "signal": 50}}), **kw)
        b.now = clk
        return b, clk

    def test_idle_delay_is_long_without_readers(self):
        b, _ = self.make()
        self.assertGreaterEqual(b.scan_delay(6.0), 60.0)

    def test_a_reader_makes_the_scan_fast_for_a_while_then_idle_again(self):
        b, clk = self.make()
        b.handle({"cmd": "wifi.scan"})
        self.assertEqual(b.scan_delay(6.0), 6.0)
        clk.t += Bridge.SCAN_ACTIVE_FOR + 1
        self.assertGreaterEqual(b.scan_delay(6.0), 60.0)

    def test_a_read_wakes_an_idle_scan_loop(self):
        b, _ = self.make()
        self.assertFalse(b._scan_wake.is_set())
        b.handle({"cmd": "wifi.scan"})
        self.assertTrue(b._scan_wake.is_set())


    def test_reads_while_active_do_not_hurry_the_loop(self):
        b, _ = self.make()
        b.handle({"cmd": "wifi.scan"})
        b._scan_wake.clear()
        b.handle({"cmd": "wifi.scan"})
        self.assertFalse(b._scan_wake.is_set())


class IfaceAddr(unittest.TestCase):
    def test_loopback_is_read_without_forking(self):
        with mock.patch.object(dev.subprocess, "run", side_effect=AssertionError("forked")):
            self.assertEqual(dev.iface_addr("lo"), "127.0.0.1")

    def test_a_missing_interface_is_none_without_forking(self):
        with mock.patch.object(dev.subprocess, "run", side_effect=AssertionError("forked")):
            self.assertIsNone(dev.iface_addr("nonexist0"))


class JackFd(unittest.TestCase):
    def test_the_node_is_opened_once_not_every_poll(self):
        with tempfile.TemporaryDirectory() as t:
            node = os.path.join(t, "event0"); open(node, "w").close()
            j = audio.EvdevJack(path=node)
            opens = []
            real = os.open
            with mock.patch.object(audio.os, "open", side_effect=lambda *a, **k: opens.append(a) or real(*a, **k)), mock.patch.object(audio.fcntl, "ioctl"):
                for _ in range(10):
                    j.read()
            self.assertEqual(len(opens), 1)

    def test_a_failing_ioctl_closes_and_reopens(self):
        with tempfile.TemporaryDirectory() as t:
            node = os.path.join(t, "event0"); open(node, "w").close()   # a plain file: the ioctl fails
            j = audio.EvdevJack(path=node)
            self.assertIsNone(j.read())
            self.assertIsNone(j._fd)


if __name__ == "__main__":
    unittest.main()

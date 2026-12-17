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
sys.path.insert(0, HERE)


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


from backends import NMWifi  # noqa: E402
from test_sysbridge import FakeNmcli  # noqa: E402


def make_net(root, ifname="wlan0", state="up"):
    d = os.path.join(root, ifname)
    os.makedirs(d)
    open(os.path.join(d, "operstate"), "w").write(state + "\n")
    return root


class LinkedAwareScan(unittest.TestCase):
    """5.7: while the link is up and associated, the idle 120 s rescan is skipped (an off-channel scan costs online-play latency); a wifi.scan read still forces one."""

    def test_link_up_reads_operstate_without_forking(self):
        for state, want in (("up", True), ("down", False), ("dormant", False), ("unknown", False), ("lowerlayerdown", False)):
            with tempfile.TemporaryDirectory() as t:
                f = FakeNmcli()
                w = NMWifi(f, ifname="wlan0", net_dir=make_net(t, state=state))
                self.assertEqual(w.link_up(), want, state)
                self.assertEqual(f.cmds, [])

    def test_link_up_is_false_without_an_interface_or_node(self):
        with tempfile.TemporaryDirectory() as t:
            f = FakeNmcli()
            self.assertFalse(NMWifi(f, net_dir=t).link_up())                       # interface not looked up yet: no fork to find it
            self.assertFalse(NMWifi(f, ifname="wlan0", net_dir=t).link_up())      # no operstate file
            self.assertEqual(f.cmds, [])

    def bridge(self, linked):
        class W(FakeWifi):
            scans = 0
            def scan(self, rescan=False):
                W.scans += 1
                return super().scan(rescan)
            def link_up(self): return linked
        b = Bridge(W({"A": {"security": "open", "signal": 50}}))
        t = [1000.0]
        b.now = lambda: t[0]
        return b, W, t

    def test_idle_and_linked_skips_the_rescan(self):
        b, W, _ = self.bridge(linked=True)
        self.assertFalse(b.scan_once(6.0))
        self.assertEqual(W.scans, 0)

    def test_idle_and_not_linked_still_rescans(self):
        b, W, _ = self.bridge(linked=False)
        self.assertTrue(b.scan_once(6.0))
        self.assertEqual(W.scans, 1)

    def test_a_scan_read_forces_the_rescan_even_when_linked(self):
        b, W, t = self.bridge(linked=True)
        b.handle({"cmd": "wifi.scan"})                       # cache empty: answered by a direct scan
        n = W.scans
        self.assertTrue(b.scan_once(6.0))                    # the woken loop: a reader is active, so scan
        self.assertEqual(W.scans, n + 1)
        t[0] += Bridge.SCAN_ACTIVE_FOR + 1                   # the reader is gone: linked and idle again
        self.assertFalse(b.scan_once(6.0))

    def test_a_backend_without_link_up_is_treated_as_not_linked(self):
        b = Bridge(FakeWifi({"A": {"security": "open", "signal": 50}}))
        self.assertTrue(b.scan_once(6.0))


def rfkill_tree(root, entries):
    """entries: {name: (type, soft, hard)}"""
    for name, (typ, soft, hard) in entries.items():
        d = os.path.join(root, name)
        os.makedirs(d)
        for fn, v in (("type", typ), ("soft", soft), ("hard", hard)):
            open(os.path.join(d, fn), "w").write(v + "\n")
    return root


class RfkillFromSysfs(unittest.TestCase):
    """5.8: the Wi-Fi radio's block state is read from /sys/class/rfkill, not by forking `rfkill` on every status and scan."""

    def wifi(self, root, ifname=None):
        f = FakeNmcli()
        return NMWifi(f, ifname=ifname, rfkill_dir=root), f

    def test_unblocked_blocked_soft_and_hard(self):
        cases = {"unblocked": ("0", "0", False), "soft": ("1", "0", True), "hard": ("0", "1", True), "both": ("1", "1", True)}
        for name, (soft, hard, want) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as t:
                w, f = self.wifi(rfkill_tree(t, {"rfkill0": ("wlan", soft, hard)}))
                self.assertEqual(w._blocked(), want)
                self.assertEqual([c for c in f.cmds if c[0] == "rfkill"], [])

    def test_only_wlan_radios_count(self):
        with tempfile.TemporaryDirectory() as t:
            w, _ = self.wifi(rfkill_tree(t, {"rfkill0": ("bluetooth", "1", "0"), "rfkill1": ("wlan", "0", "0")}))
            self.assertFalse(w._blocked())

    def test_no_wlan_radio_is_not_blocked(self):
        with tempfile.TemporaryDirectory() as t:
            w, _ = self.wifi(rfkill_tree(t, {"rfkill0": ("bluetooth", "1", "0")}))
            self.assertFalse(w._blocked())

    def test_missing_directory_falls_back_to_the_rfkill_command(self):
        w, f = self.wifi("/nonexistent/rfkill")
        self.assertFalse(w._blocked())
        self.assertTrue([c for c in f.cmds if c[0] == "rfkill"])

    def test_the_interface_own_radio_is_the_one_checked(self):
        with tempfile.TemporaryDirectory() as t, tempfile.TemporaryDirectory() as n:
            root = rfkill_tree(t, {"rfkill0": ("wlan", "1", "0"), "rfkill3": ("wlan", "0", "0")})
            os.makedirs(os.path.join(n, "wlan0", "phy80211", "rfkill3"))
            w = NMWifi(FakeNmcli(), ifname="wlan0", rfkill_dir=root, net_dir=n)
            self.assertFalse(w._blocked())            # rfkill0 is another radio's: only wlan0's own (rfkill3) counts

    def test_status_forks_no_rfkill(self):
        with tempfile.TemporaryDirectory() as t:
            w, f = self.wifi(rfkill_tree(t, {"rfkill0": ("wlan", "0", "0")}))
            w.status(); w.scan()
            self.assertEqual([c for c in f.cmds if c[0] == "rfkill"], [])

    def test_sysbridge_main_uses_the_sysfs_reader(self):
        src = open(os.path.join(ROOT, "sysbridge", "sysbridge.py")).read()
        self.assertRegex(src, r"NMWifi\(rfkill_dir=")


import io  # noqa: E402
import subprocess  # noqa: E402
import tarfile  # noqa: E402

sys.path.insert(0, ROOT)
from ota import publish  # noqa: E402


class DevTools(unittest.TestCase):
    """D9: perf (py-spy is not in Debian 13) ships in a dev build of the system image only (DEV_TOOLS=1 image/build-system.sh -> system-<arch>-dev.img);
    the release guard refuses any image that holds it."""

    def tar(self, names):
        f = tempfile.NamedTemporaryFile(suffix=".tar", delete=False)
        self.addCleanup(os.unlink, f.name)
        with tarfile.open(f.name, "w") as t:
            for n in names:
                i = tarfile.TarInfo(n); i.size = 1
                t.addfile(i, io.BytesIO(b"x"))
        return f.name

    def test_release_check_refuses_perf_and_py_spy(self):
        for n in ("usr/bin/perf", "./usr/bin/perf", "usr/bin/py-spy", "usr/local/bin/py-spy", "usr/libexec/perf-core/perf"):
            probs = publish.check_artifact(self.tar(["usr/bin/true", n]))
            self.assertTrue(any("dev tool" in p for p in probs), (n, probs))

    def test_a_dev_build_can_be_checked_with_the_allowance(self):
        self.assertEqual(publish.check_artifact(self.tar(["usr/bin/perf"]), allow_dev_tools=True), [])

    def test_the_allowance_does_not_lift_the_other_rules(self):
        probs = publish.check_artifact(self.tar(["usr/bin/perf", "aes_keys.txt"]), allow_dev_tools=True)
        self.assertTrue(any("aes_keys" in p for p in probs))

    def test_an_ordinary_image_is_clean(self):
        self.assertEqual(publish.check_artifact(self.tar(["usr/bin/python3", "usr/lib/python3/perf_helpers.py", "usr/share/doc/perf-notes"])), [])

    def test_release_check_cli_has_the_allowance_flag(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "release"), "check", "--help"], capture_output=True, text=True)
        self.assertIn("--allow-dev-tools", r.stdout)

    def test_the_build_script_adds_them_only_for_dev_tools(self):
        text = open(os.path.join(ROOT, "image", "build-system.sh")).read()
        self.assertIn("packages-dev.txt", text)
        self.assertRegex(text, r'DEV_TOOLS')
        # the dev packages join --include only behind the switch, and the output is a different file: nothing that globs system-<arch>.img can pick a dev image up
        self.assertRegex(text, r'\[ -z "\$\{DEV_TOOLS:-\}" \] \|\| grep -v \'\^#\' "\$HERE/image/packages-dev.txt"')
        self.assertRegex(text, r'IMG=system-\$ARCH\$\{DEV_TOOLS:\+-dev\}')
        self.assertRegex(text, r'release" check \$\{DEV_TOOLS:\+--allow-dev-tools\}')
        code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotIn("system-$ARCH.img", code.split("IMG=", 1)[1].split("\n", 1)[1])   # every output goes through $IMG

    def test_the_package_list_names_perf_and_not_the_release_list(self):
        dev = open(os.path.join(ROOT, "image", "packages-dev.txt")).read()
        rel = open(os.path.join(ROOT, "image", "packages.txt")).read()
        self.assertIn("linux-perf", dev)
        self.assertNotRegex(rel, r"linux-perf|py-spy")


if __name__ == "__main__":
    unittest.main()

"""Watchdog hand-off of the shipped card: boot.scr cmdline -> initramfs daemon -> systemd (docs/ota.md "A hang costs a try").

The card's U-Boot does not arm the SoC watchdog, so the chain is: the initramfs (image/initramfs/init, on eternalos.wdt=1) opens /dev/watchdog0 with a busybox
daemon (feed every -t s, timer -T s); just before switch_root it SIGKILLs the daemon (no magic close: the timer keeps the -T it was given); systemd opens
the device as PID 1 starts (RuntimeWatchdogSec in the release layer's system.conf.d/eternalos-watchdog.conf). The gap must never reach the timer, even if the kernel
does NOT feed an unopened device (watchdog.handle_boot_enabled=0 is on the command line). Real init lines run here under /bin/sh with recording fakes."""
import os
import re
import subprocess
import tempfile
import unittest

REPO = os.path.join(os.path.dirname(__file__), "..", "..")
INIT = open(os.path.join(REPO, "image/initramfs/init")).read().splitlines()
CONF = open(os.path.join(REPO, "devices/rgds/layer/etc/systemd/system.conf.d/eternalos-watchdog.conf")).read()


def arm_line():
    return next(l for l in INIT if l.startswith("case ") and "eternalos.wdt=1" in l)


def handoff_lines():
    """[the log flush, the daemon kill, switch_root]"""
    i = next(i for i, l in enumerate(INIT) if "pidof watchdog" in l)
    return INIT[i - 1:i + 2]


def run_sh(script, cmdline, dev="/dev/watchdog0"):
    """Run `script` (init lines) under /bin/sh with fake watchdog/pidof/kill/switch_root/cat and say/flushlog functions that append to a trace; returns the trace."""
    with tempfile.TemporaryDirectory() as d:
        trace = os.path.join(d, "trace")
        os.makedirs(os.path.join(d, "bin"))
        fakes = {"watchdog": 'echo "watchdog $*" >> %s' % trace, "pidof": "echo 4242",
                 "switch_root": 'echo "switch_root $*" >> %s' % trace, "cat": 'echo "%s"' % cmdline}
        for n, body in fakes.items():
            p = os.path.join(d, "bin", n)
            open(p, "w").write("#!/bin/sh\n" + body + "\n"); os.chmod(p, 0o755)
        pre = 'say() { echo "say $*" >> %s; }\nflushlog() { echo flushlog >> %s; }\nkill() { echo "kill $*" >> %s; }\n' % (trace, trace, trace)   # kill is a shell builtin: never signal a real pid
        body = script.replace("exec switch_root", "switch_root").replace("[ -c $w ]", '[ "$w" = "%s" ]' % dev)   # only this device node "exists"
        subprocess.run(["/bin/sh", "-c", pre + body], env={"PATH": os.path.join(d, "bin") + ":/bin:/usr/bin"}, check=True)
        return open(trace).read().splitlines() if os.path.exists(trace) else []


class InitramfsHandoff(unittest.TestCase):
    def test_arms_only_on_eternalos_wdt_1(self):
        self.assertEqual([l for l in run_sh(arm_line(), "eternalos.slot=a quiet") if l.startswith("watchdog")], [])
        t = run_sh(arm_line(), "eternalos.slot=a eternalos.wdt=1 panic=5")
        self.assertEqual([l for l in t if l.startswith("watchdog")], ["watchdog -t 5 -T 60 /dev/watchdog0"])

    def test_feed_period_is_well_inside_the_timer(self):
        m = re.search(r"watchdog -t (\d+) -T (\d+)", arm_line())
        feed, timer = int(m.group(1)), int(m.group(2))
        self.assertGreaterEqual(timer, 6 * feed)   # a stalled feeder or a slow SD write cannot starve it
        self.assertLessEqual(timer, 60)            # the number the driver must accept (RK3568 dw_wdt: 2^31 cycles of a 24 MHz clock is about 89 s)

    def test_handoff_is_the_last_thing_before_switch_root(self):
        flush, kill, sw = handoff_lines()
        self.assertIn("flushlog", flush)
        self.assertTrue(sw.startswith("exec switch_root"), sw)
        # the slow work (log flush to the FAT partition) happens while the daemon still feeds; between the kill and switch_root nothing else runs
        self.assertNotRegex(kill.split("kill -9", 1)[1], r"sleep|mount|cp |sync|flushlog|find|fsck")
        t = run_sh("WD=1\n" + "\n".join(handoff_lines()), "eternalos.wdt=1")
        self.assertEqual([l.split()[0] for l in t], ["say", "flushlog", "kill", "switch_root"], t)

    def test_systemd_takes_over_within_the_timer(self):
        """kill -9 leaves the timer running at -T: systemd opens the device as PID 1 starts (about 3 s after switch_root in the VM), far inside it.
        Its own timeouts must not exceed what the initramfs already asked the driver for, and its ping (half of RuntimeWatchdogSec) must leave margin."""
        timer = int(re.search(r"-T (\d+)", arm_line()).group(1))
        kv = dict(l.split("=", 1) for l in CONF.splitlines() if "=" in l)
        self.assertEqual(kv["RuntimeWatchdogSec"], "60")
        self.assertLessEqual(int(kv["RuntimeWatchdogSec"]), timer)
        self.assertEqual(kv["RebootWatchdogSec"], "60")
        self.assertGreaterEqual(timer, 10 * 3)

    def test_no_comment_claims_the_kernel_feeds_the_gap(self):
        """handle_boot_enabled=0 is on the command line: the hand-off must not depend on the kernel feeding the timer."""
        self.assertNotIn("kernel feeds the timer until systemd takes over", "\n".join(INIT))


if __name__ == "__main__":
    unittest.main()

"""The card's watchdog across sleep (docs/rgds-watchdog-sleep section in devices/rgds.md): the system-sleep hook closes systemd's watchdog before suspend and
reopens it after resume, and a timer reopens it if resume did not. Real hook runs here under /bin/sh with a fake busctl that records every call.

Why a hook that asks systemd (PID 1 owns /dev/watchdog0, nobody else can open it): RuntimeWatchdogUSec is a writable property of the manager; 0 closes the
device (magic close) and a number opens it again. Every suspend path (sysbridge's `systemctl suspend`, logind's lid switch) goes through systemd-sleep,
which runs the hooks, so one hook covers them all. Failures must never block the sleep (systemd-sleep ignores a hook's exit status), and the unsafe
direction is a resume with the watchdog still open (a reset), so the post side retries and a timer backs it up."""
import os
import stat
import subprocess
import tempfile
import unittest

REPO = os.path.join(os.path.dirname(__file__), "..", "..")
LAYER = os.path.join(REPO, "devices/rgds/layer")
HOOK = os.path.join(LAYER, "etc/systemd/system-sleep/eternalos-watchdog")
CONF = os.path.join(LAYER, "etc/systemd/system.conf.d/eternalos-watchdog.conf")
OPEN_US = "60000000"   # RuntimeWatchdogSec=60 in the shipped drop-in

FAKE_BUSCTL = r'''#!/bin/sh
# fake busctl: the manager's RuntimeWatchdogUSec lives in $FAKE/value; $FAKE/mode: ok | fail | ignore | gone
mode=$(cat "$FAKE/mode")
echo "$*" >> "$FAKE/calls"
[ "$mode" = gone ] && exit 1
case $1 in
  set-property)
    [ "$mode" = fail ] && exit 1
    # args: set-property SVC PATH IFACE PROP t N
    echo "set $6 $7" >> "$FAKE/trace"
    [ "$mode" = ignore ] || echo "$7" > "$FAKE/value";;
  get-property) echo "t $(cat "$FAKE/value")";;
esac
exit 0
'''


class Harness:
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = td.name
        self.fake = os.path.join(self.d, "fake")
        os.makedirs(self.fake)
        p = os.path.join(self.d, "busctl")
        open(p, "w").write(FAKE_BUSCTL)
        os.chmod(p, 0o755)
        self.state = os.path.join(self.d, "state")
        self.mode("ok")
        open(os.path.join(self.fake, "value"), "w").write(OPEN_US + "\n")
        open(os.path.join(self.fake, "trace"), "w").close()
        open(os.path.join(self.fake, "calls"), "w").close()

    def mode(self, m):
        open(os.path.join(self.fake, "mode"), "w").write(m)

    def run_hook(self, *args, conf=CONF, now=None, busctl=None):
        env = {"PATH": "/bin:/usr/bin", "FAKE": self.fake, "ETERNALOS_BUSCTL": busctl or os.path.join(self.d, "busctl"),
               "ETERNALOS_WDT_CONF": conf, "ETERNALOS_WDT_STATE": self.state, "ETERNALOS_WDT_LOG": os.path.join(self.d, "log"),
               "ETERNALOS_WDT_RETRY_SLEEP": "0", "ETERNALOS_TIMEOUT": ""}
        if now is not None:
            env["ETERNALOS_WDT_NOW"] = str(now)
        return subprocess.run(["/bin/sh", HOOK, *args], env=env, capture_output=True, text=True, timeout=60)

    def trace(self):
        return open(os.path.join(self.fake, "trace")).read().split("\n")[:-1]

    def value(self):
        return open(os.path.join(self.fake, "value")).read().strip()

    def st(self):
        return open(self.state).read().split()[0] if os.path.exists(self.state) else None

    def set_state(self, word, ts):
        open(self.state, "w").write("%s %d\n" % (word, ts))


class Order(Harness, unittest.TestCase):
    def test_pre_closes_and_post_reopens_in_that_order(self):
        self.assertEqual(self.run_hook("pre", "suspend").returncode, 0)
        self.assertEqual(self.value(), "0")
        self.assertEqual(self.st(), "closed")
        self.assertEqual(self.run_hook("post", "suspend").returncode, 0)
        self.assertEqual(self.value(), OPEN_US)
        self.assertEqual([l.split()[-1] for l in self.trace()], ["0", OPEN_US])
        self.assertEqual(self.st(), "open")

    def test_the_reopened_timeout_follows_the_shipped_dropin(self):
        """Not a copy of the number: a drop-in changed to 45 s is reopened at 45 s."""
        c = os.path.join(self.d, "wdt.conf")
        open(c, "w").write("[Manager]\nRuntimeWatchdogSec=45\nRebootWatchdogSec=60\n")
        self.run_hook("pre", "suspend", conf=c)
        self.run_hook("post", "suspend", conf=c)
        self.assertEqual(self.value(), "45000000")

    def test_every_kind_of_sleep(self):
        for what in ("suspend", "hibernate", "hybrid-sleep", "suspend-then-hibernate"):
            self.run_hook("pre", what)
            self.assertEqual(self.value(), "0", what)
            self.run_hook("post", what)
            self.assertEqual(self.value(), OPEN_US, what)

    def test_repeated_quiet_wake_cycles_end_open(self):
        """sysbridge/sleep.py suspends again after every quiet wake (every 15 min)."""
        for _ in range(5):
            self.run_hook("pre", "suspend")
            self.run_hook("post", "suspend")
        self.assertEqual(self.value(), OPEN_US)
        self.assertEqual(len(self.trace()), 10)

    def test_unknown_phase_does_nothing(self):
        self.assertEqual(self.run_hook("bogus").returncode, 0)
        self.assertEqual(self.run_hook().returncode, 0)
        self.assertEqual(self.trace(), [])


class Failures(Harness, unittest.TestCase):
    def test_pre_cannot_close_retries_then_fails_loudly_but_leaves_a_marker(self):
        self.mode("fail")
        r = self.run_hook("pre", "suspend")
        self.assertNotEqual(r.returncode, 0, "visible in the journal; systemd-sleep ignores the status and still suspends")
        self.assertEqual(self.st(), "close-failed")
        self.assertEqual(open(os.path.join(self.fake, "calls")).read().count("set-property"), 3)
        self.assertEqual(self.value(), OPEN_US)   # still open: the old behaviour, nothing worse

    def test_pre_failed_and_post_still_reopens_whatever_state_it_is_in(self):
        self.mode("fail")
        self.run_hook("pre", "suspend")
        self.mode("ok")
        self.assertEqual(self.run_hook("post", "suspend").returncode, 0)
        self.assertEqual(self.value(), OPEN_US)
        self.assertEqual(self.st(), "open")

    def test_set_accepted_but_value_did_not_change_counts_as_failed(self):
        """The property is read back: a manager that answers ok and keeps the watchdog open is not trusted."""
        self.mode("ignore")
        r = self.run_hook("pre", "suspend")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.st(), "close-failed")

    def test_manager_gone_pre_and_post_do_not_crash_or_hang(self):
        self.mode("gone")
        self.assertNotEqual(self.run_hook("pre", "suspend").returncode, 0)
        self.assertNotEqual(self.run_hook("post", "suspend").returncode, 0)
        self.assertEqual(self.st(), "reopen-failed")

    def test_busctl_not_installed(self):
        r = self.run_hook("pre", "suspend", busctl="/nonexistent/busctl")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.st(), "close-failed")

    def test_post_cannot_reopen_leaves_a_marker_for_the_timer(self):
        self.run_hook("pre", "suspend")
        self.mode("fail")
        r = self.run_hook("post", "suspend")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.st(), "reopen-failed")
        self.assertEqual(self.value(), "0")

    def test_resume_without_a_pre_still_reopens(self):
        """pre was killed or never ran (a different hook hung the phase): post must not need its marker."""
        self.assertFalse(os.path.exists(self.state))
        open(os.path.join(self.fake, "value"), "w").write("0\n")
        self.assertEqual(self.run_hook("post", "suspend").returncode, 0)
        self.assertEqual(self.value(), OPEN_US)

    def test_a_dropin_that_is_missing_or_unparseable_closes_nothing(self):
        """No known number to reopen with: leave the watchdog alone rather than close what cannot be reopened."""
        for body in (None, "[Manager]\n", "[Manager]\nRuntimeWatchdogSec=2min\n", "[Manager]\nRuntimeWatchdogSec=0\n", "[Manager]\nRuntimeWatchdogSec=\n"):
            c = os.path.join(self.d, "c.conf")
            if body is None:
                c = os.path.join(self.d, "absent.conf")
            else:
                open(c, "w").write(body)
            self.assertEqual(self.run_hook("pre", "suspend", conf=c).returncode, 0, body)
            self.assertEqual(self.run_hook("post", "suspend", conf=c).returncode, 0, body)
            self.assertEqual(self.trace(), [], body)


class Ensure(Harness, unittest.TestCase):
    """The timer's backstop (eternalos-watchdog-ensure.timer): reopen a watchdog a failed resume left closed."""

    def test_nothing_to_do_when_open_or_never_touched(self):
        self.assertEqual(self.run_hook("ensure", now=1000).returncode, 0)
        self.set_state("open", 0)
        self.assertEqual(self.run_hook("ensure", now=1000).returncode, 0)
        self.assertEqual(self.trace(), [])

    def test_a_fresh_closed_marker_is_left_alone(self):
        """pre has just closed and suspend is about to start: reopening now would defeat the hook."""
        self.set_state("closed", 1000)
        self.assertEqual(self.run_hook("ensure", now=1000 + 30).returncode, 0)
        self.assertEqual(self.trace(), [])

    def test_an_old_closed_marker_is_reopened(self):
        """We are running (this timer ran), so the machine is awake: closed for longer than a suspend takes to start means resume did not reopen."""
        for word in ("closed", "close-failed", "reopen-failed"):
            open(os.path.join(self.fake, "value"), "w").write("0\n")
            self.set_state(word, 1000)
            self.assertEqual(self.run_hook("ensure", now=1000 + 600).returncode, 0, word)
            self.assertEqual(self.value(), OPEN_US, word)
            self.assertEqual(self.st(), "open", word)

    def test_still_failing_stays_marked_and_reports(self):
        self.set_state("reopen-failed", 1000)
        self.mode("fail")
        self.assertNotEqual(self.run_hook("ensure", now=5000).returncode, 0)
        self.assertEqual(self.st(), "reopen-failed")


class Wiring(unittest.TestCase):
    def read(self, rel):
        return open(os.path.join(LAYER, rel)).read()

    def test_hook_is_an_executable_posix_sh_script_that_parses(self):
        self.assertTrue(os.stat(HOOK).st_mode & stat.S_IXUSR)
        self.assertTrue(open(HOOK).readline().startswith("#!/bin/sh"))
        subprocess.run(["/bin/sh", "-n", HOOK], check=True)

    def test_timer_runs_the_hook_in_ensure_mode_and_is_enabled(self):
        svc = self.read("etc/systemd/system/eternalos-watchdog-ensure.service")
        self.assertIn("ExecStart=/etc/systemd/system-sleep/eternalos-watchdog ensure", svc)
        self.assertIn("Type=oneshot", svc)
        tim = self.read("etc/systemd/system/eternalos-watchdog-ensure.timer")
        self.assertIn("OnUnitActiveSec=", tim)
        self.assertIn("OnBootSec=", tim)
        link = os.path.join(LAYER, "etc/systemd/system/timers.target.wants/eternalos-watchdog-ensure.timer")
        self.assertTrue(os.path.islink(link))
        self.assertEqual(os.readlink(link), "../eternalos-watchdog-ensure.timer")   # relative: resolves in the tree and on the card

    def test_every_suspend_goes_through_systemd_so_the_hook_always_runs(self):
        """A direct write to /sys/power/state would skip systemd-sleep and its hooks (the watchdog would stay open)."""
        for root, _, files in os.walk(os.path.join(REPO, "sysbridge")):
            for f in files:
                if f.endswith(".py") and "tests" not in root:
                    src = open(os.path.join(root, f)).read()
                    self.assertNotIn("/sys/power/state", src, f)
        hw = open(os.path.join(REPO, "sysbridge/hw.py")).read()
        self.assertIn('systemctl', hw)

    def test_the_hook_and_the_dropin_agree_on_the_variable(self):
        self.assertIn("RuntimeWatchdogSec=", open(HOOK).read())
        self.assertRegex(open(CONF).read(), r"(?m)^RuntimeWatchdogSec=\d+$")


if __name__ == "__main__":
    unittest.main()

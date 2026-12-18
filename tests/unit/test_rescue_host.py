"""tools/rescue.sh with a fake ssh/flock on PATH: the command line it builds, verb validation, retry on 255."""
import os
import stat
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools", "rescue.sh")


class Host(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.log = os.path.join(self.d.name, "calls")
        self.codes = os.path.join(self.d.name, "codes")
        with open(os.path.join(self.d.name, "ssh"), "w") as f:
            f.write('#!/bin/sh\necho "$@" >> "%s"\nc=$(head -1 "%s" 2>/dev/null); [ -n "$c" ] || c=0; sed -i 1d "%s" 2>/dev/null\necho reply\nexit $c\n' % (self.log, self.codes, self.codes))
        with open(os.path.join(self.d.name, "flock"), "w") as f:
            f.write('#!/bin/sh\necho "flock $@" >> "%s.lock"\nshift 3\nexec "$@"\n' % self.log)
        for n in ("ssh", "flock", "sleep"):
            p = os.path.join(self.d.name, n)
            if n == "sleep":
                with open(p, "w") as f:
                    f.write("#!/bin/sh\nexit 0\n")
            os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)

    def tearDown(self):
        self.d.cleanup()

    def run_it(self, *args, codes="", env=None):
        with open(self.codes, "w") as f:
            f.write(codes)
        e = dict(os.environ, PATH=self.d.name + ":" + os.environ["PATH"], RESCUE_TRIES="3")
        e.pop("BENCH_SSH_HOST", None)
        e.update(env or {})
        p = subprocess.run(["bash", SCRIPT, *args], capture_output=True, text=True, env=e)
        calls = open(self.log).read().splitlines() if os.path.exists(self.log) else []
        return p, calls

    def test_status_uses_port_2222_unpinned_and_the_device_lock(self):
        p, calls = self.run_it("status", env={"RESCUE_LOCK": "/tmp/example-device.lock"})
        self.assertEqual(p.returncode, 0)
        self.assertIn("reply", p.stdout)
        self.assertEqual(len(calls), 1)
        for s in ("-p 2222", "StrictHostKeyChecking=no", "UserKnownHostsFile=/dev/null", "HostKeyAlias=rgds-rescue", "BatchMode=yes", "rgds-rocknix status"):
            self.assertIn(s, calls[0])
        self.assertIn("/tmp/example-device.lock", open(self.log + ".lock").read())

    def test_no_lock_unless_one_is_named(self):
        p, calls = self.run_it("status")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(len(calls), 1)
        self.assertFalse(os.path.exists(self.log + ".lock"))

    def test_logs_args_pass_through_and_nolock(self):
        p, calls = self.run_it("logs", "50", "kiosk", env={"RESCUE_NOLOCK": "1", "RESCUE_LOCK": "/tmp/example-device.lock"})
        self.assertTrue(calls[0].endswith("rgds-rocknix logs 50 kiosk"))
        self.assertFalse(os.path.exists(self.log + ".lock"))

    def test_refuses_bad_verbs_and_args(self):
        for a in ((), ("sh",), ("status", "x"), ("reboot", "now"), ("logs", "5", "a;b"), ("logs", "-f"), ("logs", "$(id)")):
            p, calls = self.run_it(*a)
            self.assertEqual(p.returncode, 2, a)
            self.assertEqual(calls, [], a)

    def test_retries_on_255_then_succeeds(self):
        p, calls = self.run_it("reboot", codes="255\n255\n")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(len(calls), 3)

    def test_gives_up_with_the_next_step(self):
        p, calls = self.run_it("status", codes="255\n255\n255\n255\n")
        self.assertEqual(p.returncode, 255)
        self.assertEqual(len(calls), 3)
        self.assertIn("unreachable", p.stderr)

    def test_a_refusal_from_the_device_is_not_retried(self):
        p, calls = self.run_it("status", codes="2\n")
        self.assertEqual(p.returncode, 2)
        self.assertEqual(len(calls), 1)

    def test_not_inside_a_bench_remote_session(self):
        p, calls = self.run_it("status", env={"BENCH_SSH_HOST": "127.0.0.1"})
        self.assertEqual(p.returncode, 69)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()

"""RG DS bench: core dumps were never recorded ("coredump: N(azahar): |/etc/eternalos/corehook.sh pipe failed", 2026-12-18).

The RG DS kernel (7.3.5) has CONFIG_STATIC_USERMODEHELPER=y with CONFIG_STATIC_USERMODEHELPER_PATH=/sbin/usermode-helper: every usermode helper, the
core_pattern pipe included, is exec'd as `/sbin/usermode-helper <the real program> <args>`. The system image has no such file, so the exec failed and the
kernel logged "pipe failed". The bench layer adds it: a read-only overlay of /etc/eternalos/usbin over /usr/sbin (the devpack cannot put a file into the
read-only image), and the helper is `exec "$@"`."""
import os
import subprocess
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(REPO, "devices/rgds/boot/eternalos-usermodehelper.sh")
INSTALL = open(os.path.join(REPO, "devices/rgds/layer/install.sh")).read()


def run(dst_has_helper=False):
    with tempfile.TemporaryDirectory() as t:
        src, dst, log = os.path.join(t, "usbin"), os.path.join(t, "sbin"), os.path.join(t, "log")
        os.makedirs(src); os.makedirs(dst)
        if dst_has_helper:
            open(os.path.join(dst, "usermode-helper"), "w").write("x")
        rec = os.path.join(t, "rec.sh")
        open(rec, "w").write('#!/bin/sh\necho "$@" >> %s\n' % log); os.chmod(rec, 0o755)
        env = dict(os.environ, USERMODE_HELPER_SRC=src, USERMODE_HELPER_DST=dst, USERMODE_HELPER_MOUNT=rec)
        r = subprocess.run(["sh", SCRIPT], env=env, capture_output=True, text=True)
        calls = open(log).read().splitlines() if os.path.exists(log) else []
        return r, [c.replace(src, "SRC").replace(dst, "DST") for c in calls]


class Script(unittest.TestCase):
    def test_overlays_the_helper_dir_read_only_over_sbin(self):
        r, calls = run()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(calls, ["-t overlay overlay -o lowerdir=SRC:DST DST"])

    def test_nothing_to_do_when_the_image_has_the_helper(self):
        r, calls = run(dst_has_helper=True)
        self.assertEqual((r.returncode, calls), (0, []))

    def test_a_failed_mount_never_fails_the_boot(self):
        with tempfile.TemporaryDirectory() as t:
            env = dict(os.environ, USERMODE_HELPER_SRC=t, USERMODE_HELPER_DST=t, USERMODE_HELPER_MOUNT="false")
            self.assertEqual(subprocess.run(["sh", SCRIPT], env=env, capture_output=True).returncode, 0)


class LayerWiring(unittest.TestCase):
    def _helper(self, t):
        line = [l for l in INSTALL.splitlines() if "usbin/usermode-helper" in l and "printf" in l]
        self.assertEqual(len(line), 1)
        h = os.path.join(t, "etc/eternalos/usbin/usermode-helper")
        os.makedirs(os.path.dirname(h))
        subprocess.run(["bash", "-c", "L='%s'; %s" % (t, line[0])], check=True)
        os.chmod(h, 0o755)
        return h

    def test_helper_runs_an_absolute_program_with_its_arguments(self):
        with tempfile.TemporaryDirectory() as t:
            r = subprocess.run([self._helper(t), "/bin/sh", "-c", "echo $0 $1", "a", "b"], capture_output=True, text=True)
            self.assertEqual(r.stdout.strip(), "a b")

    def test_helper_hands_a_core_dump_call_to_the_hook(self):
        # the kernel's static helper path drops the program name of a script: `usermode-helper <pid> <comm> <sig> <time>` is what the core pipe sends
        with tempfile.TemporaryDirectory() as t:
            hook = os.path.join(t, "hook.sh")
            open(hook, "w").write('#!/bin/sh\necho "hook $*"\n'); os.chmod(hook, 0o755)
            r = subprocess.run([self._helper(t), "123", "azahar", "11", "99"], capture_output=True, text=True, env=dict(os.environ, USERMODE_HELPER_CORE=hook))
            self.assertEqual(r.stdout.strip(), "hook 123 azahar 11 99")

    def test_unit_installed_and_enabled_in_the_bench_layer(self):
        self.assertIn("eternalos-usermodehelper.sh", INSTALL)
        self.assertIn("eternalos-usermodehelper.service", INSTALL)
        self.assertIn("multi-user.target.wants/eternalos-usermodehelper.service", INSTALL)
        unit = [l for l in INSTALL.splitlines() if "Description=EternalOS: usermode helper" in l]
        self.assertEqual(len(unit), 1)
        self.assertIn("Before=", unit[0])


if __name__ == "__main__":
    unittest.main()

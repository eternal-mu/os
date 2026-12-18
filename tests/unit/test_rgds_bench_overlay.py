"""RG DS bench overlay: files under /storage/eternalos/bench-overlay/<rel> are bind-mounted over /opt/eternalos/<rel> at boot (a hotfix for a bench build
until the next image, no devpack rebuild per file). 2026-12-18: main's modelib.JIT fix was live on the card only until a reboot.
The script is run with MOUNT replaced by a recorder; the unit and the layer wiring are checked as text."""
import os
import subprocess
import tempfile
import unittest

REPO = os.path.join(os.path.dirname(__file__), "..", "..")
SCRIPT = os.path.join(REPO, "devices/rgds/boot/eternalos-bench-overlay.sh")
INSTALL = open(os.path.join(REPO, "devices/rgds/layer/install.sh")).read()


def run(files, image_files, mounted=()):
    with tempfile.TemporaryDirectory() as t:
        src, dst, log = os.path.join(t, "ov"), os.path.join(t, "opt"), os.path.join(t, "log")
        for base, names in ((src, files), (dst, image_files)):
            for n in names:
                p = os.path.join(base, n); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write("x")
        rec = os.path.join(t, "rec.sh")
        open(rec, "w").write('#!/bin/sh\necho "$@" >> %s\n' % log); os.chmod(rec, 0o755)
        env = dict(os.environ, BENCH_OVERLAY_SRC=src, BENCH_OVERLAY_DST=dst, BENCH_OVERLAY_MOUNT=rec)
        r = subprocess.run(["sh", SCRIPT], env=env, capture_output=True, text=True)
        calls = open(log).read().splitlines() if os.path.exists(log) else []
        return r, [c.replace(src, "SRC").replace(dst, "DST") for c in calls]


class Overlay(unittest.TestCase):
    def test_binds_each_file_over_the_image_file(self):
        r, calls = run(["modes/common/modelib.py"], ["modes/common/modelib.py", "modes/common/other.py"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(calls, ["--bind SRC/modes/common/modelib.py DST/modes/common/modelib.py"])

    def test_opt_overlay_binds_emulator_binaries_over_opt(self):
        with tempfile.TemporaryDirectory() as t:
            src, dst, log = os.path.join(t, "ovopt"), os.path.join(t, "opt"), os.path.join(t, "log")
            for base in (src, dst):
                os.makedirs(os.path.join(base, "melonds")); open(os.path.join(base, "melonds", "melonDS"), "w").write("x")
            rec = os.path.join(t, "rec.sh"); open(rec, "w").write('#!/bin/sh\necho "$@" >> %s\n' % log); os.chmod(rec, 0o755)
            env = dict(os.environ, BENCH_OVERLAY_SRC=os.path.join(t, "none"), BENCH_OVERLAY_DST=t, BENCH_OVERLAY_OPT_SRC=src, BENCH_OVERLAY_OPT_DST=dst, BENCH_OVERLAY_MOUNT=rec)
            self.assertEqual(subprocess.run(["sh", SCRIPT], env=env).returncode, 0)
            self.assertEqual(open(log).read().replace(src, "SRC").replace(dst, "DST").split(), ["--bind", "SRC/melonds/melonDS", "DST/melonds/melonDS"])

    def test_no_overlay_dir_is_a_no_op(self):
        with tempfile.TemporaryDirectory() as t:
            env = dict(os.environ, BENCH_OVERLAY_SRC=os.path.join(t, "none"), BENCH_OVERLAY_DST=t, BENCH_OVERLAY_OPT_SRC=os.path.join(t, "none2"), BENCH_OVERLAY_OPT_DST=t, BENCH_OVERLAY_MOUNT="false")
            self.assertEqual(subprocess.run(["sh", SCRIPT], env=env).returncode, 0)

    def test_file_the_image_does_not_have_is_skipped_never_created(self):
        r, calls = run(["modes/common/new.py"], ["modes/common/modelib.py"])
        self.assertEqual((r.returncode, calls), (0, []))

    def test_half_copied_part_files_are_ignored(self):
        r, calls = run(["modes/common/modelib.py.part"], ["modes/common/modelib.py", "modes/common/modelib.py.part"])
        self.assertEqual(calls, [])

    def test_empty_overlay_file_is_refused(self):
        with tempfile.TemporaryDirectory() as t:
            src, dst = os.path.join(t, "ov"), os.path.join(t, "opt")
            os.makedirs(src); os.makedirs(dst); open(os.path.join(src, "a.py"), "w").close(); open(os.path.join(dst, "a.py"), "w").write("x")
            env = dict(os.environ, BENCH_OVERLAY_SRC=src, BENCH_OVERLAY_DST=dst, BENCH_OVERLAY_MOUNT="false")
            r = subprocess.run(["sh", SCRIPT], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0)
            self.assertIn("empty", r.stdout + r.stderr)


class GpuOverlay(unittest.TestCase):
    """2026-12-18: the fixed Vulkan WSI layer (libVkLayer_window_system_integration.so) was live on the card only until a reboot. Files under
    /storage/eternalos/bench-overlay-gpu/<name> are bound over /usr/lib/eternalos-gpu/<name> too (devpack mount, read-only), same rules."""

    def run_gpu(self, files, image_files):
        with tempfile.TemporaryDirectory() as t:
            src, dst, log = os.path.join(t, "gpu-ov"), os.path.join(t, "gpu"), os.path.join(t, "log")
            for base, names in ((src, files), (dst, image_files)):
                for n in names:
                    p = os.path.join(base, n); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write("x")
            rec = os.path.join(t, "rec.sh")
            open(rec, "w").write('#!/bin/sh\necho "$@" >> %s\n' % log); os.chmod(rec, 0o755)
            env = dict(os.environ, BENCH_OVERLAY_SRC=os.path.join(t, "none"), BENCH_OVERLAY_GPU_SRC=src, BENCH_OVERLAY_GPU_DST=dst, BENCH_OVERLAY_MOUNT=rec)
            r = subprocess.run(["sh", SCRIPT], env=env, capture_output=True, text=True)
            calls = open(log).read().splitlines() if os.path.exists(log) else []
            return r, [c.replace(src, "SRC").replace(dst, "DST") for c in calls]

    def test_binds_the_layer_over_the_devpack_file(self):
        r, calls = self.run_gpu(["libVkLayer_window_system_integration.so"], ["libVkLayer_window_system_integration.so", "libmali.so.1"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(calls, ["--bind SRC/libVkLayer_window_system_integration.so DST/libVkLayer_window_system_integration.so"])

    def test_file_the_devpack_does_not_have_is_skipped(self):
        r, calls = self.run_gpu(["libnew.so"], ["libmali.so.1"])
        self.assertEqual((r.returncode, calls), (0, []))

    def test_part_file_is_ignored(self):
        r, calls = self.run_gpu(["libx.so.part"], ["libx.so.part"])
        self.assertEqual(calls, [])


class LayerWiring(unittest.TestCase):
    def test_bench_layer_installs_script_and_enables_unit_before_the_readers(self):
        self.assertIn("eternalos-bench-overlay.sh", INSTALL)
        self.assertIn("eternalos-bench-overlay.service", INSTALL)
        self.assertIn("multi-user.target.wants/eternalos-bench-overlay.service", INSTALL)
        unit = [l for l in INSTALL.splitlines() if "Description=EternalOS: bench hotfix overlay" in l]
        self.assertEqual(len(unit), 1)
        self.assertIn("Before=sysbridge.service kiosk.service", unit[0])


if __name__ == "__main__":
    unittest.main()

"""Guard: a run of a representative set of test modules leaves nothing behind in its TMPDIR.
(70,000 dirs piled up in /tmp on 12-16 and the disk-space floor blocked agents.) Run: python3 -m unittest discover tests/unit"""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
# leakers on 12-16: mkdtemp() never removed (test_audio, test_homes, test_hbmenu, test_firstboot, test_sysbridge), a mkstemp .toml (test_rgds_release_fixes)
UNIT = ["test_000_tmp_sandbox", "test_audio", "test_homes", "test_hbmenu", "test_firstboot", "test_rgds_release_fixes", "test_ota_uboot"]
SYSBRIDGE = ["test_000_tmp_sandbox", "test_sleep"]
MODES = ["test_000_tmp_sandbox", "test_origin", "test_twilight", "test_modes"]


class NoTmpLeak(unittest.TestCase):
    def left_behind(self, cwd, mods):
        with tempfile.TemporaryDirectory() as t:
            env = dict(os.environ, TMPDIR=t)
            env.pop("ETERNALOS_CRASH_SPOOL", None)
            p = subprocess.run([sys.executable, "-m", "unittest", *mods], cwd=cwd, env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual(p.returncode, 0, p.stderr[-2000:])
            return sorted(os.listdir(t))

    def test_unit_modules_leave_nothing(self):
        self.assertEqual(self.left_behind(HERE, UNIT), [])

    def test_sysbridge_modules_leave_nothing(self):
        self.assertEqual(self.left_behind(os.path.join(ROOT, "sysbridge", "tests"), SYSBRIDGE), [])

    def test_modes_modules_leave_nothing(self):
        self.assertEqual(self.left_behind(os.path.join(ROOT, "modes", "tests"), MODES), [])


if __name__ == "__main__":
    unittest.main()

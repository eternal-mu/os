"""The hooks guest script starts DSi the way the product does (modelib.switch: prepare, then the config), and tests/modes.sh waits for the
session-start fullscreen instead of checking the moment both panels light up (both were the sweep's two melonDS failures)."""
import os, re, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def read(p):
    with open(os.path.join(ROOT, p)) as f: return f.read()


class HooksGuest(unittest.TestCase):
    def test_dsi_launch_prepares_the_nand_work_copy_before_the_config(self):
        s = read("tests/guest/melonds-hooks-guest.py")
        i, j = s.index("real.prepare(mode)"), s.index("real.write_config(mode, game)")
        self.assertLess(i, j)
        self.assertIn('mode == "dsi"', s[s.rindex("\n", 0, i):i + 40])    # the DS part has no user files: nothing to prepare there

    def test_session_start_fullscreen_check_polls(self):
        s = read("tests/modes.sh")
        m = re.search(r'check "the session start has both melonDS windows fullscreen" \'([^\']*)\'', s)
        self.assertTrue(m)
        self.assertIn("fs_both", m.group(1))
        self.assertIn("sleep 1", re.search(r"^fs_both\(\).*$", s, re.M).group(0))


if __name__ == "__main__":
    unittest.main()

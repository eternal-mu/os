"""A VM suite that prints FAILURES must exit non-zero (the summary lines at the end of every tests/*.sh)."""
import glob, os, subprocess, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def summary_tails():
    """(script, the lines from its 'NAME: FAILURES' summary to the end of the file)."""
    for path in sorted(glob.glob(os.path.join(ROOT, "tests", "*.sh"))):
        lines = open(path).read().splitlines()
        for i, line in enumerate(lines):
            if ": FAILURES" in line and "ALL PASS" in line and "$FAILED" in line:   # not the run.log ones
                yield os.path.basename(path), "\n".join(lines[i:])
                break


class VmSuiteExit(unittest.TestCase):
    def test_every_suite_with_a_summary_is_found(self):
        self.assertGreater(len(list(summary_tails())), 20)

    def test_failures_exit_non_zero(self):
        for name, tail in summary_tails():
            with self.subTest(script=name):
                body = f"FAILED=1; vm_down() {{ :; }}; back_home() {{ :; }}\n{tail}\n"
                p = subprocess.run(["bash", "-c", body], capture_output=True, text=True, timeout=30)
                self.assertIn("FAILURES", p.stdout)
                self.assertNotEqual(p.returncode, 0, f"{name} prints FAILURES but exits 0")

    def test_all_pass_exits_zero(self):
        for name, tail in summary_tails():
            with self.subTest(script=name):
                body = f"FAILED=0; vm_down() {{ :; }}; back_home() {{ :; }}\n{tail}\n"
                p = subprocess.run(["bash", "-c", body], capture_output=True, text=True, timeout=30)
                self.assertIn("ALL PASS", p.stdout)
                self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()

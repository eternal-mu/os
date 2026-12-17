"""The showDirectoryPicker stand-in the virtual-handheld run injects (tests/e2e/vh/browser/picker-standin.mjs): runs its node tests."""
import os
import shutil
import subprocess
import unittest

T = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "e2e", "vh", "browser", "picker-standin.test.mjs")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Picker(unittest.TestCase):
    def test_node_tests_pass(self):
        r = subprocess.run(["node", "--test", T], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-500:])


if __name__ == "__main__":
    unittest.main()

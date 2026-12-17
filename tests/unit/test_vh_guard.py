"""Nothing of the virtual handheld's test hooks may be in the public site build, the OS code or the image overlays (tests/e2e/vh/vh_steps.py FORBIDDEN_IN_PUBLIC)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from tests import tmpsandbox  # noqa: E402

tmpsandbox.install()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "e2e", "vh"))
import subprocess  # noqa: E402
import tempfile  # noqa: E402

import vh_steps as steps  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SHIPPED = ["sysbridge", "modes", "image", "usbbridge", "stage", "connect", "installer", "devices", "tools"]


class Guard(unittest.TestCase):
    def test_no_test_hook_name_in_anything_that_ships(self):
        hits = []
        for d in SHIPPED:
            root = os.path.join(REPO, d)
            if os.path.isdir(root):
                hits += [d + "/" + h for h in steps.scan_forbidden(root, exts=(".py", ".sh", ".js", ".mjs", ".ts", ".json", ".html", ".conf", ".service", ".md", ".toml"))]
        self.assertEqual(hits, [])

    def test_the_scan_finds_a_planted_hook(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "a.js"), "wb") as f:
            f.write(b"window.__vhShowDirectoryPicker = 1")
        with open(os.path.join(d, "b.js"), "wb") as f:
            f.write(b"clean")
        self.assertEqual(steps.scan_forbidden(d), ["a.js"])

    def test_the_os_has_no_test_key_or_allowlist_for_the_fakes(self):
        # the fakes pass the OS's plausibility checks as they are: nothing in the checks names the harness
        for f in ("sysbridge/firstboot.py", "usbbridge/gamecheck.py", "modes/common/homes.py"):
            text = open(os.path.join(REPO, f), encoding="utf-8").read().lower()
            self.assertNotIn("fake file", text, f)
            self.assertNotIn("virtual-handheld", text, f)

    def test_the_harness_lives_under_tests_only(self):
        # the fakes and the picker stand-in never ship: they stay in the test tree (e2e harness or its unit tests)
        out = subprocess.run(["git", "-C", REPO, "ls-files", "--", "*fakefiles*", "*picker-standin*"], capture_output=True, text=True).stdout.split()
        self.assertTrue(out and all(p.startswith(("tests/e2e/", "tests/unit/")) for p in out), out)


if __name__ == "__main__":
    unittest.main()

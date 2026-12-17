"""Rename regressions the VM sweep found in the browser steps (tests/e2e/vh/browser, tests/connect-browser).

tools/rename-ids.py rewrites text blindly. Three things it broke, which only a real run against the site and the VM shows:
- the "no old product name" check searched for `eternalos\\s?os`, which matches nothing: the check could never fail again;
- the device Connect page's login dialog and the install page's remaining-games key are the site repo's ids, which that repo renames on its own schedule,
  so the steps must not pin either spelling of them.
"""
import os
import re
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FILES = [os.path.join(ROOT, p) for p in ("tests/e2e/vh/browser/install-flow.mjs", "tests/e2e/vh/browser/connect-flow.mjs", "tests/connect-browser/check.mjs")]
OLD = "du" + "et"   # not spelled whole: tools/rename-ids.py --check would rewrite this file too


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


class BrowserStepsStayRenameProof(unittest.TestCase):
    def test_login_dialog_is_not_pinned_to_a_product_prefix(self):
        for p in FILES[1:]:
            s = read(p)
            self.assertNotIn("#eternalos-login", s, p)
            self.assertNotIn("#" + OLD + "-login", s, p)
            self.assertIn("-login'] input", s, p)

    def test_remaining_games_key_is_found_by_suffix(self):
        s = read(FILES[0])
        self.assertNotIn('"eternalos.remainingGames"', s)
        self.assertIn('.remainingGames', s)

    def test_old_name_check_can_fail(self):
        s = read(FILES[0])
        self.assertIsNone(re.search(r"eternalos\\s\?os", s), "the old-name check was rewritten into a regex that matches nothing")
        m = re.search(r'new RegExp\("(\w+)" \+ "(\w+\\\\s\?\w+)", "i"\)', s)
        self.assertIsNotNone(m, "the old-name check must build its regex from two pieces so the rename tool leaves it alone")
        pattern = m.group(1) + m.group(2).replace("\\\\", "\\")
        self.assertTrue(re.search(pattern, "Welcome to " + OLD + "OS", re.I))
        self.assertTrue(re.search(pattern, "Welcome to " + OLD + " OS", re.I))
        self.assertFalse(re.search(pattern, "Welcome to EternalOS", re.I))

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_steps_parse(self):
        for p in FILES:
            r = subprocess.run(["node", "--check", p], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, p + "\n" + r.stderr)


if __name__ == "__main__":
    unittest.main()

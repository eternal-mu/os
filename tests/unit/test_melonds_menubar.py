"""melonDS kiosk build (e2e 12-17): the Qt menu bar showed on both panels in DS/DSi mode. Patch 0007 keeps it at zero height, fullscreen or not, unless
EternalOS.HideMenuBar is set false. When a melonDS source tree is at hand (MELONDS_SRC) the whole series is applied to it and the result is checked too."""
import os, re, subprocess, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
PATCH = os.path.join(ROOT, "melonds", "patches", "0007-eternalos-hide-menubar.patch")


class MenuBarPatch(unittest.TestCase):
    def setUp(self): self.p = open(PATCH).read()

    def test_default_is_hidden(self):
        self.assertRegex(self.p, r'\+\s*\{"EternalOS\.HideMenuBar", true\}')

    def test_bar_is_collapsed_at_creation_and_not_restored_after_fullscreen(self):
        self.assertRegex(self.p, r'\+\s*if \(globalCfg\.GetBool\("EternalOS\.HideMenuBar"\)\)\n\+\s*menubar->setFixedHeight\(0\)')
        self.assertRegex(self.p, r'\+\s*if \(hasMenu && !globalCfg\.GetBool\("EternalOS\.HideMenuBar"\)\)')
        self.assertNotIn("menuBar()->hide", self.p)   # hide() would stop the menu actions (melonDS's own comment)

    def test_readme_lists_it(self):
        self.assertIn("0007-eternalos-hide-menubar", open(os.path.join(ROOT, "melonds", "patches", "README")).read())

    def test_applies_on_the_pinned_tree_with_the_series(self):
        src = os.environ.get("MELONDS_SRC")
        if not src or not os.path.isdir(os.path.join(src, ".git")): self.skipTest("no MELONDS_SRC melonDS checkout")
        pin = re.search(r"^commit=(\w+)", open(os.path.join(ROOT, "melonds", "PIN")).read(), re.M).group(1)
        r = subprocess.run([os.path.join(ROOT, "tools", "apply-patches.sh"), src, os.path.join(ROOT, "melonds", "patches"), pin], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("EternalOS.HideMenuBar", open(os.path.join(src, "src/frontend/qt_sdl/Window.cpp")).read())


if __name__ == "__main__":
    unittest.main()

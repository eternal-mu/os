"""sysbridge.py imports repo-level packages (saves, themes, ...): the shared image must copy every one of them.
2026-12-16: `themes` was missing, sysbridge crash-looped on `No module named 'themes'` and each restart took eternalos-ssh down."""
import os
import re
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


class ImageShipsImports(unittest.TestCase):
    def test_every_repo_package_sysbridge_imports_is_copied_into_the_image(self):
        src = open(os.path.join(ROOT, "sysbridge", "sysbridge.py")).read()
        pkgs = {m.group(1) for m in re.finditer(r"^(?:from|import)\s+(\w+)", src, re.M) if os.path.isdir(os.path.join(ROOT, m.group(1))) and not os.path.exists(os.path.join(ROOT, "sysbridge", m.group(1) + ".py"))}
        pkgs.discard("sysbridge")
        self.assertTrue(pkgs)
        build = open(os.path.join(ROOT, "image", "build-system.sh")).read()
        shipped = set(re.search(r"^for d in ([\w ]+); do cp_tree", build, re.M).group(1).split())
        self.assertEqual(sorted(pkgs - shipped), [])


if __name__ == "__main__":
    unittest.main()

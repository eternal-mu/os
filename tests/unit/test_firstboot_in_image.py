"""The card image always carries the first-start installer (eternalos-firstboot).
2026-12-17 (fulltest.14): rc-build never built firstboot/ nor passed FIRSTBOOT_BIN, and image/build-system.sh silently shipped without it, so
the 3DS files Connect copied were never installed and .firstboot-installed was never written."""
import os
import re
import subprocess
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def read(*p):
    with open(os.path.join(ROOT, *p)) as f:
        return f.read()


def build_system(**env):
    """Run image/build-system.sh with the minimum env; it must stop at the first-start check, long before mmdebstrap."""
    with tempfile.TemporaryDirectory() as t:
        az = os.path.join(t, "azahar"); os.mkdir(az)
        e = {"PATH": os.environ["PATH"], "AZAHAR_DIR": az, "OUT": os.path.join(t, "out"), "T": os.path.join(t, "tmp"), "HOME": t}
        e.update(env)
        return subprocess.run(["bash", os.path.join(ROOT, "image", "build-system.sh")], env=e, capture_output=True, text=True, timeout=60)


class ImageRefusesWithoutFirstboot(unittest.TestCase):
    def test_no_client_is_one_clear_line_and_non_zero(self):
        r = build_system()
        self.assertNotEqual(r.returncode, 0)
        lines = [l for l in r.stderr.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, r.stderr)
        self.assertIn("eternalos-firstboot", lines[0])
        self.assertIn("ALLOW_NO_FIRSTBOOT", lines[0])

    def test_a_client_path_that_does_not_exist_is_refused_too(self):
        r = build_system(FIRSTBOOT_BIN="/nonexistent/eternalos-firstboot")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ALLOW_NO_FIRSTBOOT", r.stderr)

    def test_the_dev_flag_lets_the_build_go_on(self):
        r = build_system(ALLOW_NO_FIRSTBOOT="1")
        self.assertNotIn("ALLOW_NO_FIRSTBOOT", r.stderr)   # it stops later (no mmdebstrap here), but not at the first-start check


class RcBuildBuildsAndPassesTheClient(unittest.TestCase):
    def setUp(self):
        self.rb = read("tools", "rc-build.sh")

    def test_firstboot_is_a_build_step(self):
        self.assertRegex(self.rb, r'STEPS_ALL="[^"]*\bfirstboot\b')
        self.assertRegex(self.rb, r"(?m)^    firstboot\) .*firstboot/build\.sh")

    def test_the_release_image_requires_the_client(self):
        req = next(l for l in self.rb.splitlines() if "for f in azahar-out/azahar" in l)
        self.assertIn("firstboot/eternalos-firstboot", req)

    def test_both_image_paths_pass_the_client_to_the_image_build(self):
        sysstep = self.rb[self.rb.index("    system)"):self.rb.index("    card)")]
        self.assertGreaterEqual(sysstep.count("FIRSTBOOT_BIN="), 2, "native (CI) and builder-VM paths must both pass FIRSTBOOT_BIN")

    def test_the_vm_build_forwards_it_into_the_builder(self):
        sysstep = self.rb[self.rb.index("    system)"):self.rb.index("    card)")]
        self.assertRegex(sysstep, r"(?s)export WORK=.*?FIRSTBOOT_BIN=.*?if \[ \$NATIVE")


if __name__ == "__main__":
    unittest.main()

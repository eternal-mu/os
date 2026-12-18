"""melonDS patch 0011: the debug-log cap (melonds/eternalos/log_cap.h). The header is built and run natively by tests/melonds/log_cap_test.cpp (needs g++),
and the patch must put it in front of Platform::Log for Debug-level lines only."""
import os, re, shutil, subprocess, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
PATCH = open(os.path.join(ROOT, "melonds", "patches", "0011-eternalos-log-cap.patch")).read()


@unittest.skipUnless(shutil.which("g++"), "no g++")
class Cap(unittest.TestCase):
    def test_host_test_passes(self):
        with tempfile.TemporaryDirectory() as t:
            b = subprocess.run(["g++", "-std=c++20", "-Wall", "-Wextra", "-pthread", "-I", os.path.join(ROOT, "melonds", "eternalos"),
                                os.path.join(ROOT, "tests", "melonds", "log_cap_test.cpp"), "-o", os.path.join(t, "t")], capture_output=True, text=True)
            self.assertEqual(b.returncode, 0, b.stderr)
            r = subprocess.run([os.path.join(t, "t")], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("0 failed", r.stdout)


class Wired(unittest.TestCase):
    def test_platform_log_asks_the_cap_for_debug_lines_only(self):
        self.assertIn('+#include "eternalos/log_cap.h"', PATCH)
        self.assertRegex(PATCH, r"\+\s+unsigned dropped = 0;\n\+\s+if \(!EternalOS::DebugLogCap\(\)\.Allow\(level == LogLevel::Debug, fmt, EternalOS::MonoMillis\(\), dropped\)\)\n\+\s+return;")
        self.assertRegex(PATCH, r"if \(dropped\)\n\+\s+printf\(")

    def test_the_cap_is_keyed_by_the_format_string_not_the_text(self):
        # fmt is a string literal: one key per call site, however many values it prints (the channel number changes every line)
        self.assertIn("fmt,", PATCH)
        self.assertNotIn("vsnprintf", PATCH)

    def test_readme_lists_it(self):
        self.assertIn("0011-eternalos-log-cap", open(os.path.join(ROOT, "melonds", "patches", "README")).read())

    def test_applies_on_the_pinned_tree_with_the_series(self):
        src = os.environ.get("MELONDS_SRC")
        if not src or not os.path.isdir(os.path.join(src, ".git")): self.skipTest("no MELONDS_SRC melonDS checkout")
        pin = re.search(r"^commit=(\w+)", open(os.path.join(ROOT, "melonds", "PIN")).read(), re.M).group(1)
        r = subprocess.run([os.path.join(ROOT, "tools", "apply-patches.sh"), src, os.path.join(ROOT, "melonds", "patches"), pin], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("applied: 0011-eternalos-log-cap.patch", r.stdout)


if __name__ == "__main__":
    unittest.main()

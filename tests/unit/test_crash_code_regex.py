"""The crash/report id regex lives in one place (sysbridge/crashwatch.py); usbbridge and report use it, they do not copy it."""
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, os.path.join(ROOT, "sysbridge"))
sys.path.insert(0, ROOT)
import crashwatch  # noqa: E402
import report  # noqa: E402
from usbbridge import service  # noqa: E402


class CrashCodeRegex(unittest.TestCase):
    def test_one_definition_shared(self):
        self.assertIs(report.CODE, crashwatch.CODE)
        self.assertIs(service.CRASH_CODE, crashwatch.CODE)

    def test_no_second_copy_of_the_pattern(self):
        for f in ("sysbridge/report.py", "usbbridge/service.py"):
            src = open(os.path.join(ROOT, f)).read()
            self.assertNotIn("2-9A-HJKMNP-Z", src, f)

    def test_accepts_and_rejects(self):
        self.assertTrue(crashwatch.CODE.match("KR-2345-ABCD"))
        for bad in ("KR-2345-ABCI", "KR-1234-ABCD", "kr-2345-ABCD", "KR-2345-ABCD\n..", "KR-2345-ABC"):
            self.assertFalse(crashwatch.CODE.match(bad), bad)


if __name__ == "__main__":
    unittest.main()

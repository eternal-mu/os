"""docs/system-apps.md stays true: every file it names exists, every Settings page is in its row tables, the device steps are numbered without a gap."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "sysbridge"))
import schema  # noqa: E402

DOC = open(os.path.join(REPO, "docs", "system-apps.md")).read()


class SystemAppsDoc(unittest.TestCase):
    def test_every_file_it_names_exists(self):
        for tok in sorted(set(re.findall(r"`([A-Za-z0-9_./-]+\.(?:py|c|h|cpp|sh|md|yml|json))`", DOC))):
            if "/" in tok:
                self.assertTrue(os.path.exists(os.path.join(REPO, tok)), tok)

    def test_every_page_of_both_applets_has_rows_in_the_tables(self):
        for p in list(schema.PAGES) + list(schema.DS_PAGES):
            self.assertIn("| %s |" % p["title"], DOC, p["id"])

    def test_the_device_steps_are_numbered_one_up(self):
        steps = [int(n) for n in re.findall(r"^(\d+)\. ", DOC.split("## Device steps", 1)[1], re.M)]
        self.assertEqual(steps, list(range(1, len(steps) + 1)))
        self.assertGreaterEqual(len(steps), 15)


if __name__ == "__main__":
    unittest.main()

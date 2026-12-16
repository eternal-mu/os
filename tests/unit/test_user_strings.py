"""No old product name (ds-os / eternalos / eternalos) in anything a user sees: see tools/check_user_strings.py and docs/naming.md."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
import check_user_strings as cus  # noqa: E402


class UserStrings(unittest.TestCase):
    def test_no_old_names_in_user_visible_sources(self):
        hits = cus.scan()
        self.assertEqual(hits, [], "old product name in user-visible text:\n" + "\n".join(f"{f}:{n}: {s}" for f, n, s in hits))

    def test_guard_sees_a_planted_hit(self):
        self.assertTrue(cus.OLD.search("Install ds-os") and cus.OLD.search("Duo 3DS") and cus.OLD.search("ETERNALOS"))
        self.assertFalse(cus.OLD.search("EternalOS"))
        self.assertFalse(cus.OLD.search(cus.MACHINE.sub(" ", "/run/eternalos/x eternalos-adb.service ETERNALOS_CTL eos:sb eternalos.debug=1")))
        self.assertTrue(cus.OLD.search(cus.MACHINE.sub(" ", "the ds-os version")))


if __name__ == "__main__":
    unittest.main()

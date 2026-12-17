"""No old product name (EternalOS / ds-os / eternalos / eternalos) in anything a user sees: see tools/check_user_strings.py and docs/naming.md."""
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
        d, o = "Du" + "et", "Duo " + "3DS"                     # earlier names, in pieces so this file carries none
        self.assertTrue(cus.OLD.search("Install ds-os") and cus.OLD.search(o))
        for old in (d + "OS", d.upper() + "OS", d + " OS", d + " Connect", "Install " + d + "OS now"):
            self.assertTrue(cus.OLD_NAME.search(old), old)
        for ok in ("EternalOS", "ETERNALOS", "EternalOS Connect", "eternalos-mode", "ETERNALESP", "ETERNALOS_SOURCE_KEY"):
            self.assertFalse(cus.OLD_NAME.search(ok), ok)
        self.assertTrue(cus.HOSTNAME_SET.search("echo " + d.lower() + "os > $ROOT/etc/hostname; printf x"))
        self.assertFalse(cus.HOSTNAME_SET.search("echo eternalos > /etc/hostname"))
        for url in ("https://eternal.mu/" + d.lower() + "/connect", "github.com/" + "eter" + "nal-mu/" + d.lower() + "os", "http://" + d.lower() + "os.local:8731/"):
            self.assertTrue(cus.OLD_URL.search(url), url)
        self.assertFalse(cus.OLD_URL.search("https://eternal.mu/os/connect") or cus.OLD_URL.search("github.com/eternal-mu/os"))
        self.assertFalse(cus.OLD_NAME.search(cus.MACHINE.sub(" ", "/storage/eternalos ETERNALOS_SOURCE_KEY eternalos-games-sync.service")))
        self.assertFalse(cus.OLD.search(cus.MACHINE.sub(" ", "/run/eternalos/x eternalos-adb.service ETERNALOS_CTL eos:sb eternalos.debug=1")))
        self.assertTrue(cus.OLD.search(cus.MACHINE.sub(" ", "the ds-os version")))

    def test_american_english(self):
        hits = cus.scan_british()
        self.assertEqual(hits, [], "British spelling in user-visible text:\n" + "\n".join(f"{f}:{n}: {s}" for f, n, s in hits))

    def test_british_guard_sees_planted_words(self):
        for bad in ("Pick a colour", "Your favourites", "Behaviour", "centre it", "Customise", "Cancelled", "grey out", "Initialising"):
            self.assertTrue(cus.BRIT_BAD.search(cus.BRIT_DROP.sub(" ", bad)), bad)
        for ok in ("Pick a color", "user.colour key", "see licences/texts", "`colour`", "the license", "Canceled"):
            self.assertFalse(cus.BRIT_BAD.search(cus.BRIT_DROP.sub(" ", ok)), ok)


if __name__ == "__main__":
    unittest.main()

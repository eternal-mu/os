"""The Other home's settings files (modes/common/othercfg.py): the account file under mlc01/usr/save/system/act/<id>/account.dat (name, birthday) and
Other's settings.xml (console language). All bytes are synthetic, built to the layout read from a real store."""
import os, sys, unittest
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "..", "modes", "common"))
import guestcfg  # noqa: E402
import othercfg as w  # noqa: E402


def crc16(b, c=0):
    for x in b:
        c ^= x << 8
        for _ in range(8): c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
    return c


def mii_data(name="Mii"):
    body = bytearray(94); body[0] = 1; body[0x1A:0x1A + 20] = name.encode("utf-16-le").ljust(20, b"\0")
    return bytes(body) + crc16(body).to_bytes(2, "big")


def account(name="Mii", month=0, day=0, year=0, extra="", pid="80000001"):
    mn = name.encode("utf-16-be").ljust(22, b"\0").hex()
    return ("AccountInstance_20120705\nPersistentId=%s\nTransferableIdBase=2000004600000001\nUuid=%s\nMiiData=%s\nMiiName=%s\nAccountId=\n"
            "BirthYear=%x\nBirthMonth=%x\nBirthDay=%x\nGender=0\nEmailAddress=\nCountry=0\nSimpleAddressId=0\nPrincipalId=0\nIsPasswordCacheEnabled=0\n"
            "AccountPasswordCache=%s\n%s" % (pid, "ab" * 16, mii_data(name).hex(), mn, year, month, day, "0" * 64, extra)).encode()


def settings(lang=1, account_id="2147483649"):
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<content>\n    <mlc_path>/x/mlc01</mlc_path>\n    <console_language>%s</console_language>\n"
            "    <Account>\n        <PersistentId>%s</PersistentId>\n    </Account>\n</content>\n" % (lang, account_id)).encode()


class Account(unittest.TestCase):
    def test_reads_name_and_birthday(self):
        r = w.account_read(account("Ada", 3, 14))
        self.assertEqual((r["nickname"], r["birthday"]), ("Ada", "3-14"))

    def test_a_birthday_not_set_reads_as_nothing(self):
        self.assertIsNone(w.account_read(account("Ada"))["birthday"])
        self.assertIsNone(w.account_read(account("Ada", 13, 1))["birthday"])
        self.assertIsNone(w.account_read(account("Ada", 2, 32))["birthday"])

    def test_hex_month_twelve(self):
        self.assertEqual(w.account_read(account("Ada", 12, 31))["birthday"], "12-31")

    def test_a_ten_character_name_and_non_ascii(self):
        self.assertEqual(w.account_read(account("Ten_Chars!"))["nickname"], "Ten_Chars!")
        self.assertEqual(w.account_read(account("Zoë"))["nickname"], "Zoë")

    def test_an_empty_name_reads_as_nothing(self):
        self.assertIsNone(w.account_read(account(""))["nickname"])

    def test_malformed_files_raise_and_change_nothing(self):
        good = account("Ada", 3, 14)
        for bad in (b"", b"\xff\xfe", b"AccountInstance_20120705\n", b"Other\nMiiName=00\n", good.replace(b"MiiName=", b"MiiNam=", 1),
                    good.replace(b"AccountInstance_20120705", b"AccountInstance_20990101", 1), good.replace(b"MiiName=0041", b"MiiName=00zz", 1),
                    good.replace(b"BirthDay=e", b"BirthDay=zz", 1), good + b"MiiName=00410000\n", good[:-30], good[:-1], good.replace(b"BirthDay=e\n", b"", 1)):
            with self.assertRaises(guestcfg.FormatError, msg=bad[:40]): w.account_read(bad)

    def test_put_changes_only_the_fields_asked(self):
        old = account("Ada", 3, 14, year=1999, extra="Tail=keep\n")
        new = w.account_put(old, nickname="Bo", birthday="12-5")
        r = w.account_read(new)
        self.assertEqual((r["nickname"], r["birthday"]), ("Bo", "12-5"))
        lines = lambda b: dict(l.split(b"=", 1) for l in b.split(b"\n")[1:] if b"=" in l)
        a, b = lines(old), lines(new)
        self.assertEqual({k for k in a if a[k] != b[k]}, {b"MiiName", b"BirthMonth", b"BirthDay"})
        self.assertEqual(a[b"MiiData"], b[b"MiiData"])                    # the Mii itself is art: never touched
        self.assertTrue(new.endswith(b"Tail=keep\n")); self.assertEqual(len(b[b"MiiName"]), 44)

    def test_put_with_nothing_asked_is_the_same_bytes(self):
        old = account("Ada", 3, 14)
        self.assertEqual(w.account_put(old), old)
        self.assertEqual(w.account_put(old, nickname="Ada", birthday="3-14"), old)

    def test_put_refuses_what_the_account_cannot_hold(self):
        old = account("Ada")
        for kw in ({"nickname": ""}, {"nickname": "x" * 11}, {"nickname": "\U0001F600" * 6}, {"nickname": "a\nb"}, {"birthday": "0-1"}, {"birthday": "2-32"},
                   {"birthday": "x"}, {"birthday": "13-1"}):
            with self.assertRaises(ValueError, msg=kw): w.account_put(old, **kw)

    def test_put_on_a_malformed_file_raises(self):
        with self.assertRaises(guestcfg.FormatError): w.account_put(b"junk\n", nickname="Bo")


class Language(unittest.TestCase):
    def test_reads_the_six_languages_the_homes_share(self):
        for n, code in guestcfg.LANG.items(): self.assertEqual(w.lang_read(settings(n)), code)

    def test_other_languages_and_nonsense_read_as_nothing(self):
        for v in (6, 7, 11, 99, "x", ""): self.assertIsNone(w.lang_read(settings(v)), v)
        self.assertIsNone(w.lang_read(b"<content></content>"))

    def test_put_changes_only_that_element(self):
        old = settings(1); new = w.lang_put(old, "fr")
        self.assertEqual(new, old.replace(b"<console_language>1<", b"<console_language>2<"))
        self.assertEqual(w.lang_read(new), "fr")

    def test_put_adds_the_element_when_the_file_has_none(self):
        old = b"<?xml version=\"1.0\"?>\n<content>\n    <fullscreen>true</fullscreen>\n</content>\n"
        new = w.lang_put(old, "de")
        self.assertEqual(w.lang_read(new), "de"); self.assertIn(b"<fullscreen>true</fullscreen>", new)

    def test_put_same_language_is_the_same_bytes(self):
        self.assertEqual(w.lang_put(settings(2), "fr"), settings(2))

    def test_put_refuses_an_unknown_language_and_a_file_that_is_not_settings(self):
        with self.assertRaises(ValueError): w.lang_put(settings(1), "xx")
        for bad in (b"", b"<content", b"<other></other>", b"\xff"):
            with self.assertRaises(guestcfg.FormatError): w.lang_put(bad, "fr")
            with self.assertRaises(guestcfg.FormatError): w.lang_read(bad)


class Where(unittest.TestCase):
    def test_the_selected_account_comes_from_settings(self):
        self.assertEqual(w.account_id(settings(1, "2147483649"), ["80000001", "80000002"]), "80000001")
        self.assertEqual(w.account_id(settings(1, "2147483650"), ["80000001", "80000002"]), "80000002")

    def test_without_settings_one_account_dir_is_it_and_two_are_ambiguous(self):
        self.assertEqual(w.account_id(None, ["80000001"]), "80000001")
        self.assertIsNone(w.account_id(None, ["80000001", "80000002"]))
        self.assertIsNone(w.account_id(None, []))

    def test_a_selected_account_with_no_directory_is_nothing(self):
        self.assertIsNone(w.account_id(settings(1, "2147483650"), ["80000001"]))
        self.assertIsNone(w.account_id(settings(1, "../x"), ["80000001"]))


if __name__ == "__main__":
    unittest.main()

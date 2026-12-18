"""The words on the settings applets (sysbridge/schema.py for every applet, the 3DS applet's own table in settings-app/shared/applet.c): complete sentences,
American spelling, one wording for the same fact, labels that read like a person wrote them."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "sysbridge"))
import schema  # noqa: E402

BRITISH = re.compile(r"\b(licen[cs]e[sd]?|colou?r|behaviou?r|cancell?ed|neighbou?r|centre|grey|favou?rite|organis\w*|catalogue)\b", re.I)
BRITISH_ONLY = re.compile(r"\b(licences?|colours?|behaviours?|neighbours?|centre|grey|favourite|organis\w*|catalogue)\b", re.I)


def applet_table():
    """[(label or None, help)] for every row of the 3DS applet's tables (the home list and the page menus)."""
    src = open(os.path.join(REPO, "settings-app", "shared", "applet.c")).read()
    start, end = src.index("static const Item home[]"), src.index("static int switch_row")
    return re.findall(r'\{(NULL|"(?:[^"\\]|\\.)*")\s*,\s*("(?:[^"\\]|\\.)*")\s*,\s*-?\d+\}', src[start:end])


def unq(s):
    return s.strip('"').replace("\\n", " ")


class AppletText(unittest.TestCase):
    def test_the_applet_table_was_found(self):
        self.assertGreater(len(applet_table()), 60)

    def test_every_3ds_description_is_a_finished_sentence_without_a_hole(self):
        for label, hlp in applet_table():
            h = unq(hlp)
            where = "%s: %s" % (unq(label), h)
            self.assertRegex(h, r"[.?]$", where)
            self.assertNotRegex(h, r"@ |<|>|\s{2}", "an address placeholder was lost from " + where)
            self.assertNotRegex(h, BRITISH_ONLY, where)

    def test_schema_texts_are_finished_sentences_in_american_english(self):
        for k, m in schema.META.items():
            if m.get("help"):
                self.assertRegex(m["help"], r"[.?]$", k)
                self.assertNotRegex(m["help"], BRITISH_ONLY, k)
            self.assertNotRegex(m.get("label") or "", BRITISH_ONLY, k)
        for p in list(schema.PAGES) + list(schema.DS_PAGES):
            for r in p["rows"]:
                if r.get("help"):
                    self.assertRegex(r["help"], r"[.?]$", "%s %s" % (p["id"], r.get("label")))
                    self.assertNotRegex(r["help"], r"@<|<[a-z]", "%s %s" % (p["id"], r.get("label")))

    def test_a_choice_without_its_own_label_is_a_plain_word_that_capitalizes_well(self):
        """A product name (melonDS) needs its own entry: capitalize() would print Melonds."""
        for k, m in schema.META.items():
            for c in m.get("choices") or []:
                if c not in schema.CHOICE_LABELS:
                    self.assertRegex(c, r"^[a-z0-9]+$", "%s choice %s" % (k, c))
        self.assertEqual(schema.CHOICE_LABELS["melonds"], "melonDS")
        self.assertEqual(schema.CHOICE_LABELS["dsperate"], "DSperate")

    def test_the_lid_row_names_the_lid_once(self):
        self.assertEqual(schema.META["overlay.lid.close"]["label"].lower().count("lid"), 1)
        self.assertNotIn("lid's lid", schema.META["overlay.lid.close"]["label"])

    def test_achievements_rows_say_the_same_thing_in_every_applet(self):
        """applet.c was reworded when the PSP home got achievements; the schema (DS and DSi applets, overlay) said the old thing."""
        table = {unq(l): unq(h) for l, h in applet_table() if l != "NULL"}
        for key, label in (("ra.enabled", "Achievements"), ("ra.hardcore", "Hardcore")):
            for s in (schema.META[key]["help"], table[label]):
                self.assertIn("PSP", s, key)
        self.assertIn("DS, DSi, PSP and classic console games", schema.META["ra.enabled"]["help"])

    def test_the_resolution_and_addresses_rows_explain_themselves(self):
        table = {unq(l): unq(h) for l, h in applet_table() if l != "NULL"}
        self.assertGreater(len(table["Addresses"].split()), 5)
        self.assertNotIn("root@", table["Addresses"])
        self.assertGreater(len(table["Internal Resolution"].split()), 5)

    def test_the_license_page_says_so_in_american_english_when_the_list_is_missing(self):
        import tempfile
        from backends import FakeWifi
        from sysbridge import Bridge
        with tempfile.TemporaryDirectory() as d:
            r = Bridge(FakeWifi({}), licences_dir=os.path.join(d, "none")).handle({"cmd": "about.licences"})
        self.assertEqual(r["licences"], [])
        self.assertNotRegex(r["text"], BRITISH_ONLY)
        self.assertIn("license", r["text"])


if __name__ == "__main__":
    unittest.main()
